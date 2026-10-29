# HANDOFF: Polymarket market maker (~€100), state as of 2026-10-29 15:25 UTC

Read this first. It supersedes `research/BRIEFING.md` (written at 02:00 UTC the same day).
Details live in the files linked below.

## 1. The user and the goal

- Bankroll about €100 (~$110). Lives outside the EU; the exact country has not been given.
- Goal: average about **$2/day net, consistently**. More is a bonus.
- Not a programmer. Wants plain explanations, a recommendation rather than a list of options, and honest numbers.
- Credit-constrained: keep work lean, and spawn agents only when asked.
- Wants claims **tested on real data before they are implemented**. Paper and replay tests use Polymarket's real
  servers, never synthetic markets.
- The bot was built to answer the video youtube.com/watch?v=CTUqmUHvd2Y. In it, Claude built a weather
  market-making bot with $103: +$13, +$22, then four losing days, −$21.50 in a week. Their takeaway: "a bot is only as
  smart as its strategy".

## 2. Repository state

- Repo `Kazo67-ai/strategy-backtests`. The old backtest code was deleted and stays in git history.
- PR #1 is merged into `main` and contains everything up to commit b433e92 (version B, see §5).
- Branch `claude/serene-goldberg-h7f9yz` was restarted from `main` after the merge. It holds one new, unmerged commit:
  - **56ae763** "Guard fires relative to our quote distance, not a fixed 3c". No PR is open for it yet.
- Tests: `python -m pytest -q`, 109 passing. Lint: `ruff check pmm tests && ruff format --check pmm tests`.
  CI (`.github/workflows/tests.yml`) runs both on Python 3.11 and 3.13.
- Commit as `Claude <noreply@anthropic.com>`; a stop hook flags any other identity. When merging agent branches,
  squash them.

## 3. Environment (cloud container) and hard rules

- This container's IP is **US/OH**, and `polymarket.com/api/geoblock` returns blocked=true.
  - **Never place orders, approvals, merges or other transactions from here.**
  - Public data and logged-in **read-only** calls work.
- Allowed hosts:
  - polymarket.com, help.polymarket.com, docs.polymarket.com;
  - clob., gamma-api., data-api., ws-subscriptions-clob., relayer-v2. (all .polymarket.com);
  - polygon.drpc.org;
  - PyPI.
- Python venv with the SDK: `/tmp/claude-0/-home-user-strategy-backtests/c7c414a5-42ee-519e-b7d9-98517ee5c09a/scratchpad/venv/bin/python`.
  - It is gone in a new container. Recreate it with `pip install -e ".[dev]" ruff`.
  - The official SDK is `polymarket-client` 0.14 (import `polymarket`), pinned below 0.15. The older py-clob-client
    packages are deprecated.
- The user's keys go only in `.env` on **their own machine**. Never ask for keys in chat.
- Live trading must happen from the user's computer in an allowed country. Never suggest a VPN to get around a block.

## 4. What the bot does (package `pmm`; full explanation in docs/GUIDE.md and docs/STRATEGY.md)

Income comes mainly from Polymarket **liquidity rewards**: daily pools paid for resting orders near the midpoint,
whether or not they fill. Every order is post-only, two-sided, cash-only (BUY YES + BUY NO).

### Market selection (selector.py)

The bot rescans every 10 minutes:

1. **Gather.** Take the top 3,000 reward markets by pool, plus the newest 200 by `created_at` and by `start_date`.
2. **Prefilter** out:
   - keyword excludes: crypto up/down, sports vs/O/U, temperature, AI "released by/on/between", "release by",
     " eliminated ", " debut ";
   - markets ending within 72h;
   - questions naming a date that is past or within 72h;
   - a 24h move over 10¢;
   - prices outside 10–90¢.
3. **Price.** Fetch books for 150 established markets plus 30 new pools. Compute our quotes, the capital they lock,
   and our share via the official scoring formula. The share is capped at 50% when nobody else quotes.
4. **Reject:**
   - books wider than 3× the band, except new pools;
   - markets that don't fit the cash;
   - estimated reward under $0.25/day.
5. **Replay.** Take the top 10 established markets plus the top 10 new pools. Replay their last 7 days of real trades
   at bands 0.4 and 0.6 (0.4 needs at least 25 prints over at least 5 days).
   - The closest band wins unless a wider one nets more than $0.25/day more.
   - Markets with no trades are charged a $0.25/day prior.
6. **Smooth** reward estimates with the median of the last 3 scans.
7. **Choose:**
   - pinned markets first, then at most **1 new pool** (pool under 6h old, inventory capped at $10), then the best by
     net $/day per $ locked;
   - up to **4 markets** within 80% of cash;
   - markets already quoted get a **30% switch margin**;
   - quote nothing unless the set's total rewards reach **$1/day**, since Polymarket pays a day only if its total
     reaches $1.

### Quoting and risk (quoting.py, bot.py, risk.py)

- Every 10s: requote to the size-filtered midpoint at the market's band. Held shares are offered back first, quotes
  skew against inventory, and YES+NO pairs are merged every 10 minutes.
- **Heartbeat dead-man switch**: if the bot goes silent, Polymarket cancels all its orders within about 10s.
- **WebSocket guard** (since 56ae763): pulls quotes when the mid moves 70% of the way to our nearest order (at least
  1 tick, at most 3¢). The next pass requotes; cooldowns come only from the volatility check.
- **Volatility cooldown**: a 3¢ range within 120s pauses the market for 600s.
- **Limits**: daily loss $10, $30 per market, $60 total exposure.
- **Restarts**: leftover positions are adopted and unwound.
- Paper mode fills from real trade prints at or through our price (`fills.py`). The SQLite journal feeds
  `pmm report`, which shows markouts.
- CLI: `check`, `scan`, `costs`, `run [--live]`, `report [--paper]`, `sim`, `setup-approvals`, `cancel-all`, `merge`.

## 5. Verified findings (real data; sources in research/)

- **Reward rules**, from the docs and the help center:
  - S = ((v−s)/v)² × size;
  - Q_min = max(min(Q1,Q2), max(Q1,Q2)/3) for mids in 10–90¢, two-sided only outside that range;
  - sampled once a minute at a random offset, paid daily at midnight UTC in **USDC.e**;
  - **the $1 minimum is per day across all markets**;
  - no per-maker cap is documented.
- **Costs**:
  - fees are about $0 (post-only, and most reward markets are fee-free);
  - fixed costs about $0.03/day;
  - **adverse selection dominates**: AI-release markets lost $37–280/day, busy weather and moving politics about
    −$6/day, calm markets −$0.2 to −$1.6/day, slow macro flat to positive.
- **Band 0.4 vs 0.6**, verified out of sample (research/OPTIMIZATIONS.md §5): +$16.27 vs +$6.64/day over 30 markets
  with strict fills, and +$3.59 vs +$0.80 on 24 unseen markets. 0.3 fails.
- **Market filters**:
  - books wider than 3× the band trade 7× worse;
  - weather losses track local observation hours, not forecast releases.
- **New pools**: a ≥30% share in 71% of pools under 6h old vs 11% at 6–24h. Their trading losses are still
  **unmeasured**.
- **Best established markets** (research/BEST_MARKETS.md, 02:22 UTC): Shas and UTJ in the next Israeli government,
  Brazil 2026 inflation, the weekly Bab el-Mandeb ships market, DICK'S Q3 comps.
  - About 4 markets plausibly net $1–2/day each; a diversified four is about $1.5–2.5/day after a haircut.
  - Confidence is low to moderate, and estimates swing a lot between scans.
- **Dead ends at €100**: extreme-price markets, taker-delay sports, RFQ/combos, builder codes, crypto TWAP rewards.
  Sponsored and holding rewards are worth cents.

## 6. Paper tests so far (live books, simulated account)

- **Version A** (old code, 36 min): 9 markets, **8 switches**, 9 guard pulls, quoted past-date markets.
  Shas est $2.80/day.
- **Version B** (= merged main, 17 min): 4 markets, **1 switch**, 0 pulls, no past-date markets. Shas est $5.76/day
  at band 0.4.
- **Both**: 0 fills, 0 errors. About 80% of the estimated reward pace (~$80/day) came from one new pool capped at 50%,
  which is not credible as a steady state. Established markets alone came to about $12/day estimated (unverified).
- **Version C** (main + guard fix 56ae763) started at **15:20 UTC for 50 minutes**.
  - Config `data/c/config.toml`, journal `data/c/paper-journal.sqlite`, log `data/c/paper-run.log`.
  - A watcher alerts on errors, fills or a halt. Evaluate it the same way as A and B (journal: snapshots, fills,
    events).
  - `data/` is gitignored, so these files exist only in this container.

## 7. Next steps (in order)

1. **Evaluate paper run C.** Check guard pulls versus false alarms, fills, errors and switches. Then open a PR for
   56ae763 if it looks good.
2. **User, on their own computer** (checklist in docs/GUIDE.md §3; the user already has the steps):
   - check geoblock;
   - fund a dedicated account;
   - fill `.env`, then `pmm check` and `setup-approvals`;
   - paper-run for a few days;
   - **go live with €20–30 on 1 market** and compare real payouts with `pmm report`.
3. **Small builds the user has agreed to in principle:**
   - log Polymarket's real reward share (`SecureClient.get_reward_percentages`) next to our estimate in live mode;
   - in `sim.replay_trades`, make the guard relative too, so replays match the bot (it still uses a fixed
     `guard_move`).
4. **Open items** (docs/STRATEGY.md §4.2):
   - O13: measure new-pool adverse selection;
   - O15: calibrate the 50% cap against real payouts;
   - O16: time-of-day competition sampler;
   - O17: rescan every 5 min on Tue/Wed around 04:00 and 21:00–23:00 UTC, when new pools appear;
   - token-aware budget fitting;
   - a date-ladder consistency guard.

## 8. File map

- `README.md`: overview and commands.
- `docs/GUIDE.md`: setup, economics, €100 math, risks, taxes.
- `docs/STRATEGY.md`: §0 real-data results, the long-term playbook, every parameter and open end.
- `research/BEST_MARKETS.md`: best markets snapshot.
- `research/MAKER_PLAYBOOK.md`: ranked income ideas with build steps.
- `research/OPTIMIZATIONS.md`: band, timing, smoothing, inventory; §5 is the out-of-sample check.
- `research/*.py`: scripts that reproduce every study.
- `config.example.toml`: every setting, commented. `.env.example`: the four secrets.
