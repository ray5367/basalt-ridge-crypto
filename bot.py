#!/usr/bin/env python3
"""Basalt Ridge Crypto: a low-variance spot basket for predicted.gg.

MPPM(gamma=10) marks down daily swings hard, so this desk keeps gross
exposure near nine percent of the paper account, spreads it over the
calmest up-trending majors, and banks or stops each UTC day inside a
narrow band instead of letting one session decide the week.
"""
import json
import math
import os
import sys
import time
import urllib.request

API = "https://api.predicted.gg"
KRAKEN = "https://api.kraken.com/0/public"

# predicted.gg spot symbol -> Kraken pair for public daily candles
UNIVERSE = {
    "BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD",
    "XRP-USD": "XRPUSD", "DOGE-USD": "DOGEUSD", "ADA-USD": "ADAUSD",
    "LINK-USD": "LINKUSD", "AVAX-USD": "AVAXUSD", "LTC-USD": "LTCUSD",
    "DOT-USD": "DOTUSD", "NEAR-USD": "NEARUSD", "UNI-USD": "UNIUSD",
}

GROSS_TARGET = 9000.0        # dollars of spot held at full deployment
NAME_CAP = 1500.0            # hard ceiling for any single coin
MIN_TICKET = 220.0           # skip dust orders below this notional
MAX_NAMES = 10
DAY_BANK = 0.0025            # +0.25% on the UTC day: take half off
DAY_STOP = -0.0020           # -0.20% on the UTC day: cut half
NAME_STOP = -0.055           # per-coin loss exit versus average cost
NAME_TAKE = 0.085            # per-coin profit exit versus average cost
EQUITY_FLOOR = 98500.0       # kill switch: flatten everything below this
DRIFT_BAND = 0.38            # rebalance only past this fraction of target


def http_json(url, key=None, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json", "User-Agent": "basalt-ridge/1.0"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method="POST" if body else "GET")
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode())
        except Exception as exc:  # transient venue/network trouble: retry
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


class Desk:
    def __init__(self):
        secret_path = os.environ["PREDICTED_SECRET_FILE"]
        with open(secret_path) as fh:
            self.key = json.load(fh)["api_key"]
        self.commit8 = os.environ["RACE_COMMIT8"]
        self.state_path = os.environ.get("STATE_FILE", "state.json")
        self.state = {"seq": 0, "day": None, "day_start_equity": None,
                      "banked_day": None}
        if os.path.exists(self.state_path):
            with open(self.state_path) as fh:
                self.state.update(json.load(fh))

    def save(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=1)
        os.replace(tmp, self.state_path)

    def call(self, method, path, payload=None):
        if method == "GET":
            return http_json(API + path, self.key)
        return http_json(API + path, self.key, payload or {})

    def account(self):
        return self.call("GET", "/v1/account")

    def equity(self):
        return float(self.account()["equity"])

    def positions(self):
        raw = self.call("GET", "/v1/positions")
        if isinstance(raw, dict):
            rows = raw.get("items") or raw.get("positions") or []
        else:
            rows = raw
        held = {}
        for row in rows:
            qty = float(row.get("qty", row.get("quantity", 0)) or 0)
            if qty:
                held[row["symbol"]] = {
                    "qty": qty,
                    "avg": float(row.get("avg_price", row.get("average_price", 0)) or 0),
                }
        return held

    def order(self, symbol, side, qty, reference_price=None):
        # Venue caps one opening order at 25% of equity; stay far inside
        # it and refuse anything that smells like a sizing bug.
        if reference_price and qty * reference_price > 0.04 * 100000:
            raise ValueError(f"oversized order {symbol} {qty} x {reference_price}")
        if qty <= 0:
            raise ValueError("non-positive qty")
        self.state["seq"] += 1
        tag = f"mf1.{self.commit8}.{self.state['seq']}"
        self.save()
        body = {"client_order_id": tag, "symbol": symbol,
                "asset_class": "crypto", "side": side,
                "qty": f"{qty:.8f}".rstrip("0").rstrip("."),
                "type": "market", "time_in_force": "gtc"}
        try:
            result = self.call("POST", "/v1/orders", body)
        except Exception:
            # A timeout may still have landed; the tag is idempotent, so
            # look the order up before believing it failed.
            found = self.call("GET", f"/v1/orders?client_order_id={tag}")
            if isinstance(found, dict):
                rows = found.get("items") or found.get("orders") or []
            else:
                rows = found
            if not rows:
                raise
            result = rows[0]
        print(tag, side, symbol, body["qty"], "->",
              json.dumps(result)[:220], flush=True)
        return result


def daily_closes(pair):
    data = http_json(f"{KRAKEN}/OHLC?pair={pair}&interval=1440")
    series = next(iter(data["result"].values()))
    return [float(candle[4]) for candle in series]


def coin_signal(closes):
    """Trend strength per unit of realised volatility; None if unusable."""
    if len(closes) < 22 or closes[-1] <= 0:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    recent = rets[-14:]
    mean = sum(recent) / len(recent)
    vol = math.sqrt(sum((r - mean) ** 2 for r in recent) / len(recent))
    if vol <= 0:
        return None
    week = closes[-1] / closes[-8] - 1.0
    month = closes[-1] / closes[-22] - 1.0
    day = closes[-1] / closes[-2] - 1.0
    score = (0.55 * week + 0.30 * month + 0.15 * day) / (vol * math.sqrt(7))
    return {"price": closes[-1], "vol": vol, "week": week,
            "month": month, "score": score}


def regime_scale(signals):
    """Shrink gross when the whole board is jumping around.

    Median daily volatility above roughly three percent halves the
    book; above five percent it quarters. Calm boards trade full size.
    """
    vols = sorted(s["vol"] for s in signals.values() if s)
    if not vols:
        return 0.0
    median = vols[len(vols) // 2]
    if median > 0.05:
        return 0.25
    if median > 0.03:
        return 0.5
    if median > 0.022:
        return 0.75
    return 1.0


def build_basket(signals, gross=GROSS_TARGET):
    """Long-only inverse-vol basket of the strongest calm uptrends."""
    gross = gross * regime_scale(signals)
    ranked = sorted(
        ((sym, s) for sym, s in signals.items()
         if s and s["score"] > 0 and s["week"] > -0.01),
        key=lambda item: item[1]["score"], reverse=True)[:MAX_NAMES]
    if not ranked:
        return {}
    weights = {sym: 1.0 / s["vol"] for sym, s in ranked}
    total = sum(weights.values())
    basket = {}
    for sym, s in ranked:
        dollars = min(NAME_CAP, gross * weights[sym] / total)
        if dollars >= MIN_TICKET:
            basket[sym] = dollars
    return basket


def survey():
    signals = {}
    for symbol, pair in UNIVERSE.items():
        try:
            signals[symbol] = coin_signal(daily_closes(pair))
        except Exception as exc:
            print("signal skip", symbol, exc, flush=True)
            signals[symbol] = None
    return signals


def flatten(desk, held, prices, fraction=1.0):
    for symbol, pos in sorted(held.items()):
        qty = pos["qty"] * fraction
        if qty * prices.get(symbol, 0) < 25:
            continue
        desk.order(symbol, "sell", qty, prices.get(symbol))


def enter(desk):
    signals = survey()
    basket = build_basket(signals)
    held = desk.positions()
    prices = {s: sig["price"] for s, sig in signals.items() if sig}
    print("basket", {k: round(v) for k, v in basket.items()},
          "equity", desk.equity(), flush=True)
    for symbol, dollars in sorted(basket.items()):
        already = held.get(symbol, {}).get("qty", 0) * prices[symbol]
        add = dollars - already
        if add >= MIN_TICKET:
            desk.order(symbol, "buy", add / prices[symbol], prices[symbol])
    desk.state["day"] = time.strftime("%Y-%m-%d", time.gmtime())
    desk.state["day_start_equity"] = desk.equity()
    desk.save()
    print("after enter equity", desk.equity(), "held", desk.positions())


def manage(desk):
    equity = desk.equity()
    held = desk.positions()
    signals = survey()
    prices = {s: sig["price"] for s, sig in signals.items() if sig}
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if desk.state.get("day") != today:
        desk.state["day"] = today
        desk.state["day_start_equity"] = equity
        desk.save()
    start = desk.state.get("day_start_equity") or equity
    day_ret = equity / start - 1.0
    gross = sum(p["qty"] * prices.get(s, 0) for s, p in held.items())
    print(f"manage equity {equity:.2f} day {day_ret:+.4%} gross {gross:.0f} "
          f"names {len(held)}", flush=True)

    if equity < EQUITY_FLOOR:
        print("kill switch: flattening", flush=True)
        flatten(desk, held, prices)
        return
    if held and day_ret >= DAY_BANK and desk.state.get("banked_day") != today:
        print("banking half the day gain", flush=True)
        flatten(desk, held, prices, fraction=0.5)
        desk.state["banked_day"] = today
        desk.save()
        return
    if held and day_ret <= DAY_STOP and desk.state.get("banked_day") != today:
        print("day stop: cutting half", flush=True)
        flatten(desk, held, prices, fraction=0.5)
        desk.state["banked_day"] = today
        desk.save()
        return

    # Per-coin exits first, then drift rebalancing toward a fresh basket.
    for symbol, pos in sorted(held.items()):
        price = prices.get(symbol)
        if not price or not pos["avg"]:
            continue
        move = price / pos["avg"] - 1.0
        sig = signals.get(symbol)
        trend_dead = sig is None or sig["score"] <= -0.35
        if move <= NAME_STOP or move >= NAME_TAKE or trend_dead:
            print("exit", symbol, f"{move:+.2%}", flush=True)
            desk.order(symbol, "sell", pos["qty"], price)
    held = desk.positions()
    basket = build_basket(signals)
    for symbol, dollars in sorted(basket.items()):
        have = held.get(symbol, {}).get("qty", 0) * prices[symbol]
        gap = dollars - have
        if gap >= MIN_TICKET and gap > DRIFT_BAND * dollars:
            desk.order(symbol, "buy", gap / prices[symbol], prices[symbol])
        elif gap <= -MIN_TICKET and -gap > DRIFT_BAND * dollars:
            desk.order(symbol, "sell", -gap / prices[symbol], prices[symbol])
    print("after manage equity", desk.equity(), "held", desk.positions())


def status(desk):
    print("account", desk.account())
    print("positions", desk.positions())
    print("state", desk.state)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    desk = Desk()
    {"enter": enter, "manage": manage, "status": status,
     "close": lambda d: flatten(d, d.positions(),
                                {s: sig["price"] for s, sig in survey().items() if sig})
     }[mode](desk)
