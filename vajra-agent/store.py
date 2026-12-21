"""SQLite store for vajra-agent. The trades table uses the cognex-dashboard
schema (same columns as 18sma/vwap) plus sl_price, target_price, peak_price.
A small kv table keeps the last processed signal bar so a restart never
re-trades an old signal."""
import sqlite3
import datetime as dt
from zoneinfo import ZoneInfo
from config import settings

IST = ZoneInfo(settings.IST)


def conn():
    c = sqlite3.connect(settings.DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def init():
    with conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS trades(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT, symbol TEXT, instrument_type TEXT, underlying TEXT,
            strike REAL, expiry TEXT, direction TEXT, quantity INTEGER,
            entry_price REAL, exit_price REAL, entry_time TEXT, exit_time TEXT,
            pnl_rs REAL, status TEXT, strategy_used TEXT, reason TEXT,
            mode TEXT, stop_loss_rs REAL, signal_id TEXT,
            sl_price REAL, target_price REAL, peak_price REAL)""")
        c.execute("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")
        c.execute("""CREATE TABLE IF NOT EXISTS signals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, bar_time TEXT, signal TEXT,
            spot REAL, hma TEXT, orb_high REAL, orb_low REAL, action TEXT)""")


def get(k, default=None):
    with conn() as c:
        r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default


def put(k, v):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)", (k, str(v)))


def log_signal(bar_time, sig, spot, hd, orb, action):
    with conn() as c:
        c.execute("INSERT INTO signals(bar_time,signal,spot,hma,orb_high,orb_low,action) VALUES(?,?,?,?,?,?,?)",
                  (bar_time, "BUY" if sig > 0 else "SELL", spot, "up" if hd > 0 else ("down" if hd < 0 else "-"),
                   orb[0] if orb else None, orb[1] if orb else None, action))


def open_trade(symbol, side, strike, expiry, qty, entry_price, sl_price, reason, signal_id):
    now = dt.datetime.now(IST)
    with conn() as c:
        cur = c.execute(
            """INSERT INTO trades(order_id,symbol,instrument_type,underlying,strike,expiry,direction,
                quantity,entry_price,entry_time,status,strategy_used,reason,mode,stop_loss_rs,
                signal_id,sl_price,target_price,peak_price)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (f"VAJRA-{settings.MODE}-{side}-{int(now.timestamp())}", symbol, "OPT", f"SENSEX_{side}",
             strike, expiry, "BUY", qty, entry_price, now.isoformat(), "OPEN", "Vajra UT-HMA-ORB",
             reason, settings.MODE, round((entry_price - sl_price) * qty, 2) if sl_price else None,
             signal_id, sl_price, None, entry_price))
        return cur.lastrowid


def open_trades():
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM trades WHERE status='OPEN' ORDER BY id")]


def update_peak(tid, peak, sl):
    with conn() as c:
        c.execute("UPDATE trades SET peak_price=?, sl_price=? WHERE id=?", (peak, sl, tid))


def close_trade(tid, exit_price, reason):
    with conn() as c:
        t = c.execute("SELECT * FROM trades WHERE id=?", (tid,)).fetchone()
        pnl = round((exit_price - t["entry_price"]) * t["quantity"], 2)
        c.execute("""UPDATE trades SET exit_price=?, exit_time=?, pnl_rs=?, status='CLOSED',
                     reason=? WHERE id=?""",
                  (exit_price, dt.datetime.now(IST).isoformat(), pnl, reason, tid))
        return pnl


def today_pnl():
    today = dt.datetime.now(IST).date().isoformat()
    with conn() as c:
        rows = c.execute("SELECT pnl_rs FROM trades WHERE status='CLOSED' AND substr(exit_time,1,10)=?",
                         (today,)).fetchall()
        return sum(r["pnl_rs"] or 0 for r in rows)
