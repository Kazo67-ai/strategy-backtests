# Briefing: Polymarket market maker for a ~€100 bankroll (state as of 2026-10-29 ~02:00 UTC)

## The user and the goal
- Bankroll about €100 (~$110). Lives outside the EU (country not specified). Credit-constrained: keep work efficient.
- Goal: average about $2/day net, consistently, long term; $10/day would be a bonus. Wants every way a *maker* can make money on Polymarket, including tricks not yet checked.
- Source video (youtube CTUqmUHvd2Y), user-provided summary:
  - makers earned ~$11.8k vs ~$3.2k for skilled pickers over 2 years; the top 0.1% make markets ~half the time and average 2,300+ trades/day (automation);
  - the creators had Claude build a two-sided maker bot for US-city weather markets, using forecast models for fair value, with $103;
  - results: +$13 day 1, +$22 day 2, then four losing days, −$21.50 after one week;
  - takeaways: "a bot is only as smart as its strategy"; institutions have better infrastructure, capital and network.

## Environment facts
- This is a cloud container. Its IP is US/OH and `polymarket.com/api/geoblock` says blocked=true: **never post orders, approvals or transactions from here**.
  - Logged-in read-only calls and heartbeats do work from here; this was tested with a throwaway key.
- Allowed hosts: polymarket.com, clob., gamma-api., data-api., ws-subscriptions-clob., relayer-v2., docs.polymarket.com, polygon.drpc.org.
  - help.polymarket.com is NOT allowed.
  - Web search works.
- Repo: /home/user/strategy-backtests, branch `claude/serene-goldberg-h7f9yz`, PR Kazo67-ai/strategy-backtests#1. Latest merged commit is 1146099 or later.
- Python venv with the SDK: /tmp/claude-0/-home-user-strategy-backtests/c7c414a5-42ee-519e-b7d9-98517ee5c09a/scratchpad/venv/bin/python.
  - Official SDK `polymarket-client` 0.14.0 (import `polymarket`). Unpacked source: .../scratchpad/pkgs/pmc/polymarket/.
  - The old py-clob-client and py-clob-client-v2 are deprecated.
- Git identity for commits: Claude <noreply@anthropic.com>. Never push.

## The bot (package `pmm`)
- rewards.py: official scoring, adjusted mid, competition and share estimate (share capped at 50% for uncontested markets).
- quoting.py: two-sided quotes with cash only (BUY YES at the bid, BUY NO at 1−ask). Held shares are offered back first. Inventory skew; budget fitting.
- selector.py: scans reward markets, prices each against its live book, ranks by net $/day per $ locked. `attach_costs` adds measured trading costs for the top candidates.
- costs.py: fixed costs, rebates, capital cost, and adverse selection replayed on real trades.
- exchange.py:
  - LiveExchange (SDK): post-only orders, heartbeat dead-man switch, gasless merges.
  - PaperExchange: real books plus fills from real trade prints (fills.py).
- bot.py:
  - quote loop every 10 s;
  - WebSocket guard: on a jump it cancels immediately and requotes next pass; the cooldown only comes from the volatility check;
  - volatility cooldown, blackouts, exposure caps, daily loss limit;
  - merges every 10 min; adopts leftover positions after a restart; journal.
- report.py (markouts), sim.py (price and trade replay), research/collect.py + study.py (the strategy agent's real-data study).
- CLI: check, scan, costs, run [--live], report [--paper], sim, setup-approvals, cancel-all, merge.
- Defaults:
  - band_fraction 0.6;
  - size = the reward min size;
  - reserve 20%;
  - max_markets 2;
  - max_inventory $30 per market, $60 total;
  - excluded keywords: up or down, bitcoin, ethereum, solana, xrp, vs., o/u, spread:;
  - min_hours_to_end 72; max 24h move 10c;
  - minimum expected reward $1/day.

## Confirmed facts from real-server testing
### Reward rules (docs.polymarket.com/programs/liquidity-rewards)
- Per order: S = ((v−s)/v)^2 · b, where v is the max spread in cents and s is the distance from the size-cutoff-adjusted mid.
- Q_one = bids on m + asks on m'; Q_two = asks on m + bids on m'.
- Q_min = max(min(Q1,Q2), max(Q1,Q2)/3) when the mid is in [0.10, 0.90]; outside that range only two-sided quotes score.
- Each order must meet the min size and be inside the max spread.
- Sampling: once per minute at a random offset, normalised per sample. One UTC day per epoch; paid at midnight UTC.
- Minimum payout is $1; the docs don't say whether that is per market or per day.
- Not documented: per-maker caps, the definition of the adjusted mid, and the value of b.

### Reward market landscape
- About 10,500 reward markets; pagination works at roughly 2.6 s per 500.
- Max spread is in cents, mostly 4.5, 6.5 or 5.5 (range 2.5–8.5).
- Min size: 20 (70% of markets), 30, 50, 100, 200, up to 1000.
- Pools range from $1 to $3,000/day; the median is $5/day.
- One reward config per market; all pay in USDC.e (0x2791…4174). Reward configs end on 2500-12-31 (open-ended).
- All markets are v1 CTF; no V2 position ids.
- Collateral for trading is pUSD (0xC011…).
- Tick sizes are 0.01 or 0.001; the minimum order is 5 shares.
- The YES book is unified (NO bids mirror YES asks).
- Book requests accept up to 500 ids.
- 1-minute price history only reaches back about 7.4 days.

### market_competitiveness
- Correlates 0.92–0.94 with our in-band score estimate, but its units are unclear and the ratio isn't stable.
- About 0 means nobody is in the band. It may be time-averaged or lagged.

### Fees and rebates
- Our orders are post-only, so we pay $0 in taker fees.
- Top 150 reward markets: 67 have no fee schedule, 74 have rate 0, 7 have 0.03 with a 15% rebate (sports-style, 1 s taker delay), 1 has 0.05/15% and 1 has 0.04/25%.
- Rebates are negligible at our size.
- Fixed costs come to about $0.03/day (assumed $1 deposit, $1 withdrawal and 0.5% FX over 90 days). Merges and approvals are $0 through the gasless relayer.

### "$200/day for $18" markets
- These are new pools (start 2026-10-28) where nobody quotes inside the band: e.g. bid 0.45 / ask 0.65 against a 6.5c band.
- A lone maker really does get the whole pool while alone. It doesn't last, and it is risky because we'd become the market in a 20c-wide book.

### Adverse selection on the real trade tape (1h markouts, pessimistic fill rule)
| Market type | Trading P&L |
|---|---|
| AI-model "released by / debut" | −$37 to −$280/day (toxic, net negative even against $200 pools) |
| Busy weather (Hong Kong) | −$6.2/day |
| Moving politics | −$5.8/day |
| Calm weather | −$0.2 to −$1.6/day |
| Slow macro (Fed hike-pause-hike) | +$0.4/day |
| Busy Fed market (7h of data only) | +$5.7/day |
- Quoting further out lowers losses but also lowers the reward score.

### Strategy backtest
- Data: 15 markets, 7 days, 2,031 real taker trades.
- Trading P&L per market-day by band_fraction: 0.2: −3.00; 0.4: −2.03; 0.6: −1.02; 0.8: −0.62. That is why the default is now 0.6.
- Size multiplier 1.5 adds losses.
- Reward income in contested markets: $0.01–3.62/day per market.
- Needed for $2/day net: about $1.6–2.1 gross reward per market in slow macro, $2.2–3.7 in calm weather, about $8 in busy weather or moving politics.

### WebSocket
- Works through the proxy: about 56 events/s across 2 markets, and price_change events carry best bid/ask.

### Open questions
- O2: is the $1 minimum per market or per day?
- O6: fair-value override.
- O7: automated event calendar.
- O8: neg-risk multi-outcome events.
- O9: rebates and sponsored pools in ranking.
- Calibrating the 50% cap against real payouts.
- Time-of-day competition patterns.
- Whether the CLOB locks collateral separately for BUY YES and BUY NO in the same market or nets them.

## In progress elsewhere
- Strategy agent:
  - extended real-data testing (live paper test, 30+ markets, grids, category breakdown);
  - weather forecast-release timing;
  - a ranked list of the best current maker markets, with the criteria encoded in the selector.
- After that: a docs update pass covering GUIDE.md and STRATEGY.md.
