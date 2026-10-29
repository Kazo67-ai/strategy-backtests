# Optimizations checked on real data (2026-10-29, 02:47–03:00 UTC)

Scope: a ~$110 bankroll aiming at ~$2/day net. Everything here is read-only public data:
the reward-market list, live books, 7 days of 1-minute mids, and real taker prints.
Nothing in `pmm/` or `tests/` was changed. Scripts are in `research/`. Data goes to
`research/data/`, which is git-ignored, so re-run the scripts to reproduce it.

| # | Finding | Expected impact | Confidence |
|---|---|---|---|
| 1 | Pick the band per market: 0.4 where the replayed tape allows it, not a flat 0.6. The reward score is quadratic, so 0.4 earns 2.2x | +$2–4/day across 4 markets. It holds with queue-safe fills | Medium |
| 2 | Time the new-pool scans: 79% of new reward markets appear on Tue/Wed, mostly at 04 and 21–23 UTC | Makes the new-pool snipe catch its 0–6 h window. Upside is large but unpriced | High for the timing, unpriced for $ |
| 3 | Smooth the reward estimates: median of the last 3 scans plus 30% hysteresis | Switches drop 0.80 → 0.33 per rescan. About $0–0.5/day | Medium |
| 4 | Inventory: stronger skew hurts. One-sided quoting while holding inventory helps a little | One-sided adds +$0.03–0.04 per market-day at a 1–4% reward cost, about +$0.1/day. Optional | Medium |

---

## 1. Per-market band: tighter where the tape is calm

**Evidence.** I ran `research/inventory_variants.py --markets 30 --shortlist 90`.
- **Setup.**
  - It takes the selector's shortlist (filters from `config.toml`, min size ≤ 50, at least 3 days of mids, at least 20 prints).
  - It replays 7 days with `pmm.sim.replay_trades` and the bot's rules: skew, exposure cap, guard, cooldown, 24 h move filter.
- **Sample.** 30 markets: Fed, Senate/House/governor, Israeli coalition, Argentina CPI, Apple #2 company, CA wealth tax, Worlds.
- **Reward ratio.** It is the replayed time-weighted Q_min score against a huge fixed competitor, so it is proportional to our score.

| band_fraction | Trading P&L, sum over 30 markets ($/day) | Per market-day | Reward vs 0.6 | Fills |
|---|---|---|---|---|
| 0.7 | +1.00 | +0.033 | 0.36x | 100 |
| **0.6 (now)** | −1.47 | −0.049 | 1.00x | 140 |
| 0.5 | −3.88 | −0.129 | 1.87x | 202 |
| 0.4 | −4.15 | −0.138 | 2.21x | 326 |
| 0.3 | −2.36 | −0.079 | 3.83x | 868 |

**Strict-fill rerun.** `--strict` fills our order only on prints strictly *through* our price,
a queue-safe lower bound. Same 30 markets:

| band_fraction | Trading sum ($/day) | Per market-day | Reward vs 0.6 | Fills |
|---|---|---|---|---|
| 0.7 | −0.55 | −0.018 | 0.37x | 67 |
| **0.6 (now)** | −2.54 | −0.085 | 1.00x | 88 |
| 0.5 | −4.22 | −0.141 | 1.88x | 119 |
| **0.4** | −5.04 | −0.168 | 2.20x | 153 |
| 0.3 | **−13.16** | −0.439 | 3.82x | 280 |

- Net with strict fills (`band_net.py research/data/inventory_variants_strict.json`):
  - 0.6 = **+$8.23/day**, 0.5 = +$14.07, **0.4 = +$18.41**, 0.3 = +$22.54;
  - per-market best = +$29.53.
- Shas: 2.55 → 4.14 at 0.4. Apple: 3.80 → 9.49. Otzma: 2.01 → 3.73 (worse again at 0.3).
- **0.4 holds up under both fill rules. 0.3 does not:** its trading cost triples under strict fills, and it makes a small book's inventory swing much larger.

- **Why the reward moves so much.** The score is quadratic, ((v−s)/v)². Band 0.6 earns only 0.16 of the at-mid score, 0.4 earns 0.36, and 0.3 earns 0.49. After tick rounding the replay measured 2.2x and 3.8x.
- **Converting to dollars.** `research/band_net.py` multiplies each market's live reward estimate at 0.6 (selector `evaluate`, median of 6 snapshots) by that ratio and adds the replayed trading P&L.
  - Summed over the 30 markets: 0.6 = **+$9.29/day**, 0.5 = +$13.82, 0.4 = **+$19.20**, 0.3 = +$31.69.
  - Choosing the best band per market gives +$37.79.
  - Markets that matter for a 4-market portfolio:
    - Shas: 2.07 → 4.28 (0.4) → 7.57 (0.3);
    - Apple #2: 4.37 → 9.75 → 10.47;
    - Otzma: 1.97 → 2.00 → 3.81;
    - Argentina CPI: 0.18 → 0.63 → 0.87.
  - Some markets get worse when tighter, so the choice has to be per market:
    - NC-13 R: +0.32 → −0.56 → −2.08;
    - UTJ: −0.45 → −0.50 → −1.11.
- **Why this differs from the earlier study.** The earlier 15-market study set 0.6 globally. Its sample was weather, AI and moving politics, and the gap there was −1.0/market-day from 0.6 to 0.4. In slow, deep markets the extra trading cost is about 0.1/market-day, while the reward roughly doubles.

**Caveats.**
- `pmm.fills.reaches` fills our whole order on any print at our price and ignores the queue ahead of us. That overstates fills at tight bands in deep books, both the spread capture and the adverse selection. The strict-fill rerun above (fill only on prints *through* our price) bounds this.
- The ratio is linear only while our share is small. Near the 50% cap the gain is smaller.
- Competitors may tighten too.
- Seven days contain no big news jump for most of these markets. The Israeli coalition markets are exactly where one would hurt.

**Expected impact.**
- At the 4 markets the bot would hold (Shas, Otzma, Apple, Argentina-like), 0.6 sums to about $8.6/day of estimate and 0.4 to about $16.7.
- Halve that for queue optimism and competition reaction, and treat all estimates as ±50%: realistically **+$2–4/day**.

**Exact change.**
- `pmm/config.py` QuotingSettings: add `band_choices = [0.4, 0.6]` (start without 0.3), plus `tight_band_min_prints = 50` and `tight_band_min_days = 5`.
- `pmm/selector.py` `measure_costs`:
  - replay once per band in `band_choices` (the data is already downloaded, so this is CPU only);
  - for each band, net = `expected_daily * ratio(band) + trading(band)`;
  - store the winning `band_fraction` on `Candidate` (new field);
  - allow a band below the default only when `len(prints) >= tight_band_min_prints` and the history covers at least `tight_band_min_days`;
  - set `expected_daily`/`trading_daily` from the winning band.
- `pmm/bot.py`: build `QuoteParams` per market with `candidate.band_fraction`.
  - Keep the volatility cooldown and the guard; they matter more at 0.4.
- Test in `tests/test_selector.py`: with stub replay results where 0.4 nets more, `measure_costs` picks 0.4. With fewer than 50 prints it keeps 0.6.
- Watch the per-market journal markouts in paper mode for 2–3 days before going live.

## 2. When new pools appear (for the new-pool sniper)

**Evidence.**
- I ran `research/estimate_stability.py`, which lists the top 3,000 reward markets (2,994 unique), and `research/band_net.py`, which tabulates the `created_at` timing.
- **819 reward markets were created in the last 7 days:**
  - by weekday: Wed 386, Tue 261, Mon 84, Fri 28, Sat 27, Thu 25, Sun 8;
  - by hour (UTC): 04: 250, 22: 143, 21: 90, 23: 55, 07: 39, 06: 33.
  - So 79% of new pools land on Tue/Wed, and about 65% in the hours 21–23 and 04 UTC.
- **Recurring series** (`research/series_check.py`). These are questions or event slugs with week/weekly/daily/monthly or a date range.
  - 157 markets, 5% of the list, with a median pool of $25/day. 68% pass the prefilter; the rest are rejected as moved (28), ending soon (20) or price (7).
  - Biggest families: Elon Musk tweet counts (15), Steam weekly seller (14), Ted Cruz tweets (12), Trump Truth Social posts (9), Bab el-Mandeb ships (8), DWTS eliminations (7), MrBeast views (7), Zelenskyy tweets (6), Netflix weekly #1 (6), Hormuz ships (5).
  - They are created on Tue/Wed (113 of 157), at 22, 04 and 21 UTC.
  - Priced recurring markets had a median estimate of **$0.80/day** (50% at ≥ $1/day), against $0.09 (26%) for the rest. Several of them still sat at the uncontested cap: Phantom Blade #1, Julia Stiles, OpenRouter, Argentina 1.9%.

**Expected impact.**
- BEST_MARKETS showed that a ≥30% share is available in 71% of pools under 6 h old and in only 11% at 6–24 h.
- An hourly reselect finds a pool 30 min after creation on average. A 5-minute scan during the creation windows cuts that to about 2–3 minutes. The extra capture can't be priced without the sniper's trading P&L.
- Most new pools are AI, news and count markets. Their tape is unmeasured, and AI is toxic.

**Exact change.**
- In the sniper being built, add `[selection] fast_scan_windows = ["Tue 20:30-Wed 06:00", "Wed 20:30-Thu 06:00"]` (UTC) with `fast_scan_minutes = 5`; outside those windows keep `reselect_minutes`.
  - Instead of rescanning 3,000 markets, query only markets with `created_at` > last scan, using reward markets ordered by creation if the API allows it. Otherwise keep a set of seen condition ids and price only new ones.
- Tweet/post-count families are informed-trader markets (the counts are public in real time). Add `" of tweets"`, `"truth social posts"` and `" posts from "` to `exclude_keywords` until replayed.
  - Bab el-Mandeb, Hormuz ships and the Netflix weekly #1 are better roll candidates.
- Test: unit-test the window parser and that the bot's next-scan delay is 5 min inside a window and `reselect_minutes` outside.

## 3. Smooth the reward estimates before switching markets

**Evidence.** `research/estimate_stability.py --snapshots 6 --gap 40` re-priced the same 150-market shortlist 6 times over 3.3 minutes. `research/stability_report.py` summarises it.
- **Change between consecutive snapshots** (345 pairs with an estimate of at least $0.25): median 0%, p75 1%, p90 10%. 2% of pairs moved by more than 50%.
- **The largest swings were spikes:**
  - Hart Trophy (McDavid) 2.17 → 15.64 (x7.2);
  - CCTV/Real Madrid 0.25 → 1.60;
  - Fed hike 0.02 → 0.39;
  - Israel tourism 5.35 → 8.36.
- **Top-4 churn** (eligible markets ranked by estimate):
  - raw latest snapshot: 0.80 replacements per rescan;
  - median of the last 3 snapshots: 0.33;
  - 30% hysteresis on raw: 0.40.
- The held set's final estimate was the same ($125/day) every way, so smoothing cost nothing here.
- BEST_MARKETS saw the same thing over 4–7 minutes: Israel tourism halved, Shas went from 9.99 to 2.75.

**Expected impact.**
- Small at hourly reselection: about $0–0.5/day from fewer cancel/replace cycles and fewer moves into one-scan spikes.
- More important once the sniper rescans every few minutes, where raw ranking would switch a market almost every scan.

**Exact change.**
- `pmm/bot.py` reselect: keep `deque(maxlen=3)` of `expected_daily` per condition id and pass the median into `choose()`.
- `pmm/selector.py` `choose()`: add a `held` argument. Replace a held market only when the newcomer's net beats the worst held market's net by `switch_margin = 0.3` (new `[selection]` setting).
  - New pools inside a snipe window can bypass the margin.
- Tests in `tests/test_selector.py`:
  - a newcomer 20% better does not replace a held market; 40% better does;
  - median smoothing ignores a single-scan spike.

## 4. Inventory handling: keep as is (negative result)

Same replay as finding 1, at band 0.6, 30 markets. Default fill rule first; the strict (queue-safe) rule is in brackets:

| Variant | Trading sum ($/day) | Reward vs base | Fills |
|---|---|---|---|
| Base (skew 1, max skew 3, $30 cap) | −1.47 [−2.54] | 1.00 [1.00] | 140 [88] |
| One-sided once any inventory is held (`max_inventory_usd = 1`) | −0.64 [−1.29] | 0.96 [0.99] | 112 [70] |
| `max_inventory_usd = 10` | −0.95 [−2.25] | 0.97 [1.00] | 130 [76] |
| skew 2 | −2.26 [−3.35] | 1.04 [1.02] | 196 [100] |
| skew 2, max 6 | −2.27 [−3.93] | 1.04 [1.02] | 191 [103] |

- One-sided quoting saves $0.83 [$1.25]/day across 30 markets, which is $0.11–0.17/day for a 4-market portfolio. It costs 1–4% of reward, $0.03–0.30/day at $3–8 of reward. That is **break-even to slightly positive**.
  - No code is needed: it is just `max_inventory_usd` set to about one clip's value.
  - Revisit it after finding 1. With more fills at band 0.4 it should matter more.
- Stronger skew loses more.
- A cheap, slightly positive tweak is `max_inventory_usd = 10` (from 30). It is +$0.07/day for 4 markets, so it falls within noise. Do it only if the coordinator wants less tail risk; the gain is in risk, not P&L.
- These variants matter more at tighter bands (finding 1) because there are more fills. Re-run `inventory_variants.py` with the per-market band before tuning.

## Not checked (no time)

- Default for `unmeasured_cost_per_day`:
  - nothing new measured;
  - the forward paper runs in the scratchpad (fwd3–5) recorded 0 fills, so they say nothing yet.

---

## 5. Verification of band 0.4 (2026-10-29 02:55–03:05 UTC, against commit b774867)

**Scripts.**
- `research/band_oos.py --set original|fresh` prices our share from the live book at band 0.6 and at 0.4.
  - It uses the selector's own `evaluate`, which includes tick rounding and the min-ticks floor.
  - It splits the 7-day tape in half by time. It picks the band on the first half (reward + replayed trading; needs ≥25 prints in that half) and scores the second half.
- `research/check_measure_costs.py` runs the implemented `scan` → `measure_costs` and compares `rescale_share` with `evaluate`.

### Test 1: out of sample in time (the original 30 markets; second-half net, $/day summed)

| Fill rule | Always 0.6 | Always 0.4 | Pick per market | 0.4 picked in |
|---|---|---|---|---|
| default | +9.46 | **+17.93** | +13.94 | 22 of 30 |
| strict (queue-safe) | +6.64 | **+16.27** | +13.62 | 21 of 30 |

- Second-half trading cost of 0.4 vs 0.6: −3.2 (default) and −2.1 (strict) over 30 markets, which is about $0.07–0.11 per market-day.
- 0.4 lost out of sample in 6–7 of 30 markets. Those losses total −$1.9 (strict) to −$5.2 (default); the worst single market is −$0.82 (strict, Likud) and −$2.1 (default).

### Test 2: out of sample in markets (25 fresh markets, none in the original 30)

The fresh set is mostly giant Senate/governor pools where our share is about 0, plus Brazil CPI, NVIDIA #2, Fed and the House ladders. Excluding the one market at the 50% cap (Argentina, the same at both bands):

| Fill rule | Always 0.6 | Always 0.4 | Pick (incl. the capped market) vs always 0.4 |
|---|---|---|---|
| default | +1.88 | **+7.07** | 49.86 vs 49.03 |
| strict | +0.80 | **+3.59** | 43.97 vs 45.65 |

- 0.4 lost in 6 of 24 markets, worst −$0.57/day.

### Test 3: the implemented code (fresh scan, 15 markets measured)

- **Which markets moved to 0.4.** `measure_costs` moved only **Shas** (net +5.49) and **Otzma** (+1.66).
  - Capped/uncontested pools stay at 0.6. That is correct: `rescale_share` keeps the cap, so 0.4 gains no reward there.
  - Thin-tape markets (Houthi ×3, Hormuz, CCTV, birth rate) stay at 0.6 because of the 50-print/5-day rule, even though their share would roughly double (Hormuz 0.16 → 0.30).
- **Rescaling.** The quadratic `rescale_share` matches `evaluate` at the median (ratio 2.25 in both sets), but tick rounding moves individual markets:
  - 6.5-tick bands: the distance goes from 4 to 3 ticks, so the real ratio is (3.5/2.5)² = 1.96, not 2.25. Rescale **overstates by 12–13%**: Shas 0.039 vs 0.034, birth rate, Houthi.
  - 4.5-tick bands at a half-tick mid: 3.5 to 2.5 ticks, so rescale **understates**. Bolsonaro: evaluate 0.008 vs rescale 0.005.
  - The `min_ticks_from_mid` floor (1 tick) did not bind in any measured market. It only binds when the band is below about 2.5 ticks.

### Verdict: **keep 0.4, with two changes**

1. **The claim holds.**
   - Quoting at 0.4 instead of 0.6 roughly doubled second-half net in both out-of-sample tests and under both fill rules: +$8.5 to +$9.6 on the original 30 markets, and +$2.8 to +$5.2 on 24 fresh markets.
   - The extra trading cost is about $0.003–0.11 per market-day.
2. **The per-market pick added nothing over "always 0.4" out of sample.**
   - It was worse in 3 of 4 comparisons; it beat "always 0.4" only on the fresh set with default fills (+$0.8).
   - Most of the gap comes from the print requirement, which blocked the Israeli coalition markets: few prints in the first half, then gains at 0.4.
   - Keep the replay as a veto, which the current code does. Optionally lower `tight_band_min_prints` to 25 (for a 7-day window). Out-of-sample losers are small (worst −$0.82/day), so the 50-print rule mostly costs reward.
3. **Change: compute the 0.4 share with `evaluate`, not `rescale_share`.**
   - In `measure_costs`, rerun `side_scores` on the 0.4 quotes from `build_quotes` with `band_fraction=0.4`. The book is already fetched in `scan`; pass it along or keep it on the Candidate.
   - That removes the ±13–40% per-market error from tick rounding.
   - Test: a 6.5-tick-band market where evaluate's 0.4/0.6 share ratio is 1.96, and `measure_costs` uses 1.96.
4. **Caveats.**
   - 0.5 was not tested.
   - Neither half-window held a large news jump in most markets.
   - Rewards use today's book for both halves.
   - Keep the guard and cooldown, and watch paper markouts at 0.4 before going live.
