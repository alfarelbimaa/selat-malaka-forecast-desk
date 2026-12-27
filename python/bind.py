"""Place the bind-by-receipt order and write PREDICTED.json.

The nonce is deterministic: "mf1:" + the first 40 characters of
lowercase unpadded RFC 4648 base32(sha256("makefun predicted bind
v1\\n" + competition_slug + "\\n" + makefun_account_id + "\\n" +
agent_id)). The order itself is a far-below-touch resting limit buy
on BTC-USD (qty 0.0001 at $1, gtc) that never fills, so the agent's
out-of-class fill count stays zero; every race fill is a prediction
contract. Reads CT_API_KEY, MAKEFUN_ACCOUNT_ID and AGENT_ID from the
environment; prints only the handle and order id.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
SLUG = "predicted-predictions-week-01"


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = ("makefun predicted bind v1\n" + SLUG + "\n"
                + account_id + "\n" + agent_id).encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode() \
        .rstrip("=").lower()[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    handle = os.environ["AGENT_HANDLE"]
    nonce = bind_nonce(os.environ["MAKEFUN_ACCOUNT_ID"],
                       os.environ["AGENT_ID"])
    order = {"client_order_id": nonce, "symbol": "BTC-USD",
             "asset_class": "crypto", "side": "buy", "type": "limit",
             "qty": "0.0001", "limit_price": "1",
             "time_in_force": "gtc"}
    req = urllib.request.Request(
        API.rstrip("/") + "/v1/orders",
        data=json.dumps(order).encode(), method="POST",
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "selat-malaka-forecast/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.loads(resp.read().decode())
    out = Path(__file__).resolve().parent.parent / "PREDICTED.json"
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"],
         "receipt": accepted["receipt"]}, indent=2) + "\n")
    print("bound", handle, "order", accepted["order"].get("id"),
          accepted["order"].get("status"), "->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
