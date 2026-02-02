# app/models/hazard_mapping.py

from pydantic import BaseModel, Field, ConfigDict
from pydantic_core import core_schema
from typing import Optional, List, Literal, Any
from datetime import datetime
from bson import ObjectId

# ============================================================================
# PyObjectId for Pydantic v2
# ============================================================================

class PyObjectId(ObjectId):
    """Custom ObjectId type for Pydantic v2"""
    
    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        source_type: Any,
        handler: Any,
    ) -> core_schema.CoreSchema:
        def validate_object_id(value: Any) -> ObjectId:
            if isinstance(value, ObjectId):
                return value
            if isinstance(value, str):
                if not ObjectId.is_valid(value):
                    raise ValueError(f"Invalid ObjectId: {value}")
                return ObjectId(value)
            raise TypeError(f"ObjectId expected, got {type(value)}")
        
        return core_schema.union_schema([
            core_schema.is_instance_schema(ObjectId),
            core_schema.no_info_plain_validator_function(validate_object_id),
        ])
    
    @classmethod
    def __get_pydantic_json_schema__(
        cls, 
        core_schema: core_schema.CoreSchema, 
        handler: Any
    ) -> dict[str, Any]:
        return {"type": "string", "format": "objectid"}

# ============================================================================
# Comment Models
# ============================================================================

class CommentBase(BaseModel):
    """Base comment model"""
    user_id: str
    user_name: str
    text: str

class CommentInDB(CommentBase):
    """Comment as stored in database"""
    id: str = Field(default_factory=lambda: str(ObjectId()))
    timestamp: datetime = Field(default_factory=datetime.utcnow)

class CommentResponse(CommentBase):
    """Comment response"""
    id: str
    timestamp: datetime
    
    model_config = ConfigDict(from_attributes=True)

# ============================================================================
# Hazard Mapping Models
# ============================================================================

class HazardMappingBase(BaseModel):
    """Base hazard mapping fields"""
    project_id: str
    hazop_study_id: str
    function_id: str  # Custom ID like F001
    guideword_id: str  # Custom ID like GW001
    hazard_ids: List[str]  # List of hazard IDs (custom IDs like H001, H002)
    override_type: Literal["manual", "rejected_ai", "ai_model", "semantic"]
    notes: Optional[str] = None
    
    # ✅ NEW FIELDS
    status: Literal["in_progress", "in_review", "completed"] = "in_progress"
    confidence_score: Optional[float] = None  # For AI/semantic matches

class HazardMappingCreate(HazardMappingBase):
    """Create hazard mapping"""
    created_by: str

class HazardMappingUpdate(BaseModel):
    """Update hazard mapping"""
    hazard_ids: Optional[List[str]] = None
    notes: Optional[str] = None
    status: Optional[Literal["in_progress", "in_review", "completed"]] = None

class HazardMappingInDB(HazardMappingBase):
    """Hazard mapping in database"""
    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    created_by: str
    comments: List[CommentInDB] = Field(default_factory=list)  # ✅ NEW
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={ObjectId: str, PyObjectId: str}
    )

class HazardMappingResponse(BaseModel):
    """Hazard mapping response"""
    id: str
    project_id: str
    hazop_study_id: str
    function_id: str
    guideword_id: str
    hazard_ids: List[str]
    hazard_details: List[dict]  # Full hazard information
    override_type: str
    notes: Optional[str] = None
    status: str  # ✅ NEW
    confidence_score: Optional[float] = None  # ✅ NEW
    comments: List[CommentResponse] = Field(default_factory=list)  # ✅ NEW
    created_by: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# ============================================================================
# Comment-specific Request Models
# ============================================================================

class AddCommentRequest(BaseModel):
    """Request to add a comment to a mapping"""
    user_id: str
    user_name: str
    text: str