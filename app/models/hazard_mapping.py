# app/models/hazard_mapping.py

from pydantic import BaseModel, Field, ConfigDict
from pydantic_core import core_schema
from typing import Optional, List, Literal, Any, Dict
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
    parent_id: Optional[str] = None  # For threaded comments

class CommentInDB(CommentBase):
    """Comment as stored in database"""
    id: str = Field(default_factory=lambda: str(ObjectId()))
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    edited_at: Optional[datetime] = None

class CommentResponse(CommentBase):
    """Comment response - with camelCase serialization"""
    id: str
    user_id: str = Field(..., serialization_alias="userId")
    user_name: str = Field(..., serialization_alias="userName")
    text: str
    timestamp: datetime
    parent_id: Optional[str] = Field(None, serialization_alias="parentId")
    edited_at: Optional[datetime] = Field(None, serialization_alias="editedAt")     

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True
    )

class AddCommentRequest(BaseModel):
    """Request to add a comment to a mapping"""
    user_id: str
    user_name: str
    text: str
    parent_id: Optional[str] = None
    
    
    
 # ============================================================================
# Hazard Metadata Model
# ============================================================================

class HazardMetadata(BaseModel):
    hazard_id: str = Field(
        ...,
        alias="hazardId",           # reads camelCase from MongoDB
        serialization_alias="hazardId"  # writes camelCase to frontend
    )
    override_type: Literal["manual", "semantic", "ai_model", "llm_matching"] = Field(
        ...,
        alias="overrideType",
        serialization_alias="overrideType"
    )
    confidence: Optional[float] = None
    reason: Optional[str] = None
    added_at: datetime = Field(
        default_factory=datetime.utcnow,
        alias="addedAt",
        serialization_alias="addedAt"
    )
    added_by: Optional[str] = Field(
        None,
        alias="addedBy",
        serialization_alias="addedBy"
    )

    model_config = ConfigDict(
        populate_by_name=True,   # also accepts snake_case (hazard_id) for new data
        serialize_by_alias=True
    )
    


# ============================================================================
# Hazard Mapping Models
# ============================================================================

class HazardMappingBase(BaseModel):
    """Base hazard mapping fields"""
    project_id: str
    hazop_study_id: str
    function_id: str
    guideword_id: str
    hazard_ids: List[str]
    hazard_metadata: Dict[str, HazardMetadata] = Field(default_factory=dict)  # ✅ {"H001": {...}, "H002": {...}}
    notes: Optional[str] = None
    description: Optional[str] = None
    malfunction: Optional[str] = None
    status: Literal["in_progress", "in_review", "completed"] = "in_progress"

class HazardMappingCreate(HazardMappingBase):
    """Create hazard mapping"""
    created_by: str
    override_type: Optional[Literal["manual", "semantic", "ai_model","llm_matching"]] = "manual"
    hazard_confidences: Optional[Dict[str, float]] = None

class HazardMappingUpdate(BaseModel):
    """Update hazard mapping"""
    hazard_ids: Optional[List[str]] = None
    hazard_metadata: Optional[Dict[str, HazardMetadata]] = None
    override_type: Optional[Literal["manual", "semantic", "ai_model","llm_matching"]] = None  # ← ADD
    hazard_confidences: Optional[Dict[str, float]] = None                       # ← ADD
    notes: Optional[str] = None
    description: Optional[str] = None
    malfunction: Optional[str] = None   
    status: Optional[Literal["in_progress", "in_review", "completed"]] = None
    comments: Optional[List[CommentInDB]] = None

class HazardMappingInDB(HazardMappingBase):
    """Hazard mapping in database"""
    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    created_by: str
    hazard_metadata: Dict[str, HazardMetadata] = Field(default_factory=dict)
    comments: List[CommentInDB] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={ObjectId: str, PyObjectId: str}
    )

class HazardMappingResponse(BaseModel):
    """Hazard mapping response - with camelCase serialization for frontend"""
    id: str
    project_id: str = Field(..., serialization_alias="projectId")
    hazop_study_id: str = Field(..., serialization_alias="hazopStudyId")
    function_id: str = Field(..., serialization_alias="functionId")
    guideword_id: str = Field(..., serialization_alias="guidewordId")
    hazard_ids: List[str] = Field(..., serialization_alias="hazardIds")
    hazard_details: List[dict] = Field(..., serialization_alias="hazardDetails")
    hazard_metadata: Optional[Dict[str, HazardMetadata]] = Field(None, serialization_alias="hazardMetadata")
    notes: Optional[str] = None
    description: Optional[str] = None
    malfunction: Optional[str] = None
    status: str
    comments: List[CommentResponse] = Field(default_factory=list)
    created_by: str = Field(..., serialization_alias="createdBy")
    created_at: datetime = Field(..., serialization_alias="createdAt")
    updated_at: datetime = Field(..., serialization_alias="updatedAt")

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        serialize_by_alias = True
    )