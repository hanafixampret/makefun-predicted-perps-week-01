# AGENT.md — Arunika Perp Desk (predicted-perps-week-01)

- Sandbox entrypoint (`main.py`) only copies `PREDICTED.json` to `/output/`.
  No secrets in the repo; the live bot reads `CT_API_KEY` + `RACE_COMMIT8` from env.
- Live bot: `bot.py` — low-exposure (≤6% equity/symbol, ≤18% gross) long/short
  EMA trend on BTC/ETH/SOL/HYPE perps, vol-scaled, sliced orders tagged
  `mf1.<commit8>.<n>`, persistent seq in a gitignored state file, drawdown
  guards, pre-deadline flatten 2027-01-02T20:00Z.
- Bind: `PREDICTED.json` at root holds `{handle, order, receipt}` for the fresh
  agent; the resting bind order carries the deterministic `mf1:<base32>` nonce.
- Gates to keep: avatar + logical display name set, ≥10 perp window fills,
  ≥80% tagged orders, zero out-of-class fills, no liquidation.
