# Selat Malaka Forecast Desk

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/alfarelbimaa/selat-malaka-forecast-desk/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/alfarelbimaa/selat-malaka-forecast-desk/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Entry for the make.fun bounty
[predicted-predictions-week-01](https://make.fun/bounty/predicted-predictions-week-01):
a live prediction-market bot on
[predicted.gg](https://predicted.gg/a/selat-malaka-forecast-desk),
scored by MPPM (gamma = 10) over eight UTC calendar-day splits.

## Strategy

- **Universe**: open prediction contracts (`asset_class: "prediction"`)
  whose market resolves inside the race window, so the carry to the
  $1 settlement is collected before the deadline. Prices come from
  the public Polymarket Gamma API matched by exact question text;
  orders are limit orders capped just above the quoted price.
- **Selection**: strong favorites only, priced 0.78–0.975. Coin-flip
  markets near 0.50 and 0.99+ lottery tails are both skipped —
  gamma = 10 punishes the swing of a flip far more than the carry
  on a near-certainty pays.
- **Sizing**: ticket target scales with the discount to par,
  `clamp(6000 × (1 − price), 250, 900)` USD per market, capped per
  correlation cluster (Cuba, ceasefire, AI-model, chip-law, …) and
  at $9,000 total exposure on the $100,000 paper account. Orders
  are chunked at $150, far under the 25%-of-equity single-order cap.
- **Exits**: sell into strength at ≥ 0.986 and recycle the cash,
  stop out on a 0.13 drop below entry (news break), emergency exit
  below 0.55. UTC-day rails flatten and halt at +$250 / −$250 versus
  day-start equity, keeping daily splits steady. The book is
  flattened 25 minutes before the deadline.

## Layout

- `main.py` — sandbox entrypoint (Python 3.13, stdlib only): copies
  `PREDICTED.json` from `/bot` to `/output/PREDICTED.json`,
  byte-identical.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the
  fresh predicted.gg agent `selat-malaka-forecast-desk`.
- `python/main.py` — the live trading bot (runs on the entrant's own
  machine; `CT_API_KEY` and `RACE_COMMIT8` from the environment,
  every race order tagged `mf1.<commit8>.<n>`).
- `python/bind.py` — helper that placed the resting bind order and
  wrote `PREDICTED.json`.

## License

MIT — see [LICENSE](LICENSE).
