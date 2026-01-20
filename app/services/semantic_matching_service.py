from typing import List, Dict, Tuple, override
from click import prompt
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from motor.motor_asyncio import AsyncIOMotorDatabase
from sympy import re
from sympy import re
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository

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
    
    async def get_or_compute_embedding(
        self,
        text: str,
        entity_type: str,
        entity_id: str
    ) -> np.ndarray:
        """
        Get embedding from cache or compute it
        
        Args:
            text: Text to embed
            entity_type: Type of entity (function, guideword, hazard)
            entity_id: Unique ID of the entity
        
        Returns:
            Embedding vector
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
        
        Strategy: Create a descriptive text that combines both concepts
        Example: "Control Temperature" + "More" → "More Control Temperature" or 
                 "Increased Control Temperature"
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
        # 60% combined, 20% function, 20% guideword
        final_embedding = (
            0.6 * combined_emb +
            0.2 * function_emb +
            0.2 * guideword_emb
        )
        
        return final_embedding
    
    def _create_combined_text(self, function: str, guideword: str) -> str:
        """
        Create meaningful combined text from function and guideword
        
        Maps guidewords to natural language modifications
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
        """
        Find hazards that match a Function + Guideword combination
    
        Args:
        hazop_study_id: HAZOP study ID
        function_id: Function ID (custom ID like F001)
        guideword_id: Guideword ID (custom ID like GW001)
        top_k: Maximum number of hazards to return
        absolute_threshold: Minimum similarity score (0-1)
        relative_threshold: If highest score is X, include all scores >= (X - relative_threshold)
        use_relative_threshold: If True, use relative threshold; if False, use absolute only
    
    Example:
        - If best match has score 0.80
        - And relative_threshold = 0.3
        - Then include all hazards with score >= 0.50 (0.80 - 0.30)
    
    Returns:
        List of hazards with similarity scores
    """
    # Get function and guideword
        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
    
        if not function or not guideword:
            return []
    
        # Compute combined embedding
        combined_embedding = await self.compute_function_guideword_embedding(
            function.name,
            guideword.name,
            function.function_id,
            guideword.guideword_id
        )
    
        # Get all hazards for this study
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
    
        if not hazards:
            return []
    
        # Compute similarity with each hazard
        all_matches = []
        for hazard in hazards:
            # Get hazard embedding
            hazard_emb = await self.get_or_compute_embedding(
                hazard.name,
                "hazard",
                hazard.hazard_id
            )
        
            # Compute cosine similarity
            similarity = cosine_similarity(
                combined_embedding.reshape(1, -1),
                hazard_emb.reshape(1, -1)
            )[0][0]
        
            # Only include if above absolute threshold
            if similarity >= absolute_threshold:
                all_matches.append({
                    "hazard_id": hazard.hazard_id,
                    "hazard_name": hazard.name,
                    "similarity_score": float(similarity),
                    "mongodb_id": str(hazard.id)
                })
    
    # Sort by similarity score (highest first)
        all_matches.sort(key=lambda x: x["similarity_score"], reverse=True)
    
        if not all_matches:
            return []
    
        # Apply relative threshold if enabled
        if use_relative_threshold and len(all_matches) > 0:
            best_score = all_matches[0]["similarity_score"]
            dynamic_threshold = best_score - relative_threshold
        
            # Filter matches: must be above dynamic threshold
            filtered_matches = [
                match for match in all_matches 
                if match["similarity_score"] >= dynamic_threshold
            ]
        
            # Add metadata about thresholds used
            for match in filtered_matches:
                match["threshold_used"] = {
                    "best_score": best_score,
                    "dynamic_threshold": dynamic_threshold,
                    "relative_threshold": relative_threshold,
                    "absolute_threshold": absolute_threshold
                    }
        
            # Return top K from filtered results
            return filtered_matches[:top_k]
        else:
            # Just return top K without relative threshold
            return all_matches[:top_k]
    
    async def batch_compute_embeddings(self, hazop_study_id: str):
        """
        Pre-compute embeddings for all entities in a study
        Useful for performance optimization
        """
        print(f"Pre-computing embeddings for study: {hazop_study_id}")
        
        # Get all entities
        functions = await self.function_repo.get_by_study_id(hazop_study_id)
        guidewords = await self.guideword_repo.get_by_study_id(hazop_study_id)
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        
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
        
        print(f"Pre-computed {len(self.embeddings_cache)} embeddings")



    
    async def llm_suggest_hazards(
        self,
        hazop_study_id: str,
        function_name: str,
        guideword_name: str,
        existing_hazards: List[Dict],
        max_suggestions: int = 5
    ) -> Dict:
        """
        Use LLM to suggest hazards when semantic matching fails
        
        Args:
            hazop_study_id: HAZOP study ID
            function_name: Function name
            guideword_name: Guideword name
            existing_hazards: List of existing hazards in the study
            max_suggestions: Maximum number of suggestions
        
        Returns:
            Dict with matched_hazards and new_hazard_suggestions
        """
        if not settings.ANTHROPIC_API_KEY:
            return {
                "error": "LLM fallback not configured",
                "message": "ANTHROPIC_API_KEY not set in environment variables",
                "matched_hazards": [],
                "new_hazard_suggestions": []
            }
        
        # Create prompt for LLM
        prompt = self._create_llm_prompt(
            function_name,
            guideword_name,
            existing_hazards
        )
        
        try:
            # Call Claude API
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "Content-Type": "application/json",
                        "x-api-key": settings.ANTHROPIC_API_KEY,
                        "anthropic-version": "2023-06-01"
                    },
                    json={
                        "model": settings.LLM_MODEL,
                        "max_tokens": 2000,
                        "messages": [
                            {
                                "role": "user",
                                "content": prompt
                            }
                        ]
                    }
                )
            
            if response.status_code != 200:
                return {
                    "error": "LLM API call failed",
                    "message": f"Status code: {response.status_code}",
                    "matched_hazards": [],
                    "new_hazard_suggestions": []
                }
            
            result = response.json()
            
            # Extract text from response
            llm_response = ""
            for content in result.get("content", []):
                if content.get("type") == "text":
                    llm_response += content.get("text", "")
            
            # Parse LLM response
            parsed_result = self._parse_llm_response(llm_response, existing_hazards)
            
            return parsed_result
            
        except Exception as e:
            return {
                "error": "LLM processing failed",
                "message": str(e),
                "matched_hazards": [],
                "new_hazard_suggestions": []
            }
    
    def _create_llm_prompt(
    self,
    function_name: str,
    guideword_name: str,
    existing_hazards: List[Dict]
    ) -> str:
        """Create prompt for LLM hazard suggestion"""
    
        hazards_list = "\n".join([
            f"- {h['hazard_id']}: {h['hazard_name']}"
            for h in existing_hazards
        ])
    
        if not hazards_list:
            hazards_list = "No hazards have been defined yet."
    
        prompt = f"""You are a HAZOP (Hazard and Operability Study) safety expert. 

        I need help identifying the MOST LIKELY hazard for a specific Function + Guideword deviation.

        **Function:** {function_name}
        **Guideword:** {guideword_name}
        **Combined Meaning:** {self._create_combined_text(function_name, guideword_name)}

        **Existing Hazards in Study:**
        {hazards_list}
        **Task:**
        Identify the SINGLE MOST RELEVANT hazard for this Function + Guideword combination.

        **Rules:**
        1. You MUST select exactly ONE hazard
        2. First, check if any existing hazard matches well - if yes, use that
        3. If no existing hazard is appropriate, suggest ONE new hazard to add
        4. Provide clear reasoning for your choice

        **Response Format (MUST be valid JSON):**
        {{
            "matched_hazard": {{
            "hazard_id": "H001",
            "hazard_name": "Fire",
            "confidence": "high",
            "reasoning": "More control temperature could lead to overheating and fire risk",
            "source": "existing"
        }},
        "OR if no existing hazard matches":
            "new_hazard": {{
                "suggested_hazard_name": "Thermal Runaway",
                "reasoning": "This specific scenario could cause uncontrolled temperature increase",
            "severity": "High",
                "source": "suggested"
            }},
            "analysis": "Brief explanation of why this is the most relevant hazard"
        }}
        **Important:** 
            - Return ONLY ONE hazard (either matched_hazard OR new_hazard, not both)
            - Return ONLY the JSON object, no additional text or markdown formatting
            - Choose the most severe and most likely hazard for this scenario
        """

        return prompt

    def _parse_llm_response(
    self,
    llm_response: str,
    existing_hazards: List[Dict]
) -> Dict:
        """Parse LLM response and extract single hazard suggestion"""
    
        import re
    
        try:
            # Remove markdown code blocks if present
            cleaned_response = re.sub(r'```json\s*|\s*```', '', llm_response)
            cleaned_response = cleaned_response.strip()
        
            # Parse JSON
            parsed = json.loads(cleaned_response)
        
            matched_hazards = []
            new_suggestions = []
            analysis = parsed.get("analysis", "")
        
            # Check if LLM matched an existing hazard
            if "matched_hazard" in parsed and parsed["matched_hazard"]:
                match = parsed["matched_hazard"]
                hazard_id = match.get("hazard_id")
            
             # Find full hazard details
                full_hazard = next(
                    (h for h in existing_hazards if h["hazard_id"] == hazard_id),
                    None
                )
            
                if full_hazard:
                    matched_hazards.append({
                        "hazard_id": hazard_id,
                        "hazard_name": full_hazard["hazard_name"],
                        "mongodb_id": full_hazard.get("mongodb_id"),
                        "confidence": match.get("confidence", "medium"),
                        "reasoning": match.get("reasoning", ""),
                        "source": "llm_matched_existing"
                    })
        
            # Check if LLM suggested a new hazard
            elif "new_hazard" in parsed and parsed["new_hazard"]:
                new_hazard = parsed["new_hazard"]
                new_suggestions.append({
                    "suggested_hazard_name": new_hazard.get("suggested_hazard_name"),
                    "reasoning": new_hazard.get("reasoning", ""),
                    "severity": new_hazard.get("severity", "Medium"),
                    "source": "llm_suggested_new"
                })
        
            return {
                "success": True,
                "matched_hazards": matched_hazards,
                "new_hazard_suggestions": new_suggestions,
                "analysis": analysis,
                "source": "llm"
            }
        
        except json.JSONDecodeError as e:
            return {
                "error": "Failed to parse LLM response",
                "message": f"JSON parsing error: {str(e)}",
                "raw_response": llm_response[:500],
                "matched_hazards": [],
                "new_hazard_suggestions": []
            }
        except Exception as e:
            return {
                "error": "Failed to process LLM response",
                "message": str(e),
                "matched_hazards": [],
                "new_hazard_suggestions": []
            }
    
    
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
    LLM will suggest ONLY ONE hazard (most relevant)
    
    Args:
        hazop_study_id: HAZOP study ID
        function_id: Function ID
        guideword_id: Guideword ID
        top_k: Max results for semantic matching
        absolute_threshold: Minimum similarity score
        relative_threshold: Relative threshold from best match
        use_llm_fallback: Whether to use LLM when no semantic matches found
    
    Returns:
        Combined results from semantic + LLM matching
        """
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
            return {
            "success": True,
            "method": "semantic_matching",
            "total_matches": len(semantic_matches),
            "matches": semantic_matches,
            "llm_fallback_used": False,
            "message": f"Found {len(semantic_matches)} hazard(s) using semantic matching"
            }
    
        # Step 2: No semantic matches - try LLM fallback
        if not use_llm_fallback:
            return {
            "success": False,
            "method": "semantic_matching",
            "total_matches": 0,
            "matches": [],
            "llm_fallback_used": False,
            "message": "No semantic matches found and LLM fallback is disabled"
            }
    
        # Get function and guideword details
        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
    
        if not function or not guideword:
            return {
            "success": False,
            "error": "Function or Guideword not found",
            "matches": [],
            "llm_fallback_used": False
            }
    
        # Get all existing hazards for context
        all_hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        existing_hazards = [
            {
                "hazard_id": h.hazard_id,
                "hazard_name": h.name,
                "mongodb_id": str(h.id)
            }
            for h in all_hazards
        ]

        # Call LLM for single hazard suggestion
        llm_result = await self.llm_suggest_hazards(
            hazop_study_id=hazop_study_id,
            function_name=function.name,
            guideword_name=guideword.name,
            existing_hazards=existing_hazards,
            max_suggestions=1  # Only 1 suggestion
        )
    
        # Check if LLM returned an error
        if llm_result.get("error"):
            return {
                "success": False,
                "method": "llm_fallback",
                "total_matches": 0,
                "matches": [],
                "llm_fallback_used": True,
                "error": llm_result.get("error"),
                "message": llm_result.get("message", "LLM processing failed")
            }
    
        # Determine total matches
        matched_count = len(llm_result.get("matched_hazards", []))
        suggested_count = len(llm_result.get("new_hazard_suggestions", []))
        total = matched_count + suggested_count
    
        # Create response message
        if matched_count > 0:
            message = "LLM matched 1 existing hazard"
        elif suggested_count > 0:
            message = "LLM suggested 1 new hazard to add"
        else:
            message = "LLM could not identify a relevant hazard"
    
        return {
            "success": total > 0,
            "method": "llm_fallback",
            "total_matches": total,
            "matches": llm_result.get("matched_hazards", []),
            "new_hazard_suggestions": llm_result.get("new_hazard_suggestions", []),
            "analysis": llm_result.get("analysis", ""),
            "llm_fallback_used": True,
            "message": message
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
    
    Priority:
    1. Manual override (user-defined mapping)
    2. Semantic matching (AI)
    3. LLM fallback (if enabled)
        """
        from app.repos.hazard_mapping_repo import HazardMappingRepository
    
        # Step 1: Check for manual override
        mapping_repo = HazardMappingRepository(self.db)
        override = await mapping_repo.get_by_function_guideword(
        hazop_study_id,
        function_id,
        guideword_id
    )
    
        if override:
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
    
        # Step 2: No override - use semantic matching with LLM fallback
        return await self.match_hazards_with_llm_fallback(
            hazop_study_id=hazop_study_id,
            function_id=function_id,
        guideword_id=guideword_id,
        top_k=top_k,
        absolute_threshold=absolute_threshold,
        relative_threshold=relative_threshold,
        use_llm_fallback=use_llm_fallback
    )