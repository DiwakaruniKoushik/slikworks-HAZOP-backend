from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.api.v1 import hazop, architecture, hazop_data, semantic_matching, hazard_mapping  # Add hazard_mapping
from app.config import settings
from app.db import connect_to_mongo, close_mongo_connection

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await connect_to_mongo()
    yield
    # Shutdown
    await close_mongo_connection()

app = FastAPI(
    title="HAZOP API",
    description="HAZOP (Hazard and Operability Study) Analysis System",
    version="1.0.0",
    lifespan=lifespan
)

@app.on_event("startup")
async def startup_event():
    """Pre-load EasyOCR model at startup to avoid first-request delay"""
    print("🚀 Initializing EasyOCR...")
    get_ocr_reader()  # This will cache the reader globally
    print("✅ EasyOCR ready")

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



# Include routers
# Remove the /hazop prefix, let the router handle it
app.include_router(hazop.router, prefix="/api/v1", tags=["hazop"])
app.include_router(architecture.router, prefix="/api/v1/architecture", tags=["architecture"])
app.include_router(hazop_data.router, prefix="/api/v1/hazop-data", tags=["hazop-data"])
app.include_router(semantic_matching.router, prefix="/api/v1/semantic-matching", tags=["semantic-matching"])
app.include_router(hazard_mapping.router, prefix="/api/v1/hazard-mapping", tags=["hazard-mapping"])

@app.get("/")
async def root():
    return {"message": "HAZOP API is running"}

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "hazop"}

@app.get("/debug/tesseract")
async def debug_tesseract():
    import pytesseract
    return {"version": pytesseract.get_tesseract_version()}
