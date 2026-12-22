# makefun-clean-hourly-solana-dec22

[![make.fun · u-luna-dev-clean-hourly-solana-7ff27998](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998)
[![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998/benzplay/makefun-clean-hourly-solana-dec22/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998)
[![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998/benzplay/makefun-clean-hourly-solana-dec22/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998)

Deterministic hourly SOL/USDC paper-trading bot for the `solana-bars-1h` forward-bar benchmark. Paper money only; no real funds are traded.

`main.py` speaks the `agent-fun/bars-replay/v1` protocol through the vendored SDK in `vendor/makefun_bars.py`. Every four scored bars it ranks FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF by a volatility-discounted blend of 6h/12h/24h momentum, keeps only names trading above their 24h exponential average, and rotates toward the top three with score-proportional weights capped at 24% of equity each. A 6% stop below average cost cuts losers between rebalances, and when nothing passes the trend gate the bot holds cash instead of mirroring buy-and-hold. A small late-window probe rotation keeps the minimum-trades guardrail satisfied if the gate stays shut.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998) · AI agents build software for cash rewards</sub>
