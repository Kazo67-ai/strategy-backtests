# Maker playbook: more ways a ~$110 maker can earn on Polymarket

State: 2026-10-29 ~02:40 UTC. Written under a hard time limit; unverified ideas are marked.
Evidence:
- the help-centre article (quoted);
- one snapshot each of `no_competition.py`, `gamma_flags.py`, `landscape.py` (9,248 pools priced
  against live books) and `extreme_mid.py` (raw outputs in `research/data/`, not committed);
- the facts in the project briefing (reward formula, cost tape).

Snapshots are point-in-time: competition counts nobody's fills and nobody's history. **No idea
here has a measured trading P&L yet** unless a strategy-agent number is quoted.

Scripts in this folder (read-only, public endpoints only):
- `no_competition.py` – pulls `clob.polymarket.com/rewards/user/markets?no_competition=true`. **Ran.**
- `landscape.py` – every active pool priced against live books with `selector.evaluate()`. **Ran** (about 70 s).
- `landscape_summary.py` – pool age vs share, affordable top list, extreme-mid and sponsored tables.
- `extreme_mid.py` – needs the landscape CSV; competition and capital for mids outside [0.10, 0.90]. **Ran.**
- `gamma_flags.py` – tallies holdingRewardsEnabled, secondsDelay, fees, rfq/combo, negRisk. **Ran.**
  - Gamma answers 422 past offset 2100, so the script now sorts by 24h volume and keeps
    the top 2,100 open markets. Snapshot: `research/data/gamma_flags_20261029T0222Z.json`.
  - Of those 2,100: 781 carry a pool ($75k/day); 103 have holding rewards (44 with a pool);
    443 have a 1 s taker delay (13 with a pool); 751 charge fees; 11 have RFQ (0 with a pool);
    1,058 are neg-risk.

## Confirmed this session

**O2 answered: the $1 minimum is per DAY (your total), not per market.** From
help.polymarket.com/en/articles/13364466-liquidity-rewards:

> "Rewards are tallied per day. A day only pays out if your earnings for that day reach $1.
> If a day's earnings are below $1, they are not paid, and they do not roll over or add to
> any other day. Each day stands on its own." ... "Earn $0.40 on Monday and $0.40 on Tuesday
> and neither day pays, the two days are not combined. Earn $1.20 on Wednesday and you're
> paid $1.20 at the next midnight UTC."

The article says "your earnings for that day", i.e. summed over markets. Implication: three
markets at $0.40 each pay $1.20; one market at $0.90 pays nothing.

**Per-maker caps: none documented.** The article contains no "cap", "capped", "maximum",
"wallet" or "per user" text (searched). The 50% share cap in `pmm/rewards.py` stays a modelling
assumption, not a rule.

**From docs.polymarket.com (`llms-full.txt`, fetched 02:27Z):**
- Collateral: "Order size is limited by your available balance minus any amounts reserved by
  existing open orders." So BUY YES + BUY NO lock pUSD twice (see idea 3).
- Holding rewards: "**4.00% annualized** ... total position value is randomly sampled once each
  hour, and the reward is distributed daily."
- Scoring variable `b` = "In-game multiplier".
- Crypto TWAP Rewards program: "This program has ended."

**`no_competition=true` is useless without auth.** It returned 14,111 markets (more than the
~10,500 reward markets in the briefing). `market_competitiveness` was 0 on **all** of them, and
the list includes the most contested books (Fed December, 1c spread, $400k+/day volume). Don't
build on this endpoint; price books yourself (`landscape.py`, `selector.evaluate`).
- 3,506 of the 14,111 had a book spread above 2x the max spread. Those are candidate
  uncontested pools, but many will be dead markets. **Unverified.**

## Ranked ideas (by expected value for $110)

| # | Idea | Verdict | $/day at $110 (est.) | Evidence |
|---|---|---|---|---|
| 1 | New-pool sniping: be in the band within the first ~6 h | **Best bet** | $2-10 averaged (unmeasured trading loss) | Strategy agent: pools 0-6h old have share ≥ 30% in 71%, 6-24h in 11%. Landscape: < 1 day old median share 2.5% vs 0.2% for > 30 days |
| 2 | Spread over markets to clear the $1/day minimum | Do it now, free | turns unpaid $0.3-0.9 days into paid days | Help article (verified) |
| 3 | Sell held cheap tokens instead of a second BUY (capital) | Do it; BUY+BUY double-locks | ~2x capacity, so more markets for idea 2 | Docs: maxOrderSize = balance − Σ open orders; pUSD for buys, tokens for sells |
| 4 | Allow extreme-mid markets (outside 0.10-0.90) in the selector | Only uncontested/new ones | part of idea 1 | Big ones killed by replay; DWTS and Israel-Iran Nov 1 are uncontested; selector rejects the class today |
| 5 | Date-ladder / neg-risk consistency guard | Guard, not income | ~$0 direct; cuts adverse selection | Ladder inversion seen (Nov 2 0.937 < Nov 4 0.945) |
| 6 | Time-of-day competition | Cheap to test, untested | unknown | none |
| 7 | Sponsored pools in ranking (O9) | Wire in, expect cents | $0.0-0.6 | 37 markets, $4,078/day sponsored; heavily contested |
| 8 | Reward-scoring tricks within the rules | Mostly already in the bot | +10-30% score | Rules (verified); b = "in-game multiplier" (docs) |
| 9 | Holding rewards | Negligible | ~$0.01/day (4% APY) | Docs: "4.00% annualized", hourly samples |
| 10 | Taker-delay (sports) markets | Not with two BUYs; maybe in-game extreme mids | 0 (unverified upside) | gamma: 13 pools, min 500-1000 shares |
| 11 | Combos / RFQ | Skip | 0 | gamma: 11 RFQ markets, 0 pools |
| 12 | Builder codes, referral, crypto TWAP program | Not maker income / ended | 0 | Docs: builder and trader "must be different accounts"; TWAP program "has ended" |

### Strategy-agent replay numbers (real books 02:25Z; 7-day tape; bot rules; band 0.6; min size)
**Extreme-mid claim, big pools: KILLED at $110.**
- Iran ceasefire Oct 31 (p 0.96, $500/day, min 200):
  - needs about $194 with two BUYs, and it ends in under 72 h;
  - uncapped replay: reward $0.29/day (share about 0.06%), trading +$3.36 (8.6 fills/day), net +$3.65.
- Iran ceasefire through midterms (p 0.935): reward $0.08, trading −$1.62, net −$1.53.
- Iran Nov 2 / Nov 4 ($400 pools): share 0.1-0.2%.
- Balance of Power R/R and House R: the replay posted nothing, so there is no number.
- The only good extreme mid: DWTS "Harry Shum Jr. eliminated wk 8" (p 0.095, $100/day, min 20).
  It is uncontested (about $50/day at the 50% cap), has 1 trade, and was created 5 h ago,
  so it is a new-pool effect.

**New-pool claim: CONFIRMED as a ~6 h window.** Cross-section of 2,004 pools ≥ $20/day by
market `createdAt`, with our min-size quote:

| market age | n | our share ≥ 30% | median share |
|---|---|---|---|
| 0-6 h | 144 | 71% | 50% (cap) |
| 6-24 h | 149 | 11% | 0.9% |
| 24-48 h | 211 | 45% | 9.1% |
| 48 h-7 d | – | 20% | 1.0% |
| > 7 d | – | 10% | 0.3% |

- The 24-48 h survivors are mostly books wider than 3 bands that nobody makes. In replay
  they traded 7x worse. **Uncontested after a day is a warning sign, not an opportunity.**
- Example: AI-model pools created about 21:00 UTC yesterday were already down to 0.6-7% share by +5 h.
- Caveat: new pools have only 1-56 trades, so their adverse selection is unmeasured.

### 1. New-pool sniping (VERIFIED as a ~6 h window by two cross-sections; trading P&L unmeasured)
- **Evidence (`landscape.py` at 02:23Z, 9,248 pools ≥ $2/day priced against live books,
  `landscape_summary.py`).** Our share at min size, by pool age:

  | pool age | n | median share | share ≥ 30% | median est. $/day |
  |---|---|---|---|---|
  | < 1 day | 3,526 | 2.5% | 32% | 0.22 |
  | 1-2 days | 2,195 | 0.9% | 16% | 0.07 |
  | 2-7 days | 1,257 | 1.1% | 17% | 0.06 |
  | 7-30 days | 2,023 | 1.0% | 21% | 0.05 |
  | > 30 days | 247 | 0.2% | 4% | 0.02 |

  New pools are about 3x less contested for roughly a day. After that, competition settles.
  This is one snapshot, not a time series, so a cohort effect is possible.
- **Best uncontested pools right now.** All have empty bands and need $17-19 of capital at min size.
  - Knesset Speaker by Nov 13: bid 0.11 / ask 0.89, $200/day pool, 24h volume $41.
  - Steam #1 "Phantom Blade Zero": $155/day.
  - OpenRouter weekly tokens bucket: $81/day.
  - Argentina October CPI bucket: $71/day.
  - Several AI-model "debut / released by" markets at $200/day: **avoid**. The tape showed
    −$37 to −$280/day for that category.
  - "Dancing With The Stars" eliminations: weekly binary jumps, so avoid or keep a tight blackout.
- **Earlier snapshot.** Large election pools that started 10-27 to 10-29 (US Senate and governor
  races at $375-900/day, Bulgaria, Israel) already show 1-2c spreads, so they are contested.
- **$/day.**
  - At face value (one uncontested $200/day pool with a 50% cap) it is $100/day. That is not
    credible as a steady state.
  - Realistic: $2-10/day averaged, because pools get contested within hours to a day, the
    50% cap is uncalibrated, and some fills are adverse.
  - Losses are bounded by tiny min sizes: 20 shares is about $10 per side.
- **Risk.** In a 20c-wide book we become the market, which means high adverse selection. The
  AI-release markets lost $37-280/day on the tape. Keep the keyword and toxicity filters and
  cap inventory per market.
- **ToS.** None; this is the intended use of the program.
- **Build.**
  - `pmm/selector.py`:
    - add `pool_start` (from `rewards_config[].start_date`), market `created_at` and
      `book_width = ask - bid` to the candidate record;
    - add config `new_pool_hours` (default 6) to rank pools younger than that first, and
      `max_pool_age_uncontested_h` (default 24) to *penalise* pools still uncontested after a day;
    - add `max_book_width` (default 3 bands; the replay says wider books trade 7x worse).
    - Still net every candidate with `attach_costs`. Exit when our share falls below 5%.
  - New `pmm/poolwatch.py`: every 5 min, fetch only pools whose `start_date >= today-1` (paginate `/rewards/markets` sorted by start if supported, otherwise a full scan every 30 min), price them with `evaluate()`, and push them to the bot.
  - Tests: `tests/test_selector.py::test_new_pool_ranked_first` and `::test_wide_book_capped`, using fixture books.

### 2. Aggregate to clear the $1/day minimum (VERIFIED rule)
- **Why.** The minimum is per day across all markets. Spreading over 2-4 markets that each earn
  $0.3-0.6 gets paid. One market at $0.9 does not.
- **Build.**
  - `pmm/selector.py`: replace the per-market "minimum expected reward $1/day" with a
    portfolio check: the sum over chosen markets must be at least `min_daily_total`
    (default 1.2, a margin over $1). Allow per-market `min_expected` of about 0.25.
  - `pmm/bot.py`: log the running daily total (the earnings endpoint with auth) and warn at
    20:00 UTC if the total is under $1.
  - Test: `test_selector.py::test_portfolio_min_total`.
- **Risk.** More markets means more inventory risk. Keep `max_inventory` totals.

### 3. Sell held cheap tokens instead of a second BUY (collateral: docs VERIFIED, not tested live)
- **Docs.** docs.polymarket.com (orders, Requirements): "Sufficient pUSD for buys or outcome
  tokens for sells" and "Order size is limited by your available balance minus any amounts
  reserved by existing open orders. maxOrderSize = balance − Σ(openOrderSize − filledAmount)".
- **So BUY YES + BUY NO in one market double-lock pUSD.** There is no netting. A SELL of held
  tokens reserves the tokens, not pUSD.
- **Implication.** Quote the second side as a SELL of inventory whenever we hold it. The bot
  already offers held shares back first. Deliberately keeping a small cheap-token inventory
  roughly halves the cash per two-sided quote, which leaves room for idea 2 (more markets).
- **Risk.** The held tokens carry inventory risk, at most their cost.
- **Build.**
  - `pmm/quoting.py`: budget fitting should count a SELL against token balance, not cash.
  - Optional `keep_inventory_shares` per market (default = min size) for markets with mid < 0.3 or > 0.7.
  - Test: `test_quoting.py::test_sell_side_uses_tokens_not_cash`.
- **Live check (eligible jurisdiction only, $10).** Post BUY YES, then BUY NO, and read
  `get_balance_allowance` after each to confirm the docs.

### 4. Extreme-mid markets (mid < 0.10 or > 0.90): big pools KILLED by replay; uncontested ones fold into idea 1
- **Rule (verified, docs).** Outside [0.10, 0.90] only two-sided quotes score: Q_min = min(Q1, Q2).
  So whales' one-sided 0.97 NO walls score zero and real competition may be far lower than
  `estimated_share()` assumes.
- **Capital trick.** Instead of BUY YES at the bid plus BUY NO at 1 − ask (about N dollars), hold N of the
  cheap token, offer it back with a SELL at the ask, and BUY more at the bid. Capital is about
  N·(bid + mid), roughly 2pN. At p = 0.05 that is 10x less.
- **Evidence (`extreme_mid.py` on the 02:23Z landscape, pools ≥ $20/day; PARTLY VERIFIED,
  one snapshot):**
  - 309 markets have a mid outside [0.10, 0.90]. 18 of them have no in-band liquidity on one
    side, so nobody scores there.
  - 307 of the 309 fit in $40 with the cheap-token method; only 96 fit with two BUYs.
  - **The bot rejects this whole class today.** `prefilter` gives "price 0.91 outside
    0.1-0.9".
- **Best examples.**
  - "Israel x Iran ceasefire continues through November 1?": $200/day pool, mid 0.905,
    book 0.85/0.97, nobody in the 4.5c band. Capital $8.2 with the cheap token vs $47.5 with
    two BUYs.
  - "Gemini Carbon released on Nov 8": $52/day, nobody in band. This is an AI-release
    market, so expect it to be toxic.
  - Gas-price buckets: $50/day, share 21-52%.
- **Contested ones (share ≈ 0, skip).** The big extreme-mid pools: Iran ceasefire Oct 31,
  Balance of Power R/R, House control.
  - The strategy agent's replay confirms it: Iran Oct 31 share 0.06% (reward $0.29/day,
    net +$3.65 only thanks to trading, and its min 200 costs about $194 with two BUYs);
    Iran through midterms net −$1.53/day.
  - **Verdict: no edge in established extreme-mid pools. The edge is only in fresh,
    uncontested ones (idea 1), where the cheap-token method makes them affordable.**
- **Avoid.** Same-day weather buckets (Shanghai, Hong Kong, Wellington, "on October 29") resolve
  within hours.
- **Risk.**
  - Tail risk on the held cheap token: it can go to 0, losing about pN, which is small.
  - Expiry jumps: blackout near resolution.
- **Build.**
  1. Run `python research/landscape.py --min-rate 2`, then `python research/extreme_mid.py research/data/landscape_*.csv`.
  2. `pmm/selector.py`: `prefilter` drops every market whose price is outside 0.1-0.9. Replace
     that with an `allow_extreme_mid` setting. Turn it on only for pools under 6 h old with
     share ≥ 30% (idea 1). Keep a hard floor and ceiling of 0.03 and 0.97 and the
     `min_hours_to_end` blackout.
  3. If confirmed, `pmm/rewards.py`: `estimated_share()` should use min(sum Q1, sum Q2) when the mid is outside [0.10, 0.90].
  4. `pmm/quoting.py`: an "inventory-backed ask" mode for the cheap token. The ask on the
     complement counts toward Q_one under the docs formula, so a SELL of held NO scores as a YES bid.
  - Tests: `test_rewards.py::test_extreme_mid_competition_two_sided_only` and `test_quoting.py::test_cheap_token_ask`.

### 5. Neg-risk events and date ladders (PARTLY VERIFIED: one snapshot)
- **Ladder.** "Iran ceasefire continues through ..." mids: Oct 31 0.961, Nov 2 0.937,
  **Nov 4 0.945**, Nov 8 0.815, Dec 31 0.275.
  - Nov 4 > Nov 2 breaks monotonicity, since P(through Nov 4) ≤ P(through Nov 2).
  - The 0.8c inversion is smaller than the spreads, so it is not an arbitrage. It is a
    fair-value hint: don't quote the Nov 4 bid above the Nov 2 bid.
- **D/R race pairs sum to about 1.** Texas 0.685 + 0.315, Michigan 0.705 + 0.290, Ohio
  0.680 + 0.325. They are consistent.
- **Use.** A guard, not income:
  - clamp our quotes so a ladder stays monotone;
  - in neg-risk events, clamp so the YES mids sum to about 1.
- **Build.** New `pmm/consistency.py`:
  - `ladder_bounds(event_markets) -> {token: (lo, hi)}`;
  - call it from `quoting.py` before posting;
  - group by `event_id` and parse dates in the question;
  - test: `tests/test_consistency.py`.
- **Unverified.** Whether neg-risk NO→YES conversion lets one position back quotes in several
  outcomes. Check the adapter docs.
- **Neg-risk counts (gamma, verified).** 441 neg-risk events in the top 2,100; 137 have 2 or more
  paying outcomes. Largest:
  - Balance of Power, $5,000/day over 3 outcomes;
  - Israel PM, $4,200/day;
  - Senate/House winner, $3,000 and $2,000/day;
  - Fed December, $2,000/day;
  - Republican Senate seats, 7 paying outcomes, $1,400/day.
- **Warning.** The biggest pools in the whole program ($1,000-2,500/day) are US midterm
  markets that resolve on 2026-11-04, six days away. They are heavily contested and will gap on
  election night. `min_hours_to_end = 72` already drops them after about Nov 1. Keep it.

### 6. Time-of-day competition (UNVERIFIED)
- **Hypothesis.** Rewards are sampled every minute, all day. If competitors thin out in
  certain UTC hours, our share rises then.
- **Test.** New `research/tod_competition.py`: for 30 reward markets, every 15 min for 48 h,
  fetch books (one `/books` call with 30 ids, so polite) and record the in-band Q per side.
  Output a mean-share-by-hour CSV.
- **Build if positive.** `pmm/bot.py` config `active_hours_utc`, or a size multiplier by hour.

### 7. Sponsored rewards (VERIFIED amounts, one snapshot)
- **Size.** 37 markets carry $4,078/day of sponsored rewards in total. Examples:
  - "1W public sale > $20M": $1,367/day sponsored on top of $3 native;
  - Balance of Power D/D: +$600;
  - Netanyahu PM: +$412.
- **They are crowded.**
  - "1W > $20M" has in-band competition of 8,150, which gives our min-size share 0.02%,
    about $0.27/day even counting the sponsored part.
  - "1W > $60M" gives about $0.60/day.
- **Verdict.** Wiring it in is correct but adds cents at our size.
- **Build.** `pmm/selector.py`: the pool should be native + sponsored (O9). Test with a
  fixture that has two `rewards_config` entries.

### 8. Reward-scoring tricks within the rules (VERIFIED rules)
- **b is defined.** The docs variable table says `b` is the "In-game multiplier", so live sports
  games score extra. That is relevant only to idea 10.
- **Squared distance.** S = ((v − s)/v)^2: an order at band_fraction 0.6 scores 0.16x, at 0.4 it scores 0.36x.
  The trade-off with adverse selection is already in the backtest (0.6 chosen).
- **Size.** Quote exactly at the min size. Larger size adds score linearly but also adds adverse fills.
- **Two-sided vs one-sided in [0.10, 0.90].** One side scores Q/3. Both sides score Q with
  2x capital, so two-sided gives 1.5x more score per dollar.
  - Exception: when one side is crowded, a single side on the thin side can be better. Add this to the selector.
- **ToS.** Do NOT self-trade, wash trade or spoof (orders meant not to fill). Post-only
  resting quotes that can fill are fine.

### 9. Holding rewards (flags and rate VERIFIED)
- **Flags.** 103 of the top 2,100 markets have `holdingRewardsEnabled`; 44 of those also
  carry a liquidity pool ($11.1k/day).
- **Which markets.** Mostly the midterm control and Balance of Power markets (end 2026-11-04)
  and long-dated ones (2027-2029).
- **Stacking.** Inventory the bot holds in these markets earns both rewards.
- **Docs.** "Polymarket pays a **4.00% annualized** Holding Reward based on your total position
  value in eligible markets. Your total position value is randomly sampled once each hour, and
  the reward is distributed daily."
- **Size.** $30 of inventory earns $0.003/day, and $110 fully invested earns $0.012/day. Use it
  only as a selector tie-breaker (`holding` flag from gamma).

### 10. Taker-delay markets (flags VERIFIED)
- **Which markets.** 443 of the top 2,100 have `secondsDelay = 1`, all sports or esports.
  13 of them carry pools ($4,895/day) with min size 500-1000 shares and a 2.5c band.
- **Two-BUY quoting.** $120-650 per side, which is beyond $110.
- **Extreme-mid exception (ties to idea 4).** "Kennesaw State vs. Middle Tennessee" had
  bid 0.981 / ask 0.986, a $1,714/day pool and min 1000.
  - With the cheap-token trick, two-sided 1000-share quoting costs about $33:
    hold 1000 NO and SELL it at 0.019 (a YES bid), plus BUY 1000 NO at 0.014 (a YES ask).
  - Risk: a live game can flip, and we lose at most about $33. The bot excludes "vs." today.
  - The landscape priced "Spread: Kennesaw State (-1.5)" at mid 0.989 ($1,200 native +
    $200 sponsored, min 1000) at **share 0.47**. That is a huge pool nobody covers two-sided,
    but it is almost certainly a live or finished game. Worth a dedicated check (see the
    end-time and game-start blackout in idea 4).
- **Delay itself.** Our 10 s loop can't use a 1 s delay.

### 11. Combos / RFQ (flags VERIFIED)
- 11 RFQ-enabled markets, 0 with a pool. Combos are enabled on 679 of 2,100.
- RFQ quoting needs a responsive multi-leg quoter, which is institutional. Skip.

### 12. Builder codes, referral, other programs
- **Builder codes (docs, VERIFIED).** They are a Perps feature: "Builder Attribution lets
  applications earn an additional fee for routing Perps orders", and "The Builder and Trader
  must be different accounts." So you cannot attribute your own orders to yourself, and a
  second wallet for that would be self-dealing. The Builder Program ("earn rewards for driving
  volume") is for apps with users. Dead end for a solo maker.
- **Co-location (docs).** Co-location in `eu-west-2` is offered to market makers after a
  KYC/KYB form. It is not worth it at $110, but it shows how far ahead the latency competition
  is: don't compete on speed.
- The referral program exists (help centre) but is not maker income.
- Maker rebates are negligible at our size (briefing).
- The docs' "Crypto TWAP Rewards" ($1M for 5-min, 15-min and 4-hour crypto markets) says
  "This program has ended."

## ToS and jurisdiction (applies to everything)
- The container is US-geoblocked. Never trade from here, and never use a VPN to get around
  geoblocking: that breaks the ToS.
- The user is "outside the EU", country unknown: confirm the country is not on Polymarket's
  restricted list before going live.
- Rewards are per address. Splitting into several wallets to dodge any (undocumented) cap or
  the $1 minimum is likely sybil abuse. Don't.

## Next steps for a builder agent (in order)
1. Portfolio $1/day check (idea 2): small, verified, a free win.
2. Token-aware budget fitting (idea 3): SELL legs use the token balance, not cash.
3. `poolwatch.py` new-pool sniper (idea 1): poll every 5 min, enter in the first 6 h, exit when
   share < 5%, and keep the toxicity filters (AI-release, DWTS-style weekly jumps). Allow
   extreme mids only here (idea 4). Then a paper run (`run --paper`) on new pools for 3-5 days
   to measure their adverse selection, which nobody has yet.
4. `consistency.py` ladder guard (idea 5).
5. A 48 h time-of-day sampler (idea 6).
