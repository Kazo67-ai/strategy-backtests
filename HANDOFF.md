# HANDOFF: Polymarket market maker, state as of 2026-11-12 23:30 UTC (after r14, the 5 h rerun with the reward-terms fix, §6 and §7l)

Read this first. It supersedes `research/BRIEFING.md`. §0 is the status at a glance, §4 is how the bot works today,
§6 is the full chronological log of every paper test, §7 is what to do next. Details live in the files linked below.

## 0. Status at a glance

- **What exists:** a working Polymarket liquidity-reward market maker (`pmm`), paper and live modes, 227 offline tests,
  lint clean, CI green on Python 3.11 and 3.13. Small-account settings: `config.small.toml` (€40 / $43, one market).
- **Pre-live review (2026-11-09 evening, §7d):** twelve live-only problems fixed (merge-check crash, missed reward
  payouts, the bot using the whole wallet, same-day restart lifting the loss limit, silent guard-cancel failure,
  failed trades read as fills, halt ending the process, rescans stopping the quote loop, one-page fill feed,
  balance lag after merges, V2 ids, reward token); `pmm check` runs every account read the bot uses; `pmm report`
  shows paid vs estimated (and the uncapped published rule) per UTC day and how often our orders score.
- **Fastest answer to the open question (added 2026-11-09 21:10):** live, every 5 min the bot asks Polymarket for its
  own current share of each market's pool (`get_reward_percentages`) and logs it next to the bot's estimate
  ("reward share …: Polymarket x% | bot estimate y% (published rule z%)"); `pmm report` averages it per market.
  The first live hour should show whether the estimate is right, instead of waiting days for payouts.
  **PR #3** holds it. Every open question that docs or public data can answer was checked on 2026-11-10 (§7e).
  **5 h paper test of the final code (r10, 806aee4), 2026-11-10 02:20–07:20 UTC:** no crash, halt or false
  deposit/withdrawal detection; estimated rewards +$2.94, trading −$3.50 (one fill, held at the end), **−$0.56**
  per run; edge and no-edge identical (never alone in the band). Details: §6.
- **Stricter selection A/B (r11, 4.1 h):** strict +$2.26 (no fills) vs +$0.48 (one loss in a "between/inflation"
  market); both losing fills of r10–r11 were in types the strict rules skip. The strict rules are now the default in
  `config.small.toml`.
- **10-hour strict run (r12, 2026-11-11 00:20–10:20 UTC):** **+$6.23** estimated rewards, **0 fills, $0 trading**,
  no bot errors; rewards fell from $3.10 (first 4 h) to $0.82 (last 2 h) as Polymarket pulled pools and competitors
  arrived. One bug fixed (aa86edb): renewed reward periods (most restart at 00:00 UTC) counted as new pools until
  06:00 and skipped the wide-book check. Details: §6.
- **Reward terms now change within minutes (r13, 2026-11-12, §7l):** about 630 listed pool rates changed every
  4 minutes; the bot read them every 10 and followed short raises through three markets in 40 minutes, counting
  one pool at $20/day for 8 minutes after it was cut to $2. Fixed (2f69b47): quoted markets' terms are re-read
  every minute, a pool is valued at its lowest rate of the last 3 scans, and a cut counts at once. r13 was stopped
  at 3.9 h (+$1.30 estimated, of which the part earned alone in raised pools is doubtful; 0 fills).
- **5 h rerun with the fix (r14, 2026-11-12 18:12–23:12 UTC):** **+$2.46** estimated rewards, **0 fills, $0
  trading**, no bot errors. **$2.31 of it came from one market**: a pool created that evening (Pedro Sánchez,
  $50/day) where the bot was alone in the band for 2 h 13 min. The other five markets together paid $0.14, and for
  2.5 of the 5 hours nothing passed the strict rules or the bot was paused. The terms check caught 9 changes within
  a minute. So at $43 the result now hangs on finding a pool nobody else quotes, which is the part only a live run
  can price. Details: §6.
- **The payout question, mostly answered without money (§7f):** Polymarket paid **$85,088 in pUSD to 1,987
  wallets** for 2026-11-09 against **$71,662/day of listed pools** (8,766 markets): the pools are paid in full
  (the excess is presumably sponsored/holding rewards). Per wallet: median **$4.30**, 75th pct $14.69, 90th $70.77;
  **74% got ≥ $2**. The earlier "$0.16 per market per day" came from wallets found through fills, not farmers.
  The bot's live estimate was recomputed by hand from the docs' formula and matches (9.6% vs 9.8%). Its
  *pick-time* estimates run 2–3x above what the market then pays (§7f).
- **Paper results on Polymarket's real books** (estimated rewards + trading P&L from real prints; §6 has every run):

  | Test | Window | Recommended setup (all fixes, €40) | Best variant |
  |---|---|---|---|
  | r5 | Fri 2026-11-06 13:41–18:41 UTC (5 h) | **+$5.84** (rewards $4.75, trading +$1.09) | same |
  | r6 | Sun 2026-11-08 13:13 → Mon 06:00 UTC (17 h) | **+$11.64** (rewards $13.86, trading −$2.22) | no edge quoting +$15.13 |

  The trading side is measured against real markets. **The reward side is the bot's own estimate and has never been
  checked against a real payout.**
- **The open question is the real payout.** Evidence so far (§6, last three subsections):
  - real maker wallets in the same markets are paid a median **$0.16 per traded market per day** (best $4.64);
  - our paper bot estimates **$15–20/day from one market**;
  - the minute sampler (5.4 h of once-a-minute books over 122 markets, stopped early at the user's request) says
    that by Polymarket's *published* formula and the real books, a one-market bot would earn **$39–61/day**,
    because many $30–200/day pools have nobody else in the band for hours (26 of 122 markets more than half the time).
  - Formula and books say there is a lot of money; real makers get little. Something in Polymarket's actual scoring
    is not in the published rules or in our reading of the book. Prime suspect: the undocumented
    "size-cutoff-adjusted midpoint", which could put our near-edge quotes outside the band so they score zero.
- **The only exact test is a live run** on the user's own machine (§7 step 2). The live bot already logs whether each
  order scores (`check_scoring`, every 5 min) and the real daily payout per market (`record_rewards`), and
  `pmm report` shows paid vs estimated per market.
- **Nothing is running** (r12 ended 2026-11-11 10:20 UTC). The minute sampler was stopped on 2026-11-09; its data
  is in `research/data/minute.sqlite` (gitignored, local to the container) and the results are in §6 and §5.
- **PR #2** (75 commits) is merged into `main`. The pre-live review is on branch `claude/epic-knuth-t18z7t`.

## 1. The user and the goal

- Bankroll about €100 (~$110); the first live test will use **€40 (~$43)**. Uses EUR; lives outside the US (the
  exact country has not been given; `pmm check` verifies the geoblock on their machine).
- Goal: average about **$2/day net, consistently**. More is a bonus.
- Not a programmer. Wants plain explanations, a recommendation rather than a list of options, honest numbers, and
  short updates (for long runs: every 4 h, with quiet 2-hourly keepalive checks in between).
- Credit-constrained: keep work lean, spawn agents only when asked.
- Wants claims **tested on real data before they are implemented**. Paper and replay tests use Polymarket's real
  servers, never synthetic markets.
- Origin: the video youtube.com/watch?v=CTUqmUHvd2Y (Claude's weather market-making bot with $103: +$13, +$22, then
  four losing days, −$21.50 in a week; "a bot is only as smart as its strategy").

## 2. Repository state

- Repo `Kazo67-ai/strategy-backtests`. The old backtest code was deleted and stays in git history.
- PR #1 (merged into `main`, up to b433e92) held the first working bot.
- Branch `claude/serene-goldberg-h7f9yz` → **PR #2**, 75 commits, merged into `main` (72f3ad3).
- Branch `claude/epic-knuth-t18z7t`: the pre-live review (§7d) on top of `main`; no PR yet.
- Tests: `python -m pytest -q` (212 pass). Lint: `ruff check pmm tests && ruff format --check pmm tests`.
  CI (`.github/workflows/tests.yml`) runs both on Python 3.11 and 3.13.
- Commit as `Claude <noreply@anthropic.com>`; a stop hook flags any other identity. Squash agent branches when merging.
- `data/` and `research/data/` are gitignored: paper journals and sampler databases stay in the container.

## 3. Environment (cloud container) and hard rules

- The container's IP is **US/OH**; `polymarket.com/api/geoblock` returns blocked=true.
  - **Never place orders, approvals, merges or other transactions from here.** Public data and logged-in
    read-only calls work.
  - Live trading happens only on the user's computer in an allowed country. Never suggest a VPN.
- Reachable hosts: polymarket.com, clob., gamma-api., data-api., ws-subscriptions-clob., relayer-v2.
  (all .polymarket.com), polygon.drpc.org, PyPI, **docs.polymarket.com (reachable again 2026-11-10;
  `https://docs.polymarket.com/llms.txt` indexes it, the API spec is `/api-spec/clob-openapi.yaml`)**.
- Python venv with the SDK: `<scratchpad>/venv/bin/python` (last: session 65d0befd…). It is gone in a new
  container: recreate with `python3 -m venv <scratchpad>/venv && <scratchpad>/venv/bin/pip install -e ".[dev]" ruff`. SDK: `polymarket-client` 0.14
  (import `polymarket`), pinned below 0.15.
- **Polymarket Data API v1 is retired**: use `https://data-api.polymarket.com/v2/...` (`/v2/trades?condition_id=…&
  taker_only=true|false`, `/v2/value?user=…`).
- The user's keys go only in `.env` on **their own machine**. Never ask for keys in chat.
- **Long runs in this container:**
  - background tool calls are killed after 30 min unless given an explicit `timeout`, at most 2 h, so long waits are
    chained 2 h sleeps;
  - start bots detached: `setsid nohup timeout <s> $VENV -m pmm --config <run>/config.toml run > <run>/paper-run.log 2>&1 < /dev/null &`;
  - **container restarts kill every process**, and paper accounts live in memory, so a restart means relaunching
    as a new "segment" (fresh account) and adding segments up in the analysis. Positions held at a restart are
    counted at their mark then;
  - a run halted by the daily loss limit exits; relaunching it the same UTC day skips the limit. Only relaunch
    after 00:00 UTC, or when the halt was a proven bug.
  - The scratchpad scripts used for runs (`r5_launch.sh`, `r6_launch.sh`, `r6_status.py`, `r6_periods.py`,
    `robust_end.py`, `small_multi.py`, `sampler_keepalive.sh`, `pick_vs_live.py`, `scan_jitter.py`, `wide_study.py`)
    are not in the repo and vanish with the container. Each is under 100 lines and described where it was used in §6.

## 4. What the bot does today (package `pmm`; docs/GUIDE.md and docs/STRATEGY.md explain the ideas)

Income comes from Polymarket **liquidity rewards**: daily pools paid for resting orders near the midpoint, whether or
not they fill. Every order is post-only, two-sided and cash-only (BUY YES + BUY NO); held shares are sold back.

### Market selection (`selector.py`, `bot.select_markets`)

Every 10 minutes (`snipe_reselect_minutes`; `reselect_minutes` = 60 without sniping):
1. **Gather** the top 3,000 reward markets by pool plus the newest 200 by `created_at` and `start_date`.
2. **Prefilter** out:
   - `exclude_keywords` (config.py `DEFAULT_EXCLUDES`, each group with the study that justified it): crypto up/down,
     sports vs/O/U/spread, temperature, AI release/debut, TV eliminations, tournament rounds, announcement markets
     (token launches, "appear at", halftime, approval ratings), charts and AI/company rankings, war news (ceasefire,
     Houthi, Putin, Israel x Iran, Ben Gurion, Hezbollah, "military action", Lebanon, Hamas, airstrike, invasion),
     quarterly earnings and comp sales;
   - tags `sports`, `esports`;
   - markets ending within 72 h; questions naming a date that is past or within 72 h;
   - a 24 h move over 10¢; prices outside 10–90¢.
3. **Price** 150 established books plus up to 30 new pools: our quotes, the cash they lock, and our share by the
   official formula (`rewards.py`), capped at 50% when nobody else is in the band.
4. **Reject**: books wider than 3× the band (except new pools); markets with no price (never traded and others'
   spread over 20¢); markets that don't fit the cash; under $0.25/day; optional `max_share`, `min_share`,
   `min_volume_24h`, `max_others_spread` (all off by default).
5. **Replay** the top 10 candidates' last 7 days of real trades at bands 0.4 and 0.6 (0.4 needs ≥ 25 prints over ≥ 5
   days); the closer band wins unless a wider one nets $0.25/day more; no trades → $0.25/day charge.
   A pool is valued at its **lowest rate of the last 3 scans** (`rate_stable_scans`; unlisted in one of them =
   $0), because Polymarket raises and cuts rates within minutes (§7l); the market itself carries today's rate.
   Between scans the bot re-reads rate, minimum size and band of the markets it quotes **every minute**
   (`bot.refresh_reward_terms`, journal event `terms`); a cut of 20% or more, a higher minimum size or a
   narrower band starts a rescan at once.
6. **Smooth** the pool share (median of the last 3 scans, times the rate), **cap at what the market paid while we quoted it**
   (`realized_hours` = 3, the mean live estimate over two-sided quoting), and **discount by quoting time** (own pause
   history, or a 0.4 prior for uncontested markets).
7. **Exclude**: markets paused over half of the last 30 min ("stuck"), with their event's siblings, for 60 min
   (doubling on repeats, max 12 h; survives restarts); markets of an event already quoted (`max_markets_per_event` 1).
8. **Choose**: pinned first; a new-pool slot only when there are slots to spare; best net $/day per $ locked; up to
   `max_markets` within the cash after the reserve; quoted markets get a 30% switch margin; nothing unless the set
   reaches $1/day (Polymarket pays a day only if the total reaches $1).

### Quoting (`quoting.py`, `bot.step`)

- Every 10 s, around the size-adjusted midpoint of the *others'* book (our own orders are stripped).
- Band position 0.6 of the reward band (0.4 with enough trade history); **alone in the band → 0.85** (edge quoting:
  same share, fewer fills). Quotes are clamped strictly inside the band after tick rounding and never through the
  touch midpoint.
- Size = the market's reward minimum (20 shares in most markets). Held shares are offered back first; quotes skew
  against inventory; per-market and total inventory caps stop new buys; YES+NO pairs merge every 10 min.

### Risk (`risk.py`, `bot.py`)

- **WebSocket guard**: pulls quotes when the mid covers 70% of the way to our nearest order (≥ 1 tick, ≤ 3¢). Paper
  mode first fills what the live top of book traded through (`cross_top`).
- **Volatility pause**: a 3¢ range within 120 s, confirmed on the next pass, pauses 600 s.
- **Pause exits** (`exit_during_pause`): while paused, held shares stay offered at the cheapest other seller's price,
  never below it.
- **Daily loss limit** (`max_daily_loss_usd`, $5 in `config.small.toml`): judged on the median of 6 readings; held
  shares are valued at the touch midpoint while the book is ≤ 10¢ wide, else the last tight midpoint clamped into
  the others' bid/ask (`bot._mark`; never the book's `last_trade_price`, which is market-wide). A halt cancels all
  orders, places none until 00:00 UTC and then carries on (`resume_next_day`, default true; false = exit as before).
  A restart the same day keeps the day's first equity reading (journal), so it cannot lift the limit.
- Optional `quiet_hours_utc` and scheduled `blackouts`; `burn_after_fill_hours` (leave a market after a fill) is off.
- Fills reported late (trade feeds lag up to 5 min) are journaled at their trade time; a late fill in a market
  already left puts it back on the exit list.
- **Live only**: `live = true` in the config *and* `run --live`; geoblock and closed-only checks; cancel-all at start
  and exit (this cancels manual orders on the same account too); heartbeat dead-man switch (~10 s); positions left
  from a previous run are adopted and sold; `check_scoring` asks Polymarket every 5 min whether each order scores;
  `record_rewards` stores each day's real payout per market.
- CLI: `check`, `scan`, `costs`, `run [--live]`, `report [--paper]`, `sim`, `setup-approvals`, `cancel-all`, `merge`,
  `latency [--throwaway]`.

### Key settings in `config.small.toml` (the recommended live start)

€40 ($43 paper cash, `max_cash_usd` 43 so a bigger live wallet still trades as €40), 15% reserve, 1 market, $10 per-market and $20 total inventory, $5 daily loss limit,
`alone_band_fraction` 0.85, `realized_hours` 3, `exit_during_pause` true, `max_others_spread` 0 (off), quiet hours off,
`live = false` (set true for the live run).

## 5. Verified findings (real data; sources in research/ and §6)

- **Reward rules** (docs and help center, recorded in `rewards.py` and docs/GUIDE.md §4.2): S = ((v−s)/v)² × size;
  Q_min = max(min(Q1,Q2), max(Q1,Q2)/3) inside 10–90¢, two-sided only outside; sampled once a minute at a random
  offset, normalised per sample across the makers present, summed over the UTC day, paid at midnight in USDC.e;
  **$1 minimum per day across all markets**; no per-maker cap documented. **Audit 2026-11-09: the code implements
  these as documented**; each listing has exactly one active pool and `_active_rate` reads it correctly. Unknown: the
  exact size-cutoff-adjusted midpoint, whether each order inside an aggregated level reaches the min size, payout
  rounding.
- **Small accounts**: every reward market needs ≥ 20 shares (1,805 of the top 3,000 need exactly 20, the rest
  40–1,000). A two-sided 20-share quote locks ~$19. After one fill, €25–30 has too little cash left to quote anything
  (idle for hours in paper); **€40 is the practical minimum.**
- **Costs**: fees ≈ $0 (post-only; most reward markets are fee-free); fixed ≈ $0.03/day; **adverse selection
  dominates**.
- **Where fills lose** (category_study, keyword_whatif, r6): AI releases and rankings, charts, war news, earnings
  releases, announcement markets. Each excluded group saved $4–11 over the paper runs.
- **Holding beats stopping**: selling at market as a stop-loss would have cost $29–81 more than holding
  (stop_study); leaving a market after a fill was worse than staying (burn_study).
- **Time of day**: night (00–06 UTC) earned 3× the afternoon in r6; 15–18 UTC has the worst fills (hour_study), but
  quiet hours 15–18 did not help in practice.
- **Book width** (wide_study, all runs): others' spread < 5¢ netted −$52 over 269 market-hours; 10–15¢ +$1.42/h;
  > 30¢ +$0.41/h. Skipping wide books (`max_others_spread` 0.30) did worst in its live comparison.
- **Picking estimates** (pick_vs_live, r6): picks were made on $400/day of estimates that read $114/day once quoted
  (stale 3-scan median). Per-minute sampling (5.4 h, 356 market-hours): a single fresh look *understates* the next
  hour (21.6% capped look vs 35.6% hour average); a look that sees an empty band is followed by a 76% average share.
- **Empty reward bands are common** (minute sampler): of 122 candidate markets, 26 had nobody else in the band more
  than half of the minutes, 24 for 25–50%, 30 for 1–25%, 42 never. Median value by the published rule: $12.66/day
  per market; markets alone > 75% of the time: median $43.89/day.
- **Polymarket API facts**: the order book's `last_trade_price` is the market's last trade on either token; Data API
  v1 is retired; public `list_activity(type=REWARD)` shows any wallet's daily payout but not per market;
  `market_competitiveness` correlates 0.78–0.92 (log) with our measured competition, ratio ~50–180, unit unknown.
- **Real makers' payouts** (24 maker wallets from the markets our runs quoted, 7 days): median **$0.16 per traded
  market per day**, middle half $0.10–0.30, best $4.64. Rewards don't need fills, so per *quoted* market it is lower.
- **Band 0.4 vs 0.6**, out of sample (OPTIMIZATIONS.md §5): +$16.27 vs +$6.64/day over 30 markets; 0.3 fails.
- **Dead ends at this size**: extreme-price markets, taker-delay sports, RFQ/combos, builder codes, crypto TWAP
  rewards; sponsored and holding rewards are worth cents.

## 6. Paper tests so far (live books, simulated account)

- **Version A** (old code, 36 min): 9 markets, **8 switches**, 9 guard pulls, quoted past-date markets.
  Shas est $2.80/day.
- **Version B** (= merged main, 17 min): 4 markets, **1 switch**, 0 pulls, no past-date markets. Shas est $5.76/day
  at band 0.4.
- **Both**: 0 fills, 0 errors. About 80% of the estimated reward pace (~$80/day) came from one new pool capped at 50%,
  which is not credible as a steady state. Established markets alone came to about $12/day estimated (unverified).
- **Version C** (main + guard fix 56ae763): 15:21–15:57 UTC (35.5 min), **stopped early by the user**.
  It shut down cleanly through the STOP file and cancelled all its orders.

  **Final results:**

  | Market | Minutes quoted | Est. reward earned |
  |---|---|---|
  | Democratic Senate odds >68% on November 2? | 18 | $0.82 |
  | "Nobody Wants This: Season 3" #2 US Netflix show | 24 | $0.35 |
  | Brazil Q3 2026 GDP growth (QoQ) 0.0–0.2% | 25 | $0.31 |
  | Steven Snell wins 2026 Williamson County Judge | 15 | $0.27 |
  | Democratic Senate odds 64–66% on November 2? | 10 | $0.17 |
  | Heather Jefts wins 2026 Williamson County Judge | 5 | $0.09 |
  | OpenRouter 185–195T tokens, week of Nov 2 | 10 | $0.06 |
  | Rihanna #2 monthly Spotify listeners | 2 | $0.03 |
  | **Total** | | **≈ $2.11 estimated rewards; trading $0.00; equity $110.00** |

  - **0 fills, 0 errors, 6 warnings** (the guard pulls).
  - **6 guard pulls, all before any fill:**

    | Time | Market | Move |
    |---|---|---|
    | 15:23 | Rihanna | 0.435 → 0.635, a thin-book flash: the size-filtered mid stayed at 0.435 |
    | 15:30 | Senate 64–66% | 0.19 → 0.145 |
    | 15:30 | Senate >68% | 0.42 → 0.46 |
    | 15:42 | Steven Snell | 0.345 → 0.295 |
    | 15:46 | Senate >68% | 0.42 → 0.505 |
    | 15:51 | Netflix | 0.755 → 0.73 |

  - **Pauses and switches:** 1 logged volatility pause (Netflix 15:28); more pauses were unlogged (issue 2 below).
    3 clean exits.
  - **Caveat:** the $2.11 in 35 min is an estimate. Most of it comes from uncontested markets at the 50% planning cap,
    paper mode pays nothing, and with 0 fills nothing was learned about trading losses.
  - **Verdict:**
    - The relative guard works: every jump was caught before a fill, and thin-book flashes cost only one requote
      instead of a 10-minute pause.
    - Market flipping (issue 1) and unlogged pauses (issue 2) are the next fixes.
    - The guard fix 56ae763 is ready for a PR.
  - Same files as below: `data/c/` (journal, log, config).

- **Run C setup notes:**
  - Config `data/c/config.toml`, journal `data/c/paper-journal.sqlite`, log `data/c/paper-run.log`.
  - A watcher alerts on errors, fills or a halt. The status script is
    `/tmp/claude-0/-home-user-strategy-backtests/c7c414a5-42ee-519e-b7d9-98517ee5c09a/scratchpad/status_c.py`.
  - `data/` is gitignored, so these files exist only in this container.
  - **Interim results at 15:49 UTC (28 min; superseded by the final results above):**
    - 0 fills, 0 errors.
    - **5 guard pulls, all before any fill**, on real moves or thin-book flashes. The largest was Senate >68%,
      0.42 → 0.505. There were 3 volatility pauses (10 min each) and 2 switches.
    - Estimated rewards about **$1.38 after 24 min**, counting only time with live quotes. Most of it comes from
      uncontested markets planned at the 50% cap, so it is not credible as a steady rate.
    - Markets: Senate odds >68% / 64–66% on Nov 2, "Nobody Wants This" #2 Netflix, Rihanna Spotify,
      Brazil Q3 GDP 0.0–0.2%, OpenRouter weekly tokens, Steven Snell (Williamson County).
  - **Two issues found in run C, to fix:**
    1. **The market set flips between scans.** Netflix and Senate >68% were phased out at 15:41 and were back
       before 15:49, while OpenRouter and Senate 64–66% dropped out. The smoothing and 30% switch margin should
       prevent that. Suspects:
       - several new pools competing for the single new-pool slot;
       - eligibility flapping, i.e. a market that is rejected in one scan and accepted in the next (trade-replay
         veto, 24h-move filter).

       Debug by logging each scan's ranking and reasons.
    2. **Some pauses are not logged.** A volatility pause that starts after the guard already cancelled the orders
       writes no `pull` event, and the market also gets no snapshots while paused, so it looks "dropped". Log a
       `pause` event whenever a market is skipped for cooldown or blackout, even with no open orders.
  - "Senate odds X% on Nov 2" markets follow the main Senate market and jump with it: 4–8.5¢ moves within minutes.
    They pay well on paper but are jumpy for a maker. Consider excluding them or giving them a wider band.

- **Version D** (main + guard fix + latency command, branch head e001875): **23:19–23:43+ UTC**, a night run.
  - Config `data/d/config.toml`. Status script
    `/tmp/claude-0/-home-user-strategy-backtests/c7c414a5-42ee-519e-b7d9-98517ee5c09a/scratchpad/status.py data/d`.
  - **At 24 min: est. rewards $1.45, trading $0.00, 0 fills, 0 errors, 6 guard pulls, 1 switch.**
  - **Night effect, strongly confirmed.** At 23:19 UTC every pick was uncontested, at the 50% cap: Brazil courts oil
    tax $100/day, Microsoft #3 $70.50, LA home value $60, Brazil inflation $36.50, later Shas $66–75. By day Shas and
    Brazil inflation were worth about $1.6–6/day to us.
    - Competition came back within minutes in places: Brazil inflation went $35.86 → $3.06 between 23:33 and 23:38,
      Microsoft $70.50 → $23.31.
    - A 24/7 bot earns most at night; day-time estimates are the conservative ones (feeds O16).
  - **The relative guard fires more often in tight markets.** Brazil inflation +1.55¢ and LA −1.5¢ each triggered it,
    6 pulls in 24 min, 0 fills. If it proves too sensitive over a long run, raise `guard_fraction` to 0.8.
  - **A stuck market blocked a slot.** "Brazil's top courts strike down oil export tax" has a very thin book
    (0.42/0.51) with flashing orders. Its price jumped about 10¢ back and forth, so every 10-min pause ended in a new
    one. It was paused for 20+ minutes and was even re-picked at the 23:39 rescan, because selection didn't know it
    was paused. Fixed, see below.
- **Fixes after run D** (user request; offline tests pass, 115 total):
  1. **Stuck markets are swapped out.** The bot records every pass as paused or quoting. At each rescan, a market
     paused for more than `max_paused_fraction` (0.5) of the last `paused_window_minutes` (30) is passed to
     `scan(exclude=...)`. It loses the incumbent bonus, gets the reason "paused most of the recent window (stuck)",
     and a `stuck` event is logged. At least 30 passes (~5 min) of history are needed first.
  2. **Every pause is logged and visible.** `pause` / `resume` events are written on each transition, including
     when the guard has already cancelled the orders. A paused market keeps writing snapshots with no bid/ask and
     est. 0, so status screens show it as PAUSED instead of making it disappear. This closes §6 issue 2.
  - **Rescan rate not changed (still 10 min), by decision.** New pools stay attractive for hours, the stuck-market
    problem is fixed directly, and a rescan currently blocks quoting for its duration (tens of seconds), so faster
    rescans would cost reward time. Revisit only together with O17: faster rescans only in the Tue/Wed new-pool
    windows. If rescans become more frequent, run the scan as a background task first and cache the trade-replay
    results per market (for about 1 hour).
  - §6 issue 1 (market flipping between scans) is still open.
- **Version E** (with both fixes): started 2026-10-29 23:45 UTC. Config `data/e/config.toml`, same status script with
  `data/e`.
  - At 14 min: est. rewards $1.47, 1 fill, 0 errors.
  - The fill was tiny: BUY 0.58 YES @ 0.25 in "October 2026 unemployment rate 4.1%" (mid 0.275), from two 0.29-share
    real prints at our price.
  - The guard caught Ben Gurion flights −4¢ and Israel–Iran ceasefire −2.3¢. Pauses are now visible as PAUSED / pause
    events.
  - **Found a dust-accounting bug:** after the bot left the unemployment market, the 0.58 leftover shares (under the
    5-share minimum, so unsellable) were no longer counted. Equity showed trading −$0.14 when the real figure was
    about +$0.01.
- **Fix: leftover dust is still valued.** When the bot exits a market still holding shares below the minimum order
  size, the market goes into `Bot.dust`. Each pass:
  - fetches its book (in the same batch) and balance;
  - adds it to equity at the size-filtered mid, or the last known mid;
  - drops it once the balance is zero (merged or redeemed).

  Dust markets are never quoted. This keeps equity and the daily loss limit honest. Test:
  `test_dust_left_after_exiting_still_counts_in_equity`. 116 tests total. Run E started before this fix, so its
  reports need +$0.15 added by hand.

- **Full debug of run E at 42 min** (2026-10-30 ~00:28 UTC; script
  `/tmp/claude-0/-home-user-strategy-backtests/c7c414a5-42ee-519e-b7d9-98517ee5c09a/scratchpad/debug_run.py data/e`):
  - **Healthy:**
    - no crashes;
    - process ~1% CPU, ~120 MB RAM;
    - median pass 10.7 s;
    - 6 guard pulls with only one tiny fill (0.58 YES, slightly profitable);
    - pause/resume/stuck events all logged correctly;
    - 3 stuck swaps worked.
  - **Estimated P&L:** about $2.10 rewards in 42 min, trading about +$0.01.
  - **B1, bug: stuck exclusion lasts only one rescan.** A swapped-out stuck market is no longer in `self.markets` at the
    next scan, so it isn't excluded and gets re-picked: Ben Gurion was swapped out at 00:14 and re-picked at 00:25 at
    "$100/day".
    - Fix: remember stuck markets (condition id → until) for e.g. 60 min and keep passing them to `scan(exclude=...)`.
    - Consider excluding siblings of the same event too: Brazil courts Dec and Jun were both stuck, and Ben Gurion
      has Jan/Dec/Nov variants.
  - **B2: dust not valued in equity** (already fixed in 1fddc6b; run E predates it). Cash 109.855 + 0.58 YES is about
    $110.01 real equity, shown as $109.86.
  - **W1, the biggest finding: "uncontested $100/day" markets are the jumpy ones.**
    - Paused share: Ben Gurion 63%, ceasefire 78%, Brazil courts 68%. Contested markets (Walmart, Target, Microsoft,
      unemployment, RZP) were paused 0–2%.
    - The selector ranks them on top because the reward estimate ignores time spent paused, so it systematically
      overrates thin, empty books.
    - Fix: discount expected reward by each market's observed quoting share (history kept per condition id in the
      bot and passed into scan), and/or a thin-book volatility penalty from the 7-day price history.
  - **W2: the fixed 3¢ volatility pause** is the main driver of paused time: 33% of all market time was paused in this
    run. Make it relative to the reward band, like the guard, and/or shorten the pause when the move reverses.
    Test-first on the real tape.
  - **W3: rescans block quoting for 43–65 s** (4 times in 42 min, about 9% of the time). Run the scan as a background
    task.
  - **W4: the cloud proxy recycles connections about every 20 min** ("server_draining"), costing one failed pass each
    time. Add one immediate retry for `TransportError` inside the pass.
  - **W5: tick rounding pushes quotes further out than the chosen band** (LA bid at 0.78 of the band vs 0.6 intended).
    That loses a little reward. Consider rounding toward the mid when it still doesn't cross.
  - **W6: market flipping.** Target Q3 was quoting fine (0% paused, $30/day live) but vanished from the next scan.
    Likely, but unverified: it aged out of the 6 h new-pool window and the wide-book rule then rejected it. Fix: log
    each incumbent's scan reasons; decide whether a quoting, rarely-paused incumbent should keep the new-pool
    exemption.

- **Fixes after the run E debug** (user request; 120 tests pass):
  - **B1 fixed:** stuck markets stay excluded for `stuck_exclude_minutes` (60), **together with their event's sibling
    markets**. `MarketInfo.event_id` now comes from the reward-market API, and `scan(exclude_events=...)` handles it.
    Evidence for siblings: both Brazil-courts dates got stuck, and the Ben Gurion family has three date variants.
  - **W1 fixed:** expected reward is multiplied by the share of time a market actually quotes
    (`apply_quote_share`).
    - It uses the bot's own pause history where it has at least 30 passes.
    - Otherwise uncontested markets (share at the 50% cap) get a prior of `uncontested_quote_share` (0.4), from run E:
      uncontested markets paused 63–78%, contested 0–2%.
    - So an empty $200/day pool now plans at $40/day instead of $100.
  - **W4 fixed (cheap):** a pass failing with `TransportError` is retried at once (once) instead of waiting 10 s.
  - **W6, logging only:** at every rescan each dropped incumbent gets a `dropped` event with its reasons, or
    "outranked ($x/day)" / "not in this scan (filtered before pricing)". Use it to settle the Target-style flips.
  - **Not fixed yet, by decision:**
    - **W2, fixed 3¢ volatility pause.** Its biggest cost was in uncontested jumpy markets, which W1 now
      deprioritises. Re-measure the paused share in run F first. Changing protection needs a test on the real tape.
    - **W3, rescans block quoting about 9% of the time.** Resting orders stay in the book and the guard keeps
      watching, so the reward impact is small. A background scan needs careful concurrency work. Later.
    - **W5, tick rounding.** Small reward loss. Later.

- **Run F** (with B1/W1/W4/W6 fixes, 00:36–00:58 UTC):
  - About $1.4 est. rewards in 15 min, 0 fills. The discount worked: an empty $200/day pool was planned at $40, not
    $100. The `dropped` log worked: "Israel x Iran ceasefire: moved +0.12 in 24h".
  - **But the bot drifted into live sports.** Pickleball "advance to the Quarterfinals / Round of 16" markets:
    - Sofia Sewing jumped **0.80 → 0.42 in one move**. The guard pulled first, then it was swapped out as stuck.
    - Cause: the exclude list only caught "vs."-style sports questions.
    - The end-date filter uses the tournament's end, not the match day.
    - Their night books looked uncontested.
    - The W1 discount on empty $200 pools made $50/day pools like these relatively more attractive.
- **Fix: sports excluded two ways** (122 tests):
  1. **Tag filter:** `selection.exclude_tag_slugs = ["sports", "esports"]`. `tagged_condition_ids()` reads Polymarket's
     own tags via `list_reward_markets(tag_slugs=...)`, covering the top 3,000 by rate plus the newest 200 by
     created_at and start_date. Verified: the "sports" tag covers all the pickleball markets. The bot caches the list
     for 1 h (`TAG_CACHE_SECONDS`); the fetch costs about 20 s per hour.
  2. **Keyword backup:** " advance to the ", "round of 16/32", "quarterfinal", "semifinal", " singles ",
     " doubles ", "win the match".
- **Known limitation:** stuck-market memory lives in the process, so a restart forgets it. Run F re-picked the
  Brazil-courts family right after a restart. Persist `_stuck_until` / `_stuck_events` in the journal.

- **Run G** (sports excluded, from 00:58 UTC): at 34 min, est. rewards $0.97, trading +$1.00, 1 fill.
  - The fill: 50 NO in Israel x Iran ceasefire Nov 4, bought at 0.14 when the NO mid was about 0.16. It held for
    20+ minutes, so it was not informed flow.
  - Stuck swaps worked: Ben Gurion, then Brazil courts. Event siblings were excluded.
  - Proxy drops were retried at once, with no lost passes.
- **Code review of all `pmm/` files** (2026-10-30 ~01:35 UTC). New findings, in priority order:
  - **N1, bug, confirmed in run G: budget split mismatch causes one-sided quoting.**
    - Selection checks capital against the *total* deployable cash. A $46 market (min size 50) fits there.
    - But `bot.step` splits the buy budget *equally* (`per_market = buy_budget / len(markets)`, about $22 each).
      `_fit_budget` then drops one of the two buys.
    - Run G's ceasefire market was quoted **one-sided in 57% of its passes**. That earns a third of the planned
      two-sided score (mid inside 0.10–0.90) and gets fills from one direction only. Its 50-share fill was exactly
      that side.
    - Fix: give each chosen market its planned capital (keep `Candidate.capital` per condition id in the bot) plus
      a share of what's left. Or have `choose()` reject markets whose capital exceeds an equal split.
  - **N2, ranking bias: unmeasured candidates look cost-free.**
    - `measure_costs` replays only the top `measure_limit` (10) eligible candidates. The rest keep
      `trading_daily = None`, i.e. no trading cost, while measured ones carry theirs.
    - Stuck and same-event exclusions are applied *after* measurement, so excluded markets use up replay slots.
    - Fix: apply the exclusions before `measure_costs`, and charge `unmeasured_cost_per_day` to every eligible
      candidate that wasn't replayed.
  - **N3, paper only, minor:** late prints can fill already-cancelled orders (`PaperExchange._dead`) whose cash or
    tokens were reused by the replacement order. Paper cash or tokens can briefly go negative. Live is unaffected.
  - **Still open from before:**
    - B3: the fill price is attributed to the *current* order after a requote. Use exact fills: live
      `list_account_trades`, paper `PaperExchange` fill records.
    - L1: stuck memory is lost on restart.
    - W2: fixed 3¢ volatility pause.
    - W3: rescans block quoting about 9% of the time.
    - W5: tick rounding.
    - `sim.replay_trades` still uses a fixed `guard_move`.
    - `LiveExchange.place` uses `place_limit_order`, which may send an approval transaction on an allowance
      rejection. Fine for a funded account, but `pmm check` / `setup-approvals` should run first.
  - **Reviewed and fine:**
    - quoting.py (prices on the tick grid, never crossing, exit sizes floored);
    - rewards.py (matches the official formula);
    - risk.py, journal.py, fills.py, latency.py (safety rules tested);
    - config loading (unknown keys rejected);
    - dust valuation;
    - the stuck/pause logic;
    - the retry path.

- **All open bugs fixed** (user request, 2026-10-30 ~02:15 UTC; 130 tests, lint clean):
  - **N1, budget split:** `Bot._budgets()` gives each market the capital it was chosen with (+10% headroom),
    scaled down proportionally if cash shrank. Unplanned markets share the leftover. `Bot.planned_capital` is set at
    each rescan.
  - **N2, unmeasured looked free:** stuck and event exclusions are applied *before* `measure_costs`. Every eligible
    candidate the replay didn't reach is charged `unmeasured_cost_per_day`.
  - **N3, paper late fills:** a late print on a cancelled order only fills what free cash or shares allow
    (`PaperExchange._free_for`).
  - **N4, paused exits:** `_finish_exit_if_flat()` also runs on paused passes, so leaving markets no longer linger
    as PAUSED.
  - **B3, fill prices:** exchanges expose `drain_fills()` with the exact (asset, side, price, size, ts) of each
    fill, and the bot journals those, stamped with the mid while the order rested.
    - Paper: from `PaperExchange._fill`.
    - Live: `LiveExchange.drain_fills()` reads `list_account_trades()` and keeps our maker legs
      (`parse_maker_fills`, matching `maker_orders[].maker_address` to our wallet, deduplicated by trade id, only
      trades after start). **This is untested against a real account**, since we can't trade from here; verify it
      on the first live day.
    - Balance-change inference stays as the fallback when no exact feed is available.
  - **L1, stuck memory:** the journal has a `stuck` table (`save_stuck` / `load_stuck`), so exclusions survive
    restarts on the same journal.
  - **Replay guard:** `sim.replay_trades(guard_fraction=...)` mirrors the bot's relative guard, and `measure_costs`
    passes `risk.guard_fraction`.
  - **Still weaknesses, by decision:** W2 (fixed 3¢ volatility pause), W3 (rescans block quoting), W5 (tick rounding).
- **Run G** stopped at 02:03 UTC after 65 min: est. rewards $1.89, trading +$0.25, est. total +$2.14, 1 fill. Run H runs on the
  fixed code.
- **Run H** (all fixes above, `data/h/`), 02:05–04:02 UTC (117 min, ended by its 2 h timeout):
  - **Result:** est. rewards $2.95, trading $0.00, est. total +$2.95. 0 fills, equity flat at $110, drawdown 0.
  - **Counts:** 17 markets used, 17 drops, 10 guard pulls (all before a fill), 8 volatility pauses, 6 stuck swaps.
    3 failed passes, all proxy `httpx.WriteError` wrapped in `TransportError`; each was retried at once and recovered.
  - **N1 verified:** 0% one-sided quoting.
  - **Where the money came from:** 62% from three uncontested markets.
    - Brazil oil-tax courts: $0.72 (20 min quoted).
    - BBC/Trump defamation: $0.69 (54 min, calm).
    - Phantom Blade Steam #1: $0.42 (19 min).
    - The contested Israeli-government markets were steady but paid almost nothing: "formed by Feb 28" made $0.06 in
      113 min.
    - Night hours (02–04 UTC) are the best case for uncontested pools, so don't extrapolate this hourly rate to 24 h.
  - **New finding, S1: the stuck rule fires too early.**
    - `Bot.paused_fraction` judges a market after only `min_samples=30` passes (5 min at 10 s refresh), not the full
      30-min window.
    - So one normal 600 s cooldown right after entry is ">50% paused" and the market is swapped at the next rescan.
    - That swapped out Phantom Blade (the best earner), plus Yashar, RBNZ and Ben Gurion Nov 30, each within about
      10 min of entry.
    - It also blocked Yisrael Beiteinu, a calm market, for 60 min as Yashar's event sibling.
    - Ben Gurion came back under another date after its 60-min exclusion lapsed and stalled again.
  - **S1 fixes proposed, NOT implemented** (the user said not to change switching without a go):
    - judge only after a full window of history, or require at least 2 pauses;
    - exclude repeat offenders for longer.
  - **Switching question (user asked, explained only, nothing implemented):**
    - The bot holds markets because of:
      - the 10-min rescan;
      - the 30% incumbent switch margin;
      - the 3-scan median smoothing;
      - capital limits;
      - switching costs (a rescan blocks quoting, and a new market has no reward history yet).
    - Proposed A/B paper test, waiting for the user's go: 5-min rescan + 10% margin vs current settings, run side by
      side. S1 could ride along as a third arm.

### Runs I–L (2026-10-30, daytime from 13:17 UTC): fixes, then a side scanner

The user asked to fix what needed fixing, rerun, watch the markets with a side scanner, report every 5 min, and fix
any bugs found. Each run below started fresh (new `data/<run>/` folder, new paper account).

**Fixes before run I** (commit 026e7b0):
- **S1, stuck rule:** a market is stuck when paused more than 15 of the last 30 min (absolute paused time,
  `Bot.paused_seconds`), not more than half of the passes seen so far. One 10-min cooldown after joining no longer
  swaps it out.
- **Repeat offenders:** each stuck strike within 24 h doubles the exclusion: 60 → 120 → 240 min, capped by
  `stuck_exclude_max_minutes = 720`. This applies to the market and to its event. Strikes are stored in the
  journal's `strikes` table.
- **Calm siblings stay:** the event-sibling exclusion no longer drops a sibling we already quote.
- **Own orders in live books (live-only bug, important):**
  - Live books contain our own orders. Where we are the only maker they are the top of book, so the size-adjusted
    mid followed our own quotes.
  - Reproduced on the paper engine: after one fill the inventory skew made the quotes walk 1¢ per pass
    (0.51 → 0.50 → 0.49, selling inventory cheaper each time) until the bot paused itself.
  - Fix: `rewards.strip_orders` removes our resting orders from the book before the mid, quoting, the reward estimate
    and the selector (live incumbents).
  - The WebSocket guard (`GuardRef.others_mid`) ignores a side where our own order is the best price. It also
    ignores the gap between our cancel and our replace.
  - Paper books now show our paper orders (`rewards.overlay_orders` in `PaperExchange.books`), so paper runs this
    path.
- A date-dependent selector test broke after 2026-10-30 03:00 UTC; fixed.

**Run I** (3 min) found:
- **Touch-mid clamp (commit 68ab9ce):** the size-adjusted mid skips thin levels and sat at 0.76 over a 0.70/0.75 book
  (Bruno Mars Spotify).
  - The bid went to 0.73, above the 0.725 touch mid, and was filled 11 s later.
  - Bids now stay a tick below the touch mid, and asks a tick above.
  - Run H had quoted on the wrong side of the touch mid in 8.9% of passes.

**Run J** (17 min, +$0.27 est., 0 fills). The side scanner found two selection bugs (commit 9e8f0fe):
- **Quote share over the full window:** the reward discount for pauses used the observed share of passes. One cooldown
  just after joining valued Yashar at $0.21/day (the scanner: $10.84), so it was dropped. Now it is
  1 − paused time / 30 min.
- **Incumbents always priced:** Zelenskyy (a live $48/day pool) ranked just past the 150-book limit and was dropped
  without being priced. The log said "filtered before pricing". Quoted markets are now always shortlisted.

**Run K** (29 min; ended by the agent tool's default 30-min background limit, not by the bot): est. rewards $0.79,
trading +$0.80 realized, est. total +$1.59, 2 fills.
- **The fills:** PPI "6.8% or more" bought 20 YES at 0.28, then sold at 0.32.
  - Both were real prints, which Polymarket's trade feed reported about 5 min late.
  - The sell was hit by a buyer sweeping through 0.34 three seconds after we posted it. No guard can catch that.
  - Paper fills ignore queue position (we fill first at a price level), so paper fills are probably more frequent
    than live.
- **Late-fill journaling (commit 27246a1):** paper fills now carry the print's time, and the bot stamps the last mid at
  or before it. Before, the late sell showed "@0.32 vs mid 0.45", a fake −$2.60 markout; the mid back then was about
  0.31.
- **The A$AP Rocky "Best Rap Album" pause was right:** the scanner saw a 20.5¢ range while we were paused.

**Side scanner `research/watch.py`** (run it with `PYTHONPATH=.`):
- **What it records:**
  - books every 15 s for the bot's markets, markets left within the last hour, and its own top picks;
  - taker prints once a minute;
  - its own selector scan every 5 min, without the incumbent head start.
- **The report (`--report`):**
  1. Pause audit: the move, would-be fills, rewards given up.
  2. Swap audit: what the left market did next.
  3. Selection overlap.
  4. What each set actually paid in the 30 min after a scan: a standard quote against the sampled competition, with
     pauses counted as zero.

**Findings so far (one daytime hour; too little to act on):**
- **Pick-time estimates are about 2x optimistic.** Competitors arrive within minutes in the daytime (Google
  Image-to-Video: 24% share at the pick, 1.4% a few minutes later) and markets pause.
  - On the same live book, the selector and the in-market estimate agree within a few cents, so this is not a bug.
- **Switching (run K, 4 scans):** the scanner's picks would have paid $39.24/day and the bot's set $37.51/day.
  Following the scanner more aggressively would gain only about 5%, before switching costs.
  - The bot's slowness to leave is by design: 3-scan median smoothing plus a 30% incumbent margin.
  - The ECB market showed it: $16.55/day in the smoothed ranking while the live book said about $2/day.
- **Daytime earns less than night:** run K made about $1.60/hour of estimated rewards, and run H about $1.50/hour at
  night, but run J only about $1/hour. Don't extrapolate any single hour.

**Run L** (5 min) found a paper engine bug (commit c1b3a4d):
- A bid at 0.25 appeared over our 0.247 ask. Live, the exchange fills that at once. In paper, the WebSocket guard
  cancelled the order first, which made paper faster than the exchange.
- Now `PaperExchange.cross_top` fills crossed orders before the guard pulls (a no-op live).
- A flash order that lasted about 10 s also caused a 10-min volatility pause. That is W2 (fixed 3¢ rule), worst in
  wide books. Not changed.

**Run M** (28 min; est. rewards $1.47, trading −$5.50, est. total −$4.03, 4 fills). It found the worst bug of the day
(commit ef908e4):
- **The trade:** the bot sniped a 5-min-old pool on a brand-new market (Trump approval ≥ 39.0 on Nov 6) with book
  0.01/0.99 and no trades ever.
  - The "mid" read 0.50, so we bid 0.47.
  - Traders arrived at 0.21/0.27, our bid was hit about 23¢ above the price, and the position marked −$4.60.
- **Fix:** `selector.no_price(book, risk.max_touch_spread=0.2)` flags a market that never traded (`book.last_trade` is
  None) and whose others' bid and ask are more than 20¢ apart. The bot pauses it and the selector rejects it, snipes
  included.
  - A blanket 20¢ rule would have removed 35–65% of the night runs' estimated rewards. Wide books in markets that
    did trade (Brazil courts, Ben Gurion, Phantom Blade) have a price and keep quoting.
- **Other fills:**
  - SNB "increase" was hit at 0.36 before a move to 0.32 (−$0.80): ordinary adverse selection.
  - Shas was bought at 0.37 (mid 0.405); the late-fill fix journaled it at its real trade time.
- **Switching (scanner section 4, 3 scans):** picks $66/day, bot $68/day. At the 14:23 scan the picks paid $47 against
  $96 promised, while the bot's set paid $63. Holding was right.
- The report's "bot's own estimate" column is now time-weighted (commit 07710a7).

**W2 fix: a pause needs the move to hold** (user request; commit c0ca2d3):
- **Problem:** in thin books one order flashing or flickering at the top moved the size-adjusted mid 3¢ and back
  within a pass, and each cost a 10-min pause.
  - Run L: a ~10 s flash bid in ISM.
  - Run N: an ask flipping 0.65/0.73 in Anthropic "#2 AI lab", which cost about $0.34 of rewards while the scanner
    saw the price flat.
- **The rule now:**
  - A 3¢ move within 120 s marks the market *unconfirmed* (`RiskManager.unconfirmed`, pause reason "price jumped,
    checking it holds"). It doesn't quote that pass.
  - If the next pass still shows the move, the 10-min cooldown starts as before.
  - If the price came back, the flash is dropped from the window and quoting resumes.
  - A real move is never quoted into. It just pauses one pass later.
  - `risk.vol_confirm = false` restores the old rule.
  - The journal logs a `pause_change` event when a held-back move is confirmed.
- **Replay on all journaled mids of runs D–N** (`research/pause_replay.py`):
  - cooldowns 33 → 30, exactly the three flashes (Israel×Iran in run E, ISM in run L, Anthropic in run N);
  - paused time 263 → 251 min;
  - no real print reached our quotes in the 13 freed minutes. That sample is small.
- `sim.replay_trades` keeps the one-pass rule. It works on one-minute mids built from trades, which don't flicker.
- **Live A/B, first try:** run O (the fix) ran next to run N (the old rule) from 15:07 UTC. It ended after 50 min, when
  run N halted on the bug below.
  - 50 min: N earned $2.11 est. with 5 cooldowns; O earned $1.84 with 6 cooldowns, all confirmed real moves.
  - No flash happened, so the fix had nothing to save.

**Runs N/O (15:07–16:00) found two problems** (commit b55746f):
- **Late fill after leaving a market (bug):**
  - Run N dropped MetaMask "by June" at 15:56:45. At 15:57:30 the trade feed reported a fill on an order from before.
  - Nothing tracked the market, so its 20 NO shares counted as $0. Equity read $96.20 (the real figure was about
    $106) and the $10 daily loss limit halted the bot on a loss that did not exist.
  - Live, the shares would also never have been sold.
  - Fix: `Bot._known` remembers every market quoted. A fill on one we left puts it back into exit mode (`revived`
    event), checked at the start of each pass and after the books are read, so the shares are valued and sold.
- **Correlated markets (risk):**
  - Both runs held MetaMask "by March 31" and "by June 30" (same event). At about 15:55 MetaMask-token news moved
    YES 0.175 → 0.33 and 0.26 → 0.51.
  - Buyers took our offers on the way up in both markets: −$6.80 in each run. That's ordinary adverse selection on
    news; the guard can't stop a fill that happens in the same instant as the jump.
  - New `selection.max_markets_per_event = 1`, so one news item hits at most one market.
- **Second A/B (from about 16:03 UTC), on identical new code:** run P has `vol_confirm = false` (old rule) and run Q has
  `vol_confirm = true` (the fix), each with a side scanner. Compare them with
  `python scratchpad/compare_ab.py data/p data/q` (a copy is in the session scratchpad).
- **A/B result (16:02–17:02 UTC, 60 min, identical code apart from `vol_confirm`):**

  | | P (old rule) | Q (W2 fix) |
  |---|---|---|
  | Est. rewards | $5.19 | $5.12 |
  | Trading | −$2.80 | −$2.80 |
  | Total | +$2.39 | +$2.32 |
  | Quoting / paused | 205 / 38 min (16%) | 203 / 38 min (16%) |
  | 10-min cooldowns | 4 | 4 (4 checks, all confirmed) |

  - No flash happened that hour, so the fix had nothing to save. On real moves it behaved like the old rule, plus one
    10-s check each.
  - Keep it: it is safe, and the replay shows it removes the false pauses when they happen (3 in about 4.4 h of
    earlier data). Expect a small gain.
  - Same fill in both runs: Bank of Brazil "increase" was hit at 0.46 (YES-equivalent) before a jump to 0.595
    (−$2.70). Ordinary adverse selection.
  - The one-market-per-event cap held: Luke Combs and Justin Bieber (same "2027 Big Game halftime" event) were held
    one after the other, never together.
  - The best hour of the day: about $5.20/h of estimated rewards, +$2.39 net after the bad fill. Daytime, mostly
    uncontested pools; estimates only.
- **Then both runs halted on the $10 daily loss limit at 17:34 UTC.** These were real (paper) losses, not a bug: the
  equity matches the positions.
  - 93 min in total: est. rewards about $6.45, trading −$10.40, net about −$3.95 in each run.
  - Four fills, each one taker sweeping our quote just before a jump:

    | Market | Fill | Then | P&L |
    |---|---|---|---|
    | Bank of Brazil "increase" | ask 0.46 | 0.425 → 0.595 | −$2.80 |
    | Justin Bieber halftime | bid 0.28 | 0.32 → 0.075 | −$4.10 |
    | Pacifica token "by March" | bid 0.73 | 0.765 → 0.585 | −$2.90 |
    | Bank of Japan | | | −$0.60 |

  - **Pattern of the day:** the thin, uncontested pools pay the best rewards because nobody else wants to quote them.
    When news comes, we are the only liquidity, so we are the counterparty of the informed trade. Every −$2 to −$5
    loss today came from such markets: Trump approval (−$4.60), MetaMask (−$6.80), Brazil, Bieber, Pacifica.
  - **Open question for the user:** how to cut this adverse selection. Options:
    - exclude announcement-type markets (performer appearances, token launches, approval-rating thresholds);
    - wider quotes in uncontested pools;
    - exclude a market or event for 24 h after an adverse fill;
    - a smaller daily loss limit per market.
- **W2 A/B over the full 93 min:** Q skipped 2 flashes. That gave 9 vs 11 cooldowns, 295 vs 288 min quoting, 128 vs
  136 min paused and +$0.08 in rewards. A small gain, as expected.

### Liquid vs thin markets (2026-10-31, user request)

**Analysis of all of 2026-10-30's runs** (scratchpad `liquid_vs_thin.py`; a market is "liquid" when our median
estimated share is under 20%):

| Per market | Liquid (57 markets, share ~6%) | Thin (46 markets, share ~50%) |
|---|---|---|
| Est. rewards | $7.20/day | $41.70/day |
| Fills | 13, 0.8/h | 5, 0.5/h |
| Fill P&L 10 min later | −$0.91 in total (from −2.60 to +3.40) | −$13.90 (all 5 lost) |
| Net | about +$5.80/day | about +$8.40/day, lumpy |

- In liquid markets our share grows roughly linearly with size, so reinvested rewards compound. In thin markets we
  already hold about 50% of the pool, so more size only adds risk.
- **Every losing thin fill came with no warning:** the book was calm 50 s before, and the first print of the burst
  hit our quote.
  - We were often the best price (Bieber: our bid 0.28 vs others 0.25).
  - 4 of the 5 biggest losses were announcement markets (token launches, a halftime appearance).
  - So a faster guard can't help.

**New options** (commit 73fdd57):
- `selection.max_share` / `min_share` / `min_volume_24h`: pick the market kind.
- `quoting.alone_band_fraction`: alone in the band, quote near its edge. Same share, so small moves don't reach us.
- `risk.burn_after_fill_hours`: after a fill, leave the market and its event.

**A/B from 15:30 UTC:**
- Run R (liquid): `max_share = 0.3`, `min_volume_24h = 3000`.
- Run S (thin + guard): `min_share = 0.3`, `alone_band_fraction = 0.85`, `burn_after_fill_hours = 24`, plus the
  exclude keywords "launch a token", "appear at", "halftime" and "approval rating".
- Both use all of yesterday's fixes and W2. Compare them with
  `compare_ab.py data/r data/s 1 "A liquid" "B thin"`.
- At the start, R quoted 3 markets (about $4.10/day estimated) and S only 1 (Trump–Musk, about $20/day). The thin
  filters leave few candidates.
- R was replaced by run T with `min_volume_24h = 100`; the $3,000 floor was arbitrary. T found 4 markets for about
  $20.60/day estimated, against R's 3 for $4.10.

**Six runs in parallel, compared over the same hour (15:39–16:39 UTC)** (user request). Each is a $110 paper account
on the same code:

| Run | Setting |
|---|---|
| T | Liquid: share ≤ 30%, ≥ $100 traded in 24 h, band 0.4/0.6 |
| U | T with closer quotes: band 0.4 only |
| V | T with double size on 2 markets (`size_multiplier = 2`, `max_markets = 2`): tests whether rewards scale with size ("grind it up") |
| W | No market-kind filter, with S's guards |
| X | T with far quotes: band 0.8 only |
| S | Thin + guards, as above |

- Share thresholds of 15% and 50% were tried first and dropped: at the time they picked exactly the same markets as
  T, because the best-paying markets were all contested.
- Compare the runs with scratchpad `compare_multi.py 15:39:10 60 t:... u:...`.
- **Hour result (15:39–16:39 UTC):**

  | Run | Markets over the hour | Est. rewards | Trading | Fills (P&L 10 min later) | Lowest equity |
  |---|---|---|---|---|---|
  | T | 9 | $0.47 | +$2.10 (one lucky fill) | 1 (+0.70) | $110.00 |
  | U | 9 | $0.53 | +$0.01 | 1 (+0.01) | $110.00 |
  | V | 4 | $0.57 | $0 | 0 | $110.00 |
  | X | 4 | $0.02 | $0 | 0 | $110.00 |
  | W | 13 | $0.77 | +$0.01 | 1 (+0.01) | $110.00 |
  | S | 2 | $0.45 | $0 | 0 | $110.00 |

  - **Takeaways:**
    - No news hit any run, so no losses that hour.
    - Far quotes (X) kill the rewards. Drop band 0.8.
    - Double size (V) earned more on 2 markets than T on 4, about 2.4× per market: the "grind" scaling holds.
    - Closer quotes (U) gave about +13% over T with a flat fill.
    - All markets + guards (W) earned the most rewards. In the daytime it picks mostly contested markets anyway.
    - Thin + guards (S) earns a lot per quoting minute but rarely finds a market that passes.
  - One hour is a small sample. Only X and V's scaling are clear signals.
- **Final (15:39–17:29 UTC, 110 min; each run then ended at its 2 h limit):**

  | Run | Markets | Est. rewards | Trading | Total | Lowest equity |
  |---|---|---|---|---|---|
  | W (all markets + guards) | 21 | **$1.75** | −$0.38 | +$1.37 | $109.52 |
  | T (liquid) | 14 | $0.76 | +$2.80 (lucky fills) | +$3.56 | $110.00 |
  | U (closer quotes) | 16 | $0.90 | −$0.18 | +$0.72 | $109.32 |
  | V (2× size, 2 markets) | 7 | $0.76 | $0 | +$0.76 | $109.80 |
  | X (far quotes) | 8 | $0.10 | +$0.20 | +$0.30 | $109.70 |
  | S (thin + guards) | 8 | $1.15 | −$1.10 | +$0.05 | $106.20 |

  - **Run S's one fill:** Tate McRae "#1 US song", bought at 0.51 with the mid 0.55, then the mid went to 0.47.
    - The burn worked: the bot left the market at once and only tried to sell.
    - The $106.20 low was a momentary mid flash to 0.32, not a realized loss.
    - S's thin markets kept turning contested (our share 17% → 6% → 3% → 1%), so thin pools don't stay thin in
      the daytime.
  - **Recommendation:**
    - W as the base: all markets plus the guards (edge quoting when alone, burn after a fill, announcement keywords).
    - Quotes at band 0.4 (U: +18% rewards over T).
    - Size growing with equity (V: per-market rewards scale about 2×).
    - Confirm it over a longer run that includes a night. Then go live small and compare with real payouts.

### 6-hour test, 2026-11-01 01:37–07:37 UTC (night into morning; user request, no checks until it ends)

Five detached paper runs (`setsid nohup timeout 21600`), each a $110 account in `data/6h/<name>/`, plus the side
scanner on `rec`:

| Run | Setting |
|---|---|
| rec | The recommendation: all markets + guards (`alone_band_fraction = 0.85`, `burn_after_fill_hours = 24`, announcement keywords) + band 0.4 only |
| guards | All markets + guards, band 0.4/0.6 (yesterday's best run, W) |
| rec2x | rec with `size_multiplier = 2` on 2 markets (the "grind" scaling over a long window) |
| liquid | Share ≤ 30%, volume ≥ $100, no thin guards (run T) |
| plain | No kind filter and no thin guards: the control |

Compare them with
`compare_multi.py 01:37:06 360 6h/rec:... 6h/guards:... 6h/rec2x:... 6h/liquid:... 6h/plain:...`.

**Result (01:37–07:37 UTC, 360 min):**

| Run | Markets | Est. rewards | Trading | Total | Fills | Lowest equity |
|---|---|---|---|---|---|---|
| plain | 36 | **$16.30** | −$1.26 | **+$15.04** | 18 | $106.00 |
| rec | 31 | $6.36 | −$1.16 | +$5.20 | 9 | $106.60 |
| guards | 36 | $5.89 | −$2.51 | +$3.37 | 11 | $105.70 |
| rec2x | 17 | $4.87 | −$4.18 (one −$4.40 fill) | +$0.69 | 3 | $105.52 |
| liquid | 36 | $5.54 | −$5.39 | +$0.15 | 11 | $103.49 |

- **Why plain won: a bug in the guarded runs, not the guards themselves** (fixed in the next commit).
  - Edge quoting at 0.85 of the band was rounded away from the mid onto the band edge, where orders score nothing.
  - Bank of England "increase": plain took a 50% share ($5.05); rec took 0% in 116 of its 238 passes ($0.86). The
    same happened in Bank of Israel and China CPI.
  - Even plain had a quote on the band edge in 18% of its passes (rec: 19%).
  - Fix: bids stay at least a tick inside mid − band, asks inside mid + band.
- **Other findings that hold:**
  - At night, thin pools paid most and the fills cost little: plain made 18 fills for −$1.26.
  - The liquid-only run was not safer that night: −$5.39 trading, lowest equity $103.49.
  - Double size (rec2x) took one −$4.40 fill: bigger size also means bigger single losses.
- **Next step:** rerun rec and guards against plain on the fixed code before choosing a default.

### Second 6-hour test, 2026-11-01 11:02–17:02 UTC (daytime; band-edge fix c9b8bda; no checks until it ends)

The same five configs as the night test, in `data/6h2/<name>/`, with the side scanner on `rec`. Compare them with
`compare_multi.py 11:02:13 360 6h2/rec:... 6h2/guards:... 6h2/rec2x:... 6h2/liquid:... 6h2/plain:...`.
- **Extended to 20:00 UTC** at the user's request:
  - the `timeout` wrappers were killed with SIGKILL, so the bots kept running with their paper accounts;
  - a detached `sleep; kill -TERM` stops them at 20:00 (PIDs in `data/6h2/pids`);
  - full window 11:02–20:00, 538 min.
- **At 16:14 (312 min in):**
  - guards +$12.72 total ($11.02 rewards, +$1.70 trading);
  - rec +$12.18 ($13.90 rewards, −$1.72);
  - plain +$9.79 ($11.13, −$1.34);
  - rec2x +$5.18;
  - liquid +$1.34.
  - With the band-edge fix, the guarded versions now beat plain.
- **Final (11:02–20:00 UTC, 538 min, daytime, fixed code):**

  | Run | Markets | Est. rewards | Trading | Total | Fills | Lowest equity |
  |---|---|---|---|---|---|---|
  | **guards** | 67 | $20.75 | −$0.26 | **+$20.49** | 5 | **$108.10** |
  | plain | 61 | $21.21 | −$5.77 | +$15.44 | 12 | $101.95 |
  | liquid | 49 | $7.80 | −$1.92 | +$5.88 | 9 | $106.19 |
  | rec (band 0.4 only) | 40 | $15.85 | −$10.75 | +$5.10, **halted 16:56** | 15 | $99.25 |
  | rec2x | 25 | $7.80 | −$12.31 | −$4.50, **halted 18:50** | 3 | $97.69 |

  - **Closer quotes (rec) earn more until informed flow arrives.** Between 16:09 and 16:51 four fills
    cost it −$14.16, and the daily loss limit halted it.
    - Thriller chart −$3.60 (guards took this one too).
    - Walmart comp sales −$4.00.
    - Anthropic "best AI agent" −$3.96: bid 0.56, the price crashed to about 0.33.
    - Chile central bank −$2.60.
    - The guards run, on band 0.4/0.6 chosen per market by replay, took 5 fills in total and was never below $108.10.
  - **Double size doubles single losses:** rec2x lost −$4.13 (Anthropic) and −$6.00 (Z.ai, 40 shares).
  - **The announcement filter paid off:** plain lost −$5.70 on "TownSquare launch a token", which guards skips.
  - **Recommendation now: guards as the default.** All markets; `alone_band_fraction = 0.85` (with the band-edge
    fix); `burn_after_fill_hours = 24`; the announcement keywords; per-market band 0.4/0.6; size 1×.
    - Next: a night run of guards vs plain on the fixed code (the first night test had the band-edge bug), then a
      small live test to compare with real payouts.
    - These are estimates: about $2.30/h for guards in the daytime, but pick-time estimates ran about 2× optimistic
      in the scanner checks, and no real payout has been seen yet.

### Guards is now the default; 10-hour test 2026-11-02 19:16 → 2026-11-03 05:16 UTC (evening + night)

- Commits 22630ae and b8ddd10 make the guarded settings the code and example defaults:
  - `alone_band_fraction = 0.85` (0 = off);
  - `burn_after_fill_hours = 24`;
  - announcement keywords in `DEFAULT_EXCLUDES`.
- The bot tests' shared setup switches the first two off. Tests of those features switch them on explicitly.
- The runs: `data/10h/guards` (the defaults) against `data/10h/plain` (`alone_band_fraction = 0`,
  `burn_after_fill_hours = 0`, no announcement keywords), plus the side scanner on guards.
  - The user asked for a status at 5 h (about 00:17 UTC) and a final report at 10 h.
  - Compare them with `compare_multi.py 19:16:38 <minutes> 10h/guards:... 10h/plain:...` (the script assumes
    today's date, so pass the window carefully after midnight).
- **Status at 5 h (19:16–00:17 UTC):**
  - guards: $7.77 rewards, −$10.63 trading, −$2.86 total, 12 fills, 9 markets burned. **Halted at 23:02** on the
    daily loss limit (equity $99.37).
  - plain: $10.81 rewards, −$7.25 trading, +$3.56 total, 13 fills, lowest equity $101.64.
  - **No valuation bug:** equity matches the positions.
  - The largest loss, in both runs: NVIDIA "largest company", NO bought at 0.49 (+$0.90 after 10 min). YES then went
    to 0.795, −$5.70, while the exit-only sell never filled.
  - Thin-book mids swing equity by about ±$2 between passes, so the halt fired on a dip.
- **guards2:** a fresh $110 run of the defaults, from 00:17 to 05:16 UTC, for the second half next to plain
  (`data/10h/guards2`).
- **The container restarted at 00:46:53.** It killed guards2 and plain (paper state lives in memory, so plain's open
  positions were lost).
  - From 00:17 to 00:47: guards2 $1.77 rewards, no fills; plain $1.76 rewards, +$3.62 trading.
  - Restarted fresh as `data/10h/guards3` and `data/10h/plain3`, 00:47 → 05:16 UTC. That window is the clean
    second-half comparison.
- **A second container restart came at 01:08:23.** Disk (30 GB free) and memory (15 GB free) were fine, so the
  restarts come from the host, not from the runs.
  - The night is now split into segments, each a fresh guards/plain pair started together:
    - 3: 00:47–01:08;
    - 4: from 01:09.
  - `scratchpad/relaunch_10h.sh <n>` starts segment n after another restart.
  - Lesson: unattended multi-hour runs in this cloud session are fragile. Paper state lives in memory, so a restart
    loses it. Long tests belong on the user's machine or a VPS.
- **Final (19:16 → 05:16 UTC, stitched from four segments; scratchpad `final_10h.py`):**

  | Segment | guards | plain |
  |---|---|---|
  | 1 (19:16–00:17) | −$2.86 (halted 23:02) | +$3.56 |
  | 2 (00:17–00:47) | +$1.77 | +$5.38 |
  | 3 (00:47–01:08) | +$0.90 | +$1.09 |
  | 4 (01:09–05:16, night) | **+$15.91** ($14.70 rewards, 5 fills, lowest $109.50) | **+$15.69** ($14.79 rewards, 3 fills, lowest $110.00) |
  | **Total** | **+$15.73** ($25.15 rewards, −$9.42 trading, 17 fills) | **+$25.73** ($28.46 rewards, −$2.73 trading, 18 fills) |

  - **Takeaways:**
    - Late night is the best time: about $3.80/h each in segment 4, with almost no fill losses.
    - At night guards ≈ plain. The 10 h gap comes from the evening: guards' halt after the NVIDIA position and other
      fills, then 75 min sitting out.
    - Across both fair long tests (9 h daytime and 10 h evening/night): guards +$36.22, plain +$41.17. No clear
      winner, within the noise of a few fills.
  - **Conclusions:**
    - Keep the announcement filter: it avoided a −$5.70 fill. Keep edge quoting: no harm seen.
    - Reconsider the 24 h burn: shorter, or thin-only.
    - The real risk is holding a position while the market runs away (NVIDIA −$5.70 in both runs). Next ideas:
      - a per-position stop (time or loss) that exits at the market;
      - a daily-loss check on a smoothed valuation, since thin-book mids swing equity about ±$2.
    - Then a small live test against real payouts.

### 2026-11-03: fixes from the data, then a 6-run comparison to 00:00 UTC

**Fixes, each checked on the past runs first:**
- No per-position stop. `research/stop_study.py`: selling at the others' best price after a $1.50–3 loss would
  have cost $29–81 more than holding, over 88 fills.
- `burn_after_fill_hours` now defaults to 0. `research/burn_study.py`: staying after a fill was worth
  +$5.77 to +$15.36.
- The daily loss limit judges the median of the last 6 readings (`loss_check_passes`).
- New default exclusions:
  - charts (#1/#2, song, Steam, box office, …);
  - AI/company rankings;
  - war news (ceasefire, Houthi, Putin, Israel x Iran, Ben Gurion).

  `research/category_study.py` and `research/keyword_whatif.py`: excluding them would have saved about $20 over
  the past runs, and they are 4% of the current pools.
- `risk.quiet_hours_utc` (default off). `research/hour_study.py`: fills cost −$0.43 per market-hour from 15–18
  UTC, against $0.48 of rewards.

**Runs, all ending 00:00 UTC on 2026-11-04** (`data/2h/<name>`; 15-min checks with scratchpad `interval.py`):
- From 15:18: v3 (the new defaults minus the new keyword list, since run configs carry an explicit keyword list),
  guards (burn 24 h) and plain.
- From 16:07: v3q, guardsq and plainq, each identical to its partner except `quiet_hours_utc = [[15, 18]]`.

**Result (15:18 → 00:00 UTC): all six runs hit the $10 daily loss limit on trading.** Totals include estimated rewards.

| Run | Est. rewards | Trading | Total | Halted at |
|---|---|---|---|---|
| plain | $24.91 | −$10.71 | **+$14.19** | 23:25 |
| guards | $14.75 | −$10.60 | +$4.15 | 20:20 |
| v3q | $13.44 | −$12.20 | +$1.24 | 22:23 |
| guardsq | $13.29 | −$12.20 | +$1.09 | 22:23 |
| plainq | $11.33 | −$12.50 | −$1.17 | 22:23 |
| v3 | $8.80 | −$11.38 | −$2.58 | 18:21 |

- **Quiet hours did not help that evening.** The quiet runs lost about $12 after 18:00, with the same positions in
  all three, so they halted together at 22:23.
- **The 15–18 window was net positive** for the quoting runs: +$1.1 to +$3.9 against the quiet runs' +$0.26.
- **Losses by kind:**
  - Earnings markets: Sonos −$4.80, Williams-Sonoma, La-Z-Boy. Now excluded (commit 523ad0c).
  - Meta "AI lab": now excluded.
  - Company valuations: Epic Games −$4.00, Anthropic $1.275T −$2.90/−$3.20, Glean, Canva −$3.00.
    `valuation_whatif` keeps them: rewards $25.51 against −$16.34 of 10-min fill P&L over all runs. The damage
    came from holding positions that kept drifting.
- **Lessons:**
  1. The daily loss limit counts trading only: today's rewards are paid at midnight UTC, so they aren't in equity.
     Every run stopped earning once trading reached −$10, though the rewards estimate was higher.
  2. All decisions now hinge on the rewards estimate, which has never been checked against a real payout. A small
     live test is the most valuable next step.

### Small-account paper tests (2026-11-05, user request)

- `config.small.toml`: the guarded defaults scaled to about €25 ($27).
  - 15% reserve, 1 market, $10 per-market and $15 total inventory caps, $4 daily loss limit.
  - No reward market takes fewer than 20 shares (1805 of the top 3000 need 20, the rest 40–1000). A two-sided
    20-share quote locks about $19.20 at any price, so €25–30 fits exactly one market.
- **Live trading can't run from this cloud session:** US geoblock, and no keys here. The live test happens on the
  user's machine with `config.small.toml`.
- **Four paper runs from 14:55 UTC** (12 h limit, user updates every 30 min with scratchpad `small_multi.py`):

  | Run | Cash | Setting |
  |---|---|---|
  | small25 | $27 | guarded |
  | small30 | $32 | guarded |
  | small30plain | $32 | plain: no edge quoting, old keyword list |
  | small30mid | $32 | guarded, mid 0.20–0.40 only (the user's "30¢") |

  - The first €25 run (`data/small`) was killed by a worker restart at about 14:5x.

- **What happened (14:55–19:21 UTC):**
  - 15:27: one buyer moved US median home value $403–407k from 0.435 to 0.60 and filled small25/30/30plain
    (20 NO at 0.54). Sold at 17:27 at 0.46: −$1.60 each.
  - **€25 is too small.** After that fill it had $16.20 cash and a new market needs ~$19, so it sat idle for 2 h.
    The same happened to small30mid after an expensive-side fill (20 NO at 0.72, Elon tweets). **€40 is the
    practical minimum**; `config.small.toml` is now €40 ($43), $20 total inventory, $5 daily loss limit.
  - small30mid held those 20 NO for 40+ min with **no sell order**: the Elon book flickered (a 0.36–0.38 bid
    came and went, mid 0.24 ↔ 0.39), every flicker re-paused the market, and a pause pulled every order.
  - 19:13: **"Israel military action against Lebanon on November 24"**, others' book 0.09 / 0.71, we were alone
    at 0.35 / 0.46. One buyer moved it 0.40 → 0.65 and filled small25, small30 and small30plain at once (NO at 0.54);
    all three hit the daily loss limit and halted.
- **Fixes (d8b5e7b and the next commit):**
  - `risk.exit_during_pause` (default on): a paused market keeps a sell up for held shares at the cheapest other
    seller's price (`quoting.pause_exits`), never below it.
  - `selection.max_others_spread` (default 0 = off): skip books whose others' spread is wider than a price.
    Off because over all paper runs wide books still netted +$0.41/market-hour above 0.30 and +$0.83–1.42 at
    0.10–0.30; tight books under 5¢ were the losers (−$52 over 269 market-hours). Scratchpad `wide_study.py`.
  - War-news keywords added to the defaults (hezbollah, military action, lebanon, target israel, hamas,
    airstrike, invade, invasion): $10.41 of rewards against −$10.12 of fills over all runs, and all three halts.
- **Two fixed runs from 18:23 UTC, 3 h** (`data/fix40`, `data/fix40wide`, €40, code d8b5e7b, so *without* the
  new war keywords): fix40 = fixes on; fix40wide = also `max_others_spread = 0.30`.
  - fix40 was filled in the same Lebanon jump (20 NO at 0.54) and kept offering them at 0.39–0.41 (and 0.91–0.92
    when the 0.6 bid flickered away). Its "+$1.40 trading" at 19:21 is a flicker mark (mid 0.39); the real value
    is about −$3.80. fix40wide never quoted that book (0.62 wide).
- 19:23: the all-fixes copy (`data/fix40v2`, code with the war keywords) quoted nothing: the reserved new-pool slot
  took the only slot (max_markets = 1) for a $0.33/day Elon pool and the set fell below the $1 payout minimum,
  while RBNZ ($23.60/day) passed. Fixed in b024def (a new pool reserves a slot only when there are slots to
  spare); the copy restarted at 19:28 and the scan picked RBNZ.
- **20:08 container restart** killed every run. fix40, fix40wide and fix40v2 continued as `data/<run>-b`
  (code b024def, their own configs) to 21:23; the older small runs were not restarted (three had halted).
  Positions held at the restart are counted at their mark then. Scratchpad `fix_final.py` stitches the halves.
- **Results to 21:23 UTC** (€40 paper accounts, estimated rewards + mark-to-mid trading):

  | Run | Ran | Rewards | Trading | Total |
  |---|---|---|---|---|
  | fix40v2: all fixes incl. war block | 113 min | $2.08 | +$0.50 | **+$2.58** |
  | fix40: no war block | 177 min | $3.44 | −$2.50 | **+$0.94** (Lebanon fill −$3.60) |
  | fix40wide: + max_others_spread 0.30 | 177 min | $1.63 | −$2.25 | **−$0.62** |

  - Pause exits work: fix40wide sold 20 NO of a JGB-yield market (bought 0.649) at 0.65 and 0.637 while paused.
  - The wide-book skip was the worst of the three, as the history said: keep it off.
  - "Kai Cenat finish his GTA marathon" ($500/day pool, live stream) drew all three at 20:09: fills NO 0.35 →
    sold 0.24 (−$2.20) and NO 0.31 (open, +$1.10 at the end). Too little data to exclude live-stream markets yet.

### 5-hour comparison, 2026-11-06 13:41–18:41 UTC (all fixes, code 5fd8019; user request)

- Four paper runs, `data/r5/<run>-1`, configs `data/r5/<run>.toml` (each one change from `config.small.toml`).
  Scratchpad `r5_launch.sh` relaunches dead runs as new segments, `r5_status.py` adds segments up. No restarts.

  | Run | Rewards | Trading | Total | Worst dip | Fills |
  |---|---|---|---|---|---|
  | all40: `config.small.toml` (€40) | $4.75 | +$1.09 | **+$5.84** | −$0.37 | 6 |
  | all30: same at €30 | $4.08 | +$1.46 | **+$5.53** | −$0.10 | 5 |
  | nostream40: + "marathon", "kai cenat", "livestream", "subathon" | $3.32 | +$1.09 | **+$4.41** | −$0.10 | 6 |
  | noedge40: `alone_band_fraction = 0` | $5.46 | −$1.17 | **+$4.29** | −$1.17 | 6 |

  - No halts, no bugs; the late-fill revive unwound a Paraguay fill printed after the bot left that market.
  - Edge quoting: no-edge earned $0.71 more rewards but $2.26 less on trades (same fills, worse prices). Keep 0.85.
  - Live-stream markets: +$1.43 of rewards for one −$0.50 fill (Kai Cenat Nov 16, NO 0.14 → 0.115). Not blocked.
  - €30 still went idle after a 0.70 fill ("no market passes" in its last hour) and earned $0.67 less in rewards;
    its better trading is one fill it could not afford. €40 stays the recommendation.
  - Trading includes open positions at mid: all40 ended holding $21 of shares (15 YES Jynxzi 0.70 → 0.655,
    20 NO Kai Cenat 0.14 → 0.115, 12.2 NO Treasury 5.06% 0.70 → 0.73) next to $23 cash.

### Overnight run 2026-11-08 13:13 → 2026-11-09 06:00 UTC (user request; updates every 4 h)

- Same four configs as r5 in `data/r6/` (+ `realized40` from 17:10). Scratchpad `r6_launch.sh` (halt-aware since
  19:13: a run that halted today stays off until 00:00), `r6_status.py`, `r6_periods.py` (per time of day),
  `robust_end.py` (segment ends valued at the last tight-book price).
- **Bug 1, market picks (51e7c92):** scans read thin books in their empty moments and price them at half the pool.
  13 picks on $400/day of estimates read $114/day once quoted (Miami home value $60 vs $4.40, Bank of Korea $32 vs
  $1.06); the bot switched every 10 min and came back to the same markets. Now `selection.realized_hours = 3` caps a
  market's estimate at its live average while we quoted it. Scratchpad `pick_vs_live.py`, `scan_jitter.py`.
- **Bug 2, phantom loss halts:** held shares were valued at the size-adjusted mid, which jumps when one order leaves a
  thin book. 18:21: "US gas $4.05 (High)" 0.22 ask left, next 0.93 → 20 NO bought at 0.81 (worth ~0.805) read
  −$7.80 → four runs halted. e4077dc used Polymarket's display rule (touch mid ≤ 10c, else last trade), **but the
  book's `last_trade_price` is market-wide** (both tokens report the same 0.760 on Japan Q3 GDP 0.8–1.6%, a NO trade)
  → 22:21: 15 NO at 0.768 read −$8.42 → all five halted. Final (8eb574c, 6a0a1e5): touch midpoint while the spread is
  ≤ 10c, else the last tight midpoint clamped into the others' current bid/ask; never tight → the mid.
- Restarts as segments: −2 at 19:13 (all on e4077dc; originals with `realized_hours = 0`), −3 at 22:35 (8eb574c),
  −4 at 22:38 (6a0a1e5). The 19:11 relaunch after the first halts was wrong (fresh accounts skip the loss limit):
  set aside as `data/r6/wrongly-relaunched-*`.
- **Live-path check before the user's $40 live demo:** all 18 SDK calls of `LiveExchange` and the fields they read exist
  in polymarket-client 0.14 (no live tests exist; no orders can be sent from the cloud). Every ERROR in 35 recent logs
  was a network error (98 `TransportError`s, never more than 2 in a row), all recovered.
- **Final, 13:13 → 06:00 UTC** (segment ends valued at the last tight-book price; the four originals lost 18:21–19:13
  and 22:21–22:35 to the two false halts, realized40 started 17:10 and lost 22:21–22:35):

  | Run | 13–18 | 18–00 | 00–06 | Total | Common 17:10–06:00 | Switches since 17:10 |
  |---|---|---|---|---|---|---|
  | all40 | +2.94 | +2.26 | +6.44 | **+11.64** | +9.95 | 27 |
  | nostream40 | +2.92 | +2.49 | +6.45 | **+11.86** | +10.17 | 26 |
  | all30 | +2.94 | +2.61 | +6.58 | **+12.12** | +10.41 | 23 |
  | noedge40 | +2.93 | +2.42 | +9.79 | **+15.13** | +13.43 | 30 |
  | realized40 | — | +2.76 | +6.53 | **+10.91** (from 17:10) | +10.91 | 43 |

  - Night (00–06) paid most: $7.6–11.9 of estimated rewards per run, against $2.9 in the afternoon.
  - No edge quoting won overnight (+$4.57 rewards, −$1.08 trading vs all40), the opposite of Friday afternoon
    (r5: edge better by $1.55). Undecided; maybe edge by day, closer at night.
  - realized40: +$0.96 over all40 on the common window, about half of it the 52 min all40 lost to the 18:21 false
    halt; it switched markets more (43 vs 27), not less. Not shown to help yet.
  - €30 vs €40 and the live-stream block: no meaningful difference this run.
  - Trading −$2.2 to −$3.3 per run, mostly open positions at 06:00 (20 YES Lagarde ballot 0.19 → ~0.115) and the US gas
    round trip (YES 0.53 → sold 0.47).

### Checking the reward estimate without money (2026-11-09, user request)

- Public reward payouts (`list_activity(type=REWARD)`, any wallet) are real but not split by market.
- 24 maker wallets from the 71 markets our runs quoted (mostly 20-share fills): median **$0.16 per traded market per
  day**, best $4.64; our paper bot estimates $15–20/day from one market. Rewards don't need fills, so wallets quote
  more markets than they trade in: $0.16 is if anything an upper bound for a typical market.
- `research/real_share_check.py` tried to pin payouts to markets via wallets that traded in only one reward market.
  It fails: two such wallets were paid 3.5–3.7× their one market's whole pool, so they earn where they never trade.
  One consistent cluster: 12 wallets with identical ~204-share fills in "Jensen Huang divorce" ($50/day) earn ~2% of
  the pool each; at 20 shares that is ~$0.10/day, close to the model's ~0% for that market.
- Conclusion: no money-free way to measure our own payout. The estimate is likely optimistic; the live account's own
  daily earnings (journaled by `record_rewards`, shown by `pmm report`) are the calibration.

### Formula audit and 24 h minute sampler (2026-11-09, user request)

- **Audit of `pmm/rewards.py` against the documented rules** (docs.polymarket.com is blocked in the cloud session;
  checked against the rules recorded in §5, `docs/GUIDE.md` §4.2 and the module docstring):
  - S = ((v−s)/v)² × size, Q_one/Q_two sides, Q_min with c = 3 inside 10–90¢ and two-sided only outside,
    min size per order, per-minute normalisation, daily epoch: all implemented as documented.
  - The pool: every one of the 400 largest listings has exactly one active `rewards_config`; `_active_rate`
    reads it with its date window. No double counting.
  - Our estimates are conservative in two places: others are counted as the mean of their two sides (overstates
    one-sided makers) and our share is capped at 50% where the rule would give 100% when alone.
  - **Unknowns only a live account can settle** (`get_orders_scoring`, daily earnings): the exact
    "size-cutoff-adjusted midpoint" (edge quotes at 0.85 of the band leave ~0.15 × v of margin, about half a tick on
    a 3.5¢ band); whether other makers' orders inside an aggregated level each reach the min size; payout rounding.
- **`research/minute_sampler.py`** (running 2026-11-09 14:52 → 2026-11-10 14:52 UTC, `research/data/minute.sqlite`):
  once a minute at a random second, the book of every candidate market (the bot's eligible scan list, refreshed
  hourly), others' Q per side, and a 20-share bot's Q at the band and at the edge; hourly, the scan's own estimate
  and Polymarket's `market_competitiveness`. **`research/minute_report.py`** turns it into: each market's day-average
  share by Polymarket's per-minute rule, a single look vs the following hour, a one-market bot picking on a single
  look vs on last hour's average ($/day), and our competition vs `market_competitiveness`.
  Scratchpad `sampler_keepalive.sh` relaunches it after a container restart (it appends).
- **Result (stopped by the user at 20:17 UTC after 5.4 h: 324 minute samples, 122 markets, 356 market-hours,
  2026-11-09 14:52–20:17 UTC, evening only):**
  - How often a 20-share bot would have been **alone in the reward band**, and what the market would pay it per day
    by the published per-minute rule (share × pool):

    | Alone in the band | Markets | Median $/day |
    |---|---|---|
    | never | 42 | $1.04 |
    | 1–25% of minutes | 30 | $11.18 |
    | 25–50% | 24 | $26.61 |
    | 50–75% | 12 | $27.38 |
    | > 75% | 14 | $43.89 |

    Median over all 122 markets: $12.66/day. Top: South Korea 2026 inflation bracket ($124 pool, alone 47%,
    $68/day), SNB increase ($67, alone 100%), Bank of Korea no change ($68, 96%), Ornn B200 ≥ $10 ($113, 38%),
    Jensen Huang divorce by March 2027 ($200, 27%), Lagarde fourth-most votes ($56, 98%), NYC median home value
    ($53, 100%). Contested ones pay little: UK inflation 0.8% share, Miami home value 4.2%, Bank of Korea hike 2.4%.
  - **Single look vs the next hour:** a look capped at 50% (the bot's convention) averaged 21.6%; the following hour
    averaged 35.6%. Looks that saw an empty band (128): the next hour averaged **76.0%**. Empty bands mostly stay
    empty; r6's phantom picks came from the stale 3-scan median, not from one-minute gaps.
  - **A one-market bot under the published rule:** $12.76 in 5 h (**$61/day**) picking on a single look each hour;
    $8.20 (**$39/day**) picking on last hour's average (the `realized_hours` idea did worse here).
  - `market_competitiveness` vs our measured others' Q_min: log correlation 0.79 over 92 markets, median ratio 46;
    no market we saw empty all day was rated contested by Polymarket — so our reading of competition matches
    Polymarket's own figure.
  - **Reading:** the published formula and the real books say these pools are there for the taking (a one-market bot
    $39–61/day; the paper bot's own estimate $15–20/day is lower because it caps a lone share at 50% and pauses a lot).
    Yet real makers present in the same markets are paid ~$0.16 per market per day. Both can't be true, so Polymarket's
    actual scoring must differ from the published rules or from our reading of the book. Prime suspect: the
    undocumented size-cutoff-adjusted midpoint putting near-edge quotes outside the band (zero score); other
    possibilities: unpublished eligibility rules, or pools listed but not fully paid. Only a live account's
    `check_scoring` and daily payouts can settle it (§7 step 2). The full report text is reproducible with
    `python research/minute_report.py`.

### 5-hour test of the pre-live code, 2026-11-09 20:46 → 2026-11-10 01:46 UTC (user request; hourly updates)

- Code 4896c69 (PR #3, §7d). Two paper runs in `data/r7/<run>-<segment>/`, configs `data/r7/<run>.toml`:
  `all40` = `config.small.toml` unchanged; `noedge40` = the same with `alone_band_fraction = 0` (edge quoting won
  r5 and lost r6, still open). Scratchpad `r7_launch.sh` (END=unix end time; relaunches dead runs as new segments)
  and `r7_status.py` (per run: estimated rewards, uncapped rule, trading = equity change, fills, halts, errors).
- Stopped after 22 min (21:08 UTC) when the session's worker restarted: +$0.15 of estimated rewards each, no
  fills, no errors, identical (both alone in the same markets). Superseded by r8.

### r8 (2026-11-10 00:49–01:26 UTC, code 828de96): stopped for the trade-tape fix

- Same two configs in `data/r8/`. +$0.39 / +$0.36 of estimated rewards in 37 min, no fills, one recovered
  TransportError. 7 of 8 rescans lost the trade-tape replay to a timeout (§7f), so it was restarted as r9.

### r9 (2026-11-10 01:26–02:20 UTC, code 8d27aa6): stopped for the scoring-midpoint fix

- +$0.86 of estimated rewards per run in 54 min, no fills. It quoted the lopsided "nomination odds" books whose
  estimates the others-only midpoint inflated (§7h 1), so it was restarted as r10 on the final code.

### 5-hour test of the final code (r10), 2026-11-10 02:20–07:20 UTC (user request; hourly updates)

- Code 806aee4, `data/r10/<run>-1/`, configs `data/r10/<run>.toml` (all40 = `config.small.toml`, noedge40 =
  `alone_band_fraction = 0`). Scratchpad `r10_launch.sh` (END in `r10_end`), `r10_status.py`, `pick_vs_live.py`;
  a background watchdog checked both every minute (no alerts in 5 h).

  | Run | Est. rewards | Uncapped rule | Trading | Total | Fills | Quoted | Markets |
  |---|---|---|---|---|---|---|---|
  | all40 | $2.94 | $3.42 | −$3.50 | **−$0.56** | 1 | 62% of passes | 9 |
  | noedge40 | $2.94 | $3.42 | −$3.50 | **−$0.56** | 1 | 62% | 9 |

  - Identical runs: the bot was never alone in the band, so edge quoting never applied. Still undecided.
  - The one fill: 04:12, "Newsom's Democratic nomination odds dip to 8%" fell 0.665 → 0.60; the guard pulled but a
    seller crossed the 0.62 bid in the same move (BUY 20 YES @ 0.62). The price slid to 0.44; the pause exits
    offered the shares at the cheapest other seller all along (0.59 → 0.47) and none sold. Held at the end, marked
    at 0.445 (book 0.44 / 0.45): −$3.50. These "nomination odds hit/dip X%" markets settle on another Polymarket
    market's price, so they jump the moment it moves (like the excluded announcement markets). One fill is not
    enough to exclude them; watch them in the live run.
  - Estimated reward pace by hour: 02–03 $15.4/day, 03–04 $13.4, 04–05 $5.3, 05–06 $6.4, 06–07 $5.1, 07–08 $28.6
    (Trump Truth Social posts, alone in its band).
  - Newcomer factor: learned 0.2 (the clamp) from the first picks (live/promised 0.03–0.32), which cut switching
    from every 10 min to 0–2 per hour. It then undervalued the Trump market (pick $6.28, paid $62.42 live): over
    all 9 first picks the mean ratio was 1.61, the median far lower. The median keeps learning; worth revisiting
    with live data.
  - Robustness: 5 recovered TransportErrors, every rescan's trade-tape replay ran, no `external_flow` events.

### Stricter selection A/B (r11), 2026-11-10 10:38–14:44 UTC (planned 5 h; cut at 4.1 h)

- Code 48ac04f (§7j fixes). `data/r11/all40` = `config.small.toml` as it was; `strict40` = + 30 days to resolution,
  no questions dated within 30 days, pools ≤ $50/day, ≤ $1k traded/day, estimate ≥ $2.50/day, and the keywords
  " between ", " dip", "hit $", "inflation", "cpi", "at least" (the farmer study's rules, §7i). Both runs stopped at
  14:44 when the container lost its network (the stream logged "connect call failed" to the local proxy) and the
  session's worker restarted; the bot itself didn't crash.

  | Run | Est. rewards | Trading | Total | Fills | Quoted | Markets |
  |---|---|---|---|---|---|---|
  | all40 | $1.97 | −$1.49 | **+$0.48** | 1 | 63% of passes | 9 |
  | strict40 | $2.26 | $0.00 | **+$2.26** | 0 | 95% | 8 |

  - all40's fill: 13:09, "Brazil's Annual Inflation in 2026 between 5.50% and 5.99%" jumped 0.289 → 0.39; BUY 20 NO
    @ 0.679, held at the end (−$1.49). A strict-excluded type ("between", "inflation"), like r10's odds-market fill:
    both losing fills of r10–r11 were in markets the strict rules skip.
  - strict40 sat in long-dated, calm markets (JD Vance resigns by 2027, Aguascalientes 2027 congress, Super Bowl
    attendance, 2-year Treasury yield), paused far less (95% quoted vs 63%) and earned more rewards.
  - Pick vs live (pick_vs_live.py): strict first picks paid 2.13x their (newcomer-discounted) estimate, all40 0.67x.
  - **Adopted:** the strict rules are now in `config.small.toml` (the recommended live start).

### 10-hour strict run (r12), 2026-11-11 00:20–10:20 UTC (user request; updates every 4 h)

- Code f418075, `config.small.toml` as committed (strict rules), `data/r12/strict40-<n>`. The container restarted at
  01:38; the run was relaunched at 01:40 as segment 2 (`r12_status.py` adds segments up).

  | UTC | Est. rewards | Trading | Quoting (wall time) | New picks |
  |---|---|---|---|---|
  | 00:20–04:20 | $3.10 | $0.00 | 225 of 240 min | 3 |
  | 04:20–08:20 | $2.31 | $0.00 | 170 of 240 min | 6 |
  | 08:20–10:20 | $0.82 | $0.00 | 78 of 121 min | 6 |
  | **10 h** | **$6.23** (published rule $12.15) | **$0.00, 0 fills** | 79% | 15 |

  - No crash, halt or bot error; 15 one-pass network errors in the container, all recovered on the next pass.
  - Why the bot left markets (15 picks in 10 h, most forced from outside): Polymarket removed or briefly unlisted
    pools 5 times (UN Secretary-General, Peronist nomination; Brazilian Chief of Staff twice and Meta HLE once came
    back later), a competitor arrived within 5–15 min 3 times (Trump–Kim $25 → $2/day, PAN Baja California
    $7.3 → $1.8, MC Jalisco), books widened past 3x the band 3 times, Bank of Russia fell below 0.10, Trump at
    the Super Bowl was paused 18 of 30 min (stuck swap), and one pool's minimum size rose from 20 to 50 shares.
    For about 70 min nothing passed the strict rules. Rewards fell through the morning as the churn grew.
  - Guards: OpenAI "training pause" lost its bids a minute after we started quoting (0.33/0.38 → 0.08/0.70); the
    bot paused within a pass. 2 guard pulls, 15 jump pauses, no fills.
  - Pick vs live: new picks paid a median 1.34x their pick estimate over the next 30 min (Super Bowl 0.05x, the
    rest 1.1–2.5x), so the learned newcomer factor rose to 1 within the run. The pick estimate already carries the
    0.4 "uncontested" quoting-time prior; these markets quoted 90%+ of the time.
- **Bug found and fixed (aa86edb):** Polymarket renews most reward periods at 00:00 UTC (1,940 of the top 3,000 had
  a period starting 2026-11-11, Bank of Russia included though r11 quoted it the day before). Pool age used the
  period start, so every renewed pool counted as a ≤6 h "new pool" until 06:00 UTC and skipped the wide-book
  check: segment 2 quoted Mauro Vieira (book 6x the band) from 01:40 and dropped it at 06:02. Pool age now comes
  from the market's `created_at`; test `test_a_renewed_reward_period_is_not_a_new_pool`.
- Checked, not bugs: `min_expected_daily_reward` is judged on the book estimate before the quoting-time and
  newcomer discounts (now said in the config comments), so a pick can show "$2.40/day" next to a $2.50 floor;
  the three "< $2.50" drops were real (the estimate fell over 5–15 min, not one scan).

### 5-hour strict test (r13), 2026-11-12 14:19–18:12 UTC (code cf36d79; stopped at 3.9 h for the reward-terms fix)

- **Result:** +$1.30 estimated rewards (published rule $2.42), $0 trading, **0 fills**, quoting 88% of passes, two
  one-pass network errors, no crash or halt. Seven markets in 3.9 h.
- **Timeline:** Exponential Time Hypothesis ($20/day pool, alone in the band, booked ~$0.51 in 90 min, left when
  makers arrived and the share fell to 1%) → Morena Hidalgo ($25–29/day, 20 min) → Morena Chihuahua ($27, 10 min)
  → Morena Jalisco ($20, 10 min) → Gemini "Humanity's Last Exam" ($40, alone, 30 min, booked ~$0.40) → Vermont
  2028 (10 min, then the book went 5x the band) → nothing passed for 30 min → Morena Guanajuato ($24, alone).
- **What was wrong (§7l):** the three Morena pools and Gemini were short raises. Each was cut to $2/day within 3 to
  30 minutes (two with the minimum size raised from 20 to 50 shares), the bot noticed at the next 10-minute scan
  ("not in the reward listing": a $2 pool ranks ~6,500th, past the 3,000 scanned) and counted the old rate until
  then. Jalisco: picked 16:20:29 at $20, the other makers left the band at 16:21:21, the listing showed $2 at
  16:23; the bot booked $10/day "alone in the band" until 16:31. So part of the +$1.30 never existed; the numbers
  of this run are not comparable with r12.
- **Fixed in 2f69b47**, rerun as r14.

### 5-hour strict rerun (r14), 2026-11-12 18:12–23:12 UTC (code 2f69b47; user request, hourly updates)

- **Result:** **+$2.46** estimated rewards (published rule $4.87), **$0 trading, 0 fills**, equity flat at $43.
  One segment, no crash, halt or false cash-flow alarm; two one-pass network errors (20:37, 22:05), both recovered.
- **Per hour** (estimate, minutes quoting both sides): $0.04 (9) → $0.00 (0) → $0.44 (26) → $1.04 (60) →
  $0.93 (54). 149 of 300 minutes quoting; 11 of the ~30 scans found nothing that passed.
- **Markets (6):**

  | Market | Time | Booked | Left because |
  |---|---|---|---|
  | Morena Guanajuato ($22/day) | 18:13–18:17 | $0.02 | pool cut to $2/day, minimum size 20 → 50 (seen at 18:16:58, left 20 s later) |
  | Democrats win Utah 2028 ($50) | 18:17–18:27 | $0.01 | price jumped a minute after joining (paused), then crowded: ~$1.10/day |
  | Cory Booker, Nevada primary ($31) | 18:37–18:42 | $0.01 | pool cut to $4/day (seen at 18:41:43, left 28 s later) |
  | Democrats win Wisconsin 2028 ($45–54) | 20:12–20:32 | $0.09 | alone at first; makers arrived within 20 min, share fell to ~$0.65/day |
  | Republicans win Vermont 2028 ($35–39) | 20:32–20:43 | $0.01 | paused on a jump, then the book went 3.4x the band |
  | Pedro Sánchez resignation ($50) | 20:53–23:12 | $2.31 | still held at the end (paused 23:06, see below) |

- **The one earner:** Polymarket created the Sánchez market at 19:23 UTC with a $50/day pool (so it counted as a
  new pool: no wide-book check, inventory capped at $10). Others' book 0.13–0.18 / 0.42–0.44 the whole time; the bot
  alone in the band at 0.24 / 0.35–0.36, counted at the 50% cap ($25/day). The market has two trades on record, 20
  shares at 0.16 (19:34) and 13.9 at 0.46 (20:49, four minutes before the bot joined), so the "price" the bot quoted
  around (0.30) is a guess between them. No trade happened while it quoted. This is where both open questions sit:
  what a lone quoter is really paid, and what a fill in a market without a price costs.
- **Reward terms:** 9 changes on quoted markets, each journaled within a minute (`terms`); the two cuts ended the
  quoting in under 30 s. Under the r13 code they would have been counted at the old rate for up to 10 minutes.
- **Idle time is not the lasting-rate rule:** four scans with the bot's settings and rate history (19:19–19:36)
  found 0 eligible of ~160 priced, and the "lasting" rate equalled the listed one for every near miss. The pools
  were crowded (20 shares = 0–4% of the pool) or had books over 3x the band.
- **The lasting-rate rule, tested on 4 h of terms** (top 3,000 pools every 2 minutes, 118 samples, 19:18–23:12):
  a pool of $15/day or more that had held its rate for 20 minutes was cut by half within the next 30 minutes in
  3.2% of 29,269 cases; one that was lower 10 or 20 minutes earlier in 29.8% of 1,246 cases. A median of 131 of
  the ~3,000 rates changed every 2 minutes (max 373). Of 696 raises (at least doubled, to $15/day or more), 161
  were cut by half within 10 minutes, 132 in 10–20, 53 in 20–30, 123 later; 227 were still up after 30+ minutes.
- **Seen, kept as is:** at 23:06:30 the bot pulled its Sánchez quotes with "no price to quote around" although the
  book had not changed. The book's `last_trade_price` had turned empty 2 h 17 min after the last trade (the
  separate `/last-trade-price` endpoint still says 0.46). The no-price rule therefore reads "no trade for about two
  hours and a book wider than `max_touch_spread`", not "never traded". That is the safe side for a market like
  this one, so it stays; it cost 6 minutes here.
- **Read:** the fix did what it should and the numbers are honest now. They also say that, on this evening, a $43
  account under the strict rules earned almost nothing in contested pools; the money was in one empty new pool.

## 7. Next steps (in order)

1. **User, on their own computer, no money needed:**
   - `git pull`, `pip install -e .`, copy `config.small.toml` to `config.toml`;
   - `python -m pmm --config config.toml check` (geoblock, wallet, balance, approvals, and since §7d every account
     read the live bot makes: open orders, held positions, the fill feed, yesterday's rewards; any FAILED line
     must be fixed before going live);
   - optionally `python -m pmm latency --throwaway` (§7c): proves order signing and posting from their location.
2. **Live calibration run, €40, 2–3 days** (the only way to learn the real payout):
   - `setup-approvals`, set `live = true`, `python -m pmm --config config.toml run --live`;
   - use an account with no other open orders (cancel-all at start); watch the first 30 min for `order rejected` /
     `order not accepted` / `not scoring rewards` lines. Many `not scoring` lines while alone in the band (edge
     quoting at 0.85) would confirm the prime suspect of §0: then set `alone_band_fraction = 0`;
   - **within the first hour:** the `reward share` log lines every 5 min compare Polymarket's own share of the pool
     with the bot's estimate. Polymarket far below the estimate = the reward model is wrong, whatever the payout;
   - any time (rewards are re-read hourly, today's so far included): `python -m pmm --config config.toml report` →
     "Rewards per UTC day: estimated vs paid" and "orders scoring rewards: x of y" per market;
   - suggested variant to build first (not built yet): a `config.calibrate.toml` that quotes only near the band edge
     (`band_fraction` and `band_choices` ≈ 0.85) so it almost never fills; the payout ratio then calibrates every
     estimate at near-zero trading risk;
   - then scale the estimator by the measured factor (or use `get_reward_percentages` live) so markets are picked
     on real numbers.
3. **Minute sampler: stopped early (5.4 h, evening only).** Results in §6. If a full day is wanted (it should
   include a night, the best period), rerun `python research/minute_sampler.py --hours 24` (it appends to
   `research/data/minute.sqlite`) and then `python research/minute_report.py`. It doesn't need money and can't
   answer the real-payout question; the live run (step 2) can.
4. **Decisions waiting for data:**
   - edge quoting: better on Friday afternoon (+$1.55), worse overnight (−$3.48 vs no edge). Maybe edge by day,
     closer at night; needs more runs or the live payout data;
   - `realized_hours`: keep (it is a cap, low risk) but unproven (+$0.96 in r6, half from a false halt);
   - live-stream markets (Kai Cenat etc.): net positive so far, not blocked;
   - "Trump says/insults", tweet-count, AI benchmark (Grok/Gemini scores) markets: not excluded, watch.
5. **Known gaps:**
   - `LiveExchange` has no automated tests; its 18 SDK calls and response fields were checked against
     polymarket-client 0.14 by introspection (2026-11-08);
   - paper accounts don't survive restarts;
   - a market rescan takes ~46 s (measured 2026-11-09, mostly the trade replay); it now runs beside the quote loop.
     Event-loop stalls stay under 0.1 s, so the heartbeat is safe;
   - O13 new-pool adverse selection unmeasured; date-ladder consistency guard and token-aware budget fitting not
     built (§7b).

## 7b. Risk mitigations: status

1. **Edge quoting when alone**: built (`alone_band_fraction` 0.85, band-edge rounding fix c9b8bda), default on.
2. **Step back after a fill**: built as `burn_after_fill_hours`; tested worse than staying (burn_study, +$5.77 to
   +$15.36 for staying), default off.
3. **Total cap for uncontested markets**: not built (`config.small.toml` quotes one market, so moot for now).
4. **Consistency checks against related markets** (bucket families, date ladders): not built; sketch in
   research/MAKER_PLAYBOOK.md.
5. **Verify the share live**: `check_scoring` logs `not_scoring` every 5 min and `record_rewards` journals payouts;
   `get_reward_percentages` is not wired in yet.

Also built since the original list: one market per event, stuck-market exclusion with repeats, no-price rule,
volatility confirmation (W2), pause exits, late-fill revival, keyword exclusions, robust equity marks, realized-pay
ranking, new-pool slot only when slots spare.

The user also asked, and was told:
- **Minimum size:** competitor levels under the market's minimum are ignored; larger levels count in full (a
  conservative overestimate: the public book shows totals per price). Our orders are always ≥ the minimum.
- **Speed:** a 10 s refresh is fine; rewards are sampled once a minute and the guard handles jumps.
- **A VM near Polymarket's servers:** not needed for latency; only for uptime, and only in an allowed country.

## 7c. Live order-path and speed test without money (`pmm latency`)

Built and tested (5ebf044): `pmm/latency.py`, the `latency` command, `tests/test_latency.py`.
- `--throwaway` uses a random empty EOA wallet. It times login, books, live feed, balance, open orders, cancel-all,
  heartbeat and signing, and — only from an allowed location — posts a post-only 1¢ BUY that must be rejected for
  balance, then cancels all.
- Safety rules (each pinned by a test): never post from a geoblocked IP, never from a wallet holding more than $0.01,
  never with `place_limit_order` (it can send an approval transaction), always cancel right after.
- From this container (US, geoblocked, 2026-10-29): REST round trips ~150 ms, 10 books in one request ~142 ms, live
  feed first event 1.3 s, signing ~4 ms; posting skipped (blocked). One bot pass ≈ 11 calls ≈ 1.6 s, well inside
  the 10 s loop; guard reaction is sub-second.
- **Next:** the user runs `python -m pmm latency --throwaway` on their machine (§7 step 1).

## 7d. Pre-live review, 2026-11-09 evening (user request: "check everything before running live")

All in branch `claude/epic-knuth-t18z7t`, each with a test that fails on the old code:
1. **Merge check could end a live run.** `LiveExchange.merge` reads balances over the network before its own
   try-block, and `merge_pairs` ran outside `run`'s error handling: one network error at a 10-minute merge check
   ended the process (paper merges never touch the network, so no paper run could show it). Now logged and retried.
2. **Reward payouts could be missed for good.** `record_rewards` asked once, at the first pass after 00:00 UTC; a
   payout published later never reached the journal, and that number is the point of the live run. Now every hour
   for today (so far) and the two days before (`INSERT OR REPLACE`). Lookup failures are warnings, not debug.
3. **The live bot used the whole wallet.** `paper_cash` only sizes paper accounts; live, cash is the wallet balance,
   and docs/GUIDE.md suggests depositing ~€100. With €100 the scan could pick a 100-share market and one fill could
   be ~$50 against a $5 loss limit. New `capital.max_cash_usd` (cash + held shares, 0 = off), 43 in `config.small.toml`.
4. **A same-day restart lifted the daily loss limit** (the halt exits; a new process took the lower equity as the
   day's start). The bot now resumes the day's first equity reading from the journal.
5. **Guard cancel failures were silent**: a failed `cancel_market` in `on_tick` surfaced as a debug "reconnecting"
   line and left the quotes up during a jump. Now falls back to `cancel_all` with a warning.
6. `parse_maker_fills` skips trades with status FAILED (they never settled).

Also: `check_scoring` journals "scoring k/n" per market at every check and `pmm report` shows it; `pmm report`
has a per-UTC-day paid vs estimated table (estimate = the snapshots' $/day integrated over time, capped at 50%
alone like the selector, so the ratio is the factor to scale the selector by); `pmm check` runs every account read
(open orders, positions, fill feed, yesterday's rewards); the CLI says when no config file was found.

Checked and fine: every SDK field `LiveExchange` reads exists in polymarket-client 0.14 (incl. `OrderResponse.ok/
order_id/code/message`, `ClobTrade.maker_orders/matched_at/status`, `MakerOrder.maker_address/matched_amount`);
`merge_positions` handles neg-risk markets and reads on-chain balances; `place_limit_order` only sends an approval
transaction after an "allowance is not enough" rejection; heartbeat every 4 s is within the SDK's "every 5 s"; no
current reward-market token is a V2 position id (0 of 6,002), so `market.v2` being unset on scanned markets is latent
only (`enrich` sets it for chosen markets anyway).

Second round, same evening (user: "do all fixes and improvements"):
7. **A halt ended the process**, so an unattended run stayed off. Now no orders until 00:00 UTC, then it carries on
   (`risk.resume_next_day`, default true); the new day's loss check starts with a fresh median.
8. **Rescans stopped the quote loop for ~46 s** every 10 min (no requotes, no sells of fills). They now run as a
   background task; the first scan (nothing to quote yet) still blocks. One rescan at a time; cancelled at exit.
9. **`drain_fills` read only the first page** of account trades. Now every page since 15 min before the newest
   trade seen (`after=`), at most 1,000 trades per read.
10. **Balances could lag after a merge** (the order server keeps its own copy). After each merge the bot calls
    `/balance-allowance/update` for cash and both tokens, as the SDK does after approvals (private SDK helper,
    pinned by tests/test_sdk_contract.py).
11. **V2 position ids**: `LiveExchange.inventory` reads V2-ness from the id itself (`is_v2_position_id`, as the SDK
    does) instead of `market.v2`, which scanned markets never set. Latent today (0 of 6,002 tokens are V2).
12. **Reward token**: `earnings` warns once if a payout's `asset_address` isn't the trading collateral (pUSD), and
    `pmm check` prints which token yesterday's rewards came in. The SDK has no conversion call.
13. **Polymarket's live share of each pool** (`get_reward_percentages`, `{condition_id: percent}`) is read every
    5 min with the scoring check and journaled in `reward_shares` (Polymarket %, bot estimate %, uncapped rule %),
    logged at INFO and averaged per market by `pmm report`; a quoted market missing from the answer counts as 0.
    Read as a percentage (0–100): if the first live values look 100x off against the estimates, they are fractions.
    Verified from the cloud with a throwaway empty wallet: the real call returns a dict (empty for that wallet).
Also: snapshots now journal `formula_daily` (the published rule without the 50% lone-share cap; old journals get
the column on open) and the report's per-day line shows it as "rule"; a failing fill feed warns once per streak.

## 7e. Open questions checked against Polymarket's docs, API spec and live data (2026-11-10)

Sources: docs.polymarket.com/programs/liquidity-rewards.md, market-data/market-details.md, trading/place-orders.md,
trading/manage-orders.md, concepts/pusd.md, and the CLOB OpenAPI spec (/api-spec/clob-openapi.yaml). Probes used
public data, or a throwaway empty wallet for read-only and cancel-only calls (no orders, nothing that moves money).

| Question | Answer | Effect on the bot |
|---|---|---|
| Reward formula | Docs match `rewards.py` (S, Q_one/Q_two, Q_min with c = 3, two-sided only outside 10–90¢, per-minute samples, UTC-day epoch, $1 minimum). New in the docs: an in-game multiplier `b` (sports) and a minimum order age on markets with a taker delay (sports after kick-off) | None: sports are excluded |
| Size-cutoff-adjusted midpoint | Not defined anywhere in the docs or the API spec | Still open: the live `reward share` and `scoring` checks answer it |
| Live reward share units | `/rewards/user/percentages`: "real-time percentages", example `20` = 20% | The bot already reads it as 0–100 |
| Minimum order size | Book `min_order_size` = **shares** (place-orders guide). market-details calls it "USDC notional", which is wrong: of 35,365 real book levels, 3,817 hold ≥ 5 shares worth < $5, only 46 hold < 5 shares | The bot is right |
| Unified book | 40 of 40 markets: the YES asks are exactly the NO bids mirrored | The bot is right |
| Reward token | Reward configs list USDC.e (0x2791…4174) as their asset, but **payouts arrive as pUSD**, the trading cash: 12 of 12 real reward transfers checked on-chain, and the whole 2026-11-09 payout | Nothing to convert; the reward-token warning was removed |
| Account trades | `/data/trades`: `after` is Unix seconds; **`maker_address` is required** | Fixed: `drain_fills` passes the wallet (a deposit wallet's trades could otherwise be looked up under the signer) |
| Cancel one market | `OrderMarketCancelParams` requires **market and asset_id** (market-only is accepted, but the docs don't say it reaches both tokens) | Fixed: `cancel_market` cancels per token |
| Balance cache | `/balance-allowance/update` "forces an update … from the blockchain" | Confirms the post-merge refresh (§7d 10) |
| Payout basis | `/rewards/user` returns native rewards unless `sponsored=true`; listing rates are native too | Paid vs estimated compare like for like |
| Heartbeat | Send every 5 s; after 10 s without, a 5 s scan removes it and queues a best-effort cancel-all | Bot sends every 4 s: fine |
| Order scoring | Live on a reward market, ≥ min size, inside the spread, and live for the required duration | As modelled |

All of `LiveExchange`'s reads and cancels ran against the real server from the cloud with a throwaway wallet
(fill feed with maker_address, per-token cancel, open orders, live reward share, earnings, cash, inventory): all OK.
Placing orders can't be tested here (geoblocked); `pmm latency --throwaway` on the user's machine covers it.

## 7f. Payout reality check and estimate audit (2026-11-10, with the research hosts allowed)

New hosts allowed by the user in the Default environment: www.cftc.gov, www.polymarketexchange.com, github.com,
raw.githubusercontent.com, dev.to, medium.com (403 to scripts), startpolymarket.com, 0xinsider.com,
www.cs.cit.tum.de, www.reddit.com and old.reddit.com (403 to scripts). WebSearch works regardless.

- **Size-adjusted midpoint**: Polymarket US's CFTC rule filing (cftc.gov rules11032642173.pdf, §6.C) defines it:
  walk bids from the best price down and offers up until the cumulative size reaches the Target Size; the mean
  of those two prices is the Size-Adjusted Midpoint. That is `rewards.adjusted_mid`. (The US program scores
  differently otherwise: per-second snapshots, a discount factor per tick, a book-wide max-spread test whose
  failing seconds are forfeited, and optional volume-based caps.) Likely the same definition on the main site,
  so the "prime suspect" of §0 is probably not the explanation.
- **Pools are paid in full.** All pUSD the reward payers (0x2c2795ea…a709 $84,800, 0xdd8db71c…9e8b $288) sent
  between 00:00 and 01:20 UTC on 2026-11-10 (polygon.drpc.org eth_getLogs, 100-block chunks: the free plan only
  allows that, and only for the last ~4 h): **$85,088.19 to 1,987 wallets** (2,167 transfers, payout ~00:15 UTC).
  Listed pools for that day: **$71,661.55** over 8,766 markets. Per wallet: 25th pct $1.97, median $4.30, 75th
  $14.69, 90th $70.77, 95th $181, 99th $720; ≥ $2: 74%, ≥ $15: 25%, ≥ $100: 8% (sharing $66.5k). A TUM master's
  thesis (2025) counted $9.3M paid Nov 2023–Jul 2025 (peak $242k/week), so the program has grown. Scripts:
  scratchpad `payout_today.py`, `pool_sum.py`, `find_distributor.py` (not in the repo).
- **Bot estimate audit** (r8, Ornn RTX 6000 $1.50–1.75, pool $113, v 6.5c, min 20, our 0.57/0.63 around 0.60):
  recomputed from the docs' formula on the live book (with our quotes in it for the size-adjusted mid): 9.6% =
  $10.86/day vs the bot's 9.8% = $10.68. Midpoint and per-side scores (5.80) identical. Depending on how the
  others split across sides (unknown from the public book), $8.02–16.83/day.
- **Pick-time estimates are 2–3x high** (`pick_vs_live.py`): live estimate over the 30 min after each pick /
  pick estimate = 0.38–0.62 for first picks (r7/r8, n = 5) and 0.06–0.64 for re-picks of a quoted market (n = 5);
  r6 had $400 → $114 (0.29). Markets look best at the moment they win the ranking and then get more crowded. The
  paper reward totals use the live estimate, not the pick estimate, so earlier paper results aren't inflated by
  this; ranking and switching are noisy. No fix yet: the data don't show new markets more inflated than kept ones.
- **Trade-tape bug (fixed, 8d27aa6):** one slow download abandoned the 7-day replay for every later candidate
  (7 of 8 r8 rescans picked with no cost check). Now per market, one retry, then only that market gets the prior:
  a real scan replayed 17 candidates instead of 1.
- Reward-farming guides add nothing that changes the bot; one claims a "$1 minimum order value", but 843
  untouched whole-share orders under $1 rest on real books (probably market orders only). A dev.to write-up of a
  cloned reward bot: rewards and spread income positive, net negative after bugs and directional hits.

## 7g. Two-agent review, 2026-11-10 (user request: "make sure it does everything correct")

A research agent (GitHub bots, Polymarket docs) and a code-audit agent (Opus) reported; every finding was checked
in the code before fixing. All fixes have tests that fail on the old code (199 pass).

Code audit, fixed:
1. **A failed balance read valued the market's shares at $0** (`step` dropped it from the pass): four failures in
   a row halted the bot on a phantom loss. Now valued from the last good read (and counted in exposure), not quoted.
2. **Partly filled orders below the reward size were kept** (`reconcile` size tolerance 10%): 18.5 of 20 shares
   no longer scores, cutting the market to a third (one-sided). `reconcile(min_size=reward_min_size)` replaces them.
3. **Live rescans stripped stale own orders** (read at the start of a ~45 s scan): `scan(own_orders=callable)`
   reads them right after the books.
4. **Guard gaps**: a newly quoted market waited up to 15 s for its subscription (now 2 s); connection failures
   were DEBUG (now WARNING once per streak).
5. **Fills inferred from balances while the fill feed was down were journaled again** when it came back (it
   reaches back 15 min): fills up to the last inferred pass are skipped.
6. **Markouts could use a snapshot hours later** (after leaving a market): now only within 10 min of the horizon.
7. **Unverified assumption made safe**: whether `cash()` (Polymarket's balance) includes cash locked in our open
   BUY orders. The docs don't say; if it doesn't, equity would drop ~$19 when quotes rest and halt the bot at once.
   `Bot._check_cash_basis` decides on the first quiet pass after orders are placed (cash moves by -locked: net,
   adds it back; does not move: full balance) and logs the answer.
Documented, not changed: deposits and withdrawals move the daily loss limit (it watches the whole wallet):
deposit before starting, don't move money while it runs (docs/GUIDE.md §3.7).
Checked fine by the audit: quoting (200k-case fuzz: no crossing, band clamps, SELL ≤ held), budgets, reserve,
`max_cash_usd`, merges, `adopt_positions`, `_resume_loss_limit`, `_wait_out_halt`, volatility confirmation, quiet
hours, `GuardRef`, rescan vs `step()` concurrency, event-loop stalls (r9 pass gaps ≤ 10.4 s), SDK field types.

Research (poly-maker by warproxxx, a public reward bot, not ours; its TIPS.md; quenos fork; Polymarket docs):
- Consistent with our bot: quote exactly `rewardsMinSize` on thin books (poly-maker's worst loss was an oversized
  bid in a gapped book); exit with resting orders, never market orders (taker fees and slippage); use the live book
  for the loss limit, not the Data API positions (they lag); per-order handling of post-only rejections (we place
  one order per call and retry next pass).
- Rate limits (docs.polymarket.com/api-reference/trading-rate-limits.md): per-signer 40 orders/s (burst 60), 80
  cancels/s; Cloudflare per IP: balance-allowance 200/10 s, /books 500/10 s, relayer 25/min. We use a few per pass.
- Matching-engine restarts (trading/matching-engine.md): orders rejected, then two minutes of post-only mode;
  announced ~2 days ahead on Polymarket's Telegram/Discord. The user should follow those announcements.
- Open: the deposit-wallet order path (an issue in the older py-clob-client-v2) is untested from here:
  `pmm latency --throwaway` on the user's machine, then the first live order, settle it.

## 7h. Remaining items fixed, 2026-11-10 (user: "fix all other things")

1. **Scoring midpoint with our own orders in the book** (`rewards.scoring_mid`, used by `evaluate`, `share_at` and
   the live snapshot). Polymarket walks the whole book, ours included. In thin, lopsided books our quotes are the
   first 20 shares on each side, so the real midpoint is between them: Newsom 15% (others 0.31 / 0.37 of 1 share /
   0.94) had our 0.33 / 0.71 around an others-only midpoint of 0.65 = "half the pool, $100/day"; Polymarket's is
   0.52, both quotes 19c out: $0. Normal books are unchanged (no existing test moved; Ornn recomputation matched).
2. **Deposits, withdrawals and payouts move the loss limit with them** (`Bot._note_external_flow`): cash changes no
   fill or merge explains, judged between quiet passes (a live fill's cash can settle a pass late), threshold $1,
   journaled as `external_flow` and counted when the limit resumes after a restart.
3. **Newcomer factor** (`selection.newcomer_factor` 0.5, then the median of the bot's own last 20 picks, kept in
   0.2–1): markets without a live record are scaled so they compete fairly with quoted ones (whose live record caps
   them). Picks are journaled (`pick` events) and compared with the next 30 min of live estimates.
4. **Crash restart and keep-awake** (`runtime.restart_after_crash`, `runtime.keep_awake`, `pmm/awake.py`): an
   unexpected error restarts the bot after 30 s, 60 s, … 5 min; live runs keep Windows/macOS awake.
5. **`pmm status`**: running?, today's equity vs the loss-limit floor, the market and quotes, Polymarket's live
   reward share, scoring checks, fills, errors, halts, recent payouts.
Not built, moot for the €40 one-market setup: a total cap across uncontested markets, date-ladder consistency
checks, token-aware budget fitting (all multi-market); paper accounts surviving restarts (paper only).

## 7i. Three-agent strategy review, 2026-11-10 (Opus; user request: "what could we do next")

Agents: strategy/economics, market & farmer data study, risk/fills/exits. Scratch scripts and data in the session
scratchpad (`strategy/`, `farmers/`, `risk/`; gone with the container). Checked by me: odds markets resolve on
PredictionMarketOdds.com hourly values (gamma description of "Newsom ... odds hit 15%"); a loss-limit halt
cancels everything, exit sells included (`bot.step`).

- **Expectations** (strategy): 11 of 208 small maker wallets ($20–100 of capital) were paid every day for 7 days,
  median 6.3%/day (~$2.70 at $43); 6 of them hold $41–56 and earn $1.8–4.1/day (likely one operator). That is the
  top ~5% of small makers and 5–8x below the paper estimate. Paper r5+r6+r10 traded −$4.63 over 27 h. Realistic
  first live week: rewards $1–5/day, trading −$1 to −$4/day, **net about −$2 to +$3/day**. $2/day is likelier at
  €100 (needs 1.8%/day; regular earners with $100–500 make a median 3.2%).
- **Farmers earning $2–30/day** (n = 30 of 109 found): quote minimum size (20 shares) in very many markets (median
  268 with fills in 7 days), earn **$0.19/day per market**, ~2.5 fills per market-week, long-dated $5–20/day pools;
  rewards lumpy (CV 0.78). Smaller accounts earn more per $ (rank ρ −0.67), fewer fills go with more yield (−0.46).
- **Calm markets are rare**: 15% of trading markets are calm (7 days of trades, 304 markets); the best payers per $
  are jumpier (10% vs 21%); pools ≥ $50/day 9 of 9 jumpy; under 30 days to resolution 2–17% calm vs 17–20% at 60+;
  bad keywords "between", "dip", "inflation", "at least", "by/on November"; good "most seats", "election", "regular
  season".
- **The r10 loss, re-read** (risk): the Newsom market had 2 taker trades in its life; the paper fill came from
  `cross_top` (another maker's ask moved to 0.59, under our lone best 0.62 bid). Live it is a fill only if that
  order was not post-only. Nobody traded afterwards, so no passive exit could have sold. The pick came 66 s after a
  0.655 → 0.81 move, the fill 31 s after quoting began: a just-picked market has no volatility history.
- **"Odds" markets** (resolve on PredictionMarketOdds.com, not a Polymarket price): 37–52 listed (~$1.6–1.9k/day,
  ~4% of pools) but three $200/day ones won r9/r10's one-market ranking; 32 of them had 129 jumps ≥ 5c in 3 days,
  only 5% with an underlying Polymarket move (watching the underlying would miss 95%); jumps spread over the hour;
  they can resolve early. r9+r10: est. rewards $1.83 vs −$3.50 trading.
- **Jumps cluster**: 32% of jumps were followed by another within 30 min vs 2.8% for a random window (11x).
- **Worst day is not $5**: one 20-share fill is up to $18 of shares; the worst single fill so far lost $6.80
  (MetaMask); realistic worst day −$7 to −$10, tail −$15 to −$25 (early resolution while halted).
- **Guard**: fine as is (losing fills come as one event; queue: our quote strictly best 16% of sides, tied 32%,
  behind 53%; bad fills happen when strictly best, where queue priority doesn't matter: expect fewer, worse fills).

Proposed next steps (ranked; none built yet): exclude odds markets (`odds`, `mindshare`, `polymarket` in the
question); skip a just-picked market whose last 30 min of trades/prices moved ≥ 3c; keep exit sells up during a
halt; offer held shares at the others' best ask when that is inside the band; test stricter selection (≥ 30 days to
resolution, pools < $50/day, the bad keywords, ≥ $2.5/day estimate) as a paper A/B before adopting; live decision
rules (strategy agent): R = Polymarket share ÷ bot estimate over ≥ 6 checks: ≥ 0.5 continue, 0.2–0.5 continue and
switch selection to Polymarket's own figure, < 0.2 in 2+ markets stop after day 1; scoring < 80% while alone →
`alone_band_fraction = 0`; paid < $1 on a day estimated ≥ $5 → stop; two halts in 3 days or equity < $35 → stop;
scale to €100 (max_cash_usd 110, 2–3 markets, $10 limit) after ≥ 5 paid days averaging ≥ $2. Run 24/7 (nights paid
most in r6). Open: listed pools sum to $113k/day today vs $71.7k for 2026-11-09 (new pools; recheck the payout).

## 7j. Fixes from the strategy review, 2026-11-10 (user: "implement the fixes")

1. **Odds, mindshare and Polymarket-about-itself markets excluded** (`DEFAULT_EXCLUDES` and `config.small.toml`:
   `" odds"`, `"mindshare"`, `"polymarket"`).
2. **Calm check for markets we don't quote yet** (`selection.calm_minutes` 30): `measure_costs` skips a non-incumbent
   whose public minute prices moved `risk.vol_move_limit` (3c) within the window. No extra API calls (the 7-day tape
   download already has the prices). Only the top `measure_limit` candidates are checked.
3. **A halt keeps selling held shares**: `step()` runs in halt mode (every market "paused" for the loss limit, so
   `pause_exits` offers held shares at the cheapest other seller), no rescans, until the UTC date changes;
   `_wait_out_halt` is gone. The halt itself still cancels everything once; the next pass puts the sells back.
4. **Exits join the others' best price** when it lies inside the band and inside our quotes (`build_quotes`).
Optional, off by default, on test: `selection.max_daily_rate` and `selection.max_volume_24h`.

## 7k. Failure check before going live, 2026-11-12 (user: "check if everything is considered that can cause failure")

- Added: one bot per journal (`pmm/runlock.py`, an OS lock on `<journal>.lock`, freed on any exit): two bots on one
  account cancel each other's orders at start and fight over the heartbeat. `pmm check` compares the computer's
  clock with `clob.polymarket.com/time` (signed requests carry it; > 10 s off fails the check). Tests for both.
- Already covered (checked in code): neg-risk markets (the SDK picks the exchange and approves the neg-risk
  exchange and adapters); internet or computer sleep (Polymarket cancels all orders 10 s after the last heartbeat);
  repeated errors (cancel all, wait 60 s); crash (restart loop); missing approvals (logged with the fix); closed-only
  account and blocked IP (refuses to start); failed balance reads (valued from the last good read).
- Second pass the same day (user: "check again, leave nothing out, fix the current issue"):
  - **Settled markets (was left to the user): fixed.** Shares in a settled market can't be sold; they stayed valued
    at the last price (a lost market's loss never reached the loss limit) and winnings waited for a manual claim.
    Every `merge_minutes` and at start the bot lists `status="REDEEMABLE"` positions (`LiveExchange.settled`),
    values them at their payout (`_settled`, used by `_mark`), redeems through the relayer
    (`redeem_positions`; needs the Relayer API key like merges) and books the payout as explained cash, not a
    deposit. A failed redemption is retried hourly, warned once. Checked on real wallets: settled positions report
    `current_price` 1.0 or 0.0.
  - **The bot sold every position on the account at start-up** (`adopt_positions`), the user's own bets included.
    It now adopts and redeems only markets in its journal (`Journal.knows_market`) and warns about the rest. Start-up
    still cancels every open order, and the heartbeat's cancel is account-wide: GUIDE says use a separate account.
  - A leftover `STOP` file made `run` exit at once with one log line; it now says to delete the file.
  - Checked, fine: orders are post-only; open orders are re-read every pass (an order placed by a timed-out
    request is found and managed); SDK requests time out (connect 5 s, read 10 s) and relayer waits are bounded;
    `pmm status`/`report` can read the journal while the bot writes; five errors in a row cancel everything.
  - Left as is, by design: one fill can lose more than the daily limit (20 shares cost $2–18 depending on the
    price); the websocket guard falls back to 10 s polling when its feed is down (warned); a computer that is off
    earns nothing and sells nothing (orders are cancelled by the heartbeat).

## 7l. Reward terms change within minutes (2026-11-12, found in r13)

- **Measured (read-only, `list_reward_markets`):** the listing holds over 20,000 markets (about $106,000/day in the
  first 20,000; rank 3,000 pays $5/day, so `scan_limit` 3,000 still covers every pool the bot could use). Between
  full listings 3.7 minutes apart, about 630 rates had changed. Of pools paying $10–50/day, 22–26% had a different
  rate 10 minutes later and 2–3% had lost more than half. Examples: Treasury-yield markets $3 ↔ $40 back and
  forth, Bank of Korea $129 → $7, Japan GDP buckets $3 → $50–63, Morena state-congress markets $2 → $17–29 → $2
  with the minimum size 20 → 50 on the cut. Events keep a budget that moves between their markets (Vermont 2028:
  58/42 → 76/24). The docs don't describe it. One listing answer is consistent (27 markets read every 10 s for
  4 minutes changed once), so these are real changes, not two servers disagreeing.
- **Why the bot met the worst of it:** a raised pool that the usual makers haven't reached yet (or have just left)
  is exactly what ranks first: high rate, few or no competitors.
- **Not known:** what triggers a raise or cut (cut pools had wider books than unchanged ones, median 1.0 vs 0.44
  bands, so "cut when makers arrive" is not shown), and how a day is paid when the rate changed during it. If raises
  are aimed at empty books, the bot's own live orders could end them; paper can't show that. The live
  `reward share` log and the daily payout will.
- **Fix (2f69b47):** `selector.reward_terms` + `Bot.refresh_reward_terms` (every 60 s per quoted market, one request
  of ~0.2 s; journal event `terms`; worse terms → rescan now); `selector.RateHistory` (`rate_stable_scans` = 3: valued
  at the lowest rate of the last 3 scans, a pool unlisted in one of them counts as $0; the first scan after a start
  has no history and takes the rate as listed); `RewardSmoother` now takes the median of the share, not of
  dollars. Tests: `test_a_cut_reward_pool_is_noticed_within_a_minute`,
  `test_better_or_unreadable_reward_terms_do_not_force_a_rescan`,
  `test_a_raised_pool_counts_only_once_the_raise_has_lasted`, `test_the_first_scan_and_unlisted_pools`,
  `test_a_cut_pool_counts_at_once_despite_the_smoothing`, `test_reward_terms_reads_one_market_from_the_listing`.
- **Consequence for reading paper results:** estimates earned "alone in the band" in a pool that was raised today
  are the least trustworthy part of any run.

## 8. File map

- `README.md`: overview and commands. `docs/GUIDE.md`: setup, economics, risks, taxes. `docs/STRATEGY.md`: playbook,
  every parameter, open ends.
- `config.example.toml`: every setting, commented. `config.small.toml`: the €40 live start. `.env.example`: secrets.
- `pmm/`: `bot.py` (loop, selection, quoting pass, risk, marks, realized pay), `selector.py` (scan, filters,
  evaluate, choose), `quoting.py` (quotes, pause exits, reconcile), `rewards.py` (scoring formula, adjusted and
  touch midpoints, share), `risk.py`, `exchange.py` (Live/Paper exchanges), `fills.py`, `journal.py`, `report.py`,
  `sim.py` (trade-tape replay), `costs.py` (cost model behind `pmm costs`), `latency.py`, `cli.py`, `config.py`,
  `awake.py` (keep the computer awake), `runlock.py` (one bot per journal).
- `research/`: `BEST_MARKETS.md`, `MAKER_PLAYBOOK.md`, `OPTIMIZATIONS.md`, `BRIEFING.md` (superseded) and scripts:
  `watch.py` (side scanner), `pause_replay.py`, `stop_study.py`, `burn_study.py`, `category_study.py`,
  `keyword_whatif.py`, `hour_study.py`, `real_share_check.py` (public payouts, negative result),
  `minute_sampler.py` + `minute_report.py` (24 h per-minute reward sampling), plus the older studies.
- `data/<run>/`: paper journals (`paper-journal.sqlite`, `paper-run.log`, `config.toml`) of every run in §6,
  gitignored. `data/r5/`, `data/r6/` hold the last two comparisons (segments `<run>-1`, `-2`, …).
