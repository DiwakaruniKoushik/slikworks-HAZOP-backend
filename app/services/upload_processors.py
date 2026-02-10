# import base64
# import io
# import pandas as pd
# from typing import List, Dict, Any, Literal
# from fastapi import HTTPException, status
# import pytesseract
# from PIL import Image
# import cv2
# import numpy as np
# import re

# class ExcelProcessor:
#     """Process Excel files for HAZOP data"""
    
#     @staticmethod
#     async def process_excel(
#         file_content: bytes,
#         data_type: Literal["functions", "guidewords", "hazards"],
#         hazop_study_id: str
#     ) -> List[Dict[str, Any]]:
#         """
#         Process Excel file and extract data
        
#         Expected Excel formats:
        
#         FUNCTIONS:
#         | Function ID | Function Name        |
#         |-------------|----------------------|
#         | F001        | Control Temperature  |
#         | F002        | Monitor Pressure     |
        
#         GUIDEWORDS:
#         | Guideword ID | Guideword Name |
#         |--------------|----------------|
#         | GW001        | No             |
#         | GW002        | More           |
        
#         HAZARDS:
#         | Hazard ID | Hazard Name |
#         |-----------|-------------|
#         | H001      | Fire        |
#         | H002      | Explosion   |
#         """
#         try:
#             # Read Excel file
#             df = pd.read_excel(io.BytesIO(file_content))
            
#             # Normalize column names (strip spaces, convert to lowercase for comparison)
#             df.columns = df.columns.str.strip()
            
#             # Define expected column names based on data type
#             if data_type == "functions":
#                 id_col_name = "Function ID"
#                 name_col_name = "Function Name"
#                 db_id_field = "function_id"
#             elif data_type == "guidewords":
#                 id_col_name = "Guideword ID"
#                 name_col_name = "Guideword Name"
#                 db_id_field = "guideword_id"
#             elif data_type == "hazards":
#                 id_col_name = "Hazard ID"
#                 name_col_name = "Hazard Name"
#                 db_id_field = "hazard_id"
            
#             # Check if required columns exist
#             if id_col_name not in df.columns:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Excel file must contain a '{id_col_name}' column"
#                 )
            
#             if name_col_name not in df.columns:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Excel file must contain a '{name_col_name}' column"
#                 )
            
#             # Process rows
#             items = []
#             for idx, row in df.iterrows():
#                 # Validate ID is not empty
#                 if pd.isna(row[id_col_name]) or str(row[id_col_name]).strip() == "":
#                     raise HTTPException(
#                         status_code=status.HTTP_400_BAD_REQUEST,
#                         detail=f"Row {idx + 2}: {id_col_name} cannot be empty"
#                     )
                
#                 # Validate name is not empty
#                 if pd.isna(row[name_col_name]) or str(row[name_col_name]).strip() == "":
#                     raise HTTPException(
#                         status_code=status.HTTP_400_BAD_REQUEST,
#                         detail=f"Row {idx + 2}: {name_col_name} cannot be empty"
#                     )
                
#                 item_data = {
#                     "hazop_study_id": hazop_study_id,
#                     db_id_field: str(row[id_col_name]).strip(),
#                     "name": str(row[name_col_name]).strip(),
#                     "order": idx + 1
#                 }
                
#                 items.append(item_data)
            
#             if not items:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail="No valid data found in Excel file"
#                 )
            
#             # Check for duplicate IDs
#             ids = [item[db_id_field] for item in items]
#             duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
#             if duplicate_ids:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Duplicate {db_id_field} found: {', '.join(set(duplicate_ids))}"
#                 )
            
#             return items
            
#         except pd.errors.ParserError as e:
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail=f"Failed to parse Excel file: {str(e)}"
#             )
#         except HTTPException:
#             raise
#         except Exception as e:
#             raise HTTPException(
#                 status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#                 detail=f"Error processing Excel file: {str(e)}"
#             )

#     @staticmethod
#     def validate_excel_data(
#         items: List[Dict[str, Any]],
#         data_type: Literal["functions", "guidewords", "hazards"]
#     ) -> List[Any]:
#         """Validate and convert to Pydantic models"""
#         from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate
        
#         validated_items = []
        
#         for item in items:
#             try:
#                 if data_type == "functions":
#                     validated_items.append(FunctionCreate(**item))
#                 elif data_type == "guidewords":
#                     validated_items.append(GuidewordCreate(**item))
#                 elif data_type == "hazards":
#                     validated_items.append(HazardCreate(**item))
#             except Exception as e:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Invalid data format: {str(e)}"
#                 )
        
#         return validated_items


# class ImageProcessor:
#     """Process images using OCR to extract HAZOP data"""
    
#     def __init__(self):
#         """
#         Initialize ImageProcessor
#         Tesseract should be in system PATH
#         """
#         # pytesseract will automatically use 'tesseract' from PATH
#         # No need to set pytesseract.pytesseract.tesseract_cmd
#         pass
    
#     async def process_image(
#         self,
#         image_base64: str,
#         media_type: str,
#         data_type: Literal["functions", "guidewords", "hazards"],
#         hazop_study_id: str
#     ) -> List[Dict[str, Any]]:
#         """
#         Use OCR to extract structured data from image
#         """
#         try:
#             # Decode base64 image
#             image_bytes = base64.b64decode(image_base64)
            
#             # Convert to PIL Image
#             image = Image.open(io.BytesIO(image_bytes))
            
#             # Preprocess image for better OCR results
#             processed_image = self._preprocess_image(image)
            
#             # Perform OCR
#             extracted_text = pytesseract.image_to_string(processed_image)
            
#             # Parse the extracted text into structured data
#             items = self._parse_ocr_text(extracted_text, data_type, hazop_study_id)
            
#             return items
            
#         except Exception as e:
#             raise HTTPException(
#                 status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#                 detail=f"Error processing image with OCR: {str(e)}"
#             )
    
#     def _preprocess_image(self, image: Image.Image) -> np.ndarray:
#         """
#         Preprocess image to improve OCR accuracy
#         """
#         # Convert PIL Image to OpenCV format
#         img_array = np.array(image)
        
#         # Convert to grayscale
#         if len(img_array.shape) == 3:
#             gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
#         else:
#             gray = img_array
        
#         height, width = gray.shape
#         if height < 600:  # If image height is less than 600px
#             scale_factor = 600 / height
#             new_width = int(width * scale_factor)
#             gray = cv2.resize(gray, (new_width, 600), interpolation=cv2.INTER_CUBIC)
    
#         # Apply denoising first
#         denoised = cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21)
        
#         # Apply thresholding to get black text on white background
#         binary = cv2.adaptiveThreshold(denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
#          # Optional: Apply morphological operations to clean up
#         kernel = np.ones((1, 1), np.uint8)
#         binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
    
#         # Invert if necessary (Tesseract works better with black text on white background)
#         # Check if the image is mostly dark
#         if np.mean(binary) < 127:
#             binary = cv2.bitwise_not(binary)
    
#         return binary
        
                
    
#     def _parse_ocr_text(
#         self,
#         text: str,
#         data_type: str,
#         hazop_study_id: str
#     ) -> List[Dict[str, Any]]:
#         """
#         Parse OCR extracted text into structured data
        
#         Expected text format (table-like):
#         Function ID | Function Name
#         F001        | Control Temperature
#         F002        | Monitor Pressure
#         """
#         try:
#             # Split text into lines
#             lines = [line.strip() for line in text.split('\n') if line.strip()]
            
#             if not lines:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail="No text could be extracted from the image"
#                 )
            
#             # Determine ID field based on data type
#             if data_type == "functions":
#                 id_field = "function_id"
#                 expected_header_keywords = ["function", "id"]
#                 id_prefix = "F"
#             elif data_type == "guidewords":
#                 id_field = "guideword_id"
#                 expected_header_keywords = ["guideword", "id"]
#                 id_prefix = "GW"
#             elif data_type == "hazards":
#                 id_field = "hazard_id"
#                 expected_header_keywords = ["hazard", "id"]
#                 id_prefix = "H"
            
#             # Find header row (skip it)
#             data_start_idx = 0
#             for idx, line in enumerate(lines):
#                 line_lower = line.lower()
#                 if any(keyword in line_lower for keyword in expected_header_keywords):
#                     data_start_idx = idx + 1
#                     break
            
#             # Process data rows
#             items = []
#             for idx, line in enumerate(lines[data_start_idx:]):
#                 # Skip empty lines
#                 if not line.strip():
#                     continue
                
#                 # Try to split by common delimiters: |, tab, multiple spaces
#                 parts = None
                
#                 # Try pipe delimiter first
#                 if '|' in line:
#                     parts = [p.strip() for p in line.split('|') if p.strip()]
#                 # Try tab delimiter
#                 elif '\t' in line:
#                     parts = [p.strip() for p in line.split('\t') if p.strip()]
#                 # Try multiple spaces (2 or more)
#                 else:
#                     parts = [p.strip() for p in re.split(r'\s{2,}', line) if p.strip()]
                
#                 # Validate we have at least 2 parts (ID and Name)
#                 if not parts or len(parts) < 2:
#                     # Try one more time with single space if we only have one word
#                     parts = [p.strip() for p in line.split() if p.strip()]
#                     if len(parts) < 2:
#                         continue  # Skip malformed rows
                
#                 # Extract ID and Name
#                 item_id = parts[0].strip()
#                 item_name = ' '.join(parts[1:]).strip()  # Join remaining parts as name

#                 # Clean up OCR in ID
#                 item_id = self._clean_ocr_id(item_id, id_prefix)

#                 # Validate ID and Name are not empty
#                 if not item_id or not item_name:
#                     continue
                
#                 item_data = {
#                     "hazop_study_id": hazop_study_id,
#                     id_field: item_id,
#                     "name": item_name,
#                     "order": len(items) + 1
#                 }
                
#                 items.append(item_data)
            
#             if not items:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail="No valid data rows found in the image. Please ensure the image contains a clear table with ID and Name columns."
#                 )
            
#             # Check for duplicate IDs
#             ids = [item[id_field] for item in items]
#             duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
#             if duplicate_ids:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Duplicate {id_field} found: {', '.join(set(duplicate_ids))}"
#                 )
            
#             return items
            
#         except HTTPException:
#             raise
#         except Exception as e:
#             raise HTTPException(
#                 status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#                 detail=f"Error parsing OCR text: {str(e)}"
#             )
        
#     def _clean_ocr_id(self, ocr_id: str, expected_prefix: str) -> str:
#         """
#     Clean up common OCR errors in IDs
    
#     Strategy:
#     1. Keep the expected prefix as-is
#     2. Find the numeric portion after the prefix
#     3. Clean only the numeric portion
#         """
#         import re
    
#         # Use regex to find where the numeric part starts
#         # Match the prefix pattern, then capture everything after
#         prefix_pattern = re.escape(expected_prefix)
    
#     # Try to match: prefix followed by number-like characters
#         match = re.match(f'^{prefix_pattern}(.*)$', ocr_id, re.IGNORECASE)
    
#         if match:
#         # Found exact prefix match, clean the number part
#             number_part = match.group(1)
#         else:
#             # Prefix doesn't match exactly, try to find where numbers start
#             # Look for first occurrence of digit or digit-like character
#             number_start = len(expected_prefix)
#             for i in range(len(ocr_id)):
#                 if ocr_id[i].isdigit() or ocr_id[i] in 'Ool':
#                     number_start = i
#                     break
        
#             number_part = ocr_id[number_start:]
    
#     # Clean the number part
#         cleaned_number = number_part.replace('O', '0')  # Letter O → Zero
#         cleaned_number = cleaned_number.replace('o', '0')  # Lowercase o → Zero
#         cleaned_number = cleaned_number.replace('I', '1')  # Letter I → One
#         cleaned_number = cleaned_number.replace('l', '1')  # Lowercase L → One
#         cleaned_number = cleaned_number.replace('S', '5')  # Letter S → Five
    
#         return expected_prefix + cleaned_number


# class ManualProcessor:
#     """Process manually entered data"""
    
#     @staticmethod
#     def process_manual_data(
#         items: List[Dict[str, Any]],
#         data_type: Literal["functions", "guidewords", "hazards"],
#         hazop_study_id: str
#     ) -> List[Any]:
#         """Process and validate manually entered data"""
#         from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate
        
#         # Determine ID field
#         if data_type == "functions":
#             id_field = "function_id"
#         elif data_type == "guidewords":
#             id_field = "guideword_id"
#         elif data_type == "hazards":
#             id_field = "hazard_id"
        
#         # Validate and process items
#         for idx, item in enumerate(items):
#             # Add hazop_study_id if not present
#             if "hazop_study_id" not in item:
#                 item["hazop_study_id"] = hazop_study_id
            
#             # Validate required fields
#             if id_field not in item or not item[id_field]:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Item {idx + 1}: {id_field} is required"
#                 )
            
#             if "name" not in item or not item["name"]:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Item {idx + 1}: name is required"
#                 )
            
#             # Set order if not present
#             if "order" not in item:
#                 item["order"] = idx + 1
        
#         # Check for duplicate IDs
#         ids = [item[id_field] for item in items]
#         duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
#         if duplicate_ids:
#             raise HTTPException(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 detail=f"Duplicate {id_field} found: {', '.join(set(duplicate_ids))}"
#             )
        
#         # Validate and convert to Pydantic models
#         validated_items = []
        
#         for item in items:
#             try:
#                 if data_type == "functions":
#                     validated_items.append(FunctionCreate(**item))
#                 elif data_type == "guidewords":
#                     validated_items.append(GuidewordCreate(**item))
#                 elif data_type == "hazards":
#                     validated_items.append(HazardCreate(**item))
#             except Exception as e:
#                 raise HTTPException(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     detail=f"Invalid data format: {str(e)}"
#                 )
        
#         return validated_items



# app/utils/data_processors.py

import base64
import io
import pandas as pd
from typing import List, Dict, Any, Literal
from fastapi import HTTPException, status
import easyocr
from PIL import Image
import numpy as np
import re

# Initialize EasyOCR reader globally (do this once)
# This will be initialized at startup to avoid loading on every request
_ocr_reader = None

def get_ocr_reader():
    """Get or initialize the EasyOCR reader (singleton pattern)"""
    global _ocr_reader
    if _ocr_reader is None:
        print("🔄 Initializing EasyOCR reader...")
        _ocr_reader = easyocr.Reader(['en'], gpu=False)
        print("✅ EasyOCR reader initialized")
    return _ocr_reader


class ExcelProcessor:
    """Process Excel files for HAZOP data"""
    
    @staticmethod
    async def process_excel(
        file_content: bytes,
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str
    ) -> List[Dict[str, Any]]:
        """
        Process Excel file and extract data
        
        Expected Excel formats:
        
        FUNCTIONS:
        | Function ID | Function Name        |
        |-------------|----------------------|
        | F001        | Control Temperature  |
        | F002        | Monitor Pressure     |
        
        GUIDEWORDS:
        | Guideword ID | Guideword Name |
        |--------------|----------------|
        | GW001        | No             |
        | GW002        | More           |
        
        HAZARDS:
        | Hazard ID | Hazard Name |
        |-----------|-------------|
        | H001      | Fire        |
        | H002      | Explosion   |
        """
        try:
            # Read Excel file
            df = pd.read_excel(io.BytesIO(file_content))
            
            # Normalize column names (strip spaces, convert to lowercase for comparison)
            df.columns = df.columns.str.strip()
            
            # Define expected column names based on data type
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
            
            # Check if required columns exist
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
            
            # Process rows
            items = []
            for idx, row in df.iterrows():
                # Validate ID is not empty
                if pd.isna(row[id_col_name]) or str(row[id_col_name]).strip() == "":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 2}: {id_col_name} cannot be empty"
                    )
                
                # Validate name is not empty
                if pd.isna(row[name_col_name]) or str(row[name_col_name]).strip() == "":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Row {idx + 2}: {name_col_name} cannot be empty"
                    )
                
                item_data = {
                    "hazop_study_id": hazop_study_id,
                    db_id_field: str(row[id_col_name]).strip(),
                    "name": str(row[name_col_name]).strip(),
                    "order": idx + 1
                }
                
                items.append(item_data)
            
            if not items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No valid data found in Excel file"
                )
            
            # Check for duplicate IDs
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
        pass
    
    async def process_image(
        self,
        image_base64: str,
        media_type: str,
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str
    ) -> List[Dict[str, Any]]:
        """Use OCR to extract structured data from image"""
        try:
            # Decode base64 image
            image_bytes = base64.b64decode(image_base64)
            
            # Convert to PIL Image
            image = Image.open(io.BytesIO(image_bytes))
            
            # ✅ Use EasyOCR instead of pytesseract
            reader = get_ocr_reader()
            
            # Convert PIL Image to numpy array for EasyOCR
            img_array = np.array(image)
            
            # Extract text using EasyOCR
            # Returns list of (bbox, text, confidence)
            results = reader.readtext(img_array)
            
            # Combine all detected text into single string
            # Sort by y-coordinate to maintain reading order (top to bottom)
            sorted_results = sorted(results, key=lambda x: x[0][0][1])  # Sort by top-left y
            extracted_text = '\n'.join([detection[1] for detection in sorted_results])
            
            # Parse the extracted text into structured data
            items = self._parse_ocr_text(extracted_text, data_type, hazop_study_id)
            
            return items
            
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Error processing image with OCR: {str(e)}"
            )
    
    def _parse_ocr_text(
        self,
        text: str,
        data_type: str,
        hazop_study_id: str
    ) -> List[Dict[str, Any]]:
        """
        Parse OCR extracted text into structured data
        
        Expected text format (table-like):
        Function ID | Function Name
        F001        | Control Temperature
        F002        | Monitor Pressure
        """
        try:
            # Split text into lines
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            
            if not lines:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No text could be extracted from the image"
                )
            
            # Determine ID field based on data type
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
            
            # Find header row (skip it)
            data_start_idx = 0
            for idx, line in enumerate(lines):
                line_lower = line.lower()
                if any(keyword in line_lower for keyword in expected_header_keywords):
                    data_start_idx = idx + 1
                    break
            
            # Process data rows
            items = []
            for idx, line in enumerate(lines[data_start_idx:]):
                # Skip empty lines
                if not line.strip():
                    continue
                
                # Try to split by common delimiters: |, tab, multiple spaces
                parts = None
                
                # Try pipe delimiter first
                if '|' in line:
                    parts = [p.strip() for p in line.split('|') if p.strip()]
                # Try tab delimiter
                elif '\t' in line:
                    parts = [p.strip() for p in line.split('\t') if p.strip()]
                # Try multiple spaces (2 or more)
                else:
                    parts = [p.strip() for p in re.split(r'\s{2,}', line) if p.strip()]
                
                # Validate we have at least 2 parts (ID and Name)
                if not parts or len(parts) < 2:
                    # Try one more time with single space if we only have one word
                    parts = [p.strip() for p in line.split() if p.strip()]
                    if len(parts) < 2:
                        continue  # Skip malformed rows
                
                # Extract ID and Name
                item_id = parts[0].strip()
                item_name = ' '.join(parts[1:]).strip()  # Join remaining parts as name

                # Clean up OCR in ID
                item_id = self._clean_ocr_id(item_id, id_prefix)

                # Validate ID and Name are not empty
                if not item_id or not item_name:
                    continue
                
                item_data = {
                    "hazop_study_id": hazop_study_id,
                    id_field: item_id,
                    "name": item_name,
                    "order": len(items) + 1
                }
                
                items.append(item_data)
            
            if not items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No valid data rows found in the image. Please ensure the image contains a clear table with ID and Name columns."
                )
            
            # Check for duplicate IDs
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
        # Use regex to find where the numeric part starts
        prefix_pattern = re.escape(expected_prefix)
    
        # Try to match: prefix followed by number-like characters
        match = re.match(f'^{prefix_pattern}(.*)$', ocr_id, re.IGNORECASE)
    
        if match:
            # Found exact prefix match, clean the number part
            number_part = match.group(1)
        else:
            # Prefix doesn't match exactly, try to find where numbers start
            number_start = len(expected_prefix)
            for i in range(len(ocr_id)):
                if ocr_id[i].isdigit() or ocr_id[i] in 'Ool':
                    number_start = i
                    break
        
            number_part = ocr_id[number_start:]
    
        # Clean the number part
        cleaned_number = number_part.replace('O', '0')  # Letter O → Zero
        cleaned_number = cleaned_number.replace('o', '0')  # Lowercase o → Zero
        cleaned_number = cleaned_number.replace('I', '1')  # Letter I → One
        cleaned_number = cleaned_number.replace('l', '1')  # Lowercase L → One
        cleaned_number = cleaned_number.replace('S', '5')  # Letter S → Five
    
        return expected_prefix + cleaned_number


class ManualProcessor:
    """Process manually entered data"""
    
    @staticmethod
    def process_manual_data(
        items: List[Dict[str, Any]],
        data_type: Literal["functions", "guidewords", "hazards"],
        hazop_study_id: str
    ) -> List[Any]:
        """Process and validate manually entered data"""
        from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate
        
        # Determine ID field
        if data_type == "functions":
            id_field = "function_id"
        elif data_type == "guidewords":
            id_field = "guideword_id"
        elif data_type == "hazards":
            id_field = "hazard_id"
        
        # Validate and process items
        for idx, item in enumerate(items):
            # Add hazop_study_id if not present
            if "hazop_study_id" not in item:
                item["hazop_study_id"] = hazop_study_id
            
            # Validate required fields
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
            
            # Set order if not present
            if "order" not in item:
                item["order"] = idx + 1
        
        # Check for duplicate IDs
        ids = [item[id_field] for item in items]
        duplicate_ids = [id_val for id_val in ids if ids.count(id_val) > 1]
        if duplicate_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate {id_field} found: {', '.join(set(duplicate_ids))}"
            )
        
        # Validate and convert to Pydantic models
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