# app/api/v1/semantic_matching.py

from fastapi import APIRouter, Depends, Query, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import Dict, List
from pydantic import BaseModel
import asyncio
import numpy as np
from sklearn.metrics.pairwise import cosine_similarity

from app.deps import get_db
from app.services.semantic_matching_singleton import get_semantic_service

router = APIRouter()

# Inbuilt hazards whose name embedding is within this similarity of an existing
# study hazard are considered duplicates and excluded from the matching pool.
INBUILT_SIMILARITY_THRESHOLD = 0.85


# =============================================================================
# REQUEST / RESPONSE MODELS
# =============================================================================

class BulkMatchRequest(BaseModel):
    hazop_study_id:    str
    combos:            List[Dict[str, str]]
    top_k:             int   = 5
    absolute_threshold: float = 0.15
    relative_threshold: float = 0.1
    use_llm:           bool  = True
    llm_batch_size:    int   = 10
    inbuilt_hazards:   List[Dict] = []  # [{hazard_id, name, description}, ...]


# =============================================================================
# BULK MATCH
# Three-tier pipeline per combo:
#   1. Manual override  → returned as-is
#   2. LLM matching     → batched Claude call
#   3. Embedding fallback → cosine similarity (only when LLM errors)
# =============================================================================

@router.post("/bulk-match")
async def bulk_match_hazards(
    request: BulkMatchRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
    from app.repos.hazard_mapping_repo import HazardMappingRepository

    semantic_service = await get_semantic_service(db)

    func_repo    = FunctionRepository(db)
    gw_repo      = GuidewordRepository(db)
    hazard_repo  = HazardRepository(db)
    mapping_repo = HazardMappingRepository(db)

    # Fetch all study data in parallel
    all_functions, all_guidewords, all_hazards = await asyncio.gather(
        func_repo.get_by_study_id(request.hazop_study_id),
        gw_repo.get_by_study_id(request.hazop_study_id),
        hazard_repo.get_by_study_id(request.hazop_study_id),
    )

    if not all_hazards and not request.inbuilt_hazards:
        return {"results": [], "selected_inbuilt_hazards": []}

    func_map = {str(f.id): f for f in all_functions}
    gw_map   = {str(g.id): g for g in all_guidewords}

    # ── Build hazard pool from study hazards ──────────────────────────────────
    hazard_dicts = [
        {
            "hazard_id":          h.hazard_id,
            "hazard_name":        h.name,
            "hazard_description": getattr(h, "description", "") or "",
            "mongodb_id":         str(h.id),
        }
        for h in all_hazards
    ]

    # ── Merge inbuilt hazards, deduplicating against existing study hazards ───
    existing_hazard_ids = {h.hazard_id for h in all_hazards}

    existing_embeddings = await asyncio.gather(*[
        semantic_service.get_or_compute_embedding(
            h.name, "hazard", h.hazard_id,
            description=getattr(h, "description", "") or "",
        )
        for h in all_hazards
    ]) if all_hazards else []

    new_inbuilt_hazards = []
    for h in request.inbuilt_hazards:
        # Skip exact ID matches
        if h["hazard_id"] in existing_hazard_ids:
            continue

        # Skip semantically near-duplicate hazards
        if existing_embeddings:
            inbuilt_emb = await semantic_service.get_or_compute_embedding(
                h["name"], "hazard", h["hazard_id"],
                description=h.get("description", ""),
            )
            similarities = cosine_similarity(
                inbuilt_emb.reshape(1, -1), np.vstack(existing_embeddings)
            )[0]
            if float(np.max(similarities)) >= INBUILT_SIMILARITY_THRESHOLD:
                continue

        new_inbuilt_hazards.append(h)

    inbuilt_hazard_ids = {h["hazard_id"] for h in new_inbuilt_hazards}

    for h in new_inbuilt_hazards:
        hazard_dicts.append({
            "hazard_id":          h["hazard_id"],
            "hazard_name":        h["name"],
            "hazard_description": h.get("description", ""),
            "mongodb_id":         None,  # not yet saved to study
        })

    # Compute embeddings for inbuilt hazards that passed deduplication,
    # then combine with existing study embeddings into a single matrix.
    inbuilt_embeddings = await asyncio.gather(*[
        semantic_service.get_or_compute_embedding(
            h["name"], "hazard", h["hazard_id"],
            description=h.get("description", ""),
        )
        for h in new_inbuilt_hazards
    ]) if new_inbuilt_hazards else []

    hazard_matrix = np.vstack(list(existing_embeddings) + list(inbuilt_embeddings))

    # ── Step 1: Resolve manual overrides ─────────────────────────────────────
    all_overrides = await mapping_repo.get_by_study_id(request.hazop_study_id)
    override_map  = {(o.function_id, o.guideword_id): o for o in all_overrides}

    final_results: Dict[str, Dict] = {}
    needs_ai:      List[Dict]      = []

    for combo in request.combos:
        func       = func_map.get(combo["functionId"])
        gw         = gw_map.get(combo["guidewordId"])
        result_key = f"{combo['functionId']}|{combo['guidewordId']}"

        if not func or not gw:
            final_results[result_key] = {
                "functionId":  combo["functionId"],
                "guidewordId": combo["guidewordId"],
                "matches":     [],
                "method":      "not_found",
            }
            continue

        override = override_map.get((func.function_id, gw.guideword_id))
        if override:
            override_matches = [
                {
                    "hazard_id":          h.hazard_id,
                    "hazard_name":        h.name,
                    "hazard_description": getattr(h, "description", "") or "",
                    "mongodb_id":         str(h.id),
                    "source":             "manual_override",
                }
                for hazard_id in override.hazard_ids
                for h in all_hazards
                if h.hazard_id == hazard_id
            ]
            final_results[result_key] = {
                "functionId":  combo["functionId"],
                "guidewordId": combo["guidewordId"],
                "matches":     override_matches,
                "method":      "manual_override",
            }
            continue

        needs_ai.append({
            "functionId":           combo["functionId"],
            "guidewordId":          combo["guidewordId"],
            "function_id":          func.function_id,
            "guideword_id":         gw.guideword_id,
            "function_name":        func.name,
            "function_description": getattr(func, "description", "") or "",
            "guideword_name":       gw.name,
            "guideword_description": getattr(gw, "description", "") or "",
            "_func":                func,
            "_gw":                  gw,
        })

    # ── Step 2: Batched LLM matching ──────────────────────────────────────────
    llm_results: Dict[str, List[Dict]] = {}
    if request.use_llm and needs_ai:
        llm_results = await semantic_service.match_hazards_batch_llm(
            combos=needs_ai,
            hazards=hazard_dicts,
            top_k=request.top_k,
            batch_size=request.llm_batch_size,
        )

    # ── Step 3: Embedding fallback for combos the LLM errored on ─────────────
    async def compute_embedding_fallback(combo_info: Dict) -> tuple[str, Dict]:
        result_key  = f"{combo_info['functionId']}|{combo_info['guidewordId']}"
        func        = combo_info["_func"]
        gw          = combo_info["_gw"]

        combined_emb = await semantic_service.compute_function_guideword_embedding(
            func.name, gw.name, func.function_id, gw.guideword_id
        )
        similarities = cosine_similarity(combined_emb.reshape(1, -1), hazard_matrix)[0]

        matches = [
            {**hazard_dicts[i], "similarity_score": float(score), "source": "embedding"}
            for i, score in enumerate(similarities)
            if score >= request.absolute_threshold
        ]
        matches.sort(key=lambda x: x["similarity_score"], reverse=True)
        if matches:
            best    = matches[0]["similarity_score"]
            matches = [m for m in matches if m["similarity_score"] >= best - request.relative_threshold]
        matches = matches[:request.top_k]

        return result_key, {
            "functionId":  combo_info["functionId"],
            "guidewordId": combo_info["guidewordId"],
            "matches":     matches,
            "method":      "embedding",
        }

    needs_embedding_fallback = []
    for combo_info in needs_ai:
        result_key = f"{combo_info['functionId']}|{combo_info['guidewordId']}"
        llm_key    = f"{combo_info['function_id']}|{combo_info['guideword_id']}"

        if llm_key in llm_results:
            final_results[result_key] = {
                "functionId":  combo_info["functionId"],
                "guidewordId": combo_info["guidewordId"],
                "matches":     llm_results[llm_key],
                "method":      "llm_matching",
            }
        else:
            needs_embedding_fallback.append(combo_info)

    if needs_embedding_fallback:
        fallback_results = await asyncio.gather(*[
            compute_embedding_fallback(c) for c in needs_embedding_fallback
        ])
        for result_key, result in fallback_results:
            final_results[result_key] = result

    # ── Return results in original request order ──────────────────────────────
    ordered_results = [
        final_results.get(
            f"{c['functionId']}|{c['guidewordId']}",
            {"functionId": c["functionId"], "guidewordId": c["guidewordId"], "matches": [], "method": "not_found"},
        )
        for c in request.combos
    ]

    # Collect which inbuilt hazards the LLM actually selected
    selected_inbuilt_ids = {
        match["hazard_id"]
        for result in ordered_results
        for match in result.get("matches", [])
        if match.get("hazard_id") in inbuilt_hazard_ids
    }
    selected_inbuilt_hazards = [
        h for h in new_inbuilt_hazards if h["hazard_id"] in selected_inbuilt_ids
    ]

    return {
        "results":                   ordered_results,
        "selected_inbuilt_hazards":  selected_inbuilt_hazards,
    }


# =============================================================================
# SINGLE-PAIR MATCH WITH OVERRIDE CHECK
# =============================================================================

@router.get("/match-hazards-with-override")
async def match_hazards_with_override(
    hazop_study_id:     str   = Query(...),
    function_id:        str   = Query(...),
    guideword_id:       str   = Query(...),
    top_k:              int   = Query(10, ge=1, le=50),
    absolute_threshold: float = Query(0.3, ge=0.0, le=1.0),
    relative_threshold: float = Query(0.3, ge=0.0, le=1.0),
    use_llm_fallback:   bool  = Query(True),
    db: AsyncIOMotorDatabase  = Depends(get_db),
) -> Dict:
    service = await get_semantic_service(db)

    _base = {"hazop_study_id": hazop_study_id, "function_id": function_id, "guideword_id": guideword_id}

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
        return {
            **_base,
            "matchingStrategy": result.get("method", "semantic"),
            "totalMatches":     result.get("total_matches", 0),
            "matches":          result.get("matches", []),
            **result,
        }

    except HTTPException as e:
        return {**_base, "matchingStrategy": "semantic", "totalMatches": 0, "matches": [], "success": False, "error": e.detail}

    except Exception as e:
        import traceback; traceback.print_exc()
        return {**_base, "matchingStrategy": "semantic", "totalMatches": 0, "matches": [], "success": False, "error": str(e)}


# =============================================================================
# PRECOMPUTE EMBEDDINGS
# =============================================================================

@router.post("/precompute-embeddings")
async def precompute_embeddings(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    service = await get_semantic_service(db)
    try:
        await service.batch_compute_embeddings(hazop_study_id)
        return {
            "message":    f"Embeddings pre-computed for study {hazop_study_id}",
            "cache_size": len(service.embeddings_cache),
        }
    except Exception as e:
        import traceback; traceback.print_exc()
        return {"message": f"Failed to precompute embeddings: {e}", "cache_size": 0}


# =============================================================================
# DIRECT HAZARD MATCH (no override check)
# =============================================================================

@router.get("/match-hazards")
async def match_hazards(
    hazop_study_id:      str   = Query(...),
    function_id:         str   = Query(...),
    guideword_id:        str   = Query(...),
    top_k:               int   = Query(10, ge=1, le=50),
    absolute_threshold:  float = Query(0.3, ge=0.0, le=1.0),
    relative_threshold:  float = Query(0.3, ge=0.0, le=1.0),
    use_relative_threshold: bool = Query(True),
    db: AsyncIOMotorDatabase    = Depends(get_db),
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
        "function_id":    function_id,
        "guideword_id":   guideword_id,
        "total_matches":  len(matches),
        "matches":        matches,
        "parameters": {
            "top_k":                   top_k,
            "absolute_threshold":      absolute_threshold,
            "relative_threshold":      relative_threshold,
            "use_relative_threshold":  use_relative_threshold,
        },
    }


# =============================================================================
# CONFIDENCE SCORING FOR MANUALLY ADDED HAZARDS
# =============================================================================

@router.post("/calculate-confidence")
async def calculate_confidence_for_manual_mapping(
    hazop_study_id: str       = Query(...),
    function_id:    str       = Query(...),
    guideword_id:   str       = Query(...),
    hazard_ids:     List[str] = Query(...),
    db: AsyncIOMotorDatabase  = Depends(get_db),
) -> Dict:
    service = await get_semantic_service(db)

    try:
        scores = await service.calculate_confidence_for_hazards(
            hazop_study_id=hazop_study_id,
            function_id=function_id,
            guideword_id=guideword_id,
            hazard_ids=hazard_ids,
        )

        if not scores:
            return {
                "hazard_confidences": {},
                "average_confidence": None,
                "max_confidence":     None,
                "message":            "No confidence scores calculated",
            }

        values = list(scores.values())
        return {
            "hazard_confidences": scores,
            "average_confidence": round(sum(values) / len(values), 4),
            "max_confidence":     round(max(values), 4),
            "total_hazards":      len(scores),
        }

    except Exception as e:
        import traceback; traceback.print_exc()
        return {
            "hazard_confidences": {},
            "average_confidence": None,
            "max_confidence":     None,
            "error":              str(e),
        }