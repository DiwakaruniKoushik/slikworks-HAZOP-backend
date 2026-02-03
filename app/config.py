from pydantic_settings import BaseSettings
from typing import List
import platform
import os
class Settings(BaseSettings):
    # Database
    MONGODB_URL: str
    DATABASE_NAME: str = "fmea_db"
    
    # API
    API_V1_PREFIX: str = "/api/v1"
    
    # CORS
    ALLOWED_ORIGINS: List[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    
    # Collaboration Service
    COLLABORATION_SERVICE_URL: str = "http://127.0.0.1:5001"
    COLLABORATION_WEBHOOK_SECRET: str
    
    # ✅ NEW: Collaboration Backend for WebSocket broadcasts
    COLLABORATION_BACKEND_URL: str = "http://127.0.0.1:5002"
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    MONGODB_DATABASE: str
    # Service
    SERVICE_PORT: int = 5003
    
    # OCR - Tesseract path
    TESSERACT_CMD: str = ""
    
    # LLM Configuration (Optional - for fallback matching)
    ANTHROPIC_API_KEY: str = ""
    LLM_MODEL: str = "claude-sonnet-4-20250514"
    
    def get_tesseract_path(self) -> str:
        """Get Tesseract path based on OS"""
        if self.TESSERACT_CMD:
            return self.TESSERACT_CMD
        
        if platform.system() == "Windows":
            return r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        else:
            return "tesseract"
    
    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "allow"

settings = Settings()