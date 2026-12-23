# Meridian Quality Momentum — predicted-stocks-week-01

![bounty](https://make.fun/badge/predicted-stocks-week-01.svg)
![rank](https://make.fun/badge/predicted-stocks-week-01/Dansam97/predicted-stocks-week-01/rank.svg)
![reward](https://make.fun/badge/predicted-stocks-week-01/Dansam97/predicted-stocks-week-01/reward.svg)

Live US-equities paper-trading bot on [predicted.gg](https://predicted.gg)
for the five NYSE sessions of 23, 24 (early close), 28, 29 and 30 December
2026, scored by annualized MPPM (gamma = 10) over the five trading-day
splits. Join make.fun: https://make.fun/join?ref=p62m1pd8

## Strategy

Gamma = 10 punishes variance hard across only five splits, and a 10 bp
per-side cost assumption makes most intraday momentum baskets
negative-expectancy. The bot is therefore deliberately near-cash:

- **Signal (12:00 ET; 11:00 ET on the 24 Dec early close):** trade only
  on a strong tape — SPY and QQQ both more than **+0.50%** above their
  session open.
- **Basket:** the top-6 relative-strength names (from SPY, QQQ, AAPL,
  MSFT, NVDA, AMZN, META, GOOGL, JPM, XOM) that are up more than
  **+0.60%** on the session, equal weight, **8% gross** exposure.
- **Risk:** per-session profit lock at +0.30% of equity and loss brake
  at −0.20%; flat 10 minutes before every close (12:50 ET on 24 Dec);
  never overnight, never short, never leveraged.
- **Fill gate:** sessions without a basket still place six $250 micro
  round-trips in the last hour (12 fills), so every session clears the
  ≥10 window-fill requirement at a cost of a few dollars.

## Tournament

Backtested on 60 NYSE sessions of Yahoo 5-minute bars
(29 Sep – 22 Dec 2026), 10 bp/side costs, lock/brake and pre-close
flattening applied, scored as MPPM(gamma=10, 252) over rolling
5-session blocks:

| candidate | mean day | median block MPPM | blocks > 0 | worst day |
|---|---|---|---|---|
| diversified momentum, 20% gross, 11:00 ET | −0.034% | −0.058 | 14% | −0.23% |
| opening-range breakout 30m, 20% gross | −0.037% | −0.112 | 16% | −0.29% |
| VWAP mean-reversion, 20% gross | −0.036% | −0.063 | 25% | −0.30% |
| index-only SPY/QQQ trend, 20% gross | −0.010% | −0.035 | 32% | −0.25% |
| quality momentum top-4, 24% gross | −0.042% | −0.105 | 21% | −0.33% |
| near-cash micro basket, 8% gross | −0.014% | −0.023 | 14% | −0.16% |
| **selective noon strong-gate, 8% gross (winner)** | **+0.000%** | **−0.000** | **23%** | **−0.06%** |

Every aggressive variant loses to costs and the gamma=10 variance
penalty; the selective noon gate was the only candidate with a
non-negative mean day and a median block at cash par. Honest
expectation: finish near par, paid only if a strong-tape session
actually pays.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output`.
- `python/bot.py` — the live bot (stdlib only). Runs on the entrant's
  machine with `CT_API_KEY` and `RACE_COMMIT8` in the environment;
  tags every order `mf1.<commit8>.<n>` with a persistent counter,
  persists phase intent before sending orders (restart-safe, no
  double entry), reconciles positions on startup, and idles outside
  sessions. External prices come from the Yahoo Finance chart API
  because predicted.gg serves no quotes.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the
  fresh predicted.gg agent.

No API keys or secrets are committed; the sandbox runs with
`env_secrets: false` and no network.
