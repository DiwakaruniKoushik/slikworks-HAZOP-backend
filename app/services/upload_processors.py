import base64
import io
import pandas as pd
from typing import List, Dict, Any, Literal
from fastapi import HTTPException, status
import pytesseract
from PIL import Image
import cv2
import numpy as np
import re


class ExcelProcessor:
    """Process Excel files for HAZOP data"""

    @staticmethod
    async def process_excel(
        file_content: bytes,
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str
    ) -> List[Dict[str, Any]]:
        """
        Process Excel file and extract data.

        Expected Excel formats (Description column is optional):

        FUNCTIONS:
        | Function ID | Function Name       | Description         |
        |-------------|---------------------|---------------------|
        | F001        | Control Temperature | Maintains coolant.. |

        GUIDEWORDS:
        | Guideword ID | Guideword Name | Description              |
        |--------------|----------------|--------------------------|
        | GW001        | No             | Complete absence of flow |

        HAZARDS:
        | Hazard ID | Hazard Name | Description          |
        |-----------|-------------|----------------------|
        | H001      | Fire        | Uncontrolled burning |
        """
        try:
            df = pd.read_excel(io.BytesIO(file_content))
            df.columns = df.columns.str.strip()

            if data_type == "functions":
                id_col_name = "Function ID"
                name_col_name = "Function Name"
                db_id_field = "function_id"
            elif data_type == "guidewords":
                id_col_name = "Guideword ID"
                name_col_name = "Guideword Name"
                db_id_field = "guideword_id"
            elif data_type == "hazards":
                id_col_name = "Hazard ID"
                name_col_name = "Hazard Name"
                db_id_field = "hazard_id"

            desc_col_name = "Description"  # optional, same for all types

            if id_col_name not in df.columns:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Excel file must contain a '{id_col_name}' column"
                )

            if name_col_name not in df.columns:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Excel file must contain a '{name_col_name}' column"
                )

            items = []
            for idx, row in df.iterrows():
                if pd.isna(row[id_col_name]) or str(row[id_col_name]).strip() == "":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 2}: {id_col_name} cannot be empty"
                    )

                if pd.isna(row[name_col_name]) or str(row[name_col_name]).strip() == "":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 2}: {name_col_name} cannot be empty"
                    )

                item_data: Dict[str, Any] = {
                    "hazop_study_id": hazop_study_id,
                    db_id_field: str(row[id_col_name]).strip(),
                    "name": str(row[name_col_name]).strip(),
                    "order": idx + 1,
                }

                # ✅ Include description if column exists and cell is non-empty
                if desc_col_name in df.columns and not pd.isna(row[desc_col_name]):
                    desc_val = str(row[desc_col_name]).strip()
                    if desc_val:
                        item_data["description"] = desc_val

                items.append(item_data)

            if not items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No valid data found in Excel file"
                )

            ids = [item[db_id_field] for item in items]
            duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
            if duplicate_ids:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Duplicate {db_id_field} found: {', '.join(set(duplicate_ids))}"
                )

            return items

        except pd.errors.ParserError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to parse Excel file: {str(e)}"
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Error processing Excel file: {str(e)}"
            )

    @staticmethod
    def validate_excel_data(
        items: List[Dict[str, Any]],
        data_type: Literal["functions", "guidewords", "hazards"]
    ) -> List[Any]:
        """Validate and convert to Pydantic models"""
        from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

        validated_items = []

        for item in items:
            try:
                if data_type == "functions":
                    validated_items.append(FunctionCreate(**item))
                elif data_type == "guidewords":
                    validated_items.append(GuidewordCreate(**item))
                elif data_type == "hazards":
                    validated_items.append(HazardCreate(**item))
            except Exception as e:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid data format: {str(e)}"
                )

        return validated_items


class ImageProcessor:
    """Process images using OCR to extract HAZOP data"""

    def __init__(self):
        from app.config import settings
        import pytesseract
        tesseract_path = settings.get_tesseract_path()
        if tesseract_path:
            pytesseract.pytesseract.tesseract_cmd = tesseract_path

    async def process_image(
        self,
        image_base64: str,
        media_type: str,
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str
    ) -> List[Dict[str, Any]]:
        """Use OCR to extract structured data from image"""
        try:
            image_bytes = base64.b64decode(image_base64)
            image = Image.open(io.BytesIO(image_bytes))
            processed_image = self._preprocess_image(image)
            extracted_text = pytesseract.image_to_string(processed_image)
            items = self._parse_ocr_text(extracted_text, data_type, hazop_study_id)
            return items

        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Error processing image with OCR: {str(e)}"
            )

    def _preprocess_image(self, image: Image.Image) -> np.ndarray:
        """Preprocess image to improve OCR accuracy"""
        img_array = np.array(image)

        if len(img_array.shape) == 3:
            gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        else:
            gray = img_array

        height, width = gray.shape
        if height < 600:
            scale_factor = 600 / height
            new_width = int(width * scale_factor)
            gray = cv2.resize(gray, (new_width, 600), interpolation=cv2.INTER_CUBIC)

        denoised = cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21)
        binary = cv2.adaptiveThreshold(denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)

        kernel = np.ones((1, 1), np.uint8)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

        if np.mean(binary) < 127:
            binary = cv2.bitwise_not(binary)

        return binary

    def _parse_ocr_text(
        self,
        text: str,
        data_type: str,
        hazop_study_id: str
    ) -> List[Dict[str, Any]]:
        """
        Parse OCR extracted text into structured data.

        Expected format (Description column is optional):
        Function ID | Function Name       | Description
        F001        | Control Temperature | Maintains coolant temp...
        """
        try:
            lines = [line.strip() for line in text.split('\n') if line.strip()]

            if not lines:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No text could be extracted from the image"
                )

            if data_type == "functions":
                id_field = "function_id"
                expected_header_keywords = ["function", "id"]
                id_prefix = "F"
            elif data_type == "guidewords":
                id_field = "guideword_id"
                expected_header_keywords = ["guideword", "id"]
                id_prefix = "GW"
            elif data_type == "hazards":
                id_field = "hazard_id"
                expected_header_keywords = ["hazard", "id"]
                id_prefix = "H"

            # Find and skip header row
            data_start_idx = 0
            for idx, line in enumerate(lines):
                line_lower = line.lower()
                if any(keyword in line_lower for keyword in expected_header_keywords):
                    data_start_idx = idx + 1
                    break

            items = []
            for line in lines[data_start_idx:]:
                if not line.strip():
                    continue

                # Try delimiters in order: pipe, tab, multiple spaces
                if '|' in line:
                    parts = [p.strip() for p in line.split('|') if p.strip()]
                elif '\t' in line:
                    parts = [p.strip() for p in line.split('\t') if p.strip()]
                else:
                    parts = [p.strip() for p in re.split(r'\s{2,}', line) if p.strip()]

                if not parts or len(parts) < 2:
                    parts = [p.strip() for p in line.split() if p.strip()]
                    if len(parts) < 2:
                        continue

                item_id = parts[0].strip()
                item_name = parts[1].strip()
                # ✅ 3rd column is description if present
                item_desc = parts[2].strip() if len(parts) > 2 else None

                item_id = self._clean_ocr_id(item_id, id_prefix)

                if not item_id or not item_name:
                    continue

                item_data: Dict[str, Any] = {
                    "hazop_study_id": hazop_study_id,
                    id_field: item_id,
                    "name": item_name,
                    "order": len(items) + 1,
                }

                # ✅ Include description if OCR found a 3rd column
                if item_desc:
                    item_data["description"] = item_desc

                items.append(item_data)

            if not items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No valid data rows found in the image. Please ensure the image contains a clear table with ID and Name columns."
                )

            ids = [item[id_field] for item in items]
            duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
            if duplicate_ids:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Duplicate {id_field} found: {', '.join(set(duplicate_ids))}"
                )

            return items

        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Error parsing OCR text: {str(e)}"
            )

    def _clean_ocr_id(self, ocr_id: str, expected_prefix: str) -> str:
        """Clean up common OCR errors in IDs"""
        prefix_pattern = re.escape(expected_prefix)
        match = re.match(f'^{prefix_pattern}(.*)$', ocr_id, re.IGNORECASE)

        if match:
            number_part = match.group(1)
        else:
            number_start = len(expected_prefix)
            for i in range(len(ocr_id)):
                if ocr_id[i].isdigit() or ocr_id[i] in 'Ool':
                    number_start = i
                    break
            number_part = ocr_id[number_start:]

        cleaned_number = number_part.replace('O', '0')
        cleaned_number = cleaned_number.replace('o', '0')
        cleaned_number = cleaned_number.replace('I', '1')
        cleaned_number = cleaned_number.replace('l', '1')
        cleaned_number = cleaned_number.replace('S', '5')

        return expected_prefix + cleaned_number


class ManualProcessor:
    """Process manually entered data"""

    @staticmethod
    def process_manual_data(
        items: List[Dict[str, Any]],
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str
    ) -> List[Any]:
        """Process and validate manually entered data.
        Description passes through from the frontend payload automatically.
        """
        from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

        if data_type == "functions":
            id_field = "function_id"
        elif data_type == "guidewords":
            id_field = "guideword_id"
        elif data_type == "hazards":
            id_field = "hazard_id"

        for idx, item in enumerate(items):
            if "hazop_study_id" not in item:
                item["hazop_study_id"] = hazop_study_id

            if id_field not in item or not item[id_field]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Item {idx + 1}: {id_field} is required"
                )

            if "name" not in item or not item["name"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Item {idx + 1}: name is required"
                )

            if "order" not in item:
                item["order"] = idx + 1

            # ✅ description passes through as-is from the frontend payload
            # no stripping or defaulting needed — FunctionCreate etc. accept Optional[str]

        ids = [item[id_field] for item in items]
        duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
        if duplicate_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate {id_field} found: {', '.join(set(duplicate_ids))}"
            )

        validated_items = []
        for item in items:
            try:
                if data_type == "functions":
                    validated_items.append(FunctionCreate(**item))
                elif data_type == "guidewords":
                    validated_items.append(GuidewordCreate(**item))
                elif data_type == "hazards":
                    validated_items.append(HazardCreate(**item))
            except Exception as e:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid data format: {str(e)}"
                )

        return validated_items