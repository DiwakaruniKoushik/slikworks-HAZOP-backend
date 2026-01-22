from pydantic import BaseModel, Field
from typing import Optional, List, Literal
from datetime import datetime
from bson import ObjectId

class PyObjectId(ObjectId):
    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    @classmethod
    def validate(cls, v):
        if not ObjectId.is_valid(v):
            raise ValueError("Invalid ObjectId")
        return ObjectId(v)

    @classmethod
    def __get_pydantic_json_schema__(cls, field_schema):
        field_schema.update(type="string")

# ==================== Function Models ====================
class FunctionBase(BaseModel):
    project_id: str
    hazop_study_id: str
    function_id: str  # Custom ID like F001, F002
    name: str
    description: Optional[str] = None
    order: Optional[int] = None

class FunctionCreate(FunctionBase):
    pass

class FunctionUpdate(BaseModel):
    function_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    order: Optional[int] = None

class FunctionInDB(FunctionBase):
    id: PyObjectId = Field(default_factory=PyObjectId, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    upload_method: Literal["manual", "image", "excel"] = "manual"
    uploaded_by: Optional[str] = None

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

class FunctionResponse(BaseModel):
    id: str
    hazop_study_id: str
    function_id: str
    name: str
    description: Optional[str] = None
    order: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    upload_method: str
    uploaded_by: Optional[str] = None

    class Config:
        from_attributes = True

# ==================== Guideword Models ====================
class GuidewordBase(BaseModel):
    project_id: str
    hazop_study_id: str
    guideword_id: str  # Custom ID like GW001, GW002
    name: str
    description: Optional[str] = None
    order: Optional[int] = None

class GuidewordCreate(GuidewordBase):
    pass

class GuidewordUpdate(BaseModel):
    guideword_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    order: Optional[int] = None

class GuidewordInDB(GuidewordBase):
    id: PyObjectId = Field(default_factory=PyObjectId, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    upload_method: Literal["manual", "image", "excel"] = "manual"
    uploaded_by: Optional[str] = None

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

class GuidewordResponse(BaseModel):
    id: str
    hazop_study_id: str
    guideword_id: str
    name: str
    description: Optional[str] = None
    order: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    upload_method: str
    uploaded_by: Optional[str] = None

    class Config:
        from_attributes = True

# ==================== Hazard Models ====================
class HazardBase(BaseModel):
    project_id: str
    hazop_study_id: str
    hazard_id: str  # Custom ID like H001, H002
    name: str
    description: Optional[str] = None
    severity: Optional[str] = None  # e.g., "High", "Medium", "Low"
    order: Optional[int] = None

class HazardCreate(HazardBase):
    pass

class HazardUpdate(BaseModel):
    hazard_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    severity: Optional[str] = None
    order: Optional[int] = None

class HazardInDB(HazardBase):
    id: PyObjectId = Field(default_factory=PyObjectId, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    upload_method: Literal["manual", "image", "excel"] = "manual"
    uploaded_by: Optional[str] = None

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

class HazardResponse(BaseModel):
    id: str
    hazop_study_id: str
    hazard_id: str
    name: str
    description: Optional[str] = None
    severity: Optional[str] = None
    order: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    upload_method: str
    uploaded_by: Optional[str] = None

    class Config:
        from_attributes = True

# ==================== Bulk Upload Models ====================
class BulkUploadRequest(BaseModel):
    hazop_study_id: str
    data_type: Literal["functions", "guidewords", "hazards"]
    upload_method: Literal["manual", "image", "excel"]
    uploaded_by: str
    items: List[dict]

class BulkUploadResponse(BaseModel):
    success: bool
    data_type: str
    count: int
    items: List[dict]
    message: str