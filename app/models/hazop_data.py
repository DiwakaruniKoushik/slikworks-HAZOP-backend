# app/models/hazop_data.py

from pydantic import BaseModel, Field, ConfigDict, GetCoreSchemaHandler
from pydantic_core import core_schema
from typing import Optional, List, Literal, Any
from datetime import datetime
from bson import ObjectId


# =============================================================================
# PyObjectId — Pydantic v2 compatible wrapper around bson.ObjectId
# =============================================================================

class PyObjectId(ObjectId):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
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
# Helpers
# =============================================================================

def to_camel(string: str) -> str:
    """Convert snake_case field names to camelCase for frontend responses."""
    parts = string.split("_")
    return parts[0] + "".join(p.title() for p in parts[1:])

_UPLOAD_METHOD = Literal["manual", "image", "excel"]

_DB_CONFIG = ConfigDict(
    populate_by_name=True,
    arbitrary_types_allowed=True,
    json_encoders={ObjectId: str, PyObjectId: str},
)

_RESPONSE_CONFIG = ConfigDict(
    alias_generator=to_camel,
    populate_by_name=True,
    from_attributes=True,
)


# =============================================================================
# SHARED BASE MODELS
# All three entity types (functions, guidewords, hazards) share the same
# lifecycle fields. Concrete classes extend these with their own ID field.
# =============================================================================

class _EntityCreate(BaseModel):
    """Fields supplied by the user at creation time."""
    name: str
    description: Optional[str] = None
    model_config = ConfigDict(populate_by_name=True)

class _EntityBase(_EntityCreate):
    """Full entity fields including study context."""
    project_id:     str
    hazop_study_id: str
    order:          Optional[int] = None

class _EntityUpdate(BaseModel):
    """Partial update — all fields optional."""
    name:        Optional[str] = None
    description: Optional[str] = None
    order:       Optional[int] = None
    model_config = ConfigDict(populate_by_name=True)

class _EntityInDB(_EntityBase):
    """DB document with audit fields."""
    id:            Optional[PyObjectId]  = Field(default=None, alias="_id")
    created_at:    datetime              = Field(default_factory=datetime.utcnow)
    updated_at:    datetime              = Field(default_factory=datetime.utcnow)
    upload_method: _UPLOAD_METHOD        = "manual"
    uploaded_by:   Optional[str]         = None
    model_config   = _DB_CONFIG

class _EntityResponse(BaseModel):
    """camelCase response sent to the frontend."""
    id:            str
    project_id:    str
    hazop_study_id: str
    name:          str
    description:   Optional[str] = None
    order:         Optional[int] = None
    created_at:    datetime
    updated_at:    datetime
    upload_method: str
    uploaded_by:   Optional[str] = None
    model_config   = _RESPONSE_CONFIG


# =============================================================================
# FUNCTION MODELS
# =============================================================================

class FunctionCreate(_EntityCreate):
    function_id: str = Field(alias="functionId")

class FunctionBase(_EntityBase):
    function_id: str

class FunctionUpdate(_EntityUpdate):
    function_id: Optional[str] = Field(None, alias="functionId")

class FunctionInDB(FunctionBase, _EntityInDB):
    pass

class FunctionResponse(_EntityResponse):
    function_id: str


# =============================================================================
# GUIDEWORD MODELS
# =============================================================================

class GuidewordCreate(_EntityCreate):
    guideword_id: str = Field(alias="guidewordId")

class GuidewordBase(_EntityBase):
    guideword_id: str

class GuidewordUpdate(_EntityUpdate):
    guideword_id: Optional[str] = Field(None, alias="guidewordId")

class GuidewordInDB(GuidewordBase, _EntityInDB):
    pass

class GuidewordResponse(_EntityResponse):
    guideword_id: str


# =============================================================================
# HAZARD MODELS
# Hazards have an additional optional `severity` field.
# =============================================================================

class HazardCreate(_EntityCreate):
    hazard_id: str            = Field(alias="hazardId")
    severity:  Optional[str]  = "Medium"

class HazardBase(_EntityBase):
    hazard_id: str
    severity:  Optional[str] = "Medium"

class HazardUpdate(_EntityUpdate):
    hazard_id: Optional[str] = Field(None, alias="hazardId")
    severity:  Optional[str] = None

class HazardInDB(HazardBase, _EntityInDB):
    pass

class HazardResponse(_EntityResponse):
    hazard_id: str
    severity:  Optional[str] = None


# =============================================================================
# BULK UPLOAD RESPONSE
# =============================================================================

class BulkUploadResponse(BaseModel):
    success:   bool       = True
    data_type: str
    count:     int
    items:     List[dict]
    message:   str        = "Upload successful"
    model_config = _RESPONSE_CONFIG
    
    
# =============================================================================
# INBUILT HAZARD MODELS
# =============================================================================

class InbuiltHazardCreate(BaseModel):
    hazard_id:   str
    name:        str
    description: str
    standard:    str = "iso26262"   # iso26262 (default) or iso12100
 
 
class InbuiltHazardUpdate(BaseModel):
    name:        Optional[str] = None
    description: Optional[str] = None
 
 
def _serialize_inbuilt_hazard(doc: dict) -> dict:
    """Convert MongoDB document to API response shape."""
    return {
        "hazard_id":   doc["hazard_id"],
        "name":        doc["name"],
        "description": doc["description"],
    }