from fastapi import APIRouter, Depends, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Dict
from app.deps import get_db
from app.services.semantic_matching_service import SemanticMatchingService

router = APIRouter()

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
    """
    Find hazards that semantically match a Function + Guideword combination
    
    **Threshold Strategy:**
    - If use_relative_threshold = True:
      - Find best match (e.g., 0.80)
      - Include all hazards with score >= (best_score - relative_threshold)
      - Example: If best = 0.80 and relative_threshold = 0.3, include all >= 0.50
    
    - If use_relative_threshold = False:
      - Simply use absolute_threshold
      - Include all hazards with score >= absolute_threshold
    
    **Example:**
        Function: "Control Temperature" (F001)
        Guideword: "More" (GW001)
        Returns: ["Overheating" (0.80), "Fire" (0.65), "Thermal Runaway" (0.55)]
    """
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


@router.post("/precompute-embeddings")
async def precompute_embeddings(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Pre-compute embeddings for all Functions, Guidewords, and Hazards in a study
    
    This is optional but improves performance for subsequent matching requests
    """
    service = SemanticMatchingService(db)
    await service.batch_compute_embeddings(hazop_study_id)
    
    return {
        "message": f"Embeddings pre-computed for study {hazop_study_id}",
        "cache_size": len(service.embeddings_cache)
    }


@router.get("/match-hazards-smart")
async def match_hazards_smart(
    hazop_study_id: str = Query(..., description="HAZOP Study ID"),
    function_id: str = Query(..., description="Function ID (e.g., F001)"),
    guideword_id: str = Query(..., description="Guideword ID (e.g., GW001)"),
    top_k: int = Query(10, ge=1, le=50, description="Maximum number of results for semantic matching"),
    absolute_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Minimum similarity score"),
    relative_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Relative threshold"),
    use_llm_fallback: bool = Query(True, description="Use LLM when no semantic matches found"),
    db: AsyncIOMotorDatabase = Depends(get_db)
) -> Dict:
    """
    Smart hazard matching with automatic LLM fallback (returns only 1 hazard from LLM)
    
    **How it works:**
    1. First tries fast semantic matching using embeddings
    2. If no matches found above threshold → calls LLM (Claude)
    3. LLM suggests exactly ONE most relevant hazard:
       - Either matches from existing hazards list
       - Or suggests ONE new hazard to add
    
    **Response Structure:**
    - If semantic matching succeeds: Returns multiple hazards with similarity scores
    - If LLM fallback is used: Returns exactly 1 hazard (most relevant)
    
    **LLM Fallback Response includes:**
    - matches: Single matched hazard from existing list (if applicable)
    - new_hazard_suggestions: Single new hazard suggestion (if no existing match)
    - analysis: LLM's reasoning about the safety implications
    
    **Note:** LLM fallback requires ANTHROPIC_API_KEY in environment variables
    """
    service = SemanticMatchingService(db)
    
    result = await service.match_hazards_with_llm_fallback(
        hazop_study_id=hazop_study_id,
        function_id=function_id,
        guideword_id=guideword_id,
        top_k=top_k,
        absolute_threshold=absolute_threshold,
        relative_threshold=relative_threshold,
        use_llm_fallback=use_llm_fallback
    )
    
    return {
        "hazop_study_id": hazop_study_id,
        "function_id": function_id,
        "guideword_id": guideword_id,
        **result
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
    """
    Smart hazard matching with manual override support
    
    **Priority Order:**
    1. Manual Override (if user has defined custom mapping) → Use that
    2. Semantic Matching (AI embeddings) → Use AI suggestions
    3. LLM Fallback (if no semantic matches) → Use LLM
    
    **This is the recommended endpoint for production use**
    """
    service = SemanticMatchingService(db)
    
    result = await service.match_hazards_with_override_check(
        hazop_study_id=hazop_study_id,
        function_id=function_id,
        guideword_id=guideword_id,
        top_k=top_k,
        absolute_threshold=absolute_threshold,
        relative_threshold=relative_threshold,
        use_llm_fallback=use_llm_fallback
    )
    
    return {
        "hazop_study_id": hazop_study_id,
        "function_id": function_id,
        "guideword_id": guideword_id,
        **result
    }