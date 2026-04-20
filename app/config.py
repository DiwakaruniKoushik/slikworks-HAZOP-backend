import os
from typing import List
from pydantic_settings import BaseSettings
import platform


class Settings(BaseSettings):
    """
    Environment-aware configuration for HAZOP Backend
    
    Automatically detects:
    - PRODUCTION: When RAILWAY_ENVIRONMENT=production or ENVIRONMENT=production
    - PREVIEW: When RAILWAY_ENVIRONMENT=preview or ENVIRONMENT=preview
    - LOCAL: When running locally (no Railway env vars)
    """
    
    # ==========================================================================
    # ENVIRONMENT DETECTION
    # ==========================================================================
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "local")
    RAILWAY_ENVIRONMENT: str = os.getenv("RAILWAY_ENVIRONMENT", "")
    
    # ==========================================================================
    # MONGODB CONFIGURATION (Environment-specific)
    # ==========================================================================
    # Railway sets MONGOURL automatically, but we can override with MONGODB_URL
    MONGODB_URL: str = os.getenv(
        "MONGODB_URL",
        os.getenv("MONGOURL", "mongodb://localhost:27017")
    )
    DATABASE_NAME: str = os.getenv("DATABASE_NAME", "fmea_db")
    MONGODB_DATABASE: str = os.getenv("MONGODB_DATABASE", "fmea_db")
    
    # ==========================================================================
    # SUPABASE CONFIGURATION
    # ==========================================================================
    SUPABASE_URL: str = os.getenv(
        "SUPABASE_URL",
        "https://vtrfekobfljbubletozj.supabase.co"
    )
    SUPABASE_ANON_KEY: str = os.getenv(
        "SUPABASE_ANON_KEY",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InZ0cmZla29iZmxqYnVibGV0b3pqIiwicm9sZSI6ImFub24iLCJpYXQiOjE3Njc3MjM5OTcsImV4cCI6MjA4MzI5OTk5N30.DNwHFVvNP_RNfhedE8PtZYlrIHA_L4rG9ELby9cwjys"
    )
    SUPABASE_JWT_SECRET: str = os.getenv(
    "SUPABASE_JWT_SECRET",
    "p8AufPuxhyhrFImptlAq/wlW7O9YgA7GqhMV95InOPjqLu2VN3uhXbVaz0ueHZBV6cJay2Tk7VKM7NYX/fQsXQ=="
)
    
    # ==========================================================================
    # API CONFIGURATION
    # ==========================================================================
    API_V1_PREFIX: str = "/api/v1"
    SERVICE_PORT: int = int(os.getenv("PORT", "5003"))  # Railway sets PORT automatically
    
    # ==========================================================================
    # CORS ORIGINS (Environment-specific)
    # ==========================================================================
    @property
    def allowed_origins(self) -> List[str]:
        """Dynamically generate CORS origins based on environment"""
        env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT
        
        # Base origins for all environments
        origins = [
            "http://localhost:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:3001",
        ]
        
        # Production origins
        if env == "production":
            origins.extend([
                "https://slikworks.app",
                "https://www.slikworks.app",
                "https://striking-vision-production-d219.up.railway.app",
            ])
        
        # Preview origins
        elif env == "preview":
            origins.extend([
                "https://slikworks-frontend.vercel.app",
                "https://slikworks-frontend-git-develop-*.vercel.app",
                "https://*.vercel.app",
                "https://slikworks-frontend-lyetoz9qe-safe-link-innovations.vercel.app",
                "https://slikworks-frontend-encyxagr1-safe-link-innovations.vercel.app",
            ])
        
        # Custom CORS origins from env var (allows override)
        custom_origins = os.getenv("ALLOWED_ORIGINS", "")
        if custom_origins:
            origins.extend([origin.strip() for origin in custom_origins.split(",")])
        
        return origins
    
    ALLOWED_ORIGINS: List[str] = []  # Will be populated by allowed_origins property
    
    # ==========================================================================
    # COLLABORATION SERVICE URLS (Environment-specific)
    # ==========================================================================
    # @property
    # def collaboration_backend_url(self) -> str:
    # # Respect explicit env var override first
    #     explicit = os.getenv("COLLABORATION_BACKEND_URL")
    #     if explicit:
    #         return explicit

    #     env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT
    #     if env == "local":
    #         return "http://127.0.0.1:5002"
    #     elif env == "preview":
    #         return "https://slikworks-projectlevel-backend-preview.up.railway.app"
    #     elif env == "production":
    #         return "https://slikworks-projectlevel-backend-production.up.railway.app"
    #     return "http://127.0.0.1:5002"
    
    
    # @property
    # def collaboration_backend_url(self) -> str:
    #     """Dynamically determine collaboration backend URL based on environment"""
    #     env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT
        
    #     if env == "local":
    #         return "http://127.0.0.1:5002"
    #     elif env == "preview":
    #         return "https://slikworks-projectlevel-backend-preview.up.railway.app"
    #     elif env == "production":
    #         return "https://slikworks-projectlevel-backend-production.up.railway.app"
        
    #     return "http://127.0.0.1:5002"
    
    
    COLLABORATION_SERVICE_URL: str = os.getenv(
        "COLLABORATION_SERVICE_URL",
        "http://127.0.0.1:5001"
    )
    COLLABORATION_BACKEND_URL: str = os.getenv(
        "COLLABORATION_BACKEND_URL",
        "http://127.0.0.1:5002"
    )
    COLLABORATION_WEBHOOK_SECRET: str = os.getenv("COLLABORATION_WEBHOOK_SECRET", "")
    
    # ==========================================================================
    # OCR CONFIGURATION
    # ==========================================================================
    TESSERACT_CMD: str = os.getenv("TESSERACT_CMD", "")
    
    def get_tesseract_path(self) -> str:
        """Get Tesseract path based on OS"""
        if self.TESSERACT_CMD:
            return self.TESSERACT_CMD
        
        if platform.system() == "Windows":
            return r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        else:
            return "tesseract"
    
    # ==========================================================================
    # INBUILT HAZARDS ADMIN
    # ==========================================================================
    INBUILT_HAZARDS_ADMIN_EMAILS: str = os.getenv("INBUILT_HAZARDS_ADMIN_EMAILS", "")
    
    # ==========================================================================
    # LLM CONFIGURATION (Optional - for fallback matching)
    # ==========================================================================
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "claude-sonnet-4-20250514")
    
    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "allow"
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Populate dynamic properties after initialization
        self.ALLOWED_ORIGINS = self.allowed_origins
        # self.COLLABORATION_SERVICE_URL = self.collaboration_service_url
        # self.COLLABORATION_BACKEND_URL = self.collaboration_backend_url
        
        # Log configuration on startup (helpful for debugging)
        env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT
        print(f"🔧 HAZOP Backend Configuration:")
        print(f"   Environment: {env}")
        print(f"   MongoDB URI: {self._mask_uri(self.MONGODB_URL)}")
        print(f"   Database: {self.DATABASE_NAME}")
        print(f"   Service Port: {self.SERVICE_PORT}")
        print(f"   CORS Origins: {len(self.ALLOWED_ORIGINS)} configured")
        print(f"   Collaboration Service: {self.COLLABORATION_SERVICE_URL}")
        print(f"   Collaboration Backend: {self.COLLABORATION_BACKEND_URL}")
    
    @staticmethod
    def _mask_uri(uri: str) -> str:
        """Mask sensitive parts of MongoDB URI for logging"""
        if "mongodb://" not in uri:
            return uri
        # Show only the host part
        parts = uri.split("@")
        if len(parts) > 1:
            return f"mongodb://***@{parts[1]}"
        return "mongodb://localhost:27017"


settings = Settings()