# app/models/hazard_mapping.py

from pydantic import BaseModel, Field, ConfigDict
from pydantic_core import core_schema
from typing import Optional, List, Literal, Any, Dict
from datetime import datetime
from bson import ObjectId


# =============================================================================
# PyObjectId — Pydantic v2 compatible wrapper around bson.ObjectId
# =============================================================================

class PyObjectId(ObjectId):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: Any
    ) -> core_schema.CoreSchema:
        def validate(value: Any) -> ObjectId:
            if isinstance(value, ObjectId):
                return value
            if isinstance(value, str):
                if not ObjectId.is_valid(value):
                    raise ValueError(f"Invalid ObjectId: {value}")
                return ObjectId(value)
            raise TypeError(f"ObjectId expected, got {type(value)}")

        return core_schema.union_schema([
            core_schema.is_instance_schema(ObjectId),
            core_schema.no_info_plain_validator_function(validate),
        ])

    @classmethod
    def __get_pydantic_json_schema__(cls, _schema: Any, _handler: Any) -> dict[str, Any]:
        return {"type": "string", "format": "objectid"}


# =============================================================================
# Type aliases
# =============================================================================

_OVERRIDE_TYPE = Literal["manual", "semantic", "ai_model", "llm_matching"]
_STATUS        = Literal["in_progress", "in_review", "completed"]


# =============================================================================
# COMMENT MODELS
# =============================================================================

class CommentBase(BaseModel):
    user_id:   str
    user_name: str
    text:      str
    parent_id: Optional[str] = None


class CommentInDB(CommentBase):
    id:        str                  = Field(default_factory=lambda: str(ObjectId()))
    timestamp: datetime             = Field(default_factory=datetime.utcnow)
    edited_at: Optional[datetime]   = None


class CommentResponse(CommentBase):
    id:        str
    user_id:   str                  = Field(..., serialization_alias="userId")
    user_name: str                  = Field(..., serialization_alias="userName")
    timestamp: datetime
    parent_id: Optional[str]        = Field(None, serialization_alias="parentId")
    edited_at: Optional[datetime]   = Field(None, serialization_alias="editedAt")

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class AddCommentRequest(BaseModel):
    user_id:   str
    user_name: str
    text:      str
    parent_id: Optional[str] = None


# =============================================================================
# HAZARD METADATA
# Stores per-hazard confidence, override source, and AI reasoning.
# Uses camelCase aliases so documents round-trip cleanly to/from MongoDB.
# =============================================================================

class HazardMetadata(BaseModel):
    hazard_id:     str             = Field(..., alias="hazardId",     serialization_alias="hazardId")
    override_type: _OVERRIDE_TYPE  = Field(..., alias="overrideType", serialization_alias="overrideType")
    confidence:    Optional[float] = None
    reason:        Optional[str]   = None
    added_at:      datetime        = Field(default_factory=datetime.utcnow, alias="addedAt", serialization_alias="addedAt")
    added_by:      Optional[str]   = Field(None, alias="addedBy", serialization_alias="addedBy")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


# =============================================================================
# HAZARD MAPPING MODELS
# =============================================================================

class HazardMappingBase(BaseModel):
    project_id:      str
    hazop_study_id:  str
    function_id:     str
    guideword_id:    str
    hazard_ids:      List[str]
    hazard_metadata: Dict[str, HazardMetadata] = Field(default_factory=dict)
    notes:           Optional[str]             = None
    description:     Optional[str]             = None
    malfunction:     Optional[str]             = None
    status:          _STATUS                   = "in_progress"


class HazardMappingCreate(HazardMappingBase):
    created_by:         str
    override_type:      Optional[_OVERRIDE_TYPE]   = "manual"
    hazard_confidences: Optional[Dict[str, float]] = None


class HazardMappingUpdate(BaseModel):
    hazard_ids:         Optional[List[str]]                    = None
    hazard_metadata:    Optional[Dict[str, HazardMetadata]]    = None
    override_type:      Optional[_OVERRIDE_TYPE]               = None
    hazard_confidences: Optional[Dict[str, float]]             = None
    notes:              Optional[str]                          = None
    description:        Optional[str]                          = None
    malfunction:        Optional[str]                          = None
    status:             Optional[_STATUS]                      = None
    comments:           Optional[List[CommentInDB]]            = None


class HazardMappingInDB(HazardMappingBase):
    id:              Optional[PyObjectId]          = Field(default=None, alias="_id")
    created_by:      str
    hazard_metadata: Dict[str, HazardMetadata]     = Field(default_factory=dict)
    comments:        List[CommentInDB]             = Field(default_factory=list)
    created_at:      datetime                      = Field(default_factory=datetime.utcnow)
    updated_at:      datetime                      = Field(default_factory=datetime.utcnow)

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={ObjectId: str, PyObjectId: str},
    )


class HazardMappingResponse(BaseModel):
    id:              str
    project_id:      str                           = Field(..., serialization_alias="projectId")
    hazop_study_id:  str                           = Field(..., serialization_alias="hazopStudyId")
    function_id:     str                           = Field(..., serialization_alias="functionId")
    guideword_id:    str                           = Field(..., serialization_alias="guidewordId")
    hazard_ids:      List[str]                     = Field(..., serialization_alias="hazardIds")
    hazard_details:  List[dict]                    = Field(..., serialization_alias="hazardDetails")
    hazard_metadata: Optional[Dict[str, HazardMetadata]] = Field(None, serialization_alias="hazardMetadata")
    notes:           Optional[str]                 = None
    description:     Optional[str]                 = None
    malfunction:     Optional[str]                 = None
    status:          str
    comments:        List[CommentResponse]         = Field(default_factory=list)
    created_by:      str                           = Field(..., serialization_alias="createdBy")
    created_at:      datetime                      = Field(..., serialization_alias="createdAt")
    updated_at:      datetime                      = Field(..., serialization_alias="updatedAt")

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        serialize_by_alias=True,
    )