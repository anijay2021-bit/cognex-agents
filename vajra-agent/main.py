"""Vajra Agent - Sensex trend rider (PAPER) on AngelOne (Kiran r14592).

Strategy (best setting from the 2023-2026 backtest, real icharts option prices):
  * Sensex spot 20-minute bars counted from 09:15 (built from 1-minute candles).
  * UT Bot (key 1, ATR 10) gives a BUY or SELL flip at a bar close.
  * Take BUY only if HMA(55) is rising and the bar closed ABOVE the 09:15-09:19 high -> buy ATM CE.
    Take SELL only if HMA(55) is falling and the bar closed BELOW the 09:15-09:19 low  -> buy ATM PE.
    Current-week expiry, one position at a time, no new entries from bars ending 15:00 or later.
  * Exit: 40% trailing stop from the option's highest price since entry, or the opposite UT flip,
    or (CARRY) expiry-day close / (INTRADAY) 15:15.
Data: AngelOne SmartAPI only (candles + LTP), no Fyers. Alerts: Telegram.
"""
import datetime as dt, json, time
import requests
from zoneinfo import ZoneInfo

import store
import indicators as ind
from angel import Angel
from config import settings

IST = ZoneInfo(settings.IST)
NAME = "Vajra"
_WARNED = set()


def now(): return dt.datetime.now(IST)
def hm_int(s): return int(s.replace(":", ""))
def now_hm(): t = now(); return t.hour * 100 + t.minute
def rs(x): return f"Rs {x:+,.0f}"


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


AO = Angel(log)


def contract_for(t):
    """Find the AngelOne contract (token) for a stored trade."""
    for c in AO.contracts:
        if c["symbol"] == t["symbol"]:
            return c
    return None


def price_of(t):
    c = contract_for(t)
    if not c:
        warn_once("nosym" + t["symbol"], f"{t['symbol']} not in AngelOne scrip master")
        return None
    return AO.ltp(c)


# ---------------------------------------------------------------- trading
def enter(side, spot, bar_tag):
    if not AO.ensure():
        warn_once("login", "AngelOne login failed - entry skipped"); return
    c = AO.atm_option(spot, side)
    if not c:
        warn_once("noopt", f"no Sensex {side} contract found - entry skipped"); return
    ltp = AO.ltp(c)
    if not ltp:
        warn_once("noltp", f"no price for {c['symbol']} - entry skipped"); return
    qty = settings.LOTS * settings.LOT_SIZE
    trail = settings.TRAIL_PCT / 100.0
    sl = round(ltp * (1 - trail), 2) if trail > 0 else None
    reason = (f"UT flip {'BUY' if side == 'CE' else 'SELL'} on {settings.TIMEFRAME}-min bar {bar_tag}, "
              f"HMA {settings.HMA_LEN} {'rising' if side == 'CE' else 'falling'}, close beyond opening range. "
              f"Spot {spot:.0f}. Hold {settings.HOLD_MODE}, trail {settings.TRAIL_PCT:g}%.")
    store.open_trade(c["symbol"], side, c["strike"], c["expiry"], qty, ltp, sl, reason, f"vajra-{bar_tag}")
    log(f"ENTRY {side} {c['symbol']} @ {ltp} qty {qty} expiry {c['expiry']} SL {sl} ({bar_tag})")
    telegram(f"{NAME} ENTRY ({settings.MODE})\nBUY {c['symbol']}\nQty {qty} ({settings.LOTS} lots) @ {ltp}\n"
             f"Expiry {c['expiry']} | Spot {spot:.0f}\nTrailing SL {sl} ({settings.TRAIL_PCT:g}% from high)\n"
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
    hm, today = now_hm(), now().date().isoformat()
    trail = settings.TRAIL_PCT / 100.0
    for t in opens:
        ltp = price_of(t)
        if ltp is None:
            continue
        store.put("ltp_" + str(t["id"]), ltp)
        pk = max(t.get("peak_price") or t["entry_price"], ltp)
        sl = round(pk * (1 - trail), 2) if trail > 0 else None
        if pk != t.get("peak_price") or sl != t.get("sl_price"):
            store.update_peak(t["id"], pk, sl); t["peak_price"] = pk
        if sl is not None and ltp <= sl:
            close(t, ltp, f"Trailing stop {settings.TRAIL_PCT:g}%")
        elif settings.HOLD_MODE == "INTRADAY" and hm >= hm_int(settings.SQUAREOFF):
            close(t, ltp, f"Intraday square-off {settings.SQUAREOFF}")
        elif t.get("expiry") and (t["expiry"] < today or (t["expiry"] == today and hm >= hm_int(settings.EXPIRY_EXIT))):
            close(t, ltp, "Expiry-day close")


def process_bar(bars, sigs, i, candles):
    b = bars[i]; d, _ = b[0]
    end = b[4]; close_px = b[3]; s, hd = sigs[i]
    tag = f"{d}-{end:04d}"
    store.put("last_bar_info", json.dumps({"bar": tag, "close": round(close_px, 2), "signal": s, "hma": hd}))
    if s == 0:
        return
    orb = ind.opening_range(candles, d, hm_int(settings.ORB_END))
    ok = ind.passes_filter(s, hd, close_px, orb, end, hm_int(settings.ORB_END))
    action = []
    for t in store.open_trades():
        if (s > 0) != t["underlying"].endswith("CE"):
            px = price_of(t)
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
    """Run once just after each bar closes."""
    t = now(); tf = settings.TIMEFRAME
    m = t.hour * 60 + t.minute
    bucket = (m - 1 - 555) // tf            # bucket of the minute that just finished
    if bucket < 0:
        return
    end = ind.bar_end_hm(bucket, tf)
    end_m = (end // 100) * 60 + end % 100
    if m < end_m + 1 or t.second < 20:      # wait for the bar's last minute (+20 s for data)
        return
    key = f"{t.strftime('%Y%m%d')}-{bucket}"
    if store.get("last_bar") == key:
        return
    if m > end_m + 6:                        # restarted long after this bar closed - don't trade stale signals
        store.put("last_bar", key); return
    candles = AO.candles_1m(settings.HISTORY_DAYS)
    if not candles:
        warn_once("hist", "Sensex candles not available from AngelOne"); return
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
        log("Only PAPER mode is implemented - refusing to start")
        telegram(f"{NAME}: only PAPER mode is implemented."); time.sleep(3600); return
    log(f"{NAME} started mode={settings.MODE} broker=AngelOne tf={settings.TIMEFRAME} key={settings.UT_KEY} "
        f"atr={settings.UT_ATR} hma={settings.HMA_LEN} hold={settings.HOLD_MODE} trail={settings.TRAIL_PCT}% lots={settings.LOTS}")
    ok = AO.ensure()
    opens = store.open_trades()
    telegram(f"{NAME} Agent started ({settings.MODE}, AngelOne {'login OK' if ok else 'LOGIN FAILED'})\n"
             f"Sensex {settings.TIMEFRAME}-min UT Bot {settings.UT_KEY:g}/{settings.UT_ATR} + HMA {settings.HMA_LEN} "
             f"+ opening-range filter\nATM weekly CE/PE, {settings.LOTS} lots\n"
             f"Exit: {settings.TRAIL_PCT:g}% trail / opposite signal / {settings.HOLD_MODE}\nOpen positions: {len(opens)}")
    while True:
        try:
            t = now()
            hm = t.hour * 100 + t.minute
            if t.weekday() < 5 and hm_int(settings.MARKET_OPEN) <= hm < hm_int(settings.MARKET_CLOSE):
                monitor()
                check_signals()
            elif t.weekday() < 5 and hm_int(settings.MARKET_CLOSE) <= hm < 1600:
                day_summary()
        except Exception as e:
            log(f"Loop error: {e}")
        time.sleep(settings.MONITOR_EVERY_SEC)


if __name__ == "__main__":
    main()
