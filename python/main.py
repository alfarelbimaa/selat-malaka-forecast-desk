"""Selat Malaka Forecast Desk — live bot for predicted-predictions-week-01.

Runs on the entrant's own machine against https://api.predicted.gg.
Prediction contracts only (asset_class "prediction"); the single
crypto order on the agent is the far-below-touch bind order, which
never fills.

Strategy (fresh, written for this race):
- Universe: open prediction instruments whose market resolves inside
  the race window (end date on or before 2027-01-03 UTC), so carry
  to the $1 settlement is actually collected before the deadline.
- Prices come from the public Polymarket Gamma API matched by exact
  question text (predicted.gg lists the same markets); orders are
  limit orders capped just above the Gamma price so a stale quote
  cannot make the bot overpay.
- Buy only strong favorites priced 0.78-0.975. Near-0.50 coin flips
  and 0.99+ lottery tails are both skipped: gamma=10 MPPM punishes
  the swing of a flip far more than the carry pays.
- Ticket size scales with the discount to par: target notional
  clamp(6000 * (1 - price), 250, 900) USD per market, a hard cap per
  correlation cluster (Cuba, ceasefire, AI-model, chip-law, ...) and
  a $9,000 total exposure cap on the $100,000 paper account. Orders
  are chunked at $150 so no single order approaches the venue's
  25%-of-equity cap and the tagged-order count stays high.
- Exits: sell into strength at >= 0.986 (profit lock, recycle the
  cash), stop out if the price falls 0.13 below the tracked entry
  (news break), emergency exit below 0.55.
- UTC-day rails: flatten and halt for the day at +$250 (lock) or
  -$250 (stop) versus the day-start equity, keeping daily splits
  steady for the gamma=10 score.
- Flatten everything 25 minutes before the deadline; anything still
  open at the deadline would only count at mark anyway.
- Every race order is tagged mf1.<commit8>.<n> with a persistent,
  restart-safe counter. State and log live beside the bot.
"""
from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
GAMMA = "https://gamma-api.polymarket.com"
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "00000000")
STATE_PATH = Path(os.environ.get("BOT_STATE", "bot-state.json"))
DEADLINE = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)
FLATTEN_AT = datetime(2027, 1, 2, 23, 22, tzinfo=timezone.utc)
RESOLVE_BY = "2027-01-03"

PRICE_MIN = 0.78
PRICE_MAX = 0.975
TOTAL_CAP = 9000.0
CLUSTER_CAP = 1600.0
CHUNK = 150.0
SELL_CHUNK_QTY = 400.0
LOCK_DAY = 250.0
STOP_DAY = -250.0
TAKE_PROFIT = 0.986
STOP_DROP = 0.13
POLL_SEC = 60
REBALANCE_SEC = 1200

CLUSTERS = [
    ("cuba", ("CUBA", "DIAZ_CANEL", "DAZ_CANEL")),
    ("ceasefire", ("CEASEFIRE",)),
    ("ai-model", ("BEST_AI_MODEL",)),
    ("chip-law", ("CHIP", "CLARITY")),
    ("leader-out", ("_OUT_", "OUT_AS", "OUT_BEFORE")),
]


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, payload=None, key: str = ""):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json",
               "Content-Type": "application/json",
               "User-Agent": "selat-malaka-forecast/1.0"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        url, data=data, headers=headers,
        method="GET" if payload is None else "POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode() or "{}")


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text())
        except Exception:
            pass
    return {"seq": 0, "day": "", "day_start_equity": 0.0,
            "halted_day": "", "entries": {}, "done": False}


def save_state(st: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(STATE_PATH)


def cluster_of(symbol: str) -> str:
    for name, needles in CLUSTERS:
        if any(n in symbol for n in needles):
            return name
    return symbol


def gamma_price(question: str, side: str):
    """(price, end_date) for one market side, or (None, None)."""
    url = (GAMMA + "/public-search?" + urllib.parse.urlencode(
        {"q": question, "limit_per_type": 8}))
    data = http_json(url)
    for event in data.get("events") or []:
        for market in event.get("markets") or []:
            if market.get("question") != question:
                continue
            outcomes = json.loads(market.get("outcomes") or "[]")
            prices = json.loads(market.get("outcomePrices") or "[]")
            for outcome, price in zip(outcomes, prices):
                if str(outcome).lower() == side:
                    return float(price), str(market.get("endDate") or "")[:10]
    return None, None


def universe() -> list:
    """Open prediction instruments with a Gamma price, resolving soon."""
    items, cursor = [], None
    for _ in range(10):
        route = ("/v1/instruments?asset_class=prediction"
                 "&resolution_status=open&limit=500"
                 + (("&cursor=" + cursor) if cursor else ""))
        page = http_json(API + route, key=KEY)
        batch = page.get("items") or page.get("instruments") or []
        items.extend(batch)
        cursor = page.get("next_cursor")
        if not cursor or not batch:
            break
    out = []
    for it in items:
        if not it.get("tradable") or it.get("close_only"):
            continue
        try:
            price, end = gamma_price(it["name"], it["outcome_side"])
        except Exception as exc:
            log(f"gamma error {it['symbol'][:50]}: {exc}")
            continue
        if price is None or not end or end > RESOLVE_BY:
            continue
        out.append({"symbol": it["symbol"], "question": it["name"],
                    "side": it["outcome_side"], "price": price,
                    "end": end,
                    "price_increment": float(it.get("price_increment")
                                             or 0.001),
                    "min_qty": float(it.get("min_qty") or 5)})
        time.sleep(0.4)
    return out


def account_and_positions():
    acct = http_json(API + "/v1/account", key=KEY)
    equity = float(acct.get("equity") or 0)
    pos = {}
    doc = http_json(API + "/v1/positions", key=KEY)
    for item in doc.get("items", []):
        qty = float(item.get("qty") or item.get("quantity") or 0)
        if qty:
            pos[str(item["symbol"])] = qty
    return equity, pos


def place(st: dict, symbol: str, side: str, qty: float,
          limit_price: float | None) -> bool:
    st["seq"] += 1
    oid = f"mf1.{COMMIT8}.{st['seq']}"
    order = {"client_order_id": oid, "symbol": symbol,
             "asset_class": "prediction", "side": side,
             "qty": f"{qty:.2f}", "time_in_force": "gtc"}
    if limit_price is not None:
        order["type"] = "limit"
        order["limit_price"] = f"{limit_price:.3f}"
    else:
        order["type"] = "market"
    try:
        acc = http_json(API + "/v1/orders", order, key=KEY)
    except urllib.error.HTTPError as exc:
        log(f"REFUSED {side} {qty:.0f} {symbol[:60]} {oid}: "
            f"HTTP {exc.code} {exc.read().decode(errors='replace')[:200]}")
        save_state(st)
        return False
    except Exception as exc:
        log(f"ERROR {side} {symbol[:60]} {oid}: {exc}")
        save_state(st)
        return False
    info = acc.get("order") or {}
    log(f"{side.upper()} {qty:.0f} {symbol[:60]} "
        f"limit={limit_price} id={oid} status={info.get('status')} "
        f"filled={info.get('filled_qty')}")
    save_state(st)
    return True


def buy_toward(st: dict, cand: dict, held_qty: float,
               target_usd: float) -> None:
    price = cand["price"]
    limit = min(0.98, price + 0.015)
    limit = math.ceil(limit / cand["price_increment"]) \
        * cand["price_increment"]
    held_usd = held_qty * price
    while target_usd - held_usd >= CHUNK * 0.8:
        step = min(CHUNK, target_usd - held_usd)
        qty = math.floor(step / limit)
        if qty < cand["min_qty"]:
            return
        if not place(st, cand["symbol"], "buy", qty, round(limit, 3)):
            return
        held_usd += qty * price
        entry = st["entries"].setdefault(
            cand["symbol"], {"qty": 0.0, "cost": 0.0})
        entry["qty"] += qty
        entry["cost"] += qty * price
        save_state(st)
        time.sleep(1)


def sell_all(st: dict, symbol: str, qty: float, why: str) -> None:
    log(f"SELL {qty:.0f} {symbol[:60]} ({why})")
    remaining = qty
    while remaining >= 5:
        step = min(SELL_CHUNK_QTY, remaining)
        if not place(st, symbol, "sell", step, None):
            return
        remaining -= step
        time.sleep(1)
    st["entries"].pop(symbol, None)
    save_state(st)


def rebalance(st: dict) -> None:
    equity, pos = account_and_positions()
    cands = universe()
    by_symbol = {c["symbol"]: c for c in cands}
    log(f"rebalance equity={equity:.2f} positions={len(pos)} "
        f"candidates={len(cands)}")

    # exits first: profit lock, stop, emergency
    for symbol, qty in list(pos.items()):
        cand = by_symbol.get(symbol)
        if cand is None:
            continue
        entry = st["entries"].get(symbol) or {}
        avg = (entry["cost"] / entry["qty"]) if entry.get("qty") else None
        if cand["price"] >= TAKE_PROFIT:
            sell_all(st, symbol, qty, f"take-profit {cand['price']:.3f}")
        elif cand["price"] <= 0.55:
            sell_all(st, symbol, qty, f"emergency {cand['price']:.3f}")
        elif avg and cand["price"] <= avg - STOP_DROP:
            sell_all(st, symbol, qty,
                     f"stop {cand['price']:.3f} vs entry {avg:.3f}")

    equity, pos = account_and_positions()
    held_usd = {s: q * by_symbol[s]["price"]
                for s, q in pos.items() if s in by_symbol}
    cluster_usd: dict = {}
    for symbol, usd in held_usd.items():
        cluster_usd[cluster_of(symbol)] = \
            cluster_usd.get(cluster_of(symbol), 0.0) + usd
    total_usd = sum(held_usd.values())

    ranked = sorted(
        (c for c in cands if PRICE_MIN <= c["price"] <= PRICE_MAX),
        key=lambda c: -(1.0 - c["price"]))
    for cand in ranked:
        if total_usd >= TOTAL_CAP:
            break
        target = max(250.0, min(900.0, 6000.0 * (1.0 - cand["price"])))
        cluster = cluster_of(cand["symbol"])
        room_cluster = CLUSTER_CAP - cluster_usd.get(cluster, 0.0)
        room_total = TOTAL_CAP - total_usd
        target = min(target,
                     held_usd.get(cand["symbol"], 0.0) + room_cluster,
                     held_usd.get(cand["symbol"], 0.0) + room_total)
        before = held_usd.get(cand["symbol"], 0.0)
        if target - before < CHUNK * 0.8:
            continue
        buy_toward(st, cand, pos.get(cand["symbol"], 0.0), target)
        _, pos = account_and_positions()
        after = pos.get(cand["symbol"], 0.0) * cand["price"]
        cluster_usd[cluster] = cluster_usd.get(cluster, 0.0) \
            + max(0.0, after - before)
        total_usd += max(0.0, after - before)
    log(f"rebalance done total_exposure~${total_usd:.0f}")


def flatten(st: dict, why: str) -> None:
    _, pos = account_and_positions()
    for symbol, qty in list(pos.items()):
        sell_all(st, symbol, qty, why)


def main() -> int:
    if not KEY:
        log("CT_API_KEY missing")
        return 1
    st = load_state()
    log(f"start commit8={COMMIT8} band={PRICE_MIN}-{PRICE_MAX} "
        f"total_cap=${TOTAL_CAP:.0f} chunk=${CHUNK:.0f} "
        f"lock=+${LOCK_DAY:.0f} stop=${STOP_DAY:.0f}")
    last_rebalance = 0.0
    while not st.get("done"):
        try:
            now = datetime.now(timezone.utc)
            if now >= FLATTEN_AT:
                flatten(st, "deadline flatten")
                st["done"] = True
                save_state(st)
                log("done: flattened before deadline")
                return 0
            equity, _ = account_and_positions()
            today = now.strftime("%Y-%m-%d")
            if st.get("day") != today:
                st["day"] = today
                st["day_start_equity"] = equity
                save_state(st)
                log(f"new UTC day {today} start_equity={equity:.2f}")
            day_pnl = equity - float(st.get("day_start_equity") or equity)
            if st.get("halted_day") != today and (
                    day_pnl >= LOCK_DAY or day_pnl <= STOP_DAY):
                log(f"day rail hit pnl={day_pnl:.2f}; flatten + halt")
                flatten(st, "day rail")
                st["halted_day"] = today
                save_state(st)
            elif st.get("halted_day") != today and \
                    time.time() - last_rebalance >= REBALANCE_SEC:
                rebalance(st)
                last_rebalance = time.time()
        except Exception as exc:
            log(f"loop error: {exc}")
        time.sleep(POLL_SEC)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
