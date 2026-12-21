#!/bin/bash
# Retire vwap-agent and install vajra-agent on the cognex-agent VM (idempotent).
# Usage on the VM:  bash ~/cognex-agents/vajra-agent/install.sh
set -euo pipefail
H=/home/anijay2021; R=$H/cognex-agents; TS=$(date +%Y%m%d-%H%M)
say(){ echo "[vajra-install] $*"; }

cd "$R"
if [ -z "${SKIP_PULL:-}" ]; then
  git fetch -q origin live-order-wiring
  git checkout -q live-order-wiring 2>/dev/null || git checkout -q -b live-order-wiring origin/live-order-wiring
  git pull -q --ff-only origin live-order-wiring
fi
say "repo at $(git log --oneline -1)"

# ---- 1. retire VWAP agent ----
TG=""
[ -f $H/vwap-agent/config/telegram_config.json ] && cp $H/vwap-agent/config/telegram_config.json /tmp/vajra_tg.json && TG=/tmp/vajra_tg.json
if [ -f /etc/systemd/system/vwap-agent.service ] || systemctl is-active -q vwap-agent; then
  OPEN=$(sqlite3 $H/vwap-agent/cognex_agent.db "select count(*) from trades where status='OPEN'" 2>/dev/null || echo "?")
  say "stopping vwap-agent (open paper trades: $OPEN)"
  sudo systemctl stop vwap-agent || true
  sudo systemctl disable -q vwap-agent || true
  sudo rm -f /etc/systemd/system/vwap-agent.service
  sudo systemctl daemon-reload
  sudo systemctl reset-failed vwap-agent 2>/dev/null || true
fi
if [ -d $H/vwap-agent ]; then
  mkdir -p $H/_archive
  tar czf $H/_archive/vwap-agent-$TS.tgz --exclude=venv -C $H vwap-agent
  rm -rf $H/vwap-agent
  say "vwap-agent removed (code + trade history archived to ~/_archive/vwap-agent-$TS.tgz)"
fi
rm -f $H/patch_vwap_targets.py

# ---- 2. install Vajra ----
D=$H/vajra-agent
mkdir -p $D/logs $D/config
for f in main.py angel.py indicators.py store.py requirements.txt patch_dashboard_vajra.py README.md config/__init__.py; do
  install -m 644 "$R/vajra-agent/$f" "$D/$f"
done
# settings.py: first install only, so dashboard edits survive re-runs
[ -f $D/config/settings.py ] || install -m 644 "$R/vajra-agent/config/settings.py" $D/config/settings.py
if [ ! -f $D/config/telegram_config.json ]; then
  [ -z "$TG" ] && [ -f $H/18sma-agent/config/telegram_config.json ] && TG=$H/18sma-agent/config/telegram_config.json
  [ -n "$TG" ] && install -m 600 "$TG" $D/config/telegram_config.json && say "telegram config copied"
fi
rm -f /tmp/vajra_tg.json
# AngelOne credentials (Kiran r14592) - same .env the straddle-agent uses
if [ ! -f $D/config/.env ] && [ -f $H/straddle-agent/config/.env ]; then
  install -m 600 $H/straddle-agent/config/.env $D/config/.env && say "AngelOne credentials copied from straddle-agent"
fi
# settings.py from the Fyers version -> switch broker keys (keeps dashboard-edited values)
if grep -q '^FYERS_CLIENT_ID' $D/config/settings.py; then
  python3 - "$D/config/settings.py" <<'PY'
import sys
p=sys.argv[1]; s=open(p).read()
s=s.replace('FYERS_CLIENT_ID = "FX2G3F1GB9-100"\n','BROKER = "AngelOne"\nANGEL_INDEX_TOKEN = "99919000"\n')
s=s.replace('FYERS_TOKEN_PATH = "/home/anijay2021/fyers-auth-service/config/fyers_token.json"\n','')
open(p,'w').write(s)
PY
  say "settings.py switched to AngelOne"
fi
if [ ! -x $D/venv/bin/python3 ]; then
  say "creating venv"
  python3 -m venv $D/venv
fi
$D/venv/bin/pip install -q --disable-pip-version-check -r $D/requirements.txt
sudo install -m 644 "$R/vajra-agent/vajra-agent.service" /etc/systemd/system/vajra-agent.service
sudo systemctl daemon-reload
sudo systemctl enable -q vajra-agent
sudo systemctl restart vajra-agent

# ---- 3. dashboard + Telegram commands ----
python3 $D/patch_dashboard_vajra.py
sudo systemctl restart cognex-dashboard fyers-auth-service
sleep 8
for s in vajra-agent cognex-dashboard fyers-auth-service; do say "$s: $(systemctl is-active $s)"; done
say "last log lines:"; tail -n 5 $D/logs/vajra.log || true
