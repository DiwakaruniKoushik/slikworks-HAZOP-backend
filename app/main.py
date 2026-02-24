from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.api.v1 import hazop, architecture, hazop_data, semantic_matching, hazard_mapping
from app.config import settings
from app.db import connect_to_mongo, close_mongo_connection

@asynccontextmanager
async def lifespan(app: FastAPI):
    import subprocess
    import shutil
    if not shutil.which("tesseract"):
        print("🔧 Installing tesseract...")
        try:
            subprocess.run(["apt-get", "update", "-qq"], check=True)
            subprocess.run(["apt-get", "install", "-y", "-q", "tesseract-ocr", "tesseract-ocr-eng"], check=True)
            print("✅ Tesseract installed")
        except Exception as e:
            print(f"⚠️ Tesseract install failed: {e}")

    await connect_to_mongo()
    yield
    await close_mongo_connection()

app = FastAPI(
    title="HAZOP API",
    description="HAZOP (Hazard and Operability Study) Analysis System",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
    import os
    import pytesseract
    paths_checked = {
        path: os.path.exists(path) 
        for path in ["/usr/bin/tesseract", "/usr/local/bin/tesseract", "/app/.venv/bin/tesseract"]
    }
    try:
        version = str(pytesseract.get_tesseract_version())
    except Exception as e:
        version = f"Error: {str(e)}"
    return {"version": version, "paths": paths_checked}


@app.get("/debug/system")
async def debug_system():
    import subprocess
    import shutil
    
    results = {}
    
    # Check package managers
    results["apt"] = shutil.which("apt-get") is not None
    results["apk"] = shutil.which("apk") is not None  # Alpine Linux
    results["yum"] = shutil.which("yum") is not None
    
    # Check OS info
    try:
        os_info = subprocess.run(["cat", "/etc/os-release"], capture_output=True, text=True)
        results["os"] = os_info.stdout
    except:
        results["os"] = "unknown"
    
    return results