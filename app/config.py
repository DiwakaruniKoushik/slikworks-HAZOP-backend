import os
from typing import List
from pydantic_settings import BaseSettings
import platform


class Settings(BaseSettings):
    """
    HAZOP Backend Configuration.

    All secrets and production URLs MUST come from environment variables.
    Only localhost fallbacks remain for local development convenience.
    """

    # ==========================================================================
    # ENVIRONMENT DETECTION
    # ==========================================================================
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "local")
    RAILWAY_ENVIRONMENT: str = os.getenv("RAILWAY_ENVIRONMENT", "")

    # ==========================================================================
    # MONGODB CONFIGURATION
    # ==========================================================================
    MONGODB_URL: str = os.getenv(
        "MONGODB_URL",
        os.getenv("MONGOURL", "mongodb://localhost:27017"),
    )
    DATABASE_NAME: str = os.getenv("DATABASE_NAME", "fmea_db")
    MONGODB_DATABASE: str = os.getenv("MONGODB_DATABASE", "fmea_db")

    # ==========================================================================
    # SUPABASE CONFIGURATION (all from env — no hardcoded defaults)
    # ==========================================================================
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", "")
    SUPABASE_JWT_SECRET: str = os.getenv("SUPABASE_JWT_SECRET", "")

    # ==========================================================================
    # API CONFIGURATION
    # ==========================================================================
    API_V1_PREFIX: str = "/api/v1"
    SERVICE_PORT: int = int(os.getenv("PORT", "5003"))

    # ==========================================================================
    # CORS ORIGINS
    # Set CORS_ORIGINS (or ALLOWED_ORIGINS) env var as comma-separated list.
    # ==========================================================================
    @property
    def allowed_origins(self) -> List[str]:
        env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT

        origins = [
            "http://localhost:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:3001",
        ]

        if env == "production":
            origins.extend([
                "https://slikworks.app",
                "https://www.slikworks.app",
                
            ])
        elif env == "preview":
            origins.extend([
                "https://slikworks-frontend.vercel.app",
            ])

        custom_origins = os.getenv("ALLOWED_ORIGINS", "")
        if custom_origins:
            origins.extend([o.strip() for o in custom_origins.split(",")])

        return origins

    ALLOWED_ORIGINS: List[str] = []

    # ==========================================================================
    # CROSS-BACKEND URLs (from env — only localhost fallback)
    # ==========================================================================
    COLLABORATION_SERVICE_URL: str = os.getenv(
        "COLLABORATION_SERVICE_URL",
        "http://127.0.0.1:5001",
    )
    COLLABORATION_BACKEND_URL: str = os.getenv(
        "COLLABORATION_BACKEND_URL",
        "http://127.0.0.1:5002",
    )
    COLLABORATION_WEBHOOK_SECRET: str = os.getenv("COLLABORATION_WEBHOOK_SECRET", "")

    # ==========================================================================
    # OCR CONFIGURATION
    # ==========================================================================
    TESSERACT_CMD: str = os.getenv("TESSERACT_CMD", "")

    def get_tesseract_path(self) -> str:
        """Resolve the tesseract binary path.

        Prefer the explicit TESSERACT_CMD env var. Otherwise use OS-appropriate
        defaults so the service still works out of the box locally.
        """
        if self.TESSERACT_CMD:
            return self.TESSERACT_CMD
        if platform.system() == "Windows":
            return r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        return "tesseract"

    # ==========================================================================
    # LLM CONFIGURATION
    # ==========================================================================
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "claude-sonnet-4-6")
    
    # ==========================================================================
    # INBUILT HAZARDS — ADMIN ACCESS
    # Comma-separated list of emails allowed to manage the inbuilt hazards library.
    # ==========================================================================
    INBUILT_HAZARDS_ADMIN_EMAILS: str = os.getenv("INBUILT_HAZARDS_ADMIN_EMAILS", "")

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "allow"
        env_ignore_empty = True

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.ALLOWED_ORIGINS = self.allowed_origins

        env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT
        print(f"🔧 HAZOP Backend Configuration:")
        print(f"   Environment: {env}")
        print(f"   MongoDB URI: {self._mask_uri(self.MONGODB_URL)}")
        print(f"   Database: {self.DATABASE_NAME}")
        print(f"   Service Port: {self.SERVICE_PORT}")
        print(f"   CORS Origins: {len(self.ALLOWED_ORIGINS)} configured")
        print(f"   Collaboration Service: {self.COLLABORATION_SERVICE_URL}")
        print(f"   Collaboration Backend: {self.COLLABORATION_BACKEND_URL}")

        self._warn_if_missing_required()

    def _warn_if_missing_required(self) -> None:
        env = self.RAILWAY_ENVIRONMENT or self.ENVIRONMENT
        if env == "local":
            return
        required = {
            "SUPABASE_URL": self.SUPABASE_URL,
            "SUPABASE_ANON_KEY": self.SUPABASE_ANON_KEY,
            "SUPABASE_JWT_SECRET": self.SUPABASE_JWT_SECRET,
        }
        missing = [k for k, v in required.items() if not v]
        if missing:
            print(f"⚠️  HAZOP Backend: missing required env vars in {env}: {missing}")

    @staticmethod
    def _mask_uri(uri: str) -> str:
        if "mongodb://" not in uri:
            return uri
        parts = uri.split("@")
        if len(parts) > 1:
            return f"mongodb://***@{parts[1]}"
        return "mongodb://localhost:27017"


settings = Settings()
