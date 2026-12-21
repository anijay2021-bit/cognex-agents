"""Vajra Agent settings. Lines of the form NAME = value are edited by the
COGNEX dashboard (Settings tab -> Vajra); keep one setting per line."""
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
IST = "Asia/Kolkata"

MODE = "PAPER"                 # PAPER only - live orders are deliberately not implemented
ACCOUNT = "Kiran - r14592"

BROKER = "AngelOne"             # data + LTP from AngelOne SmartAPI; credentials in config/.env (same as straddle-agent)
ANGEL_INDEX_TOKEN = "99919000"  # BSE SENSEX index token (refreshed from the scrip master each day)

TELEGRAM_CONFIG = BASE / "config" / "telegram_config.json"
DB_PATH = BASE / "cognex_agent.db"
LOG_DIR = BASE / "logs"

# ---- Instrument ----
INDEX_SYMBOL = "BSE:SENSEX-INDEX"
STRIKE_STEP = 100
LOTS = 10
LOT_SIZE = 20

# ---- Signal: UT Bot + HMA + opening-range filter (backtested best: 20 / 1 / 10 / 55) ----
TIMEFRAME = 20                 # minutes, bars counted from 09:15
UT_KEY = 1.0                   # UT Bot key value (sensitivity)
UT_ATR = 10                    # UT Bot ATR period
HMA_LEN = 55                   # Hull MA length; CE only when rising, PE only when falling
ORB_END = "09:19"              # opening range = 1-min candles 09:15 .. ORB_END
LAST_ENTRY = "15:00"           # no new entries from signal bars ending at/after this time

# ---- Exit ----
HOLD_MODE = "CARRY"            # CARRY = hold overnight, close on expiry day | INTRADAY = square off at SQUAREOFF
TRAIL_PCT = 40.0               # exit when option falls this % below its highest price since entry (0 = off)
SQUAREOFF = "15:15"            # INTRADAY square-off time
EXPIRY_EXIT = "15:25"          # CARRY: close on expiry day at this time
DAILY_LOSS_LIMIT = 100000      # no new entries after this much closed loss today (Rs)

# ---- Loop ----
MARKET_OPEN = "09:15"
MARKET_CLOSE = "15:31"
HISTORY_DAYS = 25              # calendar days of 1-min Sensex history for indicator warm-up
MONITOR_EVERY_SEC = 3          # one AngelOne LTP call per open position per loop
