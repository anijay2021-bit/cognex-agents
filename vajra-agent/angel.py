"""AngelOne SmartAPI access for Vajra (no Fyers calls at all).
  * login: client id + MPIN + TOTP from config/.env (same keys as straddle-agent)
  * scrip master -> Sensex index token + BFO Sensex option contracts (cached daily)
  * getCandleData -> 1-minute Sensex candles for indicator warm-up
  * ltpData -> option / index LTP (REST, ~1 call every few seconds)
"""
import datetime as dt, json, os, time
import pyotp, requests
from zoneinfo import ZoneInfo
from SmartApi import SmartConnect
from config import settings

IST = ZoneInfo(settings.IST)
SCRIP_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
DATA = settings.BASE / "data"


def _env():
    vals = {}
    p = settings.BASE / "config" / ".env"
    if p.exists():
        for line in open(p):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("ANGELONE_API_KEY", "ANGELONE_CLIENT_ID", "ANGELONE_PASSWORD", "ANGELONE_TOTP_SECRET"):
        vals.setdefault(k, os.getenv(k, ""))
    return vals


class Angel:
    def __init__(self, log):
        self.log = log
        self.sc = None
        self.login_date = None
        self.index_token = settings.ANGEL_INDEX_TOKEN
        self.contracts = []          # [{token, symbol, expiry(date iso), strike, type}]
        self.scrip_date = None
        self._last_call = 0.0

    # ---------------------------------------------------------- session
    def login(self):
        e = _env()
        for attempt in range(1, 4):
            try:
                self.sc = SmartConnect(api_key=e["ANGELONE_API_KEY"])
                d = self.sc.generateSession(e["ANGELONE_CLIENT_ID"], e["ANGELONE_PASSWORD"],
                                            pyotp.TOTP(e["ANGELONE_TOTP_SECRET"]).now())
                if not d or not d.get("status"):
                    raise RuntimeError(f"login failed: {str(d)[:150]}")
                self.login_date = dt.datetime.now(IST).date()
                self.log(f"AngelOne login OK (client ***{e['ANGELONE_CLIENT_ID'][-3:]})")
                return True
            except Exception as ex:
                self.log(f"AngelOne login attempt {attempt} failed: {ex}")
                time.sleep(15)
        return False

    def ensure(self):
        if self.sc is None or self.login_date != dt.datetime.now(IST).date():
            if not self.login():
                return False
        if self.scrip_date != dt.datetime.now(IST).date():
            self.load_scrips()
        return True

    def _pace(self):
        w = 0.4 - (time.time() - self._last_call)
        if w > 0:
            time.sleep(w)
        self._last_call = time.time()

    # ---------------------------------------------------------- scrip master
    def load_scrips(self):
        DATA.mkdir(exist_ok=True)
        today = dt.datetime.now(IST).date()
        cache = DATA / f"sensex_scrips_{today:%Y%m%d}.json"
        if cache.exists():
            j = json.load(open(cache))
        else:
            rows = requests.get(SCRIP_URL, timeout=120).json()
            opts, idx = [], None
            for r in rows:
                if r.get("exch_seg") == "BFO" and r.get("name") == "SENSEX" and r.get("instrumenttype") == "OPTIDX":
                    try:
                        exp = dt.datetime.strptime(r["expiry"], "%d%b%Y").date()
                    except Exception:
                        continue
                    if exp < today:
                        continue
                    sym = r["symbol"]
                    opts.append({"token": r["token"], "symbol": sym, "expiry": exp.isoformat(),
                                 "strike": float(r["strike"]) / 100.0, "type": sym[-2:]})
                elif r.get("exch_seg") == "BSE" and r.get("symbol") == "SENSEX" and str(r.get("token", "")).startswith("999") and idx is None:
                    idx = r["token"]
            j = {"index_token": idx, "contracts": opts}
            json.dump(j, open(cache, "w"))
            for old in DATA.glob("sensex_scrips_*.json"):
                if old != cache:
                    old.unlink()
        self.contracts = j["contracts"]
        if j.get("index_token"):
            self.index_token = j["index_token"]
        self.scrip_date = today
        exps = sorted({c["expiry"] for c in self.contracts})
        self.log(f"Scrip master: {len(self.contracts)} Sensex options, next expiries {exps[:3]}, index token {self.index_token}")

    def atm_option(self, spot, side):
        """Nearest-expiry Sensex option of type CE/PE closest to spot."""
        today = dt.datetime.now(IST).date().isoformat()
        cands = [c for c in self.contracts if c["type"] == side and c["expiry"] >= today]
        if not cands:
            return None
        exp = min(c["expiry"] for c in cands)
        k0 = round(spot / settings.STRIKE_STEP) * settings.STRIKE_STEP
        return min((c for c in cands if c["expiry"] == exp), key=lambda c: abs(c["strike"] - k0))

    # ---------------------------------------------------------- data
    def candles_1m(self, days):
        """[(date_int, hhmm, o, h, l, c)] for completed minutes, 09:15-15:29."""
        if not self.ensure():
            return None
        t = dt.datetime.now(IST)
        cur_min = t.replace(second=0, microsecond=0)
        out = []
        start = t - dt.timedelta(days=days)
        while start < t:                       # ONE_MINUTE allows up to 30 days per call
            end = min(start + dt.timedelta(days=29), t)
            r = None
            for attempt in range(5):           # AngelOne rate limit is shared with straddle-agent
                self._pace()
                try:
                    r = self.sc.getCandleData({"exchange": "BSE", "symboltoken": self.index_token,
                                               "interval": "ONE_MINUTE",
                                               "fromdate": start.strftime("%Y-%m-%d 09:15"),
                                               "todate": end.strftime("%Y-%m-%d %H:%M")})
                    if r and r.get("status"):
                        break
                except Exception as e:
                    self.log(f"getCandleData attempt {attempt + 1}: {str(e)[:90]}")
                time.sleep(2 + attempt * 2)
            if not r or not r.get("status"):
                self.log(f"getCandleData failed: {str(r)[:150]}")
                if r and str(r.get("errorcode", "")).startswith("AG8"):   # token problems -> re-login next time
                    self.sc = None
                return None
            for ts, o, h, l, c, *_ in (r.get("data") or []):
                x = dt.datetime.fromisoformat(ts).astimezone(IST)
                if x >= cur_min:
                    continue
                hm = x.hour * 100 + x.minute
                if 915 <= hm <= 1529:
                    out.append((int(x.strftime("%Y%m%d")), hm, o, h, l, c))
            start = end + dt.timedelta(minutes=1)
        out.sort(key=lambda z: (z[0], z[1]))
        return out

    def ltp(self, contract):
        """contract: dict with symbol + token (BFO)."""
        if not self.ensure():
            return None
        try:
            self._pace()
            r = self.sc.ltpData("BFO", contract["symbol"], contract["token"])
            if r and r.get("status") and r.get("data"):
                return float(r["data"]["ltp"])
            self.log(f"ltpData {contract['symbol']}: {str(r)[:120]}")
            if r and str(r.get("errorcode", "")).startswith("AG8"):
                self.sc = None
        except Exception as e:
            self.log(f"ltpData {contract['symbol']} error: {e}")
        return None
