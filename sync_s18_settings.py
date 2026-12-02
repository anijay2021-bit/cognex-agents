"""Sync 18SMA-Stocks settings across agent file, legacy settings.json and dashboard (defaults/labels). Run on VM; idempotent."""
import os, re, json, shutil, subprocess

H = os.path.expanduser("~")
A = H + "/18sma-stocks-agent"
D = H + "/cognex-dashboard"

# 1. live values = config/settings.py (what the agent really uses)
live = {}
for ln in open(A + "/config/settings.py", encoding="utf-8"):
    m = re.match(r'^\s*([A-Z_]+)\s*=\s*"?([^"#\n]*?)"?\s*(#.*)?$', ln)
    if m:
        live[m.group(1)] = m.group(2).strip()
print("LIVE settings.py:", live)

# 2. legacy settings.json -> same values (agent ignores it, dashboard router default reads it)
sj = {"scan_enabled": live.get("SCAN_ENABLED", "on") == "on", "lots": int(live["LOTS"]), "product": live["PRODUCT"],
      "tgt_mode": live["TGT_MODE"], "tgt_value": float(live["TGT_VALUE"]), "sl_mode": live["SL_MODE"],
      "sl_value": float(live["SL_VALUE"]), "min_price": float(live["MIN_PRICE"]), "sma_period": int(live["SMA_PERIOD"]),
      "signal_mode": live["SIGNAL_MODE"], "scan_until": live["SCAN_UNTIL"], "squareoff_time": live["SQUAREOFF_TIME"]}
json.dump(sj, open(A + "/settings.json", "w"), indent=2)
print("settings.json synced")

# 3. dashboard defaults / labels
def rw(rel, fn):
    p = D + "/" + rel
    s = open(p, encoding="utf-8").read()
    n = fn(s)
    if n != s:
        if not os.path.exists(p + ".bak-s18sync"):
            shutil.copy(p, p + ".bak-s18sync")
        open(p, "w", encoding="utf-8").write(n)
        print("patched", rel)


DEF = {"s18s_product": ('"default":"INTRADAY"', '"default":"%s"' % live["PRODUCT"]),
       "s18s_min_price": ('"default":100.0', '"default":%s' % float(live["MIN_PRICE"])),
       "s18s_tgt_value": ('"default":30.0', '"default":%s' % float(live["TGT_VALUE"])),
       "s18s_sl_value": ('"default":20.0', '"default":%s' % float(live["SL_VALUE"])),
       "s18s_scan_until": ('"default":"15:15"', '"default":"%s"' % live["SCAN_UNTIL"])}


def cfg(s):
    out = []
    for ln in s.split("\n"):
        k = re.match(r'\s*"(s18s_[a-z_]+)"', ln)
        if k and k.group(1) in DEF:
            a, b = DEF[k.group(1)]
            ln = ln.replace(a, b, 1)
        if k and k.group(1) == "s18s_scan_until":
            ln = ln.replace("Last candle-close scanned (IST, HH:MM)", "Latest time a scan may run (IST, HH:MM) - daily scan runs at 15:25")
        out.append(ln)
    return "\n".join(out)


rw("routers/config_editor.py", cfg)
for f in ("static/index.html", "static/stocks18.html"):
    if os.path.exists(D + "/" + f):
        rw(f, lambda s: s.replace("15m 18 SMA alerts", "Daily 18 SMA alerts"))

# 4. show where the dashboard reads the file from + compile + restart
r = subprocess.run("grep -n 'S18S *=' %s/routers/config_editor.py | cut -c1-120" % D, shell=True, capture_output=True, text=True)
print(r.stdout.strip())
print("compile rc", subprocess.run(["python3", "-m", "py_compile", D + "/routers/config_editor.py"]).returncode)
