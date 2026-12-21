"""Swap the retired VWAP agent for the Vajra agent in the COGNEX dashboard and the
Telegram command bot (idempotent). Run on the VM:
    python3 ~/cognex-agents/vajra-agent/patch_dashboard_vajra.py [ROOT]
ROOT defaults to ~ (edits ~/cognex-dashboard and ~/fyers-auth-service, keeps .bak-vajra backups)."""
import json, os, re, shutil, sys

ROOT = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~")
problems = []


def edit(rel, fn, label):
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        print("missing:", rel); return
    s = open(p, encoding="utf-8").read()
    n = fn(s)
    if n == s:
        print("no change:", rel, "-", label); return
    if not os.path.exists(p + ".bak-vajra"):
        shutil.copy(p, p + ".bak-vajra")
    open(p, "w", encoding="utf-8").write(n)
    print("patched:", rel, "-", label)


def sub1(pat, rep, s, flags=0, need=True, what=""):
    n, c = re.subn(pat, rep, s, count=1, flags=flags)
    if c == 0 and need and rep not in s:
        problems.append(what or pat[:60])
    return n


# 1. config.py - AGENTS registry
VAJRA_AGENT = '''    "vajra": {
        "display_name": "Vajra",
        "account":      "Kiran - r14592",
        "service":      "vajra-agent",
        "db":           f"{BASE}/vajra-agent/cognex_agent.db",
        "log":          f"{BASE}/vajra-agent/logs/vajra.log",
        "strategies":   ["Sensex UT Bot + HMA + Opening-Range trend rider (20-min)"],
        "broker_data":  "AngelOne",
        "broker_exec":  "Paper",
    },
'''
def f_config(s):
    s = re.sub(r'    "vwap": \{.*?\n    \},\n', "", s, flags=re.S)
    s = re.sub(r'("vajra": \{.*?"broker_data":\s*)"Fyers"', r'\1"AngelOne"', s, count=1, flags=re.S)
    if '"vajra": {' not in s:
        s = sub1(r'(    "stocks18": \{)', VAJRA_AGENT.replace("\\", "\\\\") + r"\1", s, what="config.py anchor stocks18")
    return s
edit("cognex-dashboard/config.py", f_config, "AGENTS: -vwap +vajra")

# 2. config_editor.py - params
P = 'f"{BASE}/vajra-agent/config/settings.py"'
def prm(pid, label, desc, section, dot, typ, default, unit, var, pat, extra=""):
    d = json.dumps(default)
    return (f'    "{pid}": {{"label":"{label}","desc":"{desc}","group":"Vajra","section":"{section}","dot":"{dot}",'
            f'"type":"{typ}","default":{d},"unit":"{unit}","svc":"vajra-agent"{extra},"file_map": (VJ,"{var}","{pat}")}},')
VAJRA_PARAMS = "\n".join([
    "    # ---- VAJRA (Sensex UT-HMA-ORB trend rider) ----",
    prm("vj_hold", "Holding", "CARRY = hold overnight until trailing stop / opposite signal / expiry-day close. INTRADAY = square off at the time below", "General", "dot-teal", "select", "CARRY", "", "HOLD_MODE", "quoted", ',"opts":["CARRY","INTRADAY"]'),
    prm("vj_lots", "Lots", "Lots per trade (Sensex lot = 20 qty)", "General", "dot-teal", "int", 10, "lots", "LOTS", "simple", ',"min":1,"max":50'),
    prm("vj_lot_size", "Lot size", "Units per Sensex lot", "General", "dot-teal", "int", 20, "", "LOT_SIZE", "simple"),
    prm("vj_timeframe", "Timeframe", "Bar size in minutes, counted from 09:15 (backtest best: 20)", "Signal", "dot-blue", "select", "20", "min", "TIMEFRAME", "simple", ',"opts":["10","15","20","30"]'),
    prm("vj_key", "UT Bot key", "UT Bot sensitivity (backtest best: 1)", "Signal", "dot-blue", "float", 1.0, "", "UT_KEY", "simple", ',"min":0.5,"max":5'),
    prm("vj_atr", "UT Bot ATR period", "ATR period for the UT trailing line (backtest best: 10)", "Signal", "dot-blue", "int", 10, "", "UT_ATR", "simple", ',"min":1,"max":50'),
    prm("vj_hma", "HMA length", "CE only when HMA rising, PE only when falling (backtest best: 55)", "Signal", "dot-blue", "int", 55, "", "HMA_LEN", "simple", ',"min":5,"max":200'),
    prm("vj_orb_end", "Opening range ends", "Opening range = 1-min candles from 09:15 to this minute", "Signal", "dot-blue", "time", "09:19", "", "ORB_END", "quoted", ',"hhmm":True'),
    prm("vj_last_entry", "No entries from", "Signals on bars ending at/after this time are not traded", "Timing", "dot-blue", "time", "15:00", "", "LAST_ENTRY", "quoted", ',"hhmm":True'),
    prm("vj_squareoff", "Intraday square-off", "Used only when Holding = INTRADAY", "Timing", "dot-blue", "time", "15:15", "", "SQUAREOFF", "quoted", ',"hhmm":True'),
    prm("vj_trail", "Trailing stop", "Exit when the option falls this % below its highest price since entry (0 = off)", "Target & stop loss", "dot-amber", "float", 40.0, "%", "TRAIL_PCT", "simple", ',"min":0,"max":90'),
    prm("vj_daily_loss", "Daily loss limit", "No new entries after this much closed loss in a day", "Risk management", "dot-purple", "int", 100000, "INR", "DAILY_LOSS_LIMIT", "simple"),
])
def f_editor(s):
    lines = s.split("\n")
    lines = [l for l in lines if not re.match(r'^\s*"vwap_[a-z0-9_]+"\s*:', l) and l.strip() != "# ---- VWAP ----"]
    s = "\n".join(lines)
    s = re.sub(r'^VWAP\s*=\s*f"\{BASE\}/vwap-agent/config/settings\.py"\n', "", s, flags=re.M)
    if "\nVJ = " not in s:
        s = sub1(r'(\nPARAMS = \{)', "\nVJ = " + P.replace("\\", "\\\\") + r"\n\1", s, what="config_editor PARAMS anchor")
    if '"vj_hold"' not in s:
        s = sub1(r'(\n\}\n\n# ── Endpoints)', "\n" + VAJRA_PARAMS.replace("\\", "\\\\") + r"\n\1", s, what="config_editor end-of-PARAMS anchor")
    return s
edit("cognex-dashboard/routers/config_editor.py", f_editor, "params: -vwap_* +vj_*")

# 3. static/index.html
CARD = ('    <div class="ac" id="card-vajra">\n'
        '      <div class="atp"><div><div class="an">Vajra</div><div class="as2">Kiran - r14592 - Sensex UT Bot + HMA + Opening Range, 20-min - AngelOne (PAPER)</div></div><div class="sp unknown" id="pill-vajra"><div class="spd"></div><span>-</span></div></div>\n'
        '      <div class="abt"><div class="ab start" onclick="act(\'vajra\',\'start\')">Start</div><div class="ab stop" onclick="act(\'vajra\',\'stop\')">Stop</div><div class="ab restart" onclick="act(\'vajra\',\'restart\')">Restart</div></div>\n'
        '    </div>\n')
GM = ("vajra:['vj_hold','vj_lots','vj_lot_size','vj_timeframe','vj_key','vj_atr','vj_hma','vj_orb_end',"
      "'vj_last_entry','vj_squareoff','vj_trail','vj_daily_loss']")
def f_html(s):
    s = s.replace("18SMA · VWAP · 18SMA-Stocks", "18SMA · Vajra · 18SMA-Stocks")
    s = s.replace("Opening Range, 20-min (PAPER)", "Opening Range, 20-min - AngelOne (PAPER)")
    if 'id="card-vajra"' not in s:
        s = sub1(r'    <div class="ac" id="card-vwap">.*?\n    </div>\n', CARD.replace("\\", "\\\\"), s, flags=re.S, what="html vwap card")
    s = s.replace('<div class="tt" id="ttpv" onclick="setTT(\'vwap\',this)">VWAP</div>',
                  '<div class="tt" id="ttpv" onclick="setTT(\'vajra\',this)">Vajra</div>')
    s = s.replace("setHead(G.tt==='vwap');", "setHead(false);")
    s = s.replace("if(G.tt==='vwap'){body.innerHTML=renderVwap(trades);return;}", "")
    s = re.sub(r"function renderVwap\(trades\)\{.*?\n\}\n", "", s, count=1, flags=re.S)
    s = s.replace("{id:'vwap',label:'VWAP — Mean Reversion'}", "{id:'vajra',label:'Vajra — Sensex Trend Rider'}")
    s = re.sub(r"vwap:\[[^\]]*\]", GM, s)
    if "vwap" in s.lower():
        left = sorted(set(m.group(0) for m in re.finditer(r".{30}vwap.{30}", s, flags=re.I)))[:5]
        problems.append("index.html still mentions vwap: " + " | ".join(left))
    return s
edit("cognex-dashboard/static/index.html", f_html, "card, trades tab, settings group")

# 4. strategy_settings.json - drop stale vwap_* values
def f_json(s):
    try:
        d = json.loads(s)
    except Exception:
        return s
    d = {k: v for k, v in d.items() if not k.startswith("vwap_")}
    return json.dumps(d, indent=2)
edit("cognex-dashboard/strategy_settings.json", f_json, "drop vwap_* keys")

# 5. Telegram command bot
def f_cmd(s):
    s = s.replace('"vwap": ("vwap-agent", "vwap-agent.service")', '"vajra": ("vajra-agent", "vajra-agent.service")')
    s = s.replace("vwap|18sma|all", "vajra|18sma|all")
    if "vwap" in s.lower():
        problems.append("commands.py still mentions vwap")
    return s
edit("fyers-auth-service/commands.py", f_cmd, "/status /stop /start: vwap -> vajra")
edit("fyers-auth-service/main.py", lambda s: s.replace("vwap-agent", "vajra-agent"), "docstring")

print("PROBLEMS:" if problems else "ALL OK", *problems, sep="\n  ")
