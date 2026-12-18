import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "doc_intelligence.db"))

LLM_PRIMARY_URL = os.getenv("LLM_PRIMARY_URL", "http://127.0.0.1:8080/v1")
LLM_CODER_URL = os.getenv("LLM_CODER_URL", "http://127.0.0.1:8081/v1")
LLM_TIMEOUT_SEC = float(os.getenv("LLM_TIMEOUT_SEC", "25"))
LLM_FALLBACK_MODE = os.getenv("LLM_FALLBACK_MODE", "false").lower() == "true"

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xlsx", ".xls", ".csv"}

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
