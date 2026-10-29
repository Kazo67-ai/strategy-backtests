# Best maker markets for a ~$110 bankroll (snapshot 2026-10-29 02:22–02:27 UTC)

Source: `python -m pmm costs --top 20` and `python -m pmm scan --top 30` on the real servers, using
config.example.toml defaults. The scan covers the top 3,000 reward markets by pool and prices 150 books.
I ran a local `measure_limit = 20` so that 20 markets get their trades replayed. I then checked each of
the top 20 by hand: its order book, its data-api trade tape, its gamma end date and creation time, and
its event. The dump script is in the session scratchpad. The table follows the bot's ranking.

Column notes:
- **Our share** is our estimated share of the pool, from the size-filtered book.
  - **cap** means nobody quotes inside the band, so the estimate rests on the 50% uncontested cap.
- **Trading** is the replayed spread capture minus adverse selection over the last 7 days of real taker
  prints, using the bot's rules (band 0.6, min size, skew, guard, cooldown).
  - The parentheses give the number of trades and the hours they cover.
  - `*` means there were no trades, so the bot charged its −$0.25/day prior.
- **Locked** is the cash that two min-size BUY orders tie up.
- Every figure is $/day.

## Ranked list with sanity checks

| # | Market (ends) | Pool | Min | Band ±c | Mid | Book (size-filtered) | Our share | Est. reward | Trading (trades, window) | Net | Locked | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Phantom Blade Zero #1 Steam weekly seller, Oct 27–Nov 3 (Nov 4) | 161 | 20 | 4.5 | 0.33 | 0.16 / 0.49 (5 sh at 0.41) | 50% cap | 80.50 | −2.81 (24, 30 h) | 77.69 | 17.4 | New pool (created Oct 27), thin. The result comes from public sales charts. **Watch, don't trust** |
| 2 | DWTS S35: Harry Shum Jr. eliminated week 8 (Nov 3) | 100 | 20 | 6.5 | 0.095 | 0.02 / 0.17 | 50% cap | 50.00 | 0.00 (1, 1 h) | 50.00 | 18.2 | 5 h old. The mid is below 0.10, so only two-sided quotes score. The price jumps at broadcast. **New-pool snipe only** |
| 3 | OpenRouter 185–195T tokens, week of Nov 2 (Nov 9) | 81 | 20 | 6.5 | 0.37 | 0.27 / 0.46 | 50% cap | 40.50 | −0.25* (0) | 40.25 | 18.2 | 5 h old, no trades at all. **Unmeasured** |
| 4 | Israel tourism below 40K by January? (Feb 1) | 200 | 20 | 6.5 | 0.36 | 0.32 / 0.39 | 11% | 22.68 | 0.00 (8, 1 h) | 22.68 | 18.2 | 3 h old. Estimated reward fell from 46.28 to 22.68 between 02:22 and 02:26 as competition arrived. **Decaying** |
| 5 | Next Fable model (5.2+) released by Nov 9 (Nov 10) | 200 | 20 | 6.5 | 0.46 | 0.42 / 0.50 | 7% | 14.00 | +7.73 (11, 5 h) | 21.73 | 18.4 | AI-release market. Earlier studies found this category toxic (−$37 to −$280/day). **Exclude** |
| 6 | Gemini Carbon debuts ≥1520 by Jun 30 2027 | 200 | 20 | 6.5 | 0.88 | 0.85 / 0.92 | 4.6% | 9.13 | +1.98 (56, 4 h) | 11.11 | 18.2 | AI debut market, 4 h old, near the 0.90 edge. **Exclude** |
| 7 | **Shas in the next Israeli government?** (Jun 30 2027) | 150 | 20 | 6.5 | 0.27 | 0.25 / 0.26 | 6.7% | 9.99 | −0.56 (81, 7 d) | **9.43** | 18.2 | Live since Sep 21; 7 days of trades measured. Risk: coalition news. **Pick** |
| 8 | **United Torah Judaism in the next Israeli government?** (Jun 30 2027) | 150 | 20 | 6.5 | 0.24 | 0.23 / 0.25 | 2.2% | 3.32 | +0.11 (128, 7 d) | **3.43** | 18.4 | Same event as #7, so not independent. **Pick** |
| 9 | Gemini Carbon released by Nov 6 (Nov 7) | 200 | 20 | 6.5 | 0.20 | 0.18 / 0.22 | 1.6% | 3.15 | 0.00 (19, 3 h) | 3.15 | 18.4 | AI release. **Exclude** |
| 10 | Gemini Carbon released by Nov 4 (Nov 5) | 200 | 20 | 6.5 | 0.19 | 0.18 / 0.20 | 1.0% | 2.05 | 0.00 (17, 3 h) | 2.05 | 18.4 | AI release. **Exclude** |
| 11 | NVIDIA second-largest company on Oct 31 (Nov 1) | 92 | 20 | 4.5 | 0.11 | 0.099 / 0.119 | 1.4% | 1.32 | +0.53 (427, 7 d) | 1.85 | 18.9 | Resolves in 3 days on a stock close and sits at the 0.10 edge. **Skip** |
| 12 | Gemini Carbon debuts ≥1540 by Jun 30 2027 | 200 | 20 | 6.5 | 0.86 | 0.84 / 0.87 | 0.9% | 1.78 | 0.00 (15, 4 h) | 1.78 | 18.2 | AI debut. **Exclude** |
| 13 | **190–209 ships through Bab el-Mandeb, Oct 26–Nov 1** (Nov 2) | 63 | 20 | 8.5 | 0.47 | 0.46 / 0.48 | 2.2% | 1.37 | +0.29 (110, 6 d) | **1.66** | 17.6 | Weekly series; roll to the next week's market. **Pick (short)** |
| 14 | Government shutdown by Dec 31? (Jan 1) | 200 | 20 | 6.5 | 0.42 | 0.41 / 0.43 | 0.8% | 1.59 | 0.00 (7, 4 h) | 1.59 | 18.4 | New pool with a deep book (927 shares at 0.40); trading is barely measured. **Marginal** |
| 15 | **Brazil 2026 inflation 5.50–5.99%?** (Jan 13 2027) | 94 | 20 | 4.5 | 0.39 | 0.382 / 0.404 | 1.7% | 1.59 | −0.19 (101, 7 d) | **1.40** | 18.9 | Slow macro market, old and measured. **Pick** |
| 17 | **DICK'S Q3 comparable sales 3–4%?** (Nov 24) | 56 | 20 | 6.5 | 0.59 | 0.57 / 0.61 | 2.4% | 1.32 | −0.17 (46, 7 d) | **1.15** | 18.4 | Measured. Stop quoting before earnings day. **Pick (marginal)** |
| 19 | Otzma Yehudit in the next Israeli government? (Jun 30 2027) | 150 | 20 | 6.5 | 0.23 | 0.22 / 0.23 | 0.8% | 1.15 | −0.31 (147, 7 d) | 0.84 | 18.2 | Measured, below $1. Same event as #7. **Reserve** |

(#16 Fable released by Nov 4, #18 Fable top-5 debut and #20 Gemini HLE-Diamond 70% are AI markets.
The replay rejected #20 on its own: trading −$5.90 against $2.26 of reward.)

## What the snapshot says

1. **The top of the bot's ranking is new pools, almost all of them created after 21:00 UTC yesterday.**
   - Their reward rests on the 50% uncontested cap (#1–#3) or on minutes-old competition (#4).
   - Their "measured" trading P&L comes from 0–56 trades over 1–30 hours, which is too little to judge.
   - Competition arrives quickly: #4's estimate halved within 4 minutes during this check.
   - A cross-section of 2,004 pools of $20/day or more, grouped by market age (not a time series), shows how fast:

     | Market age | Pools | Our share ≥30% | Median share |
     |---|---|---|---|
     | 0–6 h | 144 | 71% | 50% (the cap) |
     | 6–24 h | 149 | 11% | 0.9% |
     | 24–48 h | 211 | 45% | 9.1% |
     | 2–7 d | 169 | 20% | 1.0% |
     | over 7 d | 1,317 | 10% | 0.3% |

   - The 24–48 h survivors are mostly books wider than 3 bands that nobody wants to make. Those traded 7x
     worse in the earlier replay.
2. **AI-model release and debut markets dominate the new $200/day pools.** Excluding them by hand removes
   7 of the top 20. The earlier tape study found them toxic, and #20 fails even on 27 trades.
3. **Extreme-mid markets (mid below 0.10 or above 0.90, two-sided scoring only) are not a free lunch at
   this size.**
   - Iran ceasefire Oct 31 (p 0.96, $500/day, min 200) needs about $194 for a two-sided min-size quote.
     Even with unlimited cash, the reward share is about 0.06% ($0.29/day).
   - "Iran ceasefire through the midterms" replays at −$1.53/day net.

4. **The reward estimates swing within minutes.** I re-ran `pmm costs` at 02:29 with the new
   release/debut excludes:
   - Shas fell from $9.99 to $2.75/day of reward, for a net of $2.45.
   - UTJ went from $3.32 to $1.88 (net $1.71) and Brazil from $1.59 to $1.42 (net $1.26).
   - A new entry took #1: "Will Ukraine target Moscow on October 30?" at $25/day, with an uncontested
     pool and a single-day news event. **Skip.**
   - Treat every reward column as ±50% to 70%.

## Markets netting $0.25–1/day, and combinations within $88

The help centre says the $1 payout minimum applies per day, summed over all markets, not per market.
So small markets count if 2–4 of them together clear $1. I re-ran the ranking at 02:30 to find them, with:
- `min_expected_daily_reward = 0.25`;
- `measure_limit = 45`;
- `book_limit = 300` (about 2.5 minutes). Pricing 300 books instead of 150 also surfaces more new
  50%-cap pools: SpaceX market cap, the Clayface box office, Spanish PP seat markets and CVS MBR.

Measured net in $/day from that run. Every market here has min size 20 and locks about $18.4.

| Market | Reward | Trading | Net | Note |
|---|---|---|---|---|
| Shas in the next government | 2.49 | −0.56 | 1.93 | Israel; 81 trades over 7 days |
| UTJ in the next government | 1.88 | −0.17 | 1.71 | Israel; 128 trades over 7 days |
| Brazil 2026 inflation 5.50–5.99% | 1.21 | −0.17 | 1.04 | 101 trades over 7 days |
| Bab el-Mandeb 190–209 ships (weekly) | 0.51 | +0.21 | 0.73 | 110 trades over 6 days; roll weekly |
| Otzma Yehudit in the next government | 0.83 | −0.34 | 0.49 | Israel; 147 trades over 7 days |
| Argentina October monthly inflation "between 1.6% and …" | 0.76 | −0.29 | 0.47 | Trade depth not hand-checked |
| DICK'S Q3 comparable sales 3–4% | 0.60 | −0.17 | 0.44 | 46 trades; stop before earnings (~Nov 24) |
| No Israeli Minister of Justice appointed by Feb 28 | 2.32 | −1.99 | 0.33 | Israel; trading eats 86% of the reward |

Also in the $0.25–1 band, but not counted:
- OpenRouter 195–205T (0.95): unmeasured.
- UKMTO 8–11 notices (0.80), Flávio Bolsonaro return (0.60) and Clayface $10–12m (0.62): measured with 0 fills.
- DWTS Tatyana Ali (0.70) and the 1W public sale (0.56): new pools or crypto.
- Houthi action "on October 4" (0.61): date-specific and stale.

**Capacity:** $88 deployable ÷ about $18.4 per two-sided min-size quote = **4 markets at once**.
- Four cost $73.6; a fifth needs about $92.
- Across the 8 established markets above:

  | Markets held | Combinations | Clearing $1/day | Clearing $2/day | Clearing $1/day with ≤2 Israeli markets |
  |---|---|---|---|---|
  | 2 | 28 | 22 | 13 | – |
  | 3 | 56 | 56 | 41 | – |
  | 4 | 70 | 70 | 67 | 53 |

- Using only the sub-$1 markets, 4 of their 10 pairs and every triple and quadruple clear $1. For example,
  Bab el-Mandeb + Otzma + Argentina + DICK'S = $2.13/day on paper.
- Shas, UTJ, Otzma and Justice resolve on the same coalition news. Hold at most two of them.

**A diversified four-market portfolio:** Shas + Brazil + Bab el-Mandeb + Argentina, or UTJ in place of
Shas. That is about $3.5–4/day on paper and about $1.5–2.5/day after a 50% haircut on reward share.
- The bot's default `max_markets = 2` uses only half of this capacity.
- Raising it to 4 is a config change. The coordinator is implementing the portfolio-level $1 rule.

## Paper forward tests (02:27–02:38 UTC, `pmm run`, paper only, real books and real prints)

| Run | Config | Markets chosen | Quoted | Fills | Errors and events |
|---|---|---|---|---|---|
| A, 10 min | Old defaults | Gemini Carbon released by Nov 11 / Nov 13 (AI, $200 pools, est. $64–100/day) | Nov 11 about 0.2 h; Nov 13 about 0 h | 0 | 3 guard pulls in 16 s (0.355→0.58, 0.36→0.465, 0.45→0.51); 1 transient httpx WriteError, which the step retry handled |
| B, 8 min | New release/debut excludes | "Ukraine target Moscow on Oct 30", "White House full lid by 6:30 PM on Oct 31" ($50 pools, uncontested, est. $25/day each) | About 0.1 h | 0 | 1 guard pull |
| C, 5 min | `include_keywords` set to the picks, `max_markets` 4 | Shas, Bab el-Mandeb Nov 2–8 (150–169), Bab el-Mandeb Oct 26–Nov 1 (170–189), Brazil inflation | About 0.1 h each, all the time | 0 | None. Estimates were $2.16, $1.90, $1.31 and $0.93 = $6.30/day on about $74 |

What the runs show:
- Without the hand checks, the selector still picks the wrong things.
  - Run A picked AI-release pools, which the guard had to pull almost at once. Those are now excluded.
  - Run B, after the fix, picked **date-specific news-event markets**. Their end date sits after the event,
    so they pass `min_hours_to_end`.
  - Next selector fix: skip questions with an event date ("on October 30", "by 6:30 PM") within 72 h, and
    require some trade depth before trusting a 50%-cap reward.
- On the hand-picked set the bot quoted cleanly, with no errors and no guard pulls.
- None of the runs filled, which is expected for a 5–10 minute window. They say nothing about adverse
  selection.

## Selection criteria

Encoded in `pmm/selector.py`, with defaults from config.example.toml:
- An active reward pool.
- At least 72 h to the end date.
- None of the excluded keywords (crypto up/down, sports lines, "temperature").
- A 24 h move of 10c or less.
- A book no wider than 3 reward bands.
- A two-sided min-size quote that fits in $88 (80% of the bankroll).
- Estimated reward of at least $1/day.
- The top `measure_limit` candidates get 7 days of real trades replayed with the bot's own rules.
- Net = reward + trading P&L. A market with no trades is charged −$0.25/day. Markets with net ≤ 0 are
  rejected. Ranking is by net per $ locked.

Manual checks used for the picks above. The selector does not encode these yet:
- **Trade history:** at least 40 real trades over at least 3 days, so the trading number means something.
- **Not resting on the uncontested cap:** a 50% share is a new-pool effect that mostly disappears within 6–24 h.
- **Category:** no AI-model release or debut markets.
- **No scheduled jump before the end date:** a TV broadcast, an earnings print or a stock close.
  Otherwise, stop quoting before it.
- **Mid inside [0.10, 0.90]:** both legs score and the cash per quote stays near $18.

## How many markets plausibly net $1–2/day each for ~$110

**About 4 today (range 3–5): Shas (#7), UTJ (#8), Bab el-Mandeb weekly (#13, rolled each week) and Brazil
inflation (#15). DICK'S (#17) is a marginal fifth until about Nov 20.**
- Each locks about $18, so all four fit in the $88 deployable. The default `max_markets = 2` uses two at a
  time, which makes about $2–4/day on paper.
- #7 and #8 are the same event, so they are not independent.

**Confidence: low to moderate. I'd put it at roughly 50% that any one of these nets ≥$1/day over the next
week.**
- The reward share is a single book snapshot.
- The 50% cap, the adjusted mid and the $1 payout minimum have not been checked against a real payout.
- The replay assumes we are first in the queue, which overstates fills. That is pessimistic for adverse
  selection, but it also overstates spread capture.
- The new-pool markets (#1–#4) could pay far more ($20–80/day) for a few hours. Their adverse selection is
  unmeasured, so treat them as a separate, opt-in sniping strategy, not as the base list.
