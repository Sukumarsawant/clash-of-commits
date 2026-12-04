import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env")

# Clash of Clans API (key is bound to your public IP at developer.clashofclans.com)
COC_API_KEY = os.getenv("COC_API_KEY", "")
COC_PLAYER_TAG = os.getenv("COC_PLAYER_TAG", "")  # your own tag, used by scripts/check_env.py

# Gemini
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_VISION_MODEL = os.getenv("GEMINI_VISION_MODEL", GEMINI_MODEL)
USE_LLM = os.getenv("USE_LLM", "1") == "1"
RUN_TOKEN_BUDGET = int(os.getenv("RUN_TOKEN_BUDGET", "60000"))

# Engine
ISO_RATIO = float(os.getenv("ISO_RATIO", "0.75"))  # tile height / tile width on screen
MAX_CRITIC_ROUNDS = int(os.getenv("MAX_CRITIC_ROUNDS", "3"))
STEP_DELAY = float(os.getenv("STEP_DELAY", "0.3"))  # seconds between agent steps (for the live view)

# Paths
DATA_DIR = ROOT / "data"
INPUTS_DIR = ROOT / "inputs"
CACHE_DIR = DATA_DIR / "cache"
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "warroom.db")))

CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
