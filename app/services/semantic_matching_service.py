from typing import List, Dict, Optional
import asyncio
import json
import httpx
import numpy as np
from concurrent.futures import ThreadPoolExecutor
# from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from motor.motor_asyncio import AsyncIOMotorDatabase
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.config import settings


class SemanticMatchingService:
    """
    Matches Function+Guideword combinations to Hazards using a two-tier strategy:

    1. LLM matching  (Claude) — primary; empty result is a valid answer (no fallback)
    2. Embedding fallback     — only used when LLM is unavailable or errors out

    Manual overrides always take priority over both.

    ⚡ All CPU-bound operations (model.encode, cosine_similarity) are offloaded
    to a dedicated single-thread executor. Using max_workers=1 is intentional:
    PyTorch is not thread-safe for concurrent inference — running multiple
    model.encode() calls simultaneously from different threads causes crashes.
    A single worker serializes all encode calls while still keeping the asyncio
    event loop free to handle other incoming requests during generation.
    """

    def __init__(self, db: AsyncIOMotorDatabase, model_name: str = "BAAI/bge-large-en-v1.5"):
        from sentence_transformers import SentenceTransformer  # lazy: keeps torch out of module import
        self.db = db
        self.function_repo  = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo    = HazardRepository(db)
        self.model          = SentenceTransformer(model_name)
        self.embeddings_cache: Dict[str, np.ndarray] = {}
        # Single-thread executor: serializes all PyTorch inference calls safely
        # while keeping the asyncio event loop free for other requests.
        self._model_executor = ThreadPoolExecutor(max_workers=1)

    def set_db(self, db: AsyncIOMotorDatabase):
        """Swap the database connection on an existing service instance."""
        self.db             = db
        self.function_repo  = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo    = HazardRepository(db)
        # Note: _model_executor is NOT reset here — the same single-thread
        # executor is reused across db swaps to preserve serialization.

    # =========================================================================
    # CPU HELPERS — all blocking work goes through _model_executor so:
    #   1. The asyncio event loop stays free for other incoming requests
    #   2. PyTorch inference is serialized (max_workers=1) to prevent crashes
    # =========================================================================

    async def _encode(self, text: str) -> np.ndarray:
        """
        Offload model.encode() to the dedicated single-thread executor.
        Using _model_executor (max_workers=1) instead of the default pool
        because PyTorch is not thread-safe for concurrent inference — multiple
        simultaneous encode() calls from different threads cause crashes.
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            self._model_executor,
            lambda: self.model.encode(text, convert_to_numpy=True),
        )

    async def _cosine_similarity(self, query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
        """
        Offload cosine_similarity to the same single-thread executor.
        Keeps numpy matrix ops off the event loop thread.
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            self._model_executor,
            lambda: cosine_similarity(query.reshape(1, -1), matrix)[0],
        )

    # =========================================================================
    # LLM MATCHING — single pair
    # =========================================================================

    async def match_hazards_with_llm(
        self,
        function_name: str,
        guideword_name: str,
        hazards: List[Dict],
        top_k: int = 5,
        function_description: str = "",
        guideword_description: str = "",
    ) -> tuple[List[Dict], bool]:
        if not settings.ANTHROPIC_API_KEY:
            return [], False

        if not hazards:
            return [], True

        hazard_list = "\n".join(
            f"- {h['hazard_id']}: {h['hazard_name']}"
            + (f" — {h['hazard_description']}" if h.get("hazard_description") else "")
            for h in hazards
        )

        function_context  = f"Function: {function_name}"
        if function_description:
            function_context += f"\nFunction Description: {function_description}"

        guideword_context = f"Guideword: {guideword_name}"
        if guideword_description:
            guideword_context += f"\nGuideword Description: {guideword_description}"

        prompt = f"""You are an experienced safety engineer performing a HAZOP (Hazard and Operability Study) analysis.

Given this Function+Guideword combination:
- {function_context}
- {guideword_context}
- Scenario: What happens when "{guideword_name}" is applied to "{function_name}"?

From the following list of hazards, select ONLY the ones that are a DIRECT and LIKELY consequence of this specific deviation.

Strict selection criteria:
- The hazard must be a plausible and reasonably direct consequence of this deviation
- Include hazards that a safety engineer would seriously consider for this scenario
- Exclude hazards that are clearly unrelated or require many additional failure steps
- Assume the function is a black box — you don't know its inner workings
- When uncertain, include the hazard — safety analysis favors completeness over precision

Available hazards:
{hazard_list}

Respond ONLY with a JSON array of relevant hazard IDs ranked by relevance (most relevant first).
Include a confidence score (0.0–1.0) and a brief reason for each. Only include hazards with confidence ≥ 0.8.
Return at most {top_k} hazards. If none qualify, return an empty array: []

Example:
[
  {{"hazard_id": "H001", "confidence": 0.95, "reason": "Loss of braking directly causes uncontrolled deceleration."}}
]

Respond with ONLY the JSON array, no explanation."""

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": settings.ANTHROPIC_API_KEY,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": settings.LLM_MODEL,
                        "max_tokens": 512,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )

                if response.status_code != 200:
                    print(f"❌ LLM API error: {response.status_code}")
                    return [], False

                raw_text = response.json()["content"][0]["text"].strip()
                if raw_text.startswith("```"):
                    raw_text = raw_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

                selected = json.loads(raw_text)
                if not isinstance(selected, list):
                    return [], False

                hazard_map = {h["hazard_id"]: h for h in hazards}
                matches = []
                for item in selected:
                    hazard_id  = item.get("hazard_id")
                    confidence = float(item.get("confidence", 0.0))
                    if confidence < 0.8 or hazard_id not in hazard_map:
                        continue
                    match = hazard_map[hazard_id].copy()
                    match["similarity_score"] = confidence
                    match["source"]           = "llm_matching"
                    match["reason"]           = item.get("reason", "")
                    matches.append(match)

                return matches, True

        except json.JSONDecodeError as e:
            print(f"❌ Failed to parse LLM response: {e}")
            return [], False
        except Exception as e:
            print(f"❌ LLM matching error: {e}")
            return [], False

    # =========================================================================
    # LLM MATCHING — batched + concurrent
    # =========================================================================

    async def match_hazards_batch_llm(
        self,
        combos: List[Dict],
        hazards: List[Dict],
        top_k: int = 5,
        batch_size: int = 25,
    ) -> Dict[str, List[Dict]]:
        if not settings.ANTHROPIC_API_KEY or not combos or not hazards:
            return {}

        hazard_list_str = "\n".join(
            f"- {h['hazard_id']}: {h['hazard_name']}"
            + (f" — {h['hazard_description']}" if h.get("hazard_description") else "")
            for h in hazards
        )
        hazard_map = {h["hazard_id"]: h for h in hazards}
        batches    = [combos[i:i + batch_size] for i in range(0, len(combos), batch_size)]

        async def process_batch(batch_idx: int, batch: List[Dict]) -> Dict[str, List[Dict]]:
            combo_lines = "\n".join(
                f"- combo_{i + 1}: "
                f"Function=\"{c['function_name']}\""
                + (f" ({c['function_description']})" if c.get("function_description") else "")
                + f", Guideword=\"{c['guideword_name']}\""
                + (f" ({c['guideword_description']})" if c.get("guideword_description") else "")
                for i, c in enumerate(batch)
            )

            prompt = f"""You are an experienced safety engineer performing a HAZOP analysis.

Below are {len(batch)} Function+Guideword combinations and a list of hazards.
For EACH combination, select ONLY the hazards that are a DIRECT and LIKELY consequence of that specific deviation.

COMBINATIONS:
{combo_lines}

AVAILABLE HAZARDS:
{hazard_list_str}

Strict selection criteria (apply to every combination):
- The hazard must be a plausible and reasonably direct consequence of this deviation
- Include hazards that a safety engineer would seriously consider for this scenario
- Exclude hazards that are clearly unrelated or require many additional failure steps
- Assume the function is a black box — you don't know its inner workings
- When uncertain, include the hazard — safety analysis favors completeness over precision

Respond ONLY with a JSON object. Keys are "combo_1", "combo_2", etc.
Each value is an array of matched hazards ranked by relevance, max {top_k} per combo.
Include confidence (0.0–1.0) and a brief reason for each. Only include hazards with confidence ≥ 0.8.
If no hazards qualify for a combo, use an empty array.

Example:
{{
  "combo_1": [{{"hazard_id": "H002", "confidence": 0.92, "reason": "Overpressure from surge."}}],
  "combo_2": []
}}

Respond with ONLY the JSON object, no explanation."""

            batch_results: Dict[str, List[Dict]] = {}
            max_retries = 2

            for attempt in range(max_retries + 1):
                try:
                    async with httpx.AsyncClient(
                        timeout=httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=5.0)
                    ) as client:
                        response = await client.post(
                            "https://api.anthropic.com/v1/messages",
                            headers={
                                "x-api-key": settings.ANTHROPIC_API_KEY,
                                "anthropic-version": "2023-06-01",
                                "content-type": "application/json",
                            },
                            json={
                                "model": settings.LLM_MODEL,
                                "max_tokens": 4096,
                                "messages": [{"role": "user", "content": prompt}],
                            },
                        )

                        if response.status_code != 200:
                            print(f"❌ LLM API error on batch {batch_idx + 1}: {response.status_code}")
                            break

                        raw_text = response.json()["content"][0]["text"].strip()
                        if raw_text.startswith("```"):
                            raw_text = raw_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

                        batch_result = json.loads(raw_text)

                        for i, combo in enumerate(batch):
                            result_key = f"{combo['function_id']}|{combo['guideword_id']}"
                            selected   = batch_result.get(f"combo_{i + 1}", [])
                            matches    = []
                            for item in selected:
                                hazard_id  = item.get("hazard_id")
                                confidence = float(item.get("confidence", 0.0))
                                if confidence < 0.8 or hazard_id not in hazard_map:
                                    continue
                                match = hazard_map[hazard_id].copy()
                                match["similarity_score"] = confidence
                                match["source"]           = "llm_matching"
                                match["reason"]           = item.get("reason", "")
                                matches.append(match)
                            batch_results[result_key] = matches

                        return batch_results

                except httpx.ReadTimeout:
                    if attempt < max_retries:
                        wait = 2 ** attempt
                        print(f"⏱️ Batch {batch_idx + 1} timed out (attempt {attempt + 1}) — retrying in {wait}s...")
                        await asyncio.sleep(wait)
                    else:
                        print(f"❌ Batch {batch_idx + 1} timed out after all retries")

                except json.JSONDecodeError as e:
                    print(f"❌ Failed to parse batch {batch_idx + 1} response: {e}")
                    break

                except Exception as e:
                    print(f"❌ Batch {batch_idx + 1} error: {e}")
                    break

            return batch_results

        # All batches run fully concurrently — semaphore=10 exceeds max batch count
        semaphore = asyncio.Semaphore(10)

        async def run_with_semaphore(idx: int, batch: List[Dict]):
            async with semaphore:
                return await process_batch(idx, batch)

        outputs = await asyncio.gather(
            *[run_with_semaphore(idx, batch) for idx, batch in enumerate(batches)],
            return_exceptions=True,
        )

        all_results: Dict[str, List[Dict]] = {}
        for output in outputs:
            if isinstance(output, dict):
                all_results.update(output)
            elif isinstance(output, Exception):
                print(f"❌ Batch raised an exception: {output}")

        print(f"✅ Batch LLM complete — {len(all_results)}/{len(combos)} combos processed")
        return all_results

    # =========================================================================
    # EMBEDDING HELPERS — all use _encode() to stay non-blocking
    # =========================================================================

    async def get_or_compute_embedding(
        self,
        text: str,
        entity_type: str,
        entity_id: str,
        description: str = "",
    ) -> np.ndarray:
        """Return cached embedding or compute via thread pool and cache."""
        cache_key = f"{entity_type}:{entity_id}"
        if cache_key not in self.embeddings_cache:
            rich_text = f"{text}: {description}" if description else text
            if entity_type == "hazard":
                rich_text = f"Represent this safety hazard for retrieval: {rich_text}"
            # ✅ _encode() offloads to thread pool — event loop stays free
            self.embeddings_cache[cache_key] = await self._encode(rich_text)
        return self.embeddings_cache[cache_key]

    async def compute_function_guideword_embedding(
        self,
        function_text: str,
        guideword_text: str,
        function_id: str,
        guideword_id: str,
    ) -> np.ndarray:
        """
        Weighted combination: 60% combined scenario + 20% function + 20% guideword.
        All three encodes run concurrently via gather, then combined with numpy.
        """
        combined_text = self._create_combined_text(function_text, guideword_text)

        # ✅ Run all three encodes concurrently — none block the event loop
        function_emb, guideword_emb, combined_emb = await asyncio.gather(
            self.get_or_compute_embedding(function_text,  "function",  function_id),
            self.get_or_compute_embedding(guideword_text, "guideword", guideword_id),
            self._encode(combined_text),
        )

        return 0.6 * combined_emb + 0.2 * function_emb + 0.2 * guideword_emb

    def _create_combined_text(self, function: str, guideword: str) -> str:
        """Map guidewords to natural-language deviation descriptions."""
        interpretations = {
            "no":         f"complete absence or failure of: {function}",
            "none":       f"total loss of: {function}",
            "more":       f"excessive or too high level of: {function}",
            "higher":     f"above normal level of: {function}",
            "less":       f"insufficient or too low level of: {function}",
            "lower":      f"below normal level of: {function}",
            "reverse":    f"reverse or opposite direction of: {function}",
            "other":      f"unintended alternative to: {function}",
            "as well as": f"additional unintended occurrence alongside: {function}",
            "part of":    f"incomplete or partial: {function}",
            "early":      f"premature occurrence of: {function}",
            "late":       f"delayed or overdue occurrence of: {function}",
            "before":     f"premature occurrence of: {function}",
            "after":      f"delayed occurrence of: {function}",
        }
        gw_lower = guideword.lower()
        scenario = next(
            (interp for key, interp in interpretations.items() if key in gw_lower),
            f"{guideword} deviation in: {function}",
        )
        return f"Represent this safety hazard scenario for retrieval: {scenario}"

    async def find_matching_hazards_embedding(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        top_k: int = 5,
        absolute_threshold: float = 0.3,
        relative_threshold: float = 0.2,
        use_relative_threshold: bool = True,
    ) -> List[Dict]:
        """Embedding-based matching — fallback only, called when LLM is unavailable."""
        function  = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
        if not function or not guideword:
            return []

        combined_emb = await self.compute_function_guideword_embedding(
            function.name, guideword.name, function.function_id, guideword.guideword_id
        )

        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        if not hazards:
            return []

        hazard_embeddings = []
        hazard_info       = []
        for hazard in hazards:
            emb = await self.get_or_compute_embedding(
                hazard.name, "hazard", hazard.hazard_id,
                description=getattr(hazard, "description", "") or "",
            )
            hazard_embeddings.append(emb)
            hazard_info.append({
                "hazard_id":          hazard.hazard_id,
                "hazard_name":        hazard.name,
                "hazard_description": getattr(hazard, "description", "") or "",
                "mongodb_id":         str(hazard.id),
            })

        # ✅ cosine_similarity offloaded to thread pool
        similarities = await self._cosine_similarity(
            combined_emb,
            np.vstack(hazard_embeddings),
        )

        matches = [
            {**hazard_info[i], "similarity_score": float(score), "source": "embedding"}
            for i, score in enumerate(similarities)
            if score >= absolute_threshold
        ]
        matches.sort(key=lambda x: x["similarity_score"], reverse=True)

        if not matches:
            return []

        if use_relative_threshold:
            best    = matches[0]["similarity_score"]
            matches = [m for m in matches if m["similarity_score"] >= best - relative_threshold]

        return matches[:top_k]

    # =========================================================================
    # MAIN ENTRY POINTS
    # =========================================================================

    async def find_matching_hazards(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        top_k: int = 5,
        absolute_threshold: float = 0.3,
        relative_threshold: float = 0.2,
        use_relative_threshold: bool = True,
    ) -> List[Dict]:
        function  = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
        if not function or not guideword:
            return []

        all_hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        if not all_hazards:
            return []

        hazard_dicts = [
            {
                "hazard_id":          h.hazard_id,
                "hazard_name":        h.name,
                "hazard_description": getattr(h, "description", "") or "",
                "mongodb_id":         str(h.id),
            }
            for h in all_hazards
        ]

        if settings.ANTHROPIC_API_KEY:
            matches, llm_succeeded = await self.match_hazards_with_llm(
                function_name=function.name,
                guideword_name=guideword.name,
                hazards=hazard_dicts,
                top_k=top_k,
                function_description=getattr(function, "description", "") or "",
                guideword_description=getattr(guideword, "description", "") or "",
            )
            if llm_succeeded:
                return matches

        print("⚠️ LLM unavailable — using embedding fallback")
        return await self.find_matching_hazards_embedding(
            hazop_study_id, function_id, guideword_id,
            top_k, absolute_threshold, relative_threshold, use_relative_threshold,
        )

    async def match_hazards_with_override_check(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        top_k: int = 10,
        absolute_threshold: float = 0.3,
        relative_threshold: float = 0.3,
        use_llm_fallback: bool = True,
    ) -> Dict:
        try:
            mapping_repo = HazardMappingRepository(self.db)
            override     = await mapping_repo.get_by_function_guideword(
                hazop_study_id, function_id, guideword_id
            )
            if override:
                hazard_details = []
                for hazard_id in override.hazard_ids:
                    hazard = await self.hazard_repo.get_by_hazard_id(hazop_study_id, hazard_id)
                    if hazard:
                        hazard_details.append({
                            "hazard_id":          hazard.hazard_id,
                            "hazard_name":        hazard.name,
                            "hazard_description": getattr(hazard, "description", "") or "",
                            "mongodb_id":         str(hazard.id),
                            "source":             "manual_override",
                        })
                return {
                    "success":       True,
                    "method":        "manual_override",
                    "total_matches": len(hazard_details),
                    "matches":       hazard_details,
                    "override_info": {
                        "override_type": override.override_type,
                        "notes":         override.notes,
                        "created_by":    override.created_by,
                        "created_at":    override.created_at.isoformat(),
                    },
                    "message": "Using manual override mapping",
                }
        except Exception as e:
            print(f"⚠️ Override check error: {e}")

        try:
            matches = await self.find_matching_hazards(
                hazop_study_id, function_id, guideword_id,
                top_k, absolute_threshold, relative_threshold,
            )
            method = matches[0].get("source", "llm_matching") if matches else "llm_matching"
            return {
                "success":       True,
                "method":        method,
                "total_matches": len(matches),
                "matches":       matches,
                "message":       f"Found {len(matches)} hazard(s)" if matches else "No relevant hazards for this combination",
            }
        except Exception as e:
            print(f"❌ Matching failed: {e}")
            import traceback
            traceback.print_exc()
            return {
                "success":       False,
                "method":        "error",
                "total_matches": 0,
                "matches":       [],
                "error":         str(e),
            }

    async def match_hazards_with_llm_fallback(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        top_k: int = 10,
        absolute_threshold: float = 0.3,
        relative_threshold: float = 0.3,
        use_llm_fallback: bool = True,
    ) -> Dict:
        matches = await self.find_matching_hazards(
            hazop_study_id, function_id, guideword_id,
            top_k, absolute_threshold, relative_threshold,
        )
        return {
            "success":       True,
            "method":        matches[0].get("source", "llm_matching") if matches else "llm_matching",
            "total_matches": len(matches),
            "matches":       matches,
            "message":       f"Found {len(matches)} hazard(s)" if matches else "No relevant hazards for this combination",
        }

    # =========================================================================
    # CONFIDENCE SCORING
    # =========================================================================

    async def calculate_confidence_for_hazards(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        hazard_ids: List[str],
    ) -> Dict[str, float]:
        function  = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)
        if not function or not guideword:
            return {}

        combined_emb = await self.compute_function_guideword_embedding(
            function.name, guideword.name, function.function_id, guideword.guideword_id
        )

        hazard_embeddings = []
        valid_ids         = []
        for hazard_id in hazard_ids:
            hazard = await self.hazard_repo.get_by_hazard_id(hazop_study_id, hazard_id)
            if not hazard:
                continue
            emb = await self.get_or_compute_embedding(
                hazard.name, "hazard", hazard.hazard_id,
                description=getattr(hazard, "description", "") or "",
            )
            hazard_embeddings.append(emb)
            valid_ids.append(hazard_id)

        if not hazard_embeddings:
            return {}

        # ✅ Offloaded to thread pool
        similarities = await self._cosine_similarity(
            combined_emb,
            np.vstack(hazard_embeddings),
        )

        return {hid: float(sim) for hid, sim in zip(valid_ids, similarities)}

    # =========================================================================
    # EMBEDDING CACHE — precompute and management
    # =========================================================================

    async def batch_compute_embeddings(self, hazop_study_id: str):
        """
        Pre-compute and cache embeddings for all entities in a study.

        Even though _encode uses max_workers=1 (single thread), asyncio.gather
        is still correct here — the tasks queue up on the single executor thread
        and process sequentially without blocking the event loop between each one.
        This is faster than sequential awaits because the event loop overhead
        between tasks is eliminated.
        """
        functions  = await self.function_repo.get_by_study_id(hazop_study_id)
        guidewords = await self.guideword_repo.get_by_study_id(hazop_study_id)
        hazards    = await self.hazard_repo.get_by_study_id(hazop_study_id)

        await asyncio.gather(
            *[
                self.get_or_compute_embedding(
                    f.name, "function", f.function_id,
                    description=getattr(f, "description", "") or "",
                )
                for f in functions
            ],
            *[
                self.get_or_compute_embedding(
                    g.name, "guideword", g.guideword_id,
                    description=getattr(g, "description", "") or "",
                )
                for g in guidewords
            ],
            *[
                self.get_or_compute_embedding(
                    h.name, "hazard", h.hazard_id,
                    description=getattr(h, "description", "") or "",
                )
                for h in hazards
            ],
        )

        print(f"✅ Pre-computed {len(self.embeddings_cache)} embeddings for study {hazop_study_id}")

    def clear_cache_for_entity(self, entity_type: str, entity_id: str):
        key = f"{entity_type}:{entity_id}"
        self.embeddings_cache.pop(key, None)

    def clear_all_cache(self):
        count = len(self.embeddings_cache)
        self.embeddings_cache = {}
        print(f"🗑️ Cleared {count} cached embeddings")