"""Add a 'Chart timeframe' select (1m..1d) to the dashboard Settings > 18SMA-Stocks and to the agent settings file. Idempotent. Run on VM."""
import os, re, shutil, subprocess

H = os.path.expanduser("~")
D = H + "/cognex-dashboard"
PYF = H + "/18sma-stocks-agent/config/settings.py"

# 1. agent settings file: make sure the key exists
s = open(PYF, encoding="utf-8").read()
if not re.search(r"^TIMEFRAME\s*=", s, re.M):
    if not s.endswith("\n"):
        s += "\n"
    open(PYF, "w", encoding="utf-8").write(s + 'TIMEFRAME = "1d"\n')
    print("settings.py: TIMEFRAME added")

# 2. dashboard param
p = D + "/routers/config_editor.py"
s = open(p, encoding="utf-8").read()
if '"s18s_timeframe"' not in s:
    line = ('    "s18s_timeframe": {"label":"Chart timeframe","desc":"Candle timeframe for the 18 SMA: 1m 2m 3m 5m 10m 15m 30m 1h 4h 1d. '
            '1d scans once at 15:25; intraday scans at every candle close. Saved changes restart the agent.",'
            '"group":"18SMA-Stocks","section":"Signal","dot":"dot-teal","type":"select","default":"1d","unit":"","svc":"18sma-stocks-agent",'
            '"opts":["1m","2m","3m","5m","10m","15m","30m","1h","4h","1d"],"file_map": (S18S,"TIMEFRAME","quoted")},')
    m = re.search(r'^    "s18s_signal_mode":[^\n]*\n', s, re.M)
    assert m, "s18s_signal_mode line not found"
    shutil.copy(p, p + ".bak-s18tf")
    open(p, "w", encoding="utf-8").write(s[:m.end()] + line + "\n" + s[m.end():])
    print("config_editor: s18s_timeframe added")

# 3. dashboard settings list + card text
p = D + "/static/index.html"
s = open(p, encoding="utf-8").read()
n = s
if "'s18s_timeframe'" not in n:
    n = n.replace("'s18s_signal_mode',", "'s18s_signal_mode','s18s_timeframe',", 1)
n = n.replace("Daily 18 SMA alerts", "18 SMA alerts").replace("15m 18 SMA alerts", "18 SMA alerts")
if n != s:
    shutil.copy(p, p + ".bak-s18tf")
    open(p, "w", encoding="utf-8").write(n)
    print("index.html patched")

print("compile rc", subprocess.run(["python3", "-m", "py_compile", D + "/routers/config_editor.py"]).returncode)
print(subprocess.run("grep -c s18s_timeframe %s/routers/config_editor.py %s/static/index.html" % (D, D), shell=True, capture_output=True, text=True).stdout)
