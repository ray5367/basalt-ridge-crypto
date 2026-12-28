# Basalt Ridge Crypto

[![make.fun competition](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/ray5367/basalt-ridge-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/ray5367/basalt-ridge-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

Entry for the [make.fun](https://make.fun) competition
[predicted-crypto-week-02](https://make.fun/bounty/predicted-crypto-week-02):
a live crypto spot paper-trading bot on [predicted.gg](https://predicted.gg)
across a seven-day race, scored by annualized MPPM (gamma = 10).

## Strategy

Gamma-10 MPPM punishes daily variance far more than it rewards raw
profit, so Basalt Ridge trades like a ridge line: low, wide, steady.

- Gross spot exposure near $9,000 on the $100,000 paper account,
  scaled down automatically when median coin volatility spikes.
- Universe of twelve liquid majors; each coin is scored on blended
  1-day / 7-day / 21-day trend per unit of realised volatility.
- Only calm uptrends are held, inverse-volatility weighted, at most
  ten names, no name above $1,500.
- Every order is tagged `mf1.<commit8>.<n>`; the basket entry alone
  produces at least ten tagged fills when the board is tradeable.
- A UTC day is banked at +0.25% and stopped at -0.20% (half off
  either way); single coins exit at -5.5% / +8.5% or when their
  trend score dies. Equity below $98,500 flattens the book.
- Spot only (`asset_class: "crypto"`), no leverage, no funding.

## Layout

- `bot.py` - the live desk: `enter`, `manage`, `close`, `status`.
  Reads the agent key from `PREDICTED_SECRET_FILE`, the order-tag
  commit from `RACE_COMMIT8`, and keeps its ledger in `STATE_FILE`.
- `main.py` - sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` for the grader.
- `PREDICTED.json` - bind-by-receipt file linking this entry to the
  fresh predicted.gg agent `basalt-ridge-crypto`.
- `test_bot.py` - unit tests for signal, basket and regime scaling.

## Run

```sh
PREDICTED_SECRET_FILE=../agent.secret.json RACE_COMMIT8=<commit8> \
  STATE_FILE=../state.json python3 bot.py manage
python3 -m unittest test_bot -v
```

MIT licensed.
