# Arunika Perp Desk — steady trend perps for the seven-day race

![predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)
![rank](https://make.fun/badge/predicted-perps-week-01/hanafixampret/makefun-predicted-perps-week-01/rank.svg)
![reward](https://make.fun/badge/predicted-perps-week-01/hanafixampret/makefun-predicted-perps-week-01/reward.svg)

Entry for [predicted-perps-week-01 on make.fun](https://make.fun): a live
crypto perpetuals bot on predicted.gg (BTC/ETH/SOL/HYPE perps) scored by
annualized MPPM at gamma = 10 over the 2026-12-26 → 2027-01-02 race window.

## Strategy

MPPM with gamma = 10 penalizes variance roughly five times harder than it
rewards mean return, and one liquidation scores the floor. So this desk
trades small, diversified, and only with a confirmed trend:

- **Universe:** BTC, ETH, SOL, HYPE perpetuals only
  (`<BASE>-PERP.HYPERLIQUID`, `asset_class="crypto"`); long and short.
  No spot order is ever sent, so out-of-class fills stay at zero.
- **Signal:** EMA(12) vs EMA(48) on Hyperliquid public 1h candles,
  tanh-scaled by trend strength and cut hard when the 24h return disagrees.
  A dead zone around zero keeps the desk flat instead of paying fees to churn.
- **Sizing:** at most 6% of equity per symbol and 18% gross, scaled down
  when 48h realized volatility rises above its calm baseline. One order adds
  at most 2.5% of equity, far under the venue's 25% cap and 5x leverage cap.
- **Turnover control:** 15-minute cycles, but a rebalance only trades when
  the target differs from the position by at least $400; sign flips close
  first and re-enter on the next cycle.
- **Risk guards:** no new adds at −0.4% from the $100k start, full flatten
  at −0.8%, and a scheduled flatten on 2027-01-02T20:00Z to lock P&L before
  the deadline.
- **Tagging:** every race order carries `client_order_id = mf1.<commit8>.<n>`
  with a persistent counter (state file, gitignored), so restarts never
  reuse an id.

## Layout

- `PREDICTED.json` — bind-by-receipt for the fresh predicted.gg agent (root).
- `main.py` — sandbox entrypoint; it only copies `PREDICTED.json` to
  `/output/PREDICTED.json` (no network, no secrets in the sandbox).
- `bot.py` — the live bot described above (Python 3.13, stdlib only).
- `bind.py` — bind-by-receipt helper.

## Run the live bot

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py
```

Keys come from the local environment only and are never committed.
