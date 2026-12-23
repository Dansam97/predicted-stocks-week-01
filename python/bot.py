"""Meridian Quality Momentum — live bot for predicted-stocks-week-01.

Five NYSE sessions (23, 24-early-close, 28, 29, 30 Dec 2026), scored by
annualized MPPM(gamma=10) over the five trading-day splits. Gamma=10
punishes variance hard, so the tournament winner is deliberately
near-cash: only on a strong midday tape (SPY and QQQ both > +0.50% vs
the session open at 12:00 ET, 11:00 ET on the early-close day) does it
buy the top-6 relative-strength names that are up > +0.60%, at 8% gross
exposure. Per-session profit lock +0.30% / loss brake -0.20% of equity,
flat 10 minutes before every close, never overnight. Sessions without
a basket still secure the fill gate with six $250 micro round-trips
(12 fills) at negligible cost. Every order is tagged mf1.<commit8>.<n>
with a persistent counter; phase intent is persisted before any order
is sent so a restart or a dropped connection can never double-enter.

Secrets come from the environment, never from this repo:
  CT_API_KEY    predicted.gg agent key
  RACE_COMMIT8  first 8 hex chars of the submitted commit
Optional: PREDICTED_API_URL/CT_API_URL, BOT_STATE_FILE, TRADE_SYMBOLS.
Stdlib only. External prices: Yahoo Finance chart API (predicted.gg
serves no quotes).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = (os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL")
       or "https://api.predicted.gg").rstrip("/")
KEY = os.environ["CT_API_KEY"]
COMMIT8 = os.environ["RACE_COMMIT8"].lower()
STATE_FILE = Path(os.environ.get(
    "BOT_STATE_FILE",
    "/home/hatch/workspace/goals/pantauan-bounty-make-fun-harian-masuk-otomatis"
    "/hidden_files/predicted-stocks-week-01/bot_state.json"))
UNIVERSE = [s.strip() for s in os.environ.get(
    "TRADE_SYMBOLS", "SPY,QQQ,AAPL,MSFT,NVDA,AMZN,META,GOOGL,JPM,XOM").split(",") if s.strip()]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"

# (open, close) UTC. 24 Dec closes early 13:00 ET = 18:00Z.
SESSIONS = [
    (datetime(2026, 12, 23, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 24, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 28, 21, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 29, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 29, 21, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 30, 21, 0, tzinfo=timezone.utc)),
]
GROSS = 0.08
GATE_INDEX = 0.0050     # SPY and QQQ both above +0.50% vs open
GATE_NAME = 0.0060      # basket names above +0.60% vs open
TOP_K = 6
LOCK, BRAKE = 0.0030, -0.0020
MICRO_NOTIONAL = 250.0
MICRO_NAMES = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN"]


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def api(method: str, path: str, body: dict | None = None, retries: int = 3) -> tuple[int, dict]:
    """GETs retry on transport errors; order POSTs never blind-retry (a
    dropped response may still have been accepted — reconcile instead)."""
    last: Exception | None = None
    for attempt in range(retries if method == "GET" else 1):
        req = urllib.request.Request(
            API + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
                     "User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode(errors="replace")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"raw": raw[:300]}
        except Exception as exc:  # transport hiccup
            last = exc
            time.sleep(5 * (attempt + 1))
    log(f"api {method} {path} transport failed: {last}")
    return 0, {}


class State:
    def __init__(self) -> None:
        self.data: dict = {"n": 0, "sessions": {}}
        if STATE_FILE.exists():
            try:
                self.data.update(json.loads(STATE_FILE.read_text()))
            except (OSError, json.JSONDecodeError):
                pass

    def save(self) -> None:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        tmp.replace(STATE_FILE)

    def session(self, day: str) -> dict:
        return self.data["sessions"].setdefault(day, {
            "start_equity": None, "signal_done": False, "entered": False,
            "micro_bought": False, "micro_sold": False, "flat_done": False,
            "orders_sent": 0})

    def next_tag(self) -> str:
        self.data["n"] += 1
        self.save()
        return f"mf1.{COMMIT8}.{self.data['n']}"


def equity() -> float | None:
    status, doc = api("GET", "/v1/account")
    if status != 200:
        log(f"account HTTP {status}: {str(doc)[:200]}")
        return None
    for field in ("equity", "balance", "cash"):
        if doc.get(field) is not None:
            return float(doc[field])
    log(f"account shape unknown: {sorted(doc.keys())}")
    return None


def positions() -> dict[str, float] | None:
    status, doc = api("GET", "/v1/positions")
    if status != 200:
        log(f"positions HTTP {status}: {str(doc)[:200]}")
        return None
    out: dict[str, float] = {}
    for item in doc.get("items", doc.get("positions", [])):
        qty = float(item.get("qty") or 0)
        if qty != 0:
            out[str(item["symbol"])] = qty
    return out


def place(state: State, day: str, symbol: str, side: str,
          notional: float | None = None, qty: float | None = None) -> bool:
    body: dict = {"client_order_id": state.next_tag(), "symbol": symbol,
                  "asset_class": "stock", "side": side, "type": "market",
                  "time_in_force": "day"}
    if notional is not None:
        body["notional"] = f"{notional:.2f}"
    if qty is not None:
        body["qty"] = f"{qty:.6f}"
    sess = state.session(day)
    sess["orders_sent"] += 1
    state.save()
    status, doc = api("POST", "/v1/orders", body)
    order = doc.get("order", {}) if isinstance(doc, dict) else {}
    log(f"order {body['client_order_id']} {side} {symbol} "
        f"{'notional=' + body['notional'] if notional else 'qty=' + body.get('qty', '')} "
        f"-> HTTP {status} status={order.get('status')}"
        f"{' ' + str(doc)[:200] if status >= 400 or status == 0 else ''}")
    return status in (200, 201, 202)


def session_returns(open_dt: datetime) -> dict[str, float]:
    """Return vs session open per symbol from Yahoo 5m bars."""
    out: dict[str, float] = {}
    for sym in UNIVERSE:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=5m&range=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                doc = json.load(resp)
            result = doc["chart"]["result"][0]
            stamps = result["timestamp"]
            closes = result["indicators"]["quote"][0]["close"]
            bars = [(t, c) for t, c in zip(stamps, closes)
                    if c and t >= open_dt.timestamp() - 300
                    and datetime.fromtimestamp(t, timezone.utc).date() == open_dt.date()]
            # Stale-feed guard: a delayed/cached chart must not open the
            # gate. Require the newest bar to be at most 15 minutes old;
            # otherwise treat the symbol as missing so the signal retries
            # inside its window instead of trading on old prices.
            fresh = bars and (time.time() - bars[-1][0]) <= 900
            if len(bars) >= 2 and fresh:
                out[sym] = bars[-1][1] / bars[0][1] - 1.0
            elif len(bars) >= 2:
                log(f"feed {sym} stale by {int(time.time() - bars[-1][0])}s; ignoring")
        except Exception as exc:
            log(f"feed {sym} failed: {exc}")
    return out


def flatten(state: State, day: str, reason: str) -> None:
    pos = positions()
    if pos is None:
        log(f"flatten ({reason}): positions unknown, will retry next tick")
        return
    if not pos:
        log(f"flatten ({reason}): already flat")
    for sym, qty in sorted(pos.items()):
        if qty > 0:
            place(state, day, sym, "sell", qty=qty)
        elif qty < 0:
            place(state, day, sym, "buy", qty=abs(qty))
    state.session(day)["flat_done"] = True
    state.save()
    log(f"flatten done ({reason})")


def try_entry(state: State, day: str, open_dt: datetime) -> None:
    sess = state.session(day)
    rets = session_returns(open_dt)
    log("session returns " + " ".join(f"{s}={rets[s]*100:+.2f}%" for s in UNIVERSE if s in rets))
    if "SPY" not in rets or "QQQ" not in rets:
        log("feed incomplete for gate; will retry within signal window")
        return
    sess["signal_done"] = True
    state.save()
    if not (rets["SPY"] > GATE_INDEX and rets["QQQ"] > GATE_INDEX):
        log(f"gate closed: SPY {rets['SPY']*100:+.2f}% QQQ {rets['QQQ']*100:+.2f}% "
            f"(need both > +{GATE_INDEX*100:.2f}%); staying near-cash")
        return
    picks = [s for s in sorted(rets, key=lambda s: -rets[s]) if rets[s] > GATE_NAME][:TOP_K]
    if len(picks) < 3:
        log(f"gate open but only {len(picks)} names > +{GATE_NAME*100:.2f}%; staying near-cash")
        return
    eq = equity() or 100000.0
    per_name = eq * GROSS / len(picks)
    sess["entered"] = True
    state.save()  # intent persisted before first order: never double-enter
    log(f"entering basket {picks} per_name=${per_name:.2f} gross={GROSS:.0%}")
    for sym in picks:
        place(state, day, sym, "buy", notional=per_name)
    time.sleep(20)
    held = [s for s, q in (positions() or {}).items() if q > 0]
    log(f"post-entry positions held={held}")
    if len(held) < TOP_K:
        extras = [s for s in UNIVERSE if s not in held][:TOP_K - len(held)]
        for sym in extras:
            place(state, day, sym, "buy", notional=MICRO_NOTIONAL)
        if extras:
            log(f"topped up micro tranches {extras} for fill count")


def micro_buy(state: State, day: str) -> None:
    sess = state.session(day)
    sess["micro_bought"] = True
    state.save()  # intent first: a dropped connection must not re-buy
    names = [s for s in MICRO_NAMES if s in UNIVERSE]
    log(f"micro round-trip buys {names} ${MICRO_NOTIONAL:.0f} each (fill gate)")
    for sym in names:
        place(state, day, sym, "buy", notional=MICRO_NOTIONAL)


def micro_sell(state: State, day: str) -> None:
    sess = state.session(day)
    pos = positions()
    if pos is None:
        log("micro sell: positions unknown, retry next tick")
        return
    sess["micro_sold"] = True
    state.save()
    for sym in MICRO_NAMES:
        if pos.get(sym, 0) > 0:
            place(state, day, sym, "sell", qty=pos[sym])
    log("micro sells sent")


def run_session_tick(state: State, open_dt: datetime, close_dt: datetime,
                     now: datetime) -> None:
    day = open_dt.date().isoformat()
    sess = state.session(day)
    early = (close_dt - open_dt) < timedelta(hours=5)
    signal_at = open_dt + (timedelta(hours=1, minutes=30) if early else timedelta(hours=2, minutes=30))
    micro_at = close_dt - timedelta(hours=1)
    micro_sell_at = close_dt - timedelta(minutes=30)
    flat_by = close_dt - timedelta(minutes=10)

    if sess["start_equity"] is None:
        eq = equity()
        if eq is not None:
            sess["start_equity"] = eq
            state.save()
            log(f"session {day} start_equity=${eq:.2f} early_close={early}")

    # Profit lock / loss brake while a basket is on.
    if sess["entered"] and not sess["flat_done"] and sess["start_equity"]:
        eq = equity()
        if eq is not None:
            pnl = eq / sess["start_equity"] - 1.0
            if pnl >= LOCK or pnl <= BRAKE:
                log(f"session PnL {pnl*100:+.3f}% hit {'lock' if pnl >= LOCK else 'brake'}")
                flatten(state, day, "lock" if pnl >= LOCK else "brake")
                return

    if not sess["signal_done"] and signal_at <= now < micro_at:
        # Single midday decision; retry only while the feed is incomplete,
        # and only inside a 20-minute window after the signal time.
        if now < signal_at + timedelta(minutes=20):
            try_entry(state, day, open_dt)
        else:
            sess["signal_done"] = True
            state.save()
            log("signal window passed without complete feed; staying near-cash")
        return

    if not sess["entered"] and not sess["micro_bought"] and micro_at <= now < micro_sell_at:
        micro_buy(state, day)
        return

    if sess["micro_bought"] and not sess["micro_sold"] and micro_sell_at <= now < flat_by:
        micro_sell(state, day)
        return

    if not sess["flat_done"] and now >= flat_by:
        flatten(state, day, "pre-close")
        return


def main() -> None:
    state = State()
    log(f"Meridian bot up commit8={COMMIT8} universe={UNIVERSE} counter={state.data['n']}")
    eq = equity()
    pos = positions()
    log(f"reconcile on startup: equity={eq} positions={pos}")
    last_heartbeat = 0.0
    while True:
        now = datetime.now(timezone.utc)
        active = None
        for open_dt, close_dt in SESSIONS:
            if open_dt <= now < close_dt:
                active = (open_dt, close_dt)
                break
        try:
            if active:
                run_session_tick(state, active[0], active[1], now)
                time.sleep(60)
            else:
                nxt = next((o for o, _ in SESSIONS if o > now), None)
                if nxt is None:
                    log("all five sessions done; bot exiting")
                    return
                if time.time() - last_heartbeat > 1800:
                    log(f"waiting; next session opens {nxt.isoformat()} equity={equity()}")
                    last_heartbeat = time.time()
                time.sleep(120)
        except Exception as exc:  # never die on a tick error
            log(f"loop error: {exc!r}")
            time.sleep(60)


if __name__ == "__main__":
    main()
