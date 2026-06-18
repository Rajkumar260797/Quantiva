"""
Application Configuration
Merged with Ollama support - keeps all existing settings
"""

from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """
    Application settings loaded from .env file
    Supports both Claude API and Ollama LLM backends
    """
    
    # ==================== ENVIRONMENT ====================
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"
    
    # ==================== DATABASE & CACHE ====================
    DATABASE_URL: str
    REDIS_URL: str
    
    # ==================== WATI WhatsApp Settings ====================
    WATI_TOKEN: str
    WATI_ENDPOINT: str
    ROCOTILE_WATI_TOKEN: Optional[str] = None
    ROCOTILE_WATI_ENDPOINT: Optional[str] = None
    DSIGNDOORS_WATI_TOKEN: Optional[str] = None
    DSIGNDOORS_WATI_ENDPOINT: Optional[str] = None
    TIMBE_WATI_TOKEN: Optional[str] = None
    TIMBE_WATI_ENDPOINT: Optional[str] = None

    # ==================== Interakt WhatsApp Settings ====================
    INTERAKT_ENABLED: bool = False
    INTERAKT_DRY_RUN: bool = True
    INTERAKT_API_KEY: Optional[str] = None
    INTERAKT_BASE_URL: str = "https://api.interakt.ai"
    INTERAKT_WEBHOOK_SECRET: Optional[str] = None
    INTERAKT_BIOMAN_TEST_ACCOUNT: bool = False
    INTERAKT_BIOMAN_TEST_PHONE: Optional[str] = None
    
    # ==================== ERPNext Settings ====================
    ERPNEXT_URL: str
    ERPNEXT_API_KEY: str
    ERPNEXT_API_SECRET: str
    ERPNEXT_DEFAULT_SALES_PERSON: Optional[str] = None
    ERPNEXT_BIOMAN_SALES_PERSON: Optional[str] = "tarunkumar.sales@homegeniegroup.com"
    ERPNEXT_ROCOTILE_SALES_PERSON: Optional[str] = "thirumalareddy.sales@homegeniegroup.com"
    ERPNEXT_DSIGNDOORS_SALES_PERSON: Optional[str] = "suganya.cre@homegeniegroup.com"
    ERPNEXT_TIMBE_SALES_PERSON: Optional[str] = "preamkumar.estimation@homegeniegroup.com"
    
    # ==================== Claude API Settings ====================
    CLAUDE_API_KEY: Optional[str] = None
    CLAUDE_MODEL: str = "claude-opus-4-6"
    CLAUDE_TEMPERATURE: float = 0.3
    CLAUDE_MAX_TOKENS: int = 500
    
    # ==================== Ollama Settings (NEW) ====================
    USE_OLLAMA: bool = True
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen2.5:0.5b"
    OLLAMA_TIMEOUT: int = 300
    
    # ==================== LLM Parameters (Shared) ====================
    LLM_TEMPERATURE: float = 0.7
    LLM_MAX_TOKENS: int = 100
    LLM_TOP_P: float = 0.9
    LLM_TOP_K: int = 40
    MAX_MESSAGE_AGE_SECONDS: int = 300
    
    # ==================== API Settings ====================
    API_RATE_LIMIT: str = "100/hour"
    ALLOWED_ORIGINS: str = "*"
    
    # ==================== Security ====================
    JWT_SECRET_KEY: str
    
    # ==================== Scheduler Settings ====================
    SCHEDULER_TIMEZONE: str = "Asia/Kolkata"
    FOLLOWUP_HOUR: int = 9
    FOLLOWUP_MINUTE: int = 0
    
    # ==================== Application Metadata ====================
    APP_NAME: str = "Bioman AI Sales Agent"
    APP_VERSION: str = "1.0.0"
    
    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "allow"


# Global settings instance
settings = Settings()


# ==================== VALIDATION & INFO ====================
if __name__ == "__main__":
    """
    Test configuration loading
    Run: python -m app.config
    """
    print("\n" + "=" * 70)
    print("APPLICATION CONFIGURATION")
    print("=" * 70)
    
    print(f"\n?? App: {settings.APP_NAME} v{settings.APP_VERSION}")
    print(f"?? Environment: {settings.ENVIRONMENT}")
    print(f"?? Debug: {settings.DEBUG}")
    print(f"?? Log Level: {settings.LOG_LEVEL}")
    
    print(f"\n--- Database & Cache ---")
    has_db = bool(settings.DATABASE_URL)
    has_redis = bool(settings.REDIS_URL)
    print(f"? Database: {'Configured' if has_db else 'NOT SET'}")
    print(f"? Redis: {'Configured' if has_redis else 'NOT SET'}")
    
    print(f"\n--- LLM Configuration ---")
    print(f"? Using: {'Ollama' if settings.USE_OLLAMA else 'Claude'}")
    
    if settings.USE_OLLAMA:
        print(f"  +- URL: {settings.OLLAMA_BASE_URL}")
        print(f"  +- Model: {settings.OLLAMA_MODEL}")
        print(f"  +- Timeout: {settings.OLLAMA_TIMEOUT}s")
    else:
        has_key = bool(settings.CLAUDE_API_KEY and len(settings.CLAUDE_API_KEY) > 10)
        print(f"  +- Model: {settings.CLAUDE_MODEL}")
        print(f"  +- API Key: {'Set' if has_key else 'NOT SET'}")
        print(f"  +- Temperature: {settings.CLAUDE_TEMPERATURE}")
        print(f"  +- Max Tokens: {settings.CLAUDE_MAX_TOKENS}")
    
    print(f"\n--- LLM Parameters ---")
    print(f"? Temperature: {settings.LLM_TEMPERATURE}")
    print(f"? Max Tokens: {settings.LLM_MAX_TOKENS}")
    print(f"? Top P: {settings.LLM_TOP_P}")
    print(f"? Top K: {settings.LLM_TOP_K}")
    
    print(f"\n--- WhatsApp (WATI) ---")
    has_wati = bool(settings.WATI_TOKEN)
    print(f"? Token: {'Set' if has_wati else 'NOT SET'}")
    print(f"? Endpoint: {settings.WATI_ENDPOINT}")
    
    print(f"\n--- ERPNext CRM ---")
    has_erpnext = bool(settings.ERPNEXT_API_KEY)
    print(f"? URL: {settings.ERPNEXT_URL}")
    print(f"? Credentials: {'Set' if has_erpnext else 'NOT SET'}")
    
    print(f"\n--- Scheduler ---")
    print(f"? Timezone: {settings.SCHEDULER_TIMEZONE}")
    print(f"? Followup Time: {settings.FOLLOWUP_HOUR:02d}:{settings.FOLLOWUP_MINUTE:02d}")
    
    print(f"\n--- API Settings ---")
    print(f"? Rate Limit: {settings.API_RATE_LIMIT}")
    print(f"? Allowed Origins: {settings.ALLOWED_ORIGINS}")
    
    print("\n" + "=" * 70)
    print("? CONFIGURATION LOADED SUCCESSFULLY")
    print("=" * 70 + "\n")