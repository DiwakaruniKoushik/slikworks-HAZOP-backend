from typing import List, Dict, Optional
import asyncio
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
    Service for matching Functions+Guidewords to Hazards.

    Strategy (in priority order):
    1. Manual override   → always wins (engineer judgment)
    2. LLM matching      → Claude reasons about safety context (most accurate)
                           Empty result = no relevant hazards (respected as-is)
    3. Embedding fallback → ONLY used when LLM is unavailable or errors out
    """

    def __init__(self, db: AsyncIOMotorDatabase, model_name: str = "BAAI/bge-large-en-v1.5"):
        self.db = db
        self.function_repo = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo = HazardRepository(db)

        print(f"Loading embedding model: {model_name}")
        self.model = SentenceTransformer(model_name)
        print("Embedding model loaded successfully")

        self.embeddings_cache = {}

    def set_db(self, db: AsyncIOMotorDatabase):
        """Update database connection for existing service instance."""
        self.db = db
        self.function_repo = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo = HazardRepository(db)

    # ──────────────────────────────────────────────────────────────────────────
    # LLM-based matching — single pair
    # Returns (matches, llm_succeeded)
    # llm_succeeded = True even if matches is empty (LLM ran fine, found nothing)
    # llm_succeeded = False only when LLM errored or was unavailable
    # ──────────────────────────────────────────────────────────────────────────

    async def match_hazards_with_llm(
        self,
        function_name: str,
        guideword_name: str,
        hazards: List[Dict],
        top_k: int = 5,
        function_description: str = "",
        guideword_description: str = ""
    ) -> tuple[List[Dict], bool]:
        """
        Use Claude to select relevant hazards for a single Function+Guideword pair.

        Returns:
            (matches, llm_succeeded)
            - llm_succeeded=True + empty matches → LLM ran fine, no relevant hazards
            - llm_succeeded=False              → LLM unavailable/errored, use embedding fallback
        """
        if not settings.ANTHROPIC_API_KEY:
            print("⚠️ ANTHROPIC_API_KEY not set — LLM unavailable")
            return [], False

        if not hazards:
            return [], True

        hazard_list = "\n".join(
            f"- {h['hazard_id']}: {h['hazard_name']}"
            + (f" — {h['hazard_description']}" if h.get("hazard_description") else "")
            for h in hazards
        )

        function_context = f"Function: {function_name}"
        if function_description:
            function_context += f"\nFunction Description: {function_description}"

        guideword_context = f"Guideword: {guideword_name}"
        if guideword_description:                               # ✅ NEW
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
- Assume the function is a black box and you don't know the inner working of the function
- When uncertain, include the hazard — safety analysis favors completeness over precision


Available hazards:
{hazard_list}

Respond ONLY with a JSON array of the relevant hazard IDs, ranked by relevance (most relevant first).
Include a confidence score (0.0 to 1.0) for each. Only include hazards with confidence ≥ 0.8.
Return at most {top_k} hazards.

Example response format:
[
  {{
    "hazard_id": "H001",
    "confidence": 0.95,
    "reason": "Loss of braking function directly results in uncontrolled vehicle deceleration, a primary consequence of complete brake failure."
  }},
  {{
    "hazard_id": "H003",
    "confidence": 0.72,
    "reason": "Hydraulic pressure loss causes brake actuator failure, leading to inadequate stopping force."
  }}
]

If no hazards meet the criteria, return an empty array: []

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
                        "model": "claude-sonnet-4-20250514",
                        "max_tokens": 512,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )

                if response.status_code != 200:
                    print(f"❌ LLM API error: {response.status_code} — LLM unavailable")
                    return [], False

                raw_text = response.json()["content"][0]["text"].strip()
                print(f"🤖 LLM raw response: {raw_text}")

                if raw_text.startswith("```"):
                    raw_text = raw_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

                selected = json.loads(raw_text)

                if not isinstance(selected, list):
                    print("⚠️ LLM returned unexpected format — treating as error")
                    return [], False

                hazard_map = {h["hazard_id"]: h for h in hazards}
                matches = []
                for item in selected:
                    hazard_id = item.get("hazard_id")
                    confidence = item.get("confidence", 0.8)
                    reason = item.get("reason", "")
                    if float(confidence) < 0.8:
                        print(f"  ⚠️ Skipping {hazard_id}: confidence {confidence:.2f} below 0.8")
                        continue

                    if hazard_id in hazard_map:
                        match = hazard_map[hazard_id].copy()
                        match["similarity_score"] = float(confidence)
                        match["source"] = "llm_matching"
                        match["reason"] = reason
                        matches.append(match)
                        print(f"  🤖 {hazard_id}: {confidence:.2f} (LLM)")

                print(f"✅ LLM selected {len(matches)} hazards (llm_succeeded=True)")
                return matches, True  # ✅ LLM ran — empty is a valid answer

        except json.JSONDecodeError as e:
            print(f"❌ Failed to parse LLM response as JSON: {e} — falling back to embeddings")
            return [], False
        except Exception as e:
            print(f"❌ LLM matching error: {str(e)} — falling back to embeddings")
            import traceback
            traceback.print_exc()
            return [], False

    # ──────────────────────────────────────────────────────────────────────────
    # LLM-based matching — batched + concurrent with retry (for bulk endpoint)
    # Returns dict where missing keys = LLM errored (use embedding fallback)
    # Keys with empty list [] = LLM ran fine, no relevant hazards
    # ──────────────────────────────────────────────────────────────────────────

    async def match_hazards_batch_llm(
        self,
        combos: List[Dict],
        hazards: List[Dict],
        top_k: int = 5,
        batch_size: int = 10,
    ) -> Dict[str, List[Dict]]:
        """
        Match hazards for multiple Function+Guideword combos in batched LLM calls.
        Batches run concurrently (max 3 at a time) with retry on timeout.

        Returns:
            Dict keyed by "function_id|guideword_id" → list of matched hazard dicts
            - Key present with [] → LLM ran, no relevant hazards (don't fallback)
            - Key absent          → LLM errored (caller should use embedding fallback)
        """
        if not settings.ANTHROPIC_API_KEY:
            print("⚠️ ANTHROPIC_API_KEY not set — skipping batch LLM matching")
            return {}

        if not combos or not hazards:
            return {}

        hazard_list_str = "\n".join(
            f"- {h['hazard_id']}: {h['hazard_name']}"
            + (f" — {h['hazard_description']}" if h.get("hazard_description") else "")
            for h in hazards
        )
        hazard_map = {h["hazard_id"]: h for h in hazards}

        batches = [combos[i:i + batch_size] for i in range(0, len(combos), batch_size)]
        print(f"🤖 Batch LLM: {len(combos)} combos → {len(batches)} batch(es) — max 3 concurrent")

        async def process_batch(batch_idx: int, batch: List[Dict]) -> Dict[str, List[Dict]]:
            print(f"  📦 Starting batch {batch_idx + 1}/{len(batches)} ({len(batch)} combos)")

            combo_lines = "\n".join(
                f"- combo_{i + 1}: "
                f"Function=\"{c['function_name']}\""
                + (f" ({c['function_description']})" if c.get("function_description") else "")
                + f", Guideword=\"{c['guideword_name']}\""
                + (f" ({c['guideword_description']})" if c.get("guideword_description") else "")  # ✅ NEW
                for i, c in enumerate(batch)
            )

            prompt = f"""You are an experienced safety engineer performing a HAZOP (Hazard and Operability Study) analysis.

Below are {len(batch)} Function+Guideword combinations (deviations) and a list of hazards.
For EACH combination, select ONLY the hazards that are a DIRECT and LIKELY consequence of that specific deviation.

COMBINATIONS:
{combo_lines}

AVAILABLE HAZARDS:
{hazard_list_str}

Strict selection criteria (apply to every combination):
- The hazard must be a plausible and reasonably direct consequence of this deviation
- Include hazards that a safety engineer would seriously consider for this scenario
- Exclude hazards that are clearly unrelated or require many additional failure steps
- Assume the function is a black box and you don't know the inner working of the function
- When uncertain, include the hazard — safety analysis favors completeness over precision

Respond ONLY with a JSON object. Keys are "combo_1", "combo_2", etc.
Each value is an array of matched hazards ranked by relevance (most relevant first), max {top_k} per combo.
Include a confidence score (0.0 to 1.0) and a brief engineering reason (2 sentences) for each match.
Only include hazards with confidence ≥ 0.8. If no hazards meet the criteria for a combo, use an empty array.

Example response format:
{{
  "combo_1": [
    {{"hazard_id": "H002", "confidence": 0.92, "reason": "Excessive flow rate causes downstream pipe overpressure due to surge effects."}}
  ],
  "combo_2": [],
  "combo_3": [
    {{"hazard_id": "H001", "confidence": 0.88, "reason": "Reverse flow introduces contaminants into the clean process stream."}}
  ]
}}

Respond with ONLY the JSON object, no explanation."""

            # ✅ Keys present = LLM ran (even if empty)
            # ✅ Keys absent  = LLM errored (caller uses embedding fallback)
            batch_results: Dict[str, List[Dict]] = {}
            max_retries = 2

            for attempt in range(max_retries + 1):
                try:
                    async with httpx.AsyncClient(
                        timeout=httpx.Timeout(
                            connect=10.0,
                            read=120.0,
                            write=10.0,
                            pool=5.0,
                        )
                    ) as client:
                        response = await client.post(
                            "https://api.anthropic.com/v1/messages",
                            headers={
                                "x-api-key": settings.ANTHROPIC_API_KEY,
                                "anthropic-version": "2023-06-01",
                                "content-type": "application/json",
                            },
                            json={
                                "model": "claude-sonnet-4-20250514",
                                "max_tokens": 2048,
                                "messages": [{"role": "user", "content": prompt}],
                            },
                        )

                        if response.status_code != 200:
                            print(f"❌ LLM API error on batch {batch_idx + 1}: {response.status_code}")
                            break  # Don't retry API errors

                        raw_text = response.json()["content"][0]["text"].strip()
                        if raw_text.startswith("```"):
                            raw_text = raw_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

                        batch_result = json.loads(raw_text)

                        for i, combo in enumerate(batch):
                            combo_key = f"combo_{i + 1}"
                            result_key = f"{combo['function_id']}|{combo['guideword_id']}"
                            selected = batch_result.get(combo_key, [])

                            matches = []
                            for item in selected:
                                hazard_id = item.get("hazard_id")
                                confidence = item.get("confidence", 0.8)
                                reason = item.get("reason", "")
                                if float(confidence) < 0.8:
                                    continue
                                if hazard_id in hazard_map:
                                    match = hazard_map[hazard_id].copy()
                                    match["similarity_score"] = float(confidence)
                                    match["source"] = "llm_matching"
                                    match["reason"] = reason
                                    matches.append(match)

                            # ✅ Always set the key — empty [] is a valid LLM answer
                            batch_results[result_key] = matches
                            print(f"    ✅ {result_key}: {len(matches)} hazards matched")

                        print(f"  ✅ Batch {batch_idx + 1} complete")
                        return batch_results  # Success — exit retry loop

                except httpx.ReadTimeout:
                    if attempt < max_retries:
                        wait_secs = 2 ** attempt
                        print(f"  ⏱️ Batch {batch_idx + 1} timed out (attempt {attempt + 1}/{max_retries + 1}) — retrying in {wait_secs}s...")
                        await asyncio.sleep(wait_secs)
                    else:
                        print(f"  ❌ Batch {batch_idx + 1} timed out after all attempts — embedding fallback will handle these combos")

                except json.JSONDecodeError as e:
                    print(f"❌ Failed to parse batch {batch_idx + 1} LLM response: {e}")
                    break

                except Exception as e:
                    print(f"❌ Batch {batch_idx + 1} LLM error: {e}")
                    import traceback
                    traceback.print_exc()
                    break

            # ✅ Intentionally return partial/empty dict — absent keys trigger embedding fallback
            print(f"  ⚠️ Batch {batch_idx + 1} failed — {len(batch) - len(batch_results)} combos will use embedding fallback")
            return batch_results

        # Semaphore limits to 3 concurrent LLM calls
        semaphore = asyncio.Semaphore(3)

        async def process_batch_with_semaphore(idx: int, batch: List[Dict]):
            async with semaphore:
                return await process_batch(idx, batch)

        batch_outputs = await asyncio.gather(
            *[process_batch_with_semaphore(idx, batch) for idx, batch in enumerate(batches)],
            return_exceptions=True
        )

        all_results: Dict[str, List[Dict]] = {}
        for output in batch_outputs:
            if isinstance(output, dict):
                all_results.update(output)
            elif isinstance(output, Exception):
                print(f"❌ A batch raised an exception: {output}")

        print(f"✅ All batches complete — {len(all_results)} combos processed by LLM")
        return all_results

    # ──────────────────────────────────────────────────────────────────────────
    # Embedding-based matching — fallback only
    # ──────────────────────────────────────────────────────────────────────────

    async def get_or_compute_embedding(
        self,
        text: str,
        entity_type: str,
        entity_id: str,
        description: str = "",
    ) -> np.ndarray:
        cache_key = f"{entity_type}:{entity_id}"
        if cache_key not in self.embeddings_cache:
            rich_text = f"{text}: {description}" if description else text
            if entity_type == "hazard":
                rich_text = f"Represent this safety hazard for retrieval: {rich_text}"
            embedding = self.model.encode(rich_text, convert_to_numpy=True)
            self.embeddings_cache[cache_key] = embedding
        return self.embeddings_cache[cache_key]

    async def compute_function_guideword_embedding(
        self,
        function_text: str,
        guideword_text: str,
        function_id: str,
        guideword_id: str,
    ) -> np.ndarray:
        function_emb = await self.get_or_compute_embedding(function_text, "function", function_id)
        guideword_emb = await self.get_or_compute_embedding(guideword_text, "guideword", guideword_id)
        combined_text = self._create_combined_text(function_text, guideword_text)
        combined_emb = self.model.encode(combined_text, convert_to_numpy=True)
        return 0.6 * combined_emb + 0.2 * function_emb + 0.2 * guideword_emb

    def _create_combined_text(self, function: str, guideword: str) -> str:
        guideword_lower = guideword.lower()
        interpretations = {
            "no":           f"complete absence or failure of: {function}",
            "none":         f"total loss of: {function}",
            "more":         f"excessive or too high level of: {function}",
            "higher":       f"above normal level of: {function}",
            "less":         f"insufficient or too low level of: {function}",
            "lower":        f"below normal level of: {function}",
            "reverse":      f"reverse or opposite direction of: {function}",
            "other":        f"unintended alternative to: {function}",
            "as well as":   f"additional unintended occurrence alongside: {function}",
            "part of":      f"incomplete or partial: {function}",
            "early":        f"premature occurrence of: {function}",
            "late":         f"delayed or overdue occurrence of: {function}",
            "before":       f"premature occurrence of: {function}",
            "after":        f"delayed occurrence of: {function}",
        }
        scenario = next(
            (interp for key, interp in interpretations.items() if key in guideword_lower),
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
        """Embedding-based fallback — only called when LLM is unavailable."""
        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)

        if not function or not guideword:
            return []

        combined_embedding = await self.compute_function_guideword_embedding(
            function.name, guideword.name, function.function_id, guideword.guideword_id
        )

        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        if not hazards:
            return []

        hazard_embeddings = []
        hazard_info = []
        for hazard in hazards:
            emb = await self.get_or_compute_embedding(
                hazard.name, "hazard", hazard.hazard_id,
                description=getattr(hazard, "description", "") or "",
            )
            hazard_embeddings.append(emb)
            hazard_info.append({
                "hazard_id": hazard.hazard_id,
                "hazard_name": hazard.name,
                "hazard_description": getattr(hazard, "description", "") or "",
                "mongodb_id": str(hazard.id),
            })

        similarities = cosine_similarity(
            combined_embedding.reshape(1, -1),
            np.vstack(hazard_embeddings),
        )[0]

        all_matches = []
        for i, score in enumerate(similarities):
            if score >= absolute_threshold:
                match = hazard_info[i].copy()
                match["similarity_score"] = float(score)
                match["source"] = "embedding"
                all_matches.append(match)

        all_matches.sort(key=lambda x: x["similarity_score"], reverse=True)

        if not all_matches:
            return []

        if use_relative_threshold:
            best = all_matches[0]["similarity_score"]
            all_matches = [m for m in all_matches if m["similarity_score"] >= best - relative_threshold]

        return all_matches[:top_k]

    # ──────────────────────────────────────────────────────────────────────────
    # Main entry points
    # ──────────────────────────────────────────────────────────────────────────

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
        """
        Main matching method for single pairs.
        LLM empty result is respected — embedding fallback only on LLM error.
        """
        print(f"🔎 Finding matches: func={function_id}, gw={guideword_id}")

        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)

        if not function or not guideword:
            print("❌ Function or guideword not found!")
            return []

        all_hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        if not all_hazards:
            return []

        hazard_dicts = [
            {
                "hazard_id": h.hazard_id,
                "hazard_name": h.name,
                "hazard_description": getattr(h, "description", "") or "",
                "mongodb_id": str(h.id),
            }
            for h in all_hazards
        ]

        if settings.ANTHROPIC_API_KEY:
            print("🤖 Trying LLM matching...")
            matches, llm_succeeded = await self.match_hazards_with_llm(
                function_name=function.name,
                guideword_name=guideword.name,
                hazards=hazard_dicts,
                top_k=top_k,
                function_description=getattr(function, "description", "") or "",
                guideword_description=getattr(guideword, "description", "") or "",
            )
            if llm_succeeded:
                # ✅ LLM ran fine — return its answer even if empty
                if not matches:
                    print("ℹ️ LLM found no relevant hazards for this combination")
                return matches
            print("⚠️ LLM unavailable/errored — falling back to embeddings")

        print("🧠 Using embedding fallback...")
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
        """Full pipeline: manual override → LLM → embedding fallback (error only)."""
        print(f"🔍 Override check: func={function_id}, gw={guideword_id}")

        try:
            mapping_repo = HazardMappingRepository(self.db)
            override = await mapping_repo.get_by_function_guideword(
                hazop_study_id, function_id, guideword_id
            )
            if override:
                print(f"✅ Manual override found — {len(override.hazard_ids)} hazards")
                hazard_details = []
                for hazard_id in override.hazard_ids:
                    hazard = await self.hazard_repo.get_by_hazard_id(hazop_study_id, hazard_id)
                    if hazard:
                        hazard_details.append({
                            "hazard_id": hazard.hazard_id,
                            "hazard_name": hazard.name,
                            "hazard_description": getattr(hazard, "description", "") or "",
                            "mongodb_id": str(hazard.id),
                            "source": "manual_override",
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
                        "created_at": override.created_at.isoformat(),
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
                "success": True,  # Empty is still a valid successful response
                "method": method,
                "total_matches": len(matches),
                "matches": matches,
                "llm_fallback_used": False,
                "message": f"Found {len(matches)} hazard(s)" if matches else "No relevant hazards for this combination",
            }
        except Exception as e:
            print(f"❌ Matching failed: {e}")
            import traceback
            traceback.print_exc()
            return {
                "success": False,
                "method": "error",
                "total_matches": 0,
                "matches": [],
                "error": str(e),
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
        """Kept for backwards compatibility — delegates to find_matching_hazards."""
        matches = await self.find_matching_hazards(
            hazop_study_id, function_id, guideword_id,
            top_k, absolute_threshold, relative_threshold,
        )
        return {
            "success": True,
            "method": matches[0].get("source", "llm_matching") if matches else "llm_matching",
            "total_matches": len(matches),
            "matches": matches,
            "llm_fallback_used": False,
            "message": f"Found {len(matches)} hazard(s)" if matches else "No relevant hazards for this combination",
        }

    # ──────────────────────────────────────────────────────────────────────────
    # Confidence scoring
    # ──────────────────────────────────────────────────────────────────────────

    async def calculate_confidence_for_hazards(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
        hazard_ids: List[str],
    ) -> Dict[str, float]:
        """Calculate embedding-based confidence scores for specific hazards."""
        print(f"🧮 Calculating confidence for {len(hazard_ids)} hazards")

        function = await self.function_repo.get_by_function_id(hazop_study_id, function_id)
        guideword = await self.guideword_repo.get_by_guideword_id(hazop_study_id, guideword_id)

        if not function or not guideword:
            return {}

        combined_embedding = await self.compute_function_guideword_embedding(
            function.name, guideword.name, function.function_id, guideword.guideword_id
        )

        hazard_embeddings = []
        valid_ids = []
        for hazard_id in hazard_ids:
            hazard = await self.hazard_repo.get_by_hazard_id(hazop_study_id, hazard_id)
            if not hazard:
                print(f"⚠️ Hazard {hazard_id} not found, skipping")
                continue
            emb = await self.get_or_compute_embedding(
                hazard.name, "hazard", hazard.hazard_id,
                description=getattr(hazard, "description", "") or "",
            )
            hazard_embeddings.append(emb)
            valid_ids.append(hazard_id)

        if not hazard_embeddings:
            return {}

        similarities = cosine_similarity(
            combined_embedding.reshape(1, -1),
            np.vstack(hazard_embeddings),
        )[0]

        scores = {hid: float(sim) for hid, sim in zip(valid_ids, similarities)}
        for hid, score in scores.items():
            print(f"  ✅ {hid}: {score:.4f}")
        return scores

    # ──────────────────────────────────────────────────────────────────────────
    # Batch precompute
    # ──────────────────────────────────────────────────────────────────────────

    async def batch_compute_embeddings(self, hazop_study_id: str):
        """Pre-compute embeddings for all entities in a study."""
        print(f"🧠 Pre-computing embeddings for study: {hazop_study_id}")
        functions = await self.function_repo.get_by_study_id(hazop_study_id)
        guidewords = await self.guideword_repo.get_by_study_id(hazop_study_id)
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)

        print(f"📊 Found: {len(functions)} functions, {len(guidewords)} guidewords, {len(hazards)} hazards")

        for f in functions:
            await self.get_or_compute_embedding(
                f.name, "function", f.function_id,
                description=getattr(f, "description", "") or "",
            )
        for g in guidewords:
            await self.get_or_compute_embedding(
                g.name, "guideword", g.guideword_id,
                description=getattr(g, "description", "") or "",
            )
        for h in hazards:
            await self.get_or_compute_embedding(
                h.name, "hazard", h.hazard_id,
                description=getattr(h, "description", "") or "",
            )

        print(f"✅ Pre-computed {len(self.embeddings_cache)} embeddings")

    # ──────────────────────────────────────────────────────────────────────────
    # Cache management
    # ──────────────────────────────────────────────────────────────────────────

    def clear_cache_for_entity(self, entity_type: str, entity_id: str):
        cache_key = f"{entity_type}:{entity_id}"
        if cache_key in self.embeddings_cache:
            del self.embeddings_cache[cache_key]
            print(f"🗑️ Cleared cache for {cache_key}")

    def clear_all_cache(self):
        count = len(self.embeddings_cache)
        self.embeddings_cache = {}
        print(f"🗑️ Cleared {count} cached embeddings")