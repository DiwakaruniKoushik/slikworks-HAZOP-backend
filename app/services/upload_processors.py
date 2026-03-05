# import base64
# import io
# import re
# import pandas as pd
# import numpy as np
# import cv2
# from PIL import Image
# from typing import List, Dict, Any, Literal
# from fastapi import HTTPException, status


# # ─── Column name mappings per data type ───────────────────────────────────────

# _COLUMN_CONFIG = {
#     "functions":  {"id_col": "Function ID",  "name_col": "Function Name",  "db_field": "function_id",  "ocr_prefix": "F",  "ocr_keywords": ["function", "id"]},
#     "guidewords": {"id_col": "Guideword ID", "name_col": "Guideword Name", "db_field": "guideword_id", "ocr_prefix": "GW", "ocr_keywords": ["guideword", "id"]},
#     "hazards":    {"id_col": "Hazard ID",    "name_col": "Hazard Name",    "db_field": "hazard_id",    "ocr_prefix": "H",  "ocr_keywords": ["hazard", "id"]},
# }


# # =============================================================================
# # EXCEL PROCESSOR
# # =============================================================================

# class ExcelProcessor:
#     """
#     Parses Excel uploads for functions, guidewords, and hazards.

#     Expected column layout (Description is optional for all types):
#         | <Type> ID | <Type> Name | Description |
#     """

#     @staticmethod
#     async def process_excel(
#         file_content: bytes,
#         data_type: Literal["functions", "guidewords", "hazards"],
#         hazop_study_id: str,
#     ) -> List[Dict[str, Any]]:
#         config    = _COLUMN_CONFIG[data_type]
#         id_col    = config["id_col"]
#         name_col  = config["name_col"]
#         db_field  = config["db_field"]

#         try:
#             df = pd.read_excel(io.BytesIO(file_content))
#             df.columns = df.columns.str.strip()

#             # Validate required columns
#             for col in (id_col, name_col):
#                 if col not in df.columns:
#                     raise HTTPException(
#                         status_code=status.HTTP_400_BAD_REQUEST,
#                         detail=f"Excel file must contain a '{col}' column",
#                     )

#             items = []
#             for idx, row in df.iterrows():
#                 if pd.isna(row[id_col]) or not str(row[id_col]).strip():
#                     raise HTTPException(
#                         status_code=status.HTTP_400_BAD_REQUEST,
#                         detail=f"Row {idx + 2}: {id_col} cannot be empty",
#                     )
#                 if pd.isna(row[name_col]) or not str(row[name_col]).strip():
#                     raise HTTPException(
#                         status_code=status.HTTP_400_BAD_REQUEST,
#                         detail=f"Row {idx + 2}: {name_col} cannot be empty",
#                     )

#                 item: Dict[str, Any] = {
#                     "hazop_study_id": hazop_study_id,
#                     db_field:         str(row[id_col]).strip(),
#                     "name":           str(row[name_col]).strip(),
#                     "order":          idx + 1,
#                 }

#                 if "Description" in df.columns and not pd.isna(row["Description"]):
#                     desc = str(row["Description"]).strip()
#                     if desc:
#                         item["description"] = desc

#                 items.append(item)

#             if not items:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail="No valid data found in Excel file",
#                 )

#             ExcelProcessor._check_duplicate_ids(items, db_field)
#             return items

#         except HTTPException:
#             raise
#         except pd.errors.ParserError as e:
#             raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,          detail=f"Failed to parse Excel file: {e}")
#         except Exception as e:
#             raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Error processing Excel file: {e}")

#     @staticmethod
#     def validate_excel_data(
#         items: List[Dict[str, Any]],
#         data_type: Literal["functions", "guidewords", "hazards"],
#     ) -> List[Any]:
#         """Convert raw dicts to Pydantic models, raising 400 on validation failure."""
#         from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

#         model_map = {
#             "functions":  FunctionCreate,
#             "guidewords": GuidewordCreate,
#             "hazards":    HazardCreate,
#         }
#         model = model_map[data_type]

#         validated = []
#         for item in items:
#             try:
#                 validated.append(model(**item))
#             except Exception as e:
#                 raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid data format: {e}")

#         return validated

#     @staticmethod
#     def _check_duplicate_ids(items: List[Dict], id_field: str):
#         ids       = [item[id_field] for item in items]
#         duplicates = {v for v in ids if ids.count(v) > 1}
#         if duplicates:
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail=f"Duplicate {id_field} found: {', '.join(duplicates)}",
#             )


# # =============================================================================
# # IMAGE PROCESSOR
# # =============================================================================

# class ImageProcessor:
#     """
#     Extracts HAZOP data from images using OCR.

#     Expected table format in the image (Description column is optional):
#         | <Type> ID | <Type> Name | Description |
#     """

#     def __init__(self):
#         from app.config import settings
#         import pytesseract
#         path = settings.get_tesseract_path()
#         if path:
#             pytesseract.pytesseract.tesseract_cmd = path

#     async def process_image(
#         self,
#         image_base64: str,
#         media_type: str,
#         data_type: Literal["functions", "guidewords", "hazards"],
#         hazop_study_id: str,
#     ) -> List[Dict[str, Any]]:
#         try:
#             import pytesseract
#             image_bytes = base64.b64decode(image_base64)
#             image       = Image.open(io.BytesIO(image_bytes))
#             processed   = self._preprocess_image(image)
#             text        = pytesseract.image_to_string(processed)
#             return self._parse_ocr_text(text, data_type, hazop_study_id)
#         except HTTPException:
#             raise
#         except Exception as e:
#             raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Error processing image with OCR: {e}")

#     def _preprocess_image(self, image: Image.Image) -> np.ndarray:
#         """
#         Convert to grayscale, upscale if small, denoise, and binarise
#         to maximise OCR accuracy.
#         """
#         img = np.array(image)
#         gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img

#         # Upscale short images so OCR has enough resolution
#         h, w = gray.shape
#         if h < 600:
#             scale = 600 / h
#             gray  = cv2.resize(gray, (int(w * scale), 600), interpolation=cv2.INTER_CUBIC)

#         denoised = cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21)
#         binary   = cv2.adaptiveThreshold(denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
#         binary   = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((1, 1), np.uint8))

#         # Invert if background is dark
#         if np.mean(binary) < 127:
#             binary = cv2.bitwise_not(binary)

#         return binary

#     def _parse_ocr_text(
#         self,
#         text: str,
#         data_type: str,
#         hazop_study_id: str,
#     ) -> List[Dict[str, Any]]:
#         """Parse raw OCR text into structured row dicts, skipping the header."""
#         config   = _COLUMN_CONFIG[data_type]
#         db_field = config["db_field"]
#         prefix   = config["ocr_prefix"]
#         keywords = config["ocr_keywords"]

#         lines = [l.strip() for l in text.split("\n") if l.strip()]
#         if not lines:
#             raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No text could be extracted from the image")

#         # Skip header row
#         data_start = 0
#         for i, line in enumerate(lines):
#             if any(kw in line.lower() for kw in keywords):
#                 data_start = i + 1
#                 break

#         items = []
#         for line in lines[data_start:]:
#             parts = self._split_line(line)
#             if len(parts) < 2:
#                 continue

#             item_id   = self._clean_ocr_id(parts[0], prefix)
#             item_name = parts[1]
#             item_desc = parts[2] if len(parts) > 2 else None

#             if not item_id or not item_name:
#                 continue

#             item: Dict[str, Any] = {
#                 "hazop_study_id": hazop_study_id,
#                 db_field:         item_id,
#                 "name":           item_name,
#                 "order":          len(items) + 1,
#             }
#             if item_desc:
#                 item["description"] = item_desc

#             items.append(item)

#         if not items:
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail="No valid data rows found in the image. Ensure the image contains a clear table with ID and Name columns.",
#             )

#         ExcelProcessor._check_duplicate_ids(items, db_field)
#         return items

#     @staticmethod
#     def _split_line(line: str) -> List[str]:
#         """Split a text line on pipes, tabs, or multiple spaces."""
#         if "|" in line:
#             return [p.strip() for p in line.split("|") if p.strip()]
#         if "\t" in line:
#             return [p.strip() for p in line.split("\t") if p.strip()]
#         parts = [p.strip() for p in re.split(r"\s{2,}", line) if p.strip()]
#         # Last resort: split on any whitespace
#         return parts if len(parts) >= 2 else [p.strip() for p in line.split() if p.strip()]

#     @staticmethod
#     def _clean_ocr_id(ocr_id: str, prefix: str) -> str:
#         """
#         Normalise common OCR misreads in ID strings
#         (e.g. O→0, l→1, S→5) and re-attach the expected prefix.
#         """
#         match = re.match(f"^{re.escape(prefix)}(.*)$", ocr_id, re.IGNORECASE)
#         if match:
#             number_part = match.group(1)
#         else:
#             # Find where the numeric portion starts
#             start = next((i for i, c in enumerate(ocr_id) if c.isdigit() or c in "Ool"), len(prefix))
#             number_part = ocr_id[start:]

#         number_part = number_part.translate(str.maketrans("OoIlS", "00115"))
#         return prefix + number_part


# # =============================================================================
# # MANUAL PROCESSOR
# # =============================================================================

# class ManualProcessor:
#     """Validates and converts manually entered data from the frontend."""

#     @staticmethod
#     def process_manual_data(
#         items: List[Dict[str, Any]],
#         data_type: Literal["functions", "guidewords", "hazards"],
#         hazop_study_id: str,
#     ) -> List[Any]:
#         from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

#         db_field  = _COLUMN_CONFIG[data_type]["db_field"]
#         model_map = {"functions": FunctionCreate, "guidewords": GuidewordCreate, "hazards": HazardCreate}
#         model     = model_map[data_type]

#         for idx, item in enumerate(items):
#             item.setdefault("hazop_study_id", hazop_study_id)
#             item.setdefault("order", idx + 1)

#             if not item.get(db_field):
#                 raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Item {idx + 1}: {db_field} is required")
#             if not item.get("name"):
#                 raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Item {idx + 1}: name is required")

#         ExcelProcessor._check_duplicate_ids(items, db_field)

#         validated = []
#         for item in items:
#             try:
#                 validated.append(model(**item))
#             except Exception as e:
#                 raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid data format: {e}")

#         return validated



import base64
import io
import json
import re
import pandas as pd
import numpy as np
from typing import List, Dict, Any, Literal
from fastapi import HTTPException, status


# ─── Column name mappings per data type ───────────────────────────────────────

_COLUMN_CONFIG = {
    "functions":  {"id_col": "Function ID",  "name_col": "Function Name",  "db_field": "function_id",  "ocr_prefix": "F"},
    "guidewords": {"id_col": "Guideword ID", "name_col": "Guideword Name", "db_field": "guideword_id", "ocr_prefix": "GW"},
    "hazards":    {"id_col": "Hazard ID",    "name_col": "Hazard Name",    "db_field": "hazard_id",    "ocr_prefix": "H"},
}

# ─── Claude Vision prompt per data type ───────────────────────────────────────

_IMAGE_PROMPTS = {
    "functions": (
        "You are a data extraction assistant for a HAZOP safety analysis tool. "
        "The image contains a table of system functions. "
        "Extract every data row and return a JSON array. Each object must have:\n"
        "  - \"function_id\": the ID string (e.g. F001, F002)\n"
        "  - \"name\": the function name/description\n"
        "  - \"description\": the description column value, or null if absent\n\n"
        "Rules:\n"
        "- Skip header rows entirely.\n"
        "- Preserve the exact IDs as shown (do not renumber).\n"
        "- If a description cell is blank or missing, set \"description\" to null.\n"
        "- Return ONLY valid JSON — no markdown, no commentary, no code fences.\n"
        "Example output: [{\"function_id\": \"F001\", \"name\": \"Control Speed\", \"description\": null}]"
    ),
    "guidewords": (
        "You are a data extraction assistant for a HAZOP safety analysis tool. "
        "The image contains a table of HAZOP guidewords. "
        "Extract every data row and return a JSON array. Each object must have:\n"
        "  - \"guideword_id\": the ID string (e.g. GW001, GW002)\n"
        "  - \"name\": the guideword name\n"
        "  - \"description\": the description column value, or null if absent\n\n"
        "Rules:\n"
        "- Skip header rows entirely.\n"
        "- Preserve the exact IDs as shown (do not renumber).\n"
        "- If a description cell is blank or missing, set \"description\" to null.\n"
        "- Return ONLY valid JSON — no markdown, no commentary, no code fences.\n"
        "Example output: [{\"guideword_id\": \"GW001\", \"name\": \"No/None\", \"description\": \"Complete negation of the design intent\"}]"
    ),
    "hazards": (
        "You are a data extraction assistant for a HAZOP safety analysis tool. "
        "The image contains a table of hazards. "
        "Extract every data row and return a JSON array. Each object must have:\n"
        "  - \"hazard_id\": the ID string (e.g. H001, H002)\n"
        "  - \"name\": the hazard name/description\n"
        "  - \"description\": the description column value, or null if absent\n\n"
        "Rules:\n"
        "- Skip header rows entirely.\n"
        "- Preserve the exact IDs as shown (do not renumber).\n"
        "- If a description cell is blank or missing, set \"description\" to null.\n"
        "- Return ONLY valid JSON — no markdown, no commentary, no code fences.\n"
        "Example output: [{\"hazard_id\": \"H001\", \"name\": \"Loss of Control\", \"description\": null}]"
    ),
}


# =============================================================================
# EXCEL PROCESSOR
# =============================================================================

class ExcelProcessor:
    """
    Parses Excel uploads for functions, guidewords, and hazards.

    Expected column layout (Description is optional for all types):
        | <Type> ID | <Type> Name | Description |
    """

    @staticmethod
    async def process_excel(
        file_content: bytes,
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str,
    ) -> List[Dict[str, Any]]:
        config   = _COLUMN_CONFIG[data_type]
        id_col   = config["id_col"]
        name_col = config["name_col"]
        db_field = config["db_field"]

        try:
            df = pd.read_excel(io.BytesIO(file_content))
            df.columns = df.columns.str.strip()

            for col in (id_col, name_col):
                if col not in df.columns:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Excel file must contain a '{col}' column",
                    )

            items = []
            for idx, row in df.iterrows():
                if pd.isna(row[id_col]) or not str(row[id_col]).strip():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 2}: {id_col} cannot be empty",
                    )
                if pd.isna(row[name_col]) or not str(row[name_col]).strip():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 2}: {name_col} cannot be empty",
                    )

                item: Dict[str, Any] = {
                    "hazop_study_id": hazop_study_id,
                    db_field:         str(row[id_col]).strip(),
                    "name":           str(row[name_col]).strip(),
                    "order":          idx + 1,
                }

                if "Description" in df.columns and not pd.isna(row["Description"]):
                    desc = str(row["Description"]).strip()
                    if desc:
                        item["description"] = desc

                items.append(item)

            if not items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No valid data found in Excel file",
                )

            ExcelProcessor._check_duplicate_ids(items, db_field)
            return items

        except HTTPException:
            raise
        except pd.errors.ParserError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,          detail=f"Failed to parse Excel file: {e}")
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Error processing Excel file: {e}")

    @staticmethod
    def validate_excel_data(
        items: List[Dict[str, Any]],
        data_type: Literal["functions", "guidewords", "hazards"],
    ) -> List[Any]:
        """Convert raw dicts to Pydantic models, raising 400 on validation failure."""
        from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

        model_map = {
            "functions":  FunctionCreate,
            "guidewords": GuidewordCreate,
            "hazards":    HazardCreate,
        }
        model = model_map[data_type]

        validated = []
        for item in items:
            try:
                validated.append(model(**item))
            except Exception as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid data format: {e}")

        return validated

    @staticmethod
    def _check_duplicate_ids(items: List[Dict], id_field: str):
        ids        = [item[id_field] for item in items]
        duplicates = {v for v in ids if ids.count(v) > 1}
        if duplicates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate {id_field} found: {', '.join(duplicates)}",
            )


# =============================================================================
# IMAGE PROCESSOR  (Claude Vision — replaces Tesseract OCR)
# =============================================================================

class ImageProcessor:
    """
    Extracts HAZOP table data from images using Claude Vision.

    Sends the image directly to the Anthropic messages API with a
    structured prompt, parses the JSON response, and returns the same
    List[Dict] shape that ExcelProcessor produces — so the rest of the
    save/validation pipeline is unchanged.
    """

    def __init__(self):
        import anthropic
        from app.config import settings
        self._client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)

    async def process_image(
        self,
        image_base64: str,
        media_type: str,
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str,
    ) -> List[Dict[str, Any]]:
        """
        1. Send image + structured prompt to Claude.
        2. Parse the JSON array from the response.
        3. Attach hazop_study_id and order, then return.
        """
        try:
            prompt  = _IMAGE_PROMPTS[data_type]
            db_field = _COLUMN_CONFIG[data_type]["db_field"]

            # ── Call Claude Vision ──────────────────────────────────────────
            response = self._client.messages.create(
                model="claude-opus-4-5",
                max_tokens=2048,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type":       "base64",
                                    "media_type": media_type,   # e.g. "image/png"
                                    "data":       image_base64,
                                },
                            },
                            {
                                "type": "text",
                                "text": prompt,
                            },
                        ],
                    }
                ],
            )

            raw_text = response.content[0].text.strip()

            # ── Strip accidental markdown fences ───────────────────────────
            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
            raw_text = re.sub(r"\s*```$",           "", raw_text)

            # ── Parse JSON ─────────────────────────────────────────────────
            try:
                rows = json.loads(raw_text)
            except json.JSONDecodeError as e:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Claude returned invalid JSON: {e}. Raw response: {raw_text[:300]}",
                )

            if not isinstance(rows, list):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Claude response was not a JSON array.",
                )

            # ── Normalise rows ─────────────────────────────────────────────
            items: List[Dict[str, Any]] = []
            for idx, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue

                item_id   = str(row.get(db_field, "")).strip()
                item_name = str(row.get("name", "")).strip()

                if not item_id or not item_name:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 1} is missing '{db_field}' or 'name'.",
                    )

                item: Dict[str, Any] = {
                    "hazop_study_id": hazop_study_id,
                    db_field:         item_id,
                    "name":           item_name,
                    "order":          idx + 1,
                }

                desc = row.get("description")
                if desc and str(desc).strip():
                    item["description"] = str(desc).strip()

                items.append(item)

            if not items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Claude could not find any data rows in the image. "
                           "Ensure the image contains a clear table with ID and Name columns.",
                )

            ExcelProcessor._check_duplicate_ids(items, db_field)
            return items

        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Error processing image with Claude Vision: {e}",
            )


# =============================================================================
# MANUAL PROCESSOR
# =============================================================================

class ManualProcessor:
    """Validates and converts manually entered data from the frontend."""

    @staticmethod
    def process_manual_data(
        items: List[Dict[str, Any]],
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str,
    ) -> List[Any]:
        from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

        db_field  = _COLUMN_CONFIG[data_type]["db_field"]
        model_map = {"functions": FunctionCreate, "guidewords": GuidewordCreate, "hazards": HazardCreate}
        model     = model_map[data_type]

        for idx, item in enumerate(items):
            item.setdefault("hazop_study_id", hazop_study_id)
            item.setdefault("order", idx + 1)

            if not item.get(db_field):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Item {idx + 1}: {db_field} is required")
            if not item.get("name"):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Item {idx + 1}: name is required")

        ExcelProcessor._check_duplicate_ids(items, db_field)

        validated = []
        for item in items:
            try:
                validated.append(model(**item))
            except Exception as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid data format: {e}")

        return validated