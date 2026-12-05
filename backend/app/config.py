import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()

# Clash of Clans API (key is bound to your public IP at developer.clashofclans.com)
COC_API_KEY = os.getenv("COC_API_KEY", "")
COC_PLAYER_TAG = os.getenv("COC_PLAYER_TAG", "")  # your own tag, used by scripts/check_env.py
COC_CLAN_TAG = os.getenv("COC_CLAN_TAG", "")
# automatic keys for any IP: your developer.clashofclans.com login (see app/coc_keys.py)
COC_DEV_EMAIL = os.getenv("COC_DEV_EMAIL", "").strip()
COC_DEV_PASSWORD = os.getenv("COC_DEV_PASSWORD", "")
COC_KEY_NAME = os.getenv("COC_KEY_NAME", "clash-of-commits-auto")      # your clan; used to fetch the war roster when the profile has no clan

# Gemini
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_VISION_MODEL = os.getenv("GEMINI_VISION_MODEL", GEMINI_MODEL)
# tried in order when the primary model errors (unknown name, quota, overload); comma separated
GEMINI_FALLBACK_MODELS = [m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.8-flash,gemini-3.5-flash,gemini-3.1-flash-lite").split(",") if m.strip()]
USE_LLM =os.getenv("USE_LLM", "1") == "1"
RUN_TOKEN_BUDGET = int(os.getenv("RUN_TOKEN_BUDGET", "60000"))
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "45"))                # seconds per text call
LLM_VISION_TIMEOUT = float(os.getenv("LLM_VISION_TIMEOUT", "90"))  # seconds per screenshot call
CRITIC_LLM = os.getenv("CRITIC_LLM", "0") == "1"                   # extra AI review: slower, off by default
RUN_TIME_LIMIT = float(os.getenv("RUN_TIME_LIMIT", "150"))         # whole scout; optional LLM calls skipped near it

# Emulator capture (read-only screenshots of LDPlayer 9)
CAPTURE_SOURCE = os.getenv("CAPTURE_SOURCE", "auto")      # auto | adb | window
LDPLAYER_ADB = os.getenv("LDPLAYER_ADB", "")               # e.g. D:\LDPlayer\LDPlayer9\adb.exe
ADB_SERIAL = os.getenv("ADB_SERIAL", "emulator-5554")     # or 127.0.0.1:5555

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

# the village autopilot re-plans on its own every N minutes (0 = off) and raises reminders for the overlay
VILLAGE_AUTOPILOT_MINUTES = float(os.getenv("VILLAGE_AUTOPILOT_MINUTES", "30"))
# village file (inputs/villages/<name>.json) the autopilot uses when the overlay doesn't name one
VILLAGE_FILE = os.getenv("VILLAGE_FILE", "").strip()
# the autopilot reminds you to scout your own village again after this many days
SCOUT_REMINDER_DAYS = float(os.getenv("SCOUT_REMINDER_DAYS", "2"))
