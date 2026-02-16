from fastapi import APIRouter, Depends, Query, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import Dict, List
from app.deps import get_db
from app.services.semantic_matching_service import SemanticMatchingService
from app.services.semantic_matching_singleton import get_semantic_service

router = APIRouter()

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
    """
    Smart hazard matching with manual override support
    ✅ ALWAYS returns 200 with proper structure
    """
    print(f"\n🔍 API Route: Match request received")
    print(f"  study={hazop_study_id}")
    print(f"  function_id={function_id}")
    print(f"  guideword_id={guideword_id}")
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
            use_llm_fallback=use_llm_fallback
        )
        
        print(f"✅ Service returned: method={result.get('method')}, matches={result.get('total_matches')}")
        
        # ✅ ALWAYS RETURN 200 with proper structure
        return {
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id,
            "matchingStrategy": result.get("method", "semantic"),
            "totalMatches": result.get("total_matches", 0),
            "matches": result.get("matches", []),
            **result
        }
        
    except HTTPException as http_exc:
        # ✅ CATCH HTTPException and return 200 with empty result
        print(f"⚠️ HTTPException caught: {http_exc.status_code} - {http_exc.detail}")
        return {
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id,
            "matchingStrategy": "semantic",
            "totalMatches": 0,
            "matches": [],
            "success": False,
            "error": http_exc.detail
        }
        
    except Exception as e:
        print(f"❌ ERROR in route: {str(e)}")
        import traceback
        traceback.print_exc()
        
        # ✅ RETURN 200 with empty result
        return {
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id,
            "matchingStrategy": "semantic",
            "totalMatches": 0,
            "matches": [],
            "success": False,
            "error": str(e)
        }


@router.post("/precompute-embeddings")
async def precompute_embeddings(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Pre-compute embeddings for all Functions, Guidewords, and Hazards"""
    print(f"\n🧠 Precompute request for study: {hazop_study_id}")
    
    service = await get_semantic_service(db)
    
    try:
        await service.batch_compute_embeddings(hazop_study_id)
        
        return {
            "message": f"Embeddings pre-computed for study {hazop_study_id}",
            "cache_size": len(service.embeddings_cache)
        }
    except Exception as e:
        print(f"❌ Error precomputing embeddings: {str(e)}")
        import traceback
        traceback.print_exc()
        
        return {
            "message": f"Failed to precompute embeddings: {str(e)}",
            "cache_size": 0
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
    """Find hazards that semantically match a Function + Guideword combination"""
    service = await get_semantic_service(db)
    
    matches = await service.find_matching_hazards(
        hazop_study_id=hazop_study_id,
        function_id=function_id,
        guideword_id=guideword_id,
        top_k=top_k,
        absolute_threshold=absolute_threshold,
        relative_threshold=relative_threshold,
        use_relative_threshold=use_relative_threshold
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
            "use_relative_threshold": use_relative_threshold
        }
    }


@router.post("/calculate-confidence")
async def calculate_confidence_for_manual_mapping(
    hazop_study_id: str = Query(..., description="HAZOP Study ID"),
    function_id: str = Query(..., description="Function ID (e.g., F001)"),
    guideword_id: str = Query(..., description="Guideword ID (e.g., GW001)"),
    hazard_ids: List[str] = Query(..., description="List of hazard IDs"),
    db: AsyncIOMotorDatabase = Depends(get_db)
) -> Dict:
    """
    Calculate semantic confidence scores for manually selected hazards.
    Used when users manually add/link hazards to get AI confidence feedback.
    
    Returns:
        {
            "hazard_confidences": {"H001": 0.85, "H002": 0.62},
            "average_confidence": 0.735,
            "max_confidence": 0.85
        }
    """
    print(f"\n🧮 Calculate confidence request")
    print(f"  study={hazop_study_id}")
    print(f"  function_id={function_id}")
    print(f"  guideword_id={guideword_id}")
    print(f"  hazard_ids={hazard_ids}")
    
    service = await get_semantic_service(db)
    
    try:
        confidence_scores = await service.calculate_confidence_for_hazards(
            hazop_study_id=hazop_study_id,
            function_id=function_id,
            guideword_id=guideword_id,
            hazard_ids=hazard_ids
        )
        
        if not confidence_scores:
            return {
                "hazard_confidences": {},
                "average_confidence": None,
                "max_confidence": None,
                "message": "No confidence scores calculated"
            }
        
        # Calculate statistics
        scores = list(confidence_scores.values())
        avg_confidence = sum(scores) / len(scores)
        max_confidence = max(scores)
        
        return {
            "hazard_confidences": confidence_scores,
            "average_confidence": round(avg_confidence, 4),
            "max_confidence": round(max_confidence, 4),
            "total_hazards": len(confidence_scores)
        }
        
    except Exception as e:
        print(f"❌ ERROR calculating confidence: {str(e)}")
        import traceback
        traceback.print_exc()
        
        return {
            "hazard_confidences": {},
            "average_confidence": None,
            "max_confidence": None,
            "error": str(e)
        }