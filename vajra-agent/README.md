# Vajra Agent - Sensex trend rider (PAPER)

Replaces the retired VWAP agent (Dec 2026). Runs as systemd service `vajra-agent`
on the `cognex-agent` VM, Kiran r14592, AngelOne data (no Fyers), paper trades only.

## Strategy (from the 2023-2026 backtest)
- Sensex spot, 20-minute bars counted from 09:15 (built from 1-minute candles).
- UT Bot (key 1, ATR 10) flip at a bar close.
- BUY flip + HMA(55) rising + close above the 09:15-09:19 high -> buy ATM weekly CE.
  SELL flip + HMA(55) falling + close below the 09:15-09:19 low -> buy ATM weekly PE.
- One position at a time; no new entries from bars ending 15:00 or later.
- Exit: 40% trailing stop from the option's highest price since entry, the opposite UT flip,
  or expiry-day close (CARRY) / 15:15 (INTRADAY).
- Backtest, 10 lots after costs, Aug 2023 - 21 Dec 2026: carry-forward +Rs 28.3L
  (worst fall Rs 1.68L), intraday +Rs 13.1L. Not financial advice.

The indicator code (`indicators.py`) reproduces the backtest signals exactly
(80/80 signals for Nov-Dec 2026 using only a 25-day warm-up window).

## Files
- `angel.py` AngelOne SmartAPI: login (MPIN + TOTP from `config/.env`, same as straddle-agent),
  daily scrip master (Sensex BFO options), 1-min Sensex candles, LTP.
- `main.py` loop: monitors open trades every 3 s (AngelOne LTP), checks for a signal 20 s
  after each bar closes (one AngelOne candle call per bar), Telegram on start / entry / exit /
  warnings, day summary after 15:31.
- `store.py` SQLite `cognex_agent.db` (dashboard schema + `signals` and `kv` tables).
- `config/settings.py` all tunables; 12 of them are editable in the dashboard (Settings -> Vajra).
- `install.sh` retire vwap-agent, install/refresh vajra-agent, patch dashboard + Telegram bot.
- `patch_dashboard_vajra.py` idempotent dashboard / command-bot patch.

## Operate
```bash
bash ~/cognex-agents/vajra-agent/install.sh      # install or update
sudo journalctl -u vajra-agent -f                 # service events
tail -f ~/vajra-agent/logs/vajra.log              # agent log
sqlite3 ~/vajra-agent/cognex_agent.db "select * from signals order by id desc limit 10"
```
Telegram: `/status`, `/positions`, `/stop vajra`, `/start vajra`.
