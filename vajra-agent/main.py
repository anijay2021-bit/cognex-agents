"""Vajra Agent - Sensex trend rider (PAPER).

Strategy (best setting from the 2023-2026 backtest, real icharts option prices):
  * Sensex spot 20-minute bars counted from 09:15 (built from 1-minute candles).
  * UT Bot (key 1, ATR 10) gives a BUY or SELL flip at a bar close.
  * Take BUY only if HMA(55) is rising and the bar closed ABOVE the 09:15-09:19 high -> buy ATM CE.
    Take SELL only if HMA(55) is falling and the bar closed BELOW the 09:15-09:19 low  -> buy ATM PE.
    Current-week expiry, one position at a time, no new entries from bars ending 15:00 or later.
  * Exit: 40% trailing stop from the option's highest price since entry, or the opposite UT flip,
    or (CARRY) expiry-day close / (INTRADAY) 15:15.
Data: Fyers (shared request budget + WebSocket LTP from ~/cognex-shared). Alerts: Telegram.
"""
import datetime as dt, json, os, sys, time
import requests
from zoneinfo import ZoneInfo
from fyers_apiv3 import fyersModel

import store
import indicators as ind
from config import settings

sys.path.insert(0, os.path.expanduser("~/cognex-shared"))
import fyers_guard as guard
from fyers_ws import LivePrices

IST = ZoneInfo(settings.IST)
NAME = "Vajra"
_LIVE = None
_LAST_REST = [0.0]
_WARNED = set()


# ---------------------------------------------------------------- utils
def now(): return dt.datetime.now(IST)
def hm_int(s): return int(s.replace(":", ""))
def now_hm(): t = now(); return t.hour * 100 + t.minute


def log(msg):
    print(f"[{now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def telegram(msg):
    try:
        cfg = json.load(open(settings.TELEGRAM_CONFIG))
        requests.post(f"https://api.telegram.org/bot{cfg['bot_token']}/sendMessage",
                      json={"chat_id": cfg["chat_id"], "text": msg}, timeout=10)
    except Exception as e:
        log(f"Telegram error: {e}")


def warn_once(key, msg):
    k = (now().date(), key)
    if k not in _WARNED:
        _WARNED.add(k); log(msg); telegram(f"{NAME} WARNING: {msg}")


def token():
    return json.load(open(settings.FYERS_TOKEN_PATH))["token"]


def fyers():
    return fyersModel.FyersModel(token=token(), is_async=False, client_id=settings.FYERS_CLIENT_ID, log_path="")


def rs(x): return f"Rs {x:+,.0f}"


# ---------------------------------------------------------------- prices
def rest_quotes(symbols, kind):
    out = {}
    if not symbols or not guard.acquire(kind, telegram):
        return out
    try:
        r = requests.get("https://api-t1.fyers.in/data/quotes",
                         headers={"Authorization": f"{settings.FYERS_CLIENT_ID}:{token()}"},
                         params={"symbols": ",".join(symbols)}, timeout=10).json()
        if r.get("s") == "ok":
            for d in r.get("d", []):
                v = d.get("v", {})
                if "lp" in v:
                    out[d["n"]] = float(v["lp"])
        else:
            log(f"Quote not ok: {r.get('code')} {str(r.get('message'))[:80]}")
    except Exception as e:
        log(f"Quote error: {e}")
    return out


def get_prices(symbols, kind="exit"):
    """WebSocket LTP first; budgeted REST (max every 15s) for anything stale."""
    global _LIVE
    if _LIVE is None:
        _LIVE = LivePrices(settings.FYERS_CLIENT_ID, token, log)
    prices, stale = {}, []
    try:
        _LIVE.sync(symbols)
    except Exception as e:
        log(f"WS sync error: {e}")
    for s in symbols:
        p = _LIVE.get(s)
        (stale.append(s) if p is None else prices.__setitem__(s, p))
    if stale and time.time() - _LAST_REST[0] >= 15:
        _LAST_REST[0] = time.time()
        prices.update(rest_quotes(stale, kind))
    return prices


# ---------------------------------------------------------------- data
def fetch_spot_candles():
    """1-min Sensex candles for the last HISTORY_DAYS, completed minutes only."""
    if not guard.acquire("entry", telegram):
        return None
    t = now()
    r = fyers().history(data={
        "symbol": settings.INDEX_SYMBOL, "resolution": "1", "date_format": "1",
        "range_from": (t - dt.timedelta(days=settings.HISTORY_DAYS)).strftime("%Y-%m-%d"),
        "range_to": t.strftime("%Y-%m-%d"), "cont_flag": "1"})
    if r.get("s") != "ok" or not r.get("candles"):
        warn_once("hist", f"Sensex history not available: {str(r)[:150]}")
        return None
    cur_min = t.replace(second=0, microsecond=0)
    out = []
    for ts, o, h, l, c, *_ in r["candles"]:
        x = dt.datetime.fromtimestamp(ts, IST)
        if x >= cur_min:
            continue                      # still-forming minute
        hm = x.hour * 100 + x.minute
        if 915 <= hm <= 1529:
            out.append((int(x.strftime("%Y%m%d")), hm, o, h, l, c))
    return out


def option_chain():
    if not guard.acquire("entry", telegram):
        return None
    try:
        j = requests.get("https://api-t1.fyers.in/data/options-chain-v3",
                         headers={"Authorization": f"{settings.FYERS_CLIENT_ID}:{token()}"},
                         params={"symbol": settings.INDEX_SYMBOL, "strikecount": 5}, timeout=10).json()
    except Exception as e:
        log(f"Option chain error: {e}"); return None
    if j.get("s") != "ok":
        log(f"Option chain not ok: {str(j)[:150]}"); return None
    data = j.get("data", {})
    exp = (data.get("expiryData") or [{}])[0]
    expiry = None
    try:
        expiry = dt.datetime.fromtimestamp(int(exp["expiry"]), IST).date().isoformat()
    except Exception:
        try:
            expiry = dt.datetime.strptime(exp.get("date", ""), "%d-%m-%Y").date().isoformat()
        except Exception:
            pass
    rows = [r for r in data.get("optionsChain", []) if r.get("option_type") in ("CE", "PE")]
    return {"expiry": expiry, "rows": rows}


# ---------------------------------------------------------------- trading
def enter(side, spot, bar_tag):
    ch = option_chain()
    if not ch or not ch["rows"]:
        warn_once("chain", "option chain unavailable - entry skipped"); return
    k0 = round(spot / settings.STRIKE_STEP) * settings.STRIKE_STEP
    cands = [r for r in ch["rows"] if r["option_type"] == side]
    row = min(cands, key=lambda r: abs(float(r.get("strike_price", 0)) - k0))
    sym = row["symbol"]
    ltp = get_prices([sym], "entry").get(sym) or float(row.get("ltp") or 0)
    if not ltp:
        warn_once("noltp", f"no price for {sym} - entry skipped"); return
    qty = settings.LOTS * settings.LOT_SIZE
    trail = settings.TRAIL_PCT / 100.0
    sl = round(ltp * (1 - trail), 2) if trail > 0 else None
    reason = (f"UT flip {'BUY' if side == 'CE' else 'SELL'} on {settings.TIMEFRAME}-min bar {bar_tag}, "
              f"HMA {settings.HMA_LEN} {'rising' if side == 'CE' else 'falling'}, close beyond opening range. "
              f"Spot {spot:.0f}. Hold {settings.HOLD_MODE}, trail {settings.TRAIL_PCT:g}%.")
    store.open_trade(sym, side, float(row.get("strike_price", k0)), ch["expiry"], qty, ltp, sl, reason, f"vajra-{bar_tag}")
    log(f"ENTRY {side} {sym} @ {ltp} qty {qty} expiry {ch['expiry']} SL {sl} ({bar_tag})")
    telegram(f"{NAME} ENTRY ({settings.MODE})\nBUY {sym}\nQty {qty} ({settings.LOTS} lots) @ {ltp}\n"
             f"Expiry {ch['expiry']} | Spot {spot:.0f}\nTrailing SL {sl} ({settings.TRAIL_PCT:g}% from high)\n"
             f"Hold: {settings.HOLD_MODE}")


def close(t, price, why):
    pnl = store.close_trade(t["id"], price, why)
    log(f"EXIT {why} {t['symbol']} @ {price} pnl {pnl}")
    telegram(f"{NAME} EXIT - {why}\n{t['symbol']}\nEntry {t['entry_price']} -> Exit {price}\n"
             f"High seen {t.get('peak_price')}\nP&L {rs(pnl)} | Today {rs(store.today_pnl())}")


def monitor():
    opens = store.open_trades()
    if not opens:
        return
    prices = get_prices([t["symbol"] for t in opens])
    hm, today = now_hm(), now().date().isoformat()
    trail = settings.TRAIL_PCT / 100.0
    for t in opens:
        ltp = prices.get(t["symbol"])
        if ltp is None:
            continue
        pk = max(t.get("peak_price") or t["entry_price"], ltp)
        sl = round(pk * (1 - trail), 2) if trail > 0 else None
        if pk != t.get("peak_price"):
            store.update_peak(t["id"], pk, sl); t["peak_price"] = pk
        if sl is not None and ltp <= sl:
            close(t, ltp, f"Trailing stop {settings.TRAIL_PCT:g}%")
        elif settings.HOLD_MODE == "INTRADAY" and hm >= hm_int(settings.SQUAREOFF):
            close(t, ltp, f"Intraday square-off {settings.SQUAREOFF}")
        elif t.get("expiry") and (t["expiry"] < today or (t["expiry"] == today and hm >= hm_int(settings.EXPIRY_EXIT))):
            close(t, ltp, "Expiry-day close")


def process_bar(bars, sigs, i, candles):
    b = bars[i]; d, bucket = b[0]
    end = b[4]; close_px = b[3]; s, hd = sigs[i]
    tag = f"{d}-{end:04d}"
    if s == 0:
        return
    orb = ind.opening_range(candles, d, hm_int(settings.ORB_END))
    ok = ind.passes_filter(s, hd, close_px, orb, end, hm_int(settings.ORB_END))
    action = []
    for t in store.open_trades():
        if (s > 0) != (t["underlying"].endswith("CE")):
            px = get_prices([t["symbol"]]).get(t["symbol"])
            if px is None:
                px = rest_quotes([t["symbol"]], "exit").get(t["symbol"])
            if px is not None:
                close(t, px, "Opposite signal"); action.append("closed opposite")
            else:
                warn_once("opp" + t["symbol"], f"opposite signal but no price for {t['symbol']} - still open")
    if ok and not store.open_trades():
        if end >= hm_int(settings.LAST_ENTRY):
            action.append("too late")
        elif store.today_pnl() <= -abs(settings.DAILY_LOSS_LIMIT):
            action.append("daily loss limit"); warn_once("dll", "daily loss limit hit - no new entries today")
        else:
            enter("CE" if s > 0 else "PE", close_px, tag); action.append("entered")
    elif not ok:
        action.append("filtered")
    store.log_signal(tag, s, close_px, hd, orb, ",".join(action) or "-")
    log(f"Signal {'BUY' if s > 0 else 'SELL'} {tag} close {close_px:.2f} hma {hd} orb {orb} -> {action}")


def check_signals():
    """Run once just after each 20-min bar closes."""
    t = now(); tf = settings.TIMEFRAME
    m = t.hour * 60 + t.minute
    bucket = (m - 1 - 555) // tf            # bucket of the minute that just finished
    if bucket < 0:
        return
    end = ind.bar_end_hm(bucket, tf)
    end_m = (end // 100) * 60 + end % 100
    if m < end_m + 1 or t.second < 20:      # wait for the bar last minute to be complete (+20s for data)
        return
    key = f"{t.strftime('%Y%m%d')}-{bucket}"
    if store.get("last_bar") == key:
        return
    if m > end_m + 6:                        # restarted long after this bar closed - don't trade stale signals
        store.put("last_bar", key); return
    candles = fetch_spot_candles()
    if not candles:
        return
    bars = ind.build_bars(candles, tf)
    sigs = ind.ut_signals(bars, settings.UT_KEY, settings.UT_ATR, settings.HMA_LEN)
    d = int(t.strftime("%Y%m%d"))
    idx = [i for i, b in enumerate(bars) if b[0] == (d, bucket)]
    store.put("last_bar", key)
    if idx:
        process_bar(bars, sigs, idx[0], candles)


def day_summary():
    key = now().date().isoformat()
    if store.get("summary_day") == key:
        return
    store.put("summary_day", key)
    opens = store.open_trades()
    lines = [f"{NAME} day summary {key} ({settings.MODE})", f"Closed P&L today: {rs(store.today_pnl())}"]
    for t in opens:
        lines.append(f"Carrying: {t['symbol']} x{t['quantity']} entry {t['entry_price']} high {t.get('peak_price')} SL {t.get('sl_price')}")
    if not opens:
        lines.append("No open position.")
    telegram("\n".join(lines))


def main():
    store.init()
    if settings.MODE != "PAPER":
        log("Only PAPER mode is implemented - refusing to start"); telegram(f"{NAME}: only PAPER mode is implemented."); time.sleep(3600); return
    log(f"{NAME} started mode={settings.MODE} tf={settings.TIMEFRAME} key={settings.UT_KEY} atr={settings.UT_ATR} "
        f"hma={settings.HMA_LEN} hold={settings.HOLD_MODE} trail={settings.TRAIL_PCT}% lots={settings.LOTS}")
    opens = store.open_trades()
    telegram(f"{NAME} Agent started ({settings.MODE})\nSensex {settings.TIMEFRAME}-min UT Bot {settings.UT_KEY:g}/{settings.UT_ATR} "
             f"+ HMA {settings.HMA_LEN} + opening-range filter\nATM weekly CE/PE, {settings.LOTS} lots\n"
             f"Exit: {settings.TRAIL_PCT:g}% trail / opposite signal / {settings.HOLD_MODE}\n"
             f"Open positions: {len(opens)}")
    while True:
        try:
            t = now()
            hm = t.hour * 100 + t.minute
            if t.weekday() < 5 and hm_int(settings.MARKET_OPEN) <= hm < hm_int(settings.MARKET_CLOSE):
                monitor()
                check_signals()
            elif t.weekday() < 5 and hm >= hm_int(settings.MARKET_CLOSE) and hm < 1600:
                day_summary()
        except Exception as e:
            log(f"Loop error: {e}")
        time.sleep(settings.MONITOR_EVERY_SEC)


if __name__ == "__main__":
    main()
