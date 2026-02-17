from typing import List, Dict
import json
import httpx
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from motor.motor_asyncio import AsyncIOMotorDatabase
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.config import settings

class SemanticMatchingService:
    """
    Service for semantic matching between Functions, Guidewords, and Hazards
    """
    
    def __init__(self, db: AsyncIOMotorDatabase, model_name: str = "all-MiniLM-L6-v2"):
        """
        Initialize semantic matching service
        
        Args:
            db: MongoDB database connection
            model_name: Sentence transformer model to use
        """
        self.db = db
        self.function_repo = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo = HazardRepository(db)
        
        # Load embedding model
        print(f"Loading embedding model: {model_name}")
        self.model = SentenceTransformer(model_name)
        print("Embedding model loaded successfully")
        
        # Cache for embeddings
        self.embeddings_cache = {}
        
    def set_db(self, db: AsyncIOMotorDatabase):
        """Update database connection for existing service instance"""
        self.db = db
        self.function_repo = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo = HazardRepository(db)
    
    async def get_or_compute_embedding(
        self,
        text: str,
        entity_type: str,
        entity_id: str
    ) -> np.ndarray:
        """
        Get embedding from cache or compute it
        """
        cache_key = f"{entity_type}:{entity_id}"
        
        if cache_key not in self.embeddings_cache:
            # Compute embedding
            embedding = self.model.encode(text, convert_to_numpy=True)
            self.embeddings_cache[cache_key] = embedding
        
        return self.embeddings_cache[cache_key]
    
    async def compute_function_guideword_embedding(
        self,
        function_text: str,
        guideword_text: str,
        function_id: str,
        guideword_id: str
    ) -> np.ndarray:
        """
        Compute combined embedding for Function + Guideword pair
        """
        # Get individual embeddings
        function_emb = await self.get_or_compute_embedding(
            function_text, "function", function_id
        )
        guideword_emb = await self.get_or_compute_embedding(
            guideword_text, "guideword", guideword_id
        )
        
        # Create combined text for better semantic understanding
        combined_text = self._create_combined_text(function_text, guideword_text)
        combined_emb = self.model.encode(combined_text, convert_to_numpy=True)
        
        # Weighted average: give more weight to combined text
        final_embedding = (
            0.6 * combined_emb +
            0.2 * function_emb +
            0.2 * guideword_emb
        )
        
        return final_embedding
    
    def _create_combined_text(self, function: str, guideword: str) -> str:
        """
        Create meaningful combined text from function and guideword
        """
        guideword_lower = guideword.lower()
        
        # Guideword interpretation mapping
        interpretations = {
            "no": f"absence of {function.lower()}",
            "none": f"complete lack of {function.lower()}",
            "more": f"excessive {function.lower()}",
            "higher": f"increased {function.lower()}",
            "less": f"insufficient {function.lower()}",
            "lower": f"reduced {function.lower()}",
            "reverse": f"opposite direction of {function.lower()}",
            "other": f"different type of {function.lower()}",
            "as well as": f"additional {function.lower()}",
            "part of": f"partial {function.lower()}",
            "early": f"premature {function.lower()}",
            "late": f"delayed {function.lower()}",
            "before": f"premature {function.lower()}",
            "after": f"delayed {function.lower()}",
        }
        
        # Try to find matching interpretation
        for key, interpretation in interpretations.items():
            if key in guideword_lower:
                return interpretation
        
        # Default: just combine them
        return f"{guideword} {function}"
    
    async def find_matching_hazards(
    self,
    hazop_study_id: str,
    function_id: str,
    guideword_id: str,
    top_k: int = 5,
    absolute_threshold: float = 0.4,
    relative_threshold: float = 0.2,
    use_relative_threshold: bool = True
) -> List[Dict]:
        """Find hazards that match a Function + Guideword combination"""
    
        print(f"🔎 Finding matches: study={hazop_study_id}, func={function_id}, gw={guideword_id}, threshold={absolute_threshold}")
    
    # Get function and guideword
        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
    
        print(f"📍 Function found: {function is not None}, Guideword found: {guideword is not None}")
    
        if not function or not guideword:
            print(f"❌ Function or guideword not found!")
            return []
    
        print(f"✅ Function: '{function.name}', Guideword: '{guideword.name}'")
    
    # Compute combined embedding
        combined_embedding = await self.compute_function_guideword_embedding(
            function.name,
            guideword.name,
            function.function_id,
            guideword.guideword_id
        )
    
    # Get all hazards for this study
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
    
        print(f"📋 Found {len(hazards)} hazards in study")
    
        if not hazards:
            print(f"❌ No hazards found in study!")
            return []
    
        # Compute similarity with each hazard
        #all_matches = []
        # Pre-compute ALL hazard embeddings at once
        hazard_embeddings = []
        hazard_info = []
        
        for hazard in hazards:
        # Get hazard embedding
            hazard_emb = await self.get_or_compute_embedding(
                hazard.name,
                "hazard",
            hazard.hazard_id
            )
            hazard_embeddings.append(hazard_emb)
            hazard_info.append({
                "hazard_id": hazard.hazard_id,
                "hazard_name": hazard.name,
                "mongodb_id": str(hazard.id)
            })
        
        # Stack all embeddings into a matrix
        hazard_embeddings_matrix = np.vstack(hazard_embeddings)
        # Compute cosine similarity
        similarities = cosine_similarity(
            combined_embedding.reshape(1, -1),
            hazard_embeddings_matrix
        )[0] # Returns array of all similarities
        
        print(f"🚀 Vectorized calculation complete for {len(hazards)} hazards")
        
        all_matches = []
            # ✅ CRITICAL: Only include if above absolute threshold
        for i, similarity in enumerate(similarities):
            if similarity >= absolute_threshold:
                match = hazard_info[i].copy()
                match["similarity_score"] = float(similarity)
                all_matches.append(match)
                print(f"  ✅ {match['hazard_id']}: {similarity:.4f}")
            else:
                print(f"  ❌ {hazard_info[i]['hazard_id']}: {similarity:.4f} (below threshold)")
    
    # Sort by similarity score (highest first)
        all_matches.sort(key=lambda x: x["similarity_score"], reverse=True)
    
        print(f"🎯 Matches above absolute threshold ({absolute_threshold}): {len(all_matches)}")
    
        if not all_matches:
            print(f"❌ Returning empty list - no matches above threshold")
            return []
    
        print(f"✅ Returning {len(all_matches[:top_k])} matches (top_k={top_k})")
    
    # Apply relative threshold if enabled
        if use_relative_threshold and len(all_matches) > 0:
            best_score = all_matches[0]["similarity_score"]
            dynamic_threshold = best_score - relative_threshold
        
            print(f"📊 Relative threshold: best={best_score:.4f}, dynamic_threshold={dynamic_threshold:.4f}")
        
            # Filter matches: must be above dynamic threshold
            filtered_matches = [
                match for match in all_matches 
                if match["similarity_score"] >= dynamic_threshold
            ]
        
            print(f"📊 After relative filtering: {len(filtered_matches)} matches")
        
        # Add metadata about thresholds used
            for match in filtered_matches:
                match["threshold_used"] = {
                "best_score": best_score,
                "dynamic_threshold": dynamic_threshold,
                "relative_threshold": relative_threshold,
                "absolute_threshold": absolute_threshold
                }
        
        # Return top K from filtered results
            final_results = filtered_matches[:top_k]
            print(f"🎯 FINAL RETURN: {len(final_results)} matches")
            return final_results
        else:
            # Just return top K without relative threshold
            final_results = all_matches[:top_k]
            print(f"🎯 FINAL RETURN (no relative): {len(final_results)} matches")
            return final_results
    
    async def batch_compute_embeddings(self, hazop_study_id: str):
        """
        Pre-compute embeddings for all entities in a study
        """
        print(f"🧠 Pre-computing embeddings for study: {hazop_study_id}")
        
        # Get all entities
        functions = await self.function_repo.get_by_study_id(hazop_study_id)
        guidewords = await self.guideword_repo.get_by_study_id(hazop_study_id)
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        
        print(f"📊 Found: {len(functions)} functions, {len(guidewords)} guidewords, {len(hazards)} hazards")
        
        # Compute all embeddings
        for function in functions:
            await self.get_or_compute_embedding(
                function.name, "function", function.function_id
            )
        
        for guideword in guidewords:
            await self.get_or_compute_embedding(
                guideword.name, "guideword", guideword.guideword_id
            )
        
        for hazard in hazards:
            await self.get_or_compute_embedding(
                hazard.name, "hazard", hazard.hazard_id
            )
        
        print(f"✅ Pre-computed {len(self.embeddings_cache)} embeddings")
    
    async def match_hazards_with_llm_fallback(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        top_k: int = 10,
        absolute_threshold: float = 0.3,
        relative_threshold: float = 0.3,
        use_llm_fallback: bool = True
    ) -> Dict:
        """
        Try semantic matching first, fall back to LLM if no matches found
        """
        print(f"🧪 match_hazards_with_llm_fallback called")
        
        # Step 1: Try semantic matching
        semantic_matches = await self.find_matching_hazards(
            hazop_study_id=hazop_study_id,
            function_id=function_id,
            guideword_id=guideword_id,
            top_k=top_k,
            absolute_threshold=absolute_threshold,
            relative_threshold=relative_threshold,
            use_relative_threshold=True
        )
        
        # If we have good matches, return them
        if len(semantic_matches) > 0:
            print(f"✅ Returning {len(semantic_matches)} semantic matches")
            return {
                "success": True,
                "method": "semantic_matching",
                "total_matches": len(semantic_matches),
                "matches": semantic_matches,
                "llm_fallback_used": False,
                "message": f"Found {len(semantic_matches)} hazard(s) using semantic matching"
            }
        
        # Step 2: No semantic matches
        print(f"ℹ️ No semantic matches found (LLM fallback: {use_llm_fallback})")
        
        if not use_llm_fallback:
            return {
                "success": False,
                "method": "semantic_matching",
                "total_matches": 0,
                "matches": [],
                "llm_fallback_used": False,
                "message": "No semantic matches found and LLM fallback is disabled"
            }
        
        # If LLM fallback needed, would go here (not implemented for now)
        return {
            "success": False,
            "method": "semantic_matching",
            "total_matches": 0,
            "matches": [],
            "llm_fallback_used": False,
            "message": "No semantic matches found"
        }
    
    async def match_hazards_with_override_check(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        top_k: int = 10,
        absolute_threshold: float = 0.3,
        relative_threshold: float = 0.3,
        use_llm_fallback: bool = True
    ) -> Dict:
        """
        Check for manual override first, then fall back to semantic matching
        """
        from app.repos.hazard_mapping_repo import HazardMappingRepository
        
        print(f"🔍 match_hazards_with_override_check: study={hazop_study_id}, func={function_id}, gw={guideword_id}")
        
        try:
            # Step 1: Check for manual override
            mapping_repo = HazardMappingRepository(self.db)
            override = await mapping_repo.get_by_function_guideword(
                hazop_study_id,
                function_id,
                guideword_id
            )
            
            if override:
                print(f"✅ Found manual override with {len(override.hazard_ids)} hazards")
                # Get full hazard details
                hazard_details = []
                for hazard_id in override.hazard_ids:
                    hazard = await self.hazard_repo.get_by_hazard_id(
                        hazop_study_id,
                        hazard_id
                    )
                    if hazard:
                        hazard_details.append({
                            "hazard_id": hazard.hazard_id,
                            "hazard_name": hazard.name,
                            "mongodb_id": str(hazard.id),
                            "source": "manual_override"
                        })
                
                return {
                    "success": True,
                    "method": "manual_override",
                    "total_matches": len(hazard_details),
                    "matches": hazard_details,
                    "override_info": {
                        "override_type": override.override_type,
                        "notes": override.notes,
                        "created_by": override.created_by,
                        "created_at": override.created_at.isoformat()
                    },
                    "message": "Using manual override mapping"
                }
        except Exception as e:
            print(f"⚠️ Error checking override: {str(e)}")
            # Continue to semantic matching
        
        # Step 2: No override - use semantic matching
        print(f"🧠 No override found, trying semantic matching...")
        
        try:
            result = await self.match_hazards_with_llm_fallback(
                hazop_study_id=hazop_study_id,
                function_id=function_id,
                guideword_id=guideword_id,
                top_k=top_k,
                absolute_threshold=absolute_threshold,
                relative_threshold=relative_threshold,
                use_llm_fallback=use_llm_fallback
            )
            return result
        except Exception as e:
            print(f"❌ Semantic matching failed: {str(e)}")
            import traceback
            traceback.print_exc()
            
            # Return empty result instead of raising
            return {
                "success": False,
                "method": "semantic_matching",
                "total_matches": 0,
                "matches": [],
                "error": str(e)
            }
    
    async def llm_suggest_hazards(
        self,
        hazop_study_id: str,
        function_name: str,
        guideword_name: str,
        existing_hazards: List[Dict],
        max_suggestions: int = 5
    ) -> Dict:
        """Use LLM to suggest hazards when semantic matching fails"""
        if not settings.ANTHROPIC_API_KEY:
            return {
                "error": "LLM fallback not configured",
                "message": "ANTHROPIC_API_KEY not set in environment variables",
                "matched_hazards": [],
                "new_hazard_suggestions": []
            }
        
        # LLM implementation would go here
        return {
            "matched_hazards": [],
            "new_hazard_suggestions": []
        }
    

    async def calculate_confidence_for_hazards(
    self,
    hazop_study_id: str,
    function_id: str,
    guideword_id: str,
    hazard_ids: List[str]
    ) -> Dict[str, float]:
        """
    Calculate semantic similarity confidence scores for specific hazards
    against a Function+Guideword combination.
    
    Args:
        hazop_study_id: HAZOP study ID
        function_id: Function custom ID (e.g., "F001")
        guideword_id: Guideword custom ID (e.g., "GW001")
        hazard_ids: List of hazard custom IDs (e.g., ["H001", "H002"])
    
    Returns:
        Dict mapping hazard_id -> confidence_score
            Example: {"H001": 0.85, "H002": 0.62}
        """
        print(f"🧮 Calculating confidence for {len(hazard_ids)} hazards")
    
        # Get function and guideword
        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
    
        if not function or not guideword:
            print(f"❌ Function or guideword not found!")
            return {}
    
    # Compute combined Function+Guideword embedding
        combined_embedding = await self.compute_function_guideword_embedding(
        function.name,
        guideword.name,
        function.function_id,
        guideword.guideword_id
        )
    
    # Calculate confidence for each requested hazard
        # ✅ OPTIMIZED: Batch fetch and vectorized calculation
        hazard_embeddings = []
        valid_hazard_ids = []

        for hazard_id in hazard_ids:
            hazard = await self.hazard_repo.get_by_hazard_id(hazop_study_id, hazard_id)
    
            if not hazard:
                print(f"⚠️ Hazard {hazard_id} not found, skipping")
                continue
    
            hazard_emb = await self.get_or_compute_embedding(
            hazard.name,
            "hazard",
            hazard.hazard_id
            )
    
            hazard_embeddings.append(hazard_emb)
            valid_hazard_ids.append(hazard_id)

        if not hazard_embeddings:
            return {}

# ✅ VECTORIZED: Calculate all similarities at once
        hazard_embeddings_matrix = np.vstack(hazard_embeddings)
        similarities = cosine_similarity(
        combined_embedding.reshape(1, -1),
        hazard_embeddings_matrix
        )[0]

# Build confidence scores dict
        confidence_scores = {}
        for hazard_id, similarity in zip(valid_hazard_ids, similarities):
            confidence_scores[hazard_id] = float(similarity)
            print(f"  ✅ {hazard_id}: {similarity:.4f}")

        return confidence_scores
    
    
    
    def clear_cache_for_entity(self, entity_type: str, entity_id: str):
        """Clear cached embedding for a specific entity"""
        cache_key = f"{entity_type}:{entity_id}"
        if cache_key in self.embeddings_cache:
            del self.embeddings_cache[cache_key]
            print(f"🗑️ Cleared cache for {cache_key}")

    def clear_all_cache(self):
        """Clear entire embeddings cache"""
        count = len(self.embeddings_cache)
        self.embeddings_cache = {}
        print(f"🗑️ Cleared {count} cached embeddings")