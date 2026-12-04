import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env")

COC_API_KEY = os.getenv("COC_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
TOKEN_BUDGET = int(os.getenv("TOKEN_BUDGET", "200000"))
STEP_DELAY = float(os.getenv("STEP_DELAY", "0.6"))  # seconds between streamed events
CORS_ORIGINS = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:3000,http://localhost:5173,https://localhost,http://localhost,capacitor://localhost,https://appassets.androidplatform.net,*",
).split(",")
DATA_DIR = ROOT / "data"
