from fastapi import APIRouter, Depends, Query, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import Dict
from app.deps import get_db
from app.services.semantic_matching_service import SemanticMatchingService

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
    
    service = SemanticMatchingService(db)
    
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
    
    service = SemanticMatchingService(db)
    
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
    service = SemanticMatchingService(db)
    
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