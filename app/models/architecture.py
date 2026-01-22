from pydantic import BaseModel, Field
from typing import Optional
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

class ArchitectureBase(BaseModel):
    project_id: str  # ✅ ADD THIS
    hazop_study_id: str
    filename: str
    file_type: str
    file_size: int
    uploaded_by: str
    is_visible: bool = False

class ArchitectureCreate(ArchitectureBase):
    file_data: str

class ArchitectureUpdate(BaseModel):
    is_visible: Optional[bool] = None
    filename: Optional[str] = None

class ArchitectureInDB(ArchitectureBase):
    id: PyObjectId = Field(default_factory=PyObjectId, alias="_id")
    file_data: str
    uploaded_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

class ArchitectureResponse(BaseModel):
    id: str
    project_id: str  # ✅ ADD THIS
    hazop_study_id: str
    filename: str
    file_type: str
    file_size: int
    uploaded_by: str
    is_visible: bool
    uploaded_at: datetime
    updated_at: datetime
    file_data: Optional[str] = None

    class Config:
        from_attributes = True