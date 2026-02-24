from fastapi import APIRouter, Depends, Query, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import Dict, List
from app.deps import get_db
from app.services.semantic_matching_service import SemanticMatchingService
from app.services.semantic_matching_singleton import get_semantic_service
import numpy as np
from sklearn.metrics.pairwise import cosine_similarity
from pydantic import BaseModel
import asyncio

router = APIRouter()

INBUILT_SIMILARITY_THRESHOLD = 0.85  # skip inbuilt hazard if too similar to a user hazard


class BulkMatchRequest(BaseModel):
    hazop_study_id: str
    combos: List[Dict[str, str]]
    top_k: int = 5
    absolute_threshold: float = 0.15
    relative_threshold: float = 0.1
    use_llm: bool = True
    llm_batch_size: int = 10
    inbuilt_hazards: List[Dict] = []  # [{hazard_id, name, description}, ...]


class BulkMatchResult(BaseModel):
    functionId: str
    guidewordId: str
    matches: List[Dict]


@router.post("/bulk-match")
async def bulk_match_hazards(
    request: BulkMatchRequest,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    semantic_service = await get_semantic_service(db)

    from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
    from app.repos.hazard_mapping_repo import HazardMappingRepository

    func_repo = FunctionRepository(db)
    gw_repo = GuidewordRepository(db)
    hazard_repo = HazardRepository(db)
    mapping_repo = HazardMappingRepository(db)

    # ── Fetch all study data once, in parallel ────────────────────────────────
    all_functions, all_guidewords, all_hazards = await asyncio.gather(
        func_repo.get_by_study_id(request.hazop_study_id),
        gw_repo.get_by_study_id(request.hazop_study_id),
        hazard_repo.get_by_study_id(request.hazop_study_id),
    )

    # Only bail if BOTH study hazards AND inbuilt hazards are empty
    if not all_hazards and not request.inbuilt_hazards:
        return {"results": [], "selected_inbuilt_hazards": []}

    func_map = {str(f.id): f for f in all_functions}
    gw_map = {str(g.id): g for g in all_guidewords}

    # ── Build hazard_dicts from study hazards ─────────────────────────────────
    hazard_dicts = [
        {
            "hazard_id": h.hazard_id,
            "hazard_name": h.name,
            "hazard_description": getattr(h, "description", "") or "",
            "mongodb_id": str(h.id),
        }
        for h in all_hazards
    ]

    # ── Merge inbuilt hazards — with deduplication ────────────────────────────
    existing_hazard_ids = {h.hazard_id for h in all_hazards}

    # Pre-compute embeddings for existing study hazards (for similarity check)
    existing_embeddings = await asyncio.gather(*[
        semantic_service.get_or_compute_embedding(
            h.name, "hazard", h.hazard_id,
            description=getattr(h, "description", "") or "",
        )
        for h in all_hazards
    ]) if all_hazards else []

    new_inbuilt_hazards = []
    for h in request.inbuilt_hazards:
        # ── Check 1: exact ID match — skip ────────────────────────────────────
        if h["hazard_id"] in existing_hazard_ids:
            print(f"⏭️ Skipping inbuilt {h['hazard_id']} — ID already in study")
            continue

        # ── Check 2: semantic similarity — user hazard always wins ────────────
        if existing_embeddings:
            inbuilt_emb = await semantic_service.get_or_compute_embedding(
                h["name"], "hazard", h["hazard_id"],
                description=h.get("description", ""),
            )
            similarities = cosine_similarity(
                inbuilt_emb.reshape(1, -1),
                np.vstack(existing_embeddings)
            )[0]
            max_sim = float(np.max(similarities))
            most_similar = all_hazards[int(np.argmax(similarities))]

            if max_sim >= INBUILT_SIMILARITY_THRESHOLD:
                print(
                    f"⏭️ Skipping inbuilt {h['hazard_id']} '{h['name']}' — "
                    f"too similar to user hazard '{most_similar.hazard_id} {most_similar.name}' "
                    f"({max_sim:.2f})"
                )
                continue

        new_inbuilt_hazards.append(h)

    inbuilt_hazard_ids = {h["hazard_id"] for h in new_inbuilt_hazards}

    if new_inbuilt_hazards:
        for h in new_inbuilt_hazards:
            hazard_dicts.append({
                "hazard_id": h["hazard_id"],
                "hazard_name": h["name"],
                "hazard_description": h.get("description", ""),
                "mongodb_id": None,  # not yet saved to study
            })
        print(f"✅ Merged {len(new_inbuilt_hazards)} inbuilt hazards into matching pool")

    # ── Build embedding matrix AFTER full hazard_dicts is ready ──────────────
    # existing_embeddings already computed above — reuse them
    # Compute embeddings for inbuilt hazards that passed dedup
    inbuilt_embeddings = await asyncio.gather(*[
        semantic_service.get_or_compute_embedding(
            h["name"], "hazard", h["hazard_id"],
            description=h.get("description", ""),
        )
        for h in new_inbuilt_hazards
    ]) if new_inbuilt_hazards else []

    all_embeddings = list(existing_embeddings) + list(inbuilt_embeddings)
    hazard_matrix = np.vstack(all_embeddings)  # always has data now

    # ── Step 1: Resolve ALL overrides in parallel ─────────────────────────────
    all_overrides = await mapping_repo.get_by_study_id(request.hazop_study_id)
    override_map = {
        (o.function_id, o.guideword_id): o
        for o in all_overrides
    }

    final_results: Dict[str, Dict] = {}
    needs_ai: List[Dict] = []

    for combo in request.combos:
        func = func_map.get(combo["functionId"])
        gw = gw_map.get(combo["guidewordId"])
        result_key = f"{combo['functionId']}|{combo['guidewordId']}"

        if not func or not gw:
            final_results[result_key] = {
                "functionId": combo["functionId"],
                "guidewordId": combo["guidewordId"],
                "matches": [],
                "method": "not_found",
            }
            continue

        override = override_map.get((func.function_id, gw.guideword_id))

        if override:
            override_matches = []
            for hazard_id in override.hazard_ids:
                hazard = next((h for h in all_hazards if h.hazard_id == hazard_id), None)
                if hazard:
                    override_matches.append({
                        "hazard_id": hazard.hazard_id,
                        "hazard_name": hazard.name,
                        "hazard_description": getattr(hazard, "description", "") or "",
                        "mongodb_id": str(hazard.id),
                        "source": "manual_override",
                    })
            final_results[result_key] = {
                "functionId": combo["functionId"],
                "guidewordId": combo["guidewordId"],
                "matches": override_matches,
                "method": "manual_override",
            }
            print(f"✅ Override: {result_key} → {len(override_matches)} hazards")
            continue

        needs_ai.append({
            "functionId": combo["functionId"],
            "guidewordId": combo["guidewordId"],
            "function_id": func.function_id,
            "guideword_id": gw.guideword_id,
            "function_name": func.name,
            "function_description": getattr(func, "description", "") or "",
            "guideword_name": gw.name,
            "guideword_description": getattr(gw, "description", "") or "",
            "_func": func,
            "_gw": gw,
        })

    print(f"📊 {len(final_results)} overrides resolved, {len(needs_ai)} combos need AI")

    # ── Step 2: Batched LLM matching ──────────────────────────────────────────
    llm_results: Dict[str, List[Dict]] = {}

    if request.use_llm and needs_ai:
        llm_results = await semantic_service.match_hazards_batch_llm(
            combos=needs_ai,
            hazards=hazard_dicts,  # full list including inbuilt
            top_k=request.top_k,
            batch_size=request.llm_batch_size,
        )

    # ── Step 3: Embedding fallback for LLM errors, in parallel ───────────────
    async def compute_embedding_fallback(combo_info: Dict) -> tuple[str, Dict]:
        result_key = f"{combo_info['functionId']}|{combo_info['guidewordId']}"
        func = combo_info["_func"]
        gw = combo_info["_gw"]

        combined_emb = await semantic_service.compute_function_guideword_embedding(
            func.name, gw.name, func.function_id, gw.guideword_id
        )
        # hazard_matrix includes both study + inbuilt embeddings
        similarities = cosine_similarity(combined_emb.reshape(1, -1), hazard_matrix)[0]

        matches = []
        for i, score in enumerate(similarities):
            if score >= request.absolute_threshold:
                match = hazard_dicts[i].copy()
                match["similarity_score"] = float(score)
                match["source"] = "embedding"
                matches.append(match)

        matches.sort(key=lambda x: x["similarity_score"], reverse=True)
        if matches:
            best = matches[0]["similarity_score"]
            matches = [m for m in matches if m["similarity_score"] >= best - request.relative_threshold]
        matches = matches[:request.top_k]

        return result_key, {
            "functionId": combo_info["functionId"],
            "guidewordId": combo_info["guidewordId"],
            "matches": matches,
            "method": "embedding",
        }

    needs_embedding_fallback = []

    for combo_info in needs_ai:
        result_key = f"{combo_info['functionId']}|{combo_info['guidewordId']}"
        llm_key = f"{combo_info['function_id']}|{combo_info['guideword_id']}"

        if llm_key in llm_results:
            final_results[result_key] = {
                "functionId": combo_info["functionId"],
                "guidewordId": combo_info["guidewordId"],
                "matches": llm_results[llm_key],
                "method": "llm_matching",
            }
        else:
            needs_embedding_fallback.append(combo_info)

    if needs_embedding_fallback:
        print(f"🧠 Running {len(needs_embedding_fallback)} embedding fallbacks in parallel")
        fallback_results = await asyncio.gather(*[
            compute_embedding_fallback(c) for c in needs_embedding_fallback
        ])
        for result_key, result in fallback_results:
            final_results[result_key] = result

    # ── Return in original request order ─────────────────────────────────────
    ordered_results = [
        final_results.get(
            f"{c['functionId']}|{c['guidewordId']}",
            {"functionId": c["functionId"], "guidewordId": c["guidewordId"], "matches": [], "method": "not_found"},
        )
        for c in request.combos
    ]

    # ── Collect which inbuilt hazard IDs were selected by LLM ────────────────
    selected_inbuilt_ids: set[str] = set()

    for result in ordered_results:
        for match in result.get("matches", []):
            hid = match.get("hazard_id")
            if hid and hid in inbuilt_hazard_ids:
                selected_inbuilt_ids.add(hid)

    selected_inbuilt_hazards = [
        h for h in new_inbuilt_hazards
        if h["hazard_id"] in selected_inbuilt_ids
    ]

    print(f"✅ LLM selected {len(selected_inbuilt_hazards)} inbuilt hazards to save")

    return {
        "results": ordered_results,
        "selected_inbuilt_hazards": selected_inbuilt_hazards,
    }


@router.get("/match-hazards-with-override")
async def match_hazards_with_override(
    hazop_study_id: str = Query(..., description="HAZOP Study ID"),
    function_id: str = Query(..., description="Function ID (e.g., F001)"),
    guideword_id: str = Query(..., description="Guideword ID (e.g., GW001)"),
    top_k: int = Query(10, ge=1, le=50, description="Maximum number of results"),
    absolute_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Minimum similarity score"),
    relative_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Relative threshold"),
    use_llm_fallback: bool = Query(True, description="Use LLM when no semantic matches found"),
    db: AsyncIOMotorDatabase = Depends(get_db)
) -> Dict:
    print(f"\n🔍 Match request: study={hazop_study_id}, func={function_id}, gw={guideword_id}")
    print(f"  threshold={absolute_threshold}")

    service = await get_semantic_service(db)

    try:
        result = await service.match_hazards_with_override_check(
            hazop_study_id=hazop_study_id,
            function_id=function_id,
            guideword_id=guideword_id,
            top_k=top_k,
            absolute_threshold=absolute_threshold,
            relative_threshold=relative_threshold,
            use_llm_fallback=use_llm_fallback,
        )

        print(f"✅ Service returned: method={result.get('method')}, matches={result.get('total_matches')}")

        return {
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id,
            "matchingStrategy": result.get("method", "semantic"),
            "totalMatches": result.get("total_matches", 0),
            "matches": result.get("matches", []),
            **result,
        }

    except HTTPException as http_exc:
        print(f"⚠️ HTTPException caught: {http_exc.status_code} - {http_exc.detail}")
        return {
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id,
            "matchingStrategy": "semantic",
            "totalMatches": 0,
            "matches": [],
            "success": False,
            "error": http_exc.detail,
        }

    except Exception as e:
        print(f"❌ ERROR in route: {str(e)}")
        import traceback
        traceback.print_exc()
        return {
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id,
            "matchingStrategy": "semantic",
            "totalMatches": 0,
            "matches": [],
            "success": False,
            "error": str(e),
        }


@router.post("/precompute-embeddings")
async def precompute_embeddings(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    print(f"\n🧠 Precompute request for study: {hazop_study_id}")

    service = await get_semantic_service(db)

    try:
        await service.batch_compute_embeddings(hazop_study_id)
        return {
            "message": f"Embeddings pre-computed for study {hazop_study_id}",
            "cache_size": len(service.embeddings_cache),
        }
    except Exception as e:
        print(f"❌ Error precomputing embeddings: {str(e)}")
        import traceback
        traceback.print_exc()
        return {
            "message": f"Failed to precompute embeddings: {str(e)}",
            "cache_size": 0,
        }


@router.get("/match-hazards")
async def match_hazards(
    hazop_study_id: str = Query(..., description="HAZOP Study ID"),
    function_id: str = Query(..., description="Function ID (e.g., F001)"),
    guideword_id: str = Query(..., description="Guideword ID (e.g., GW001)"),
    top_k: int = Query(10, ge=1, le=50, description="Maximum number of results"),
    absolute_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Minimum similarity score"),
    relative_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Include hazards within this range of best match"),
    use_relative_threshold: bool = Query(True, description="Use relative threshold strategy"),
    db: AsyncIOMotorDatabase = Depends(get_db)
) -> Dict:
    service = await get_semantic_service(db)

    matches = await service.find_matching_hazards(
        hazop_study_id=hazop_study_id,
        function_id=function_id,
        guideword_id=guideword_id,
        top_k=top_k,
        absolute_threshold=absolute_threshold,
        relative_threshold=relative_threshold,
        use_relative_threshold=use_relative_threshold,
    )

    return {
        "hazop_study_id": hazop_study_id,
        "function_id": function_id,
        "guideword_id": guideword_id,
        "total_matches": len(matches),
        "matches": matches,
        "parameters": {
            "top_k": top_k,
            "absolute_threshold": absolute_threshold,
            "relative_threshold": relative_threshold,
            "use_relative_threshold": use_relative_threshold,
        },
    }


@router.post("/calculate-confidence")
async def calculate_confidence_for_manual_mapping(
    hazop_study_id: str = Query(..., description="HAZOP Study ID"),
    function_id: str = Query(..., description="Function ID (e.g., F001)"),
    guideword_id: str = Query(..., description="Guideword ID (e.g., GW001)"),
    hazard_ids: List[str] = Query(..., description="List of hazard IDs"),
    db: AsyncIOMotorDatabase = Depends(get_db)
) -> Dict:
    print(f"\n🧮 Confidence request: study={hazop_study_id}, func={function_id}, gw={guideword_id}")
    print(f"  hazard_ids={hazard_ids}")

    service = await get_semantic_service(db)

    try:
        confidence_scores = await service.calculate_confidence_for_hazards(
            hazop_study_id=hazop_study_id,
            function_id=function_id,
            guideword_id=guideword_id,
            hazard_ids=hazard_ids,
        )

        if not confidence_scores:
            return {
                "hazard_confidences": {},
                "average_confidence": None,
                "max_confidence": None,
                "message": "No confidence scores calculated",
            }

        scores = list(confidence_scores.values())
        return {
            "hazard_confidences": confidence_scores,
            "average_confidence": round(sum(scores) / len(scores), 4),
            "max_confidence": round(max(scores), 4),
            "total_hazards": len(confidence_scores),
        }

    except Exception as e:
        print(f"❌ ERROR calculating confidence: {str(e)}")
        import traceback
        traceback.print_exc()
        return {
            "hazard_confidences": {},
            "average_confidence": None,
            "max_confidence": None,
            "error": str(e),
        }