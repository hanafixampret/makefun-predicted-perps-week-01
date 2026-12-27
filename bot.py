#!/usr/bin/env python3
"""Arunika Perp Desk — live crypto perps bot for predicted-perps-week-01.

Runs on the entrant's own machine against https://api.predicted.gg (paper).
Scoring is annualized MPPM(gamma=10) over UTC daily splits, which penalizes
variance about five times harder than it rewards mean return, so this desk
trades small, diversified, and only with a confirmed hourly trend:

- Universe: BTC/ETH/SOL/HYPE perpetuals (``<BASE>-PERP.HYPERLIQUID``),
  ``asset_class="crypto"`` on every order; no spot order is ever sent.
- Signal: EMA(12) vs EMA(48) on Coinbase public 1h candles, confirmed by
  24h return sign. Signal strength is tanh-scaled, so weak trends get small
  size and flat markets get (almost) none. Long and short both allowed.
- Sizing: at most 6% of equity per symbol, 18% gross total, further scaled
  down when 48h realized volatility is above its calm baseline. One order
  adds at most 2.5% of equity (well under the 25% venue cap).
- Turnover control: rebalance every 15 minutes but only when the target
  differs from the current position by at least $400, capping fee drag.
- Risk guards: no new adds once equity is 0.4% below the $100k start; full
  flatten at -0.8%; scheduled flatten 2027-01-02T20:00Z, before the
  2027-01-02T23:48Z deadline, to lock P&L into the final splits.
- Tagging: every race order carries ``client_order_id = mf1.<commit8>.<n>``
  with a persistent counter in a gitignored state file, so restarts never
  reuse an id.

Environment: CT_API_KEY (agent key, never committed), RACE_COMMIT8 (first 8
hex chars of the submitted commit). Optional: PREDICTED_API_URL, STATE_PATH,
POLL_SEC, ONCE=1 for a single cycle.
"""
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_PATH = os.environ.get("STATE_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot-state.json"))
POLL_SEC = max(60, int(os.environ.get("POLL_SEC", "900")))
SYMBOLS = ["BTC", "ETH", "SOL", "HYPE"]
QTY_DECIMALS = {"BTC": 5, "ETH": 4, "SOL": 2, "HYPE": 2}
MAX_PER_SYMBOL = 0.06
MAX_GROSS = 0.18
MAX_ORDER_FRAC = 0.025
REBALANCE_MIN_USD = 400.0
START_EQUITY = 100_000.0
NO_ADD_DD = 0.004
FLATTEN_DD = 0.008
FLATTEN_AT = datetime(2027, 1, 2, 20, 0, tzinfo=timezone.utc)
END_AT = datetime(2027, 1, 3, 1, 0, tzinfo=timezone.utc)


def log(msg):
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url, payload=None, headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "arunika-perp-desk/1.0",
                                          **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def api(path, payload=None):
    return http_json(API + path, payload, {"Authorization": f"Bearer {KEY}"})


def load_state():
    try:
        with open(STATE_PATH) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"seq": int(time.time()), "orders": 0}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.replace(tmp, STATE_PATH)


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def signal_and_vol(coin):
    """Return (strength in [-1,1], hourly realized vol, last price).

    Prices come from Coinbase public 1h candles (predicted.gg serves no
    quotes; the spot close tracks the perp mark closely for signal use).
    Coinbase rows are [time, low, high, open, close, volume], newest first.
    """
    candles = http_json(
        f"https://api.exchange.coinbase.com/products/{coin}-USD/candles?granularity=3600")
    closes = [float(c[4]) for c in reversed(candles[:96]) if float(c[4]) > 0]
    if len(closes) < 50:
        return 0.0, 0.0, closes[-1] if closes else 0.0
    fast, slow = ema(closes, 12), ema(closes, 48)
    trend = (fast - slow) / slow
    ret24 = closes[-1] / closes[-25] - 1.0
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 48, len(closes))]
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
    strength = math.tanh(trend / 0.004)
    if strength * ret24 < 0:
        strength *= 0.35  # trend and 24h return disagree: cut size hard
    if abs(trend) < 0.0008:
        strength = 0.0  # dead zone: do not pay fees to churn
    return strength, vol, closes[-1]


def fmt_qty(coin, qty):
    dec = QTY_DECIMALS[coin]
    scale = 10 ** dec
    floored = math.floor(abs(qty) * scale) / scale
    return f"{floored:.{dec}f}"


def place(state, coin, side, notional_usd, price, reason):
    qty = fmt_qty(coin, notional_usd / price)
    if float(qty) <= 0:
        return False
    state["seq"] += 1
    cid = f"mf1.{COMMIT8}.{state['seq']}"
    body = {
        "client_order_id": cid,
        "symbol": f"{coin}-PERP.HYPERLIQUID",
        "asset_class": "crypto",
        "side": side,
        "type": "market",
        "qty": qty,
        "time_in_force": "gtc",
    }
    try:
        accepted = api("/v1/orders", body)
    except Exception as err:  # venue refusal: log and move on, never retry blind
        log(f"{coin} {side} refused ({reason}): {err}")
        save_state(state)
        return False
    state["orders"] += 1
    save_state(state)
    order = accepted.get("order", {})
    log(f"{side} {qty} {coin}-PERP (~${notional_usd:,.0f}) {reason} id={cid} status={order.get('status')}")
    return True


def cycle(state):
    account = api("/v1/account")
    equity = float(account.get("equity") or 0)
    if equity <= 0:
        # crypto_perp domain equity fallback
        for dom in account.get("domains", []):
            if dom.get("domain") == "crypto_perp":
                equity = float(dom.get("domain_equity") or 0)
    if equity <= 0:
        log("equity unavailable, skipping cycle")
        return
    positions = {}
    for p in api("/v1/positions").get("items", []):
        positions[str(p.get("symbol"))] = float(p.get("qty") or 0)

    now = datetime.now(timezone.utc)
    flatten = now >= FLATTEN_AT or equity <= START_EQUITY * (1 - FLATTEN_DD)
    no_add = equity <= START_EQUITY * (1 - NO_ADD_DD)

    targets = {}
    prices = {}
    for coin in SYMBOLS:
        try:
            strength, vol, price = signal_and_vol(coin)
        except Exception as err:
            log(f"{coin} signal failed: {err}")
            continue
        if price <= 0:
            continue
        prices[coin] = price
        # Vol scaling: calm baseline hourly vol ~0.35%; halve size at 0.7%+.
        vol_scale = min(1.0, 0.0035 / vol) if vol > 0 else 1.0
        targets[coin] = 0.0 if flatten else equity * MAX_PER_SYMBOL * strength * vol_scale
        log(f"{coin} px={price:.4f} strength={strength:+.2f} vol1h={vol:.4f} target=${targets[coin]:,.0f}")

    gross = sum(abs(v) for v in targets.values())
    cap = equity * MAX_GROSS
    if gross > cap:
        targets = {k: v * cap / gross for k, v in targets.items()}

    for coin, target in targets.items():
        price = prices[coin]
        current = positions.get(f"{coin}-PERP.HYPERLIQUID", 0.0) * price
        delta = target - current
        if abs(delta) < REBALANCE_MIN_USD and not (flatten and abs(current) >= 50):
            continue
        if no_add and not flatten and abs(target) > abs(current) and delta * (1 if target >= 0 else -1) > 0:
            log(f"{coin} add blocked by drawdown guard (equity ${equity:,.0f})")
            continue
        # Slice toward target; a sign flip closes first, adds next cycle.
        if current != 0 and target * current < 0:
            delta = -current
        step = max(-equity * MAX_ORDER_FRAC, min(equity * MAX_ORDER_FRAC, delta))
        place(state, coin, "buy" if step > 0 else "sell", abs(step), price,
              "flatten" if flatten else "rebalance")
    log(f"cycle done equity=${equity:,.2f} orders_total={state['orders']}")


def main():
    if not KEY:
        sys.exit("CT_API_KEY is required")
    if len(COMMIT8) != 8 or any(c not in "0123456789abcdef" for c in COMMIT8):
        sys.exit("RACE_COMMIT8 must be 8 hex chars")
    state = load_state()
    log(f"Arunika Perp Desk starting commit8={COMMIT8} poll={POLL_SEC}s")
    while True:
        try:
            cycle(state)
        except Exception as err:
            log(f"cycle error: {err}")
        if os.environ.get("ONCE") == "1" or datetime.now(timezone.utc) >= END_AT:
            break
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
