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


class HazardMappingBase(BaseModel):
    project_id: str
    hazop_study_id: str
    function_id: str  # Custom ID like F001
    guideword_id: str  # Custom ID like GW001
    hazard_ids: List[str]  # List of hazard IDs (custom IDs like H001, H002)
    override_type: Literal["manual", "rejected_ai"]  # How this override was created
    notes: Optional[str] = None  # User notes about why they made this override


class HazardMappingCreate(HazardMappingBase):
    created_by: str  # User who created the override


class HazardMappingUpdate(BaseModel):
    hazard_ids: Optional[List[str]] = None
    notes: Optional[str] = None


class HazardMappingInDB(HazardMappingBase):
    id: PyObjectId = Field(default_factory=PyObjectId, alias="_id")
    created_by: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}


class HazardMappingResponse(BaseModel):
    id: str
    hazop_study_id: str
    function_id: str
    guideword_id: str
    hazard_ids: List[str]
    hazard_details: List[dict]  # Full hazard information
    override_type: str
    notes: Optional[str] = None
    created_by: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True