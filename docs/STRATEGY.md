# Winning long term with retail infrastructure

The video's conclusion is that ordinary users lose to firms with better
infrastructure and far more capital. Its own bot lost $21.50 in a week. That is true
**for the games those firms play**. This document is about choosing different games,
then running a feedback loop that keeps you in the ones that pay. The last part lists
every open end that still needs tuning or deciding, and how to settle each one with
data.

---

## 0. What testing on the real servers showed (29 Oct 2026)

Details: [research/BEST_MARKETS.md](../research/BEST_MARKETS.md), [research/MAKER_PLAYBOOK.md](../research/MAKER_PLAYBOOK.md), `research/study*.py`.

* **Losses to informed traders decide everything.** Fees are about $0 for post-only
  makers, and fixed costs come to about $0.03/day. Trading P&L measured on real trades:
  AI-model "released by / debut" markets −$37 to −$280/day, busy weather ≈ −$6,
  moving politics ≈ −$6, calm weather −$0.2 to −$1.6, slow macro/Fed flat to slightly
  positive.
* **Quote further out.** Across 15 markets and 7 days, trading P&L per market-day was
  −3.00 at band 0.2, −2.03 at 0.4, −1.02 at 0.6 and −0.62 at 0.8. The default is 0.6.
* **Skip wide books.** Books wider than 3× the reward band traded 7× worse
  (`max_book_width = 3`).
* **Skip weather.** Its losses follow local observation hours, not forecast releases,
  so a blackout can't fix them; `temperature` is excluded by default.
* **AI-release markets** are excluded by default.
* **New reward pools are the biggest opportunity, but only briefly.** We'd get a ≥30%
  share in 71% of pools under 6 hours old, but in only 11% at 6–24 hours. Pools still
  empty after a day are mostly abandoned wide books.
* **The $1 payout minimum is per day across all markets**, so four smaller markets can
  add up.
* **Mid-sized pools pay best per dollar.** The best net per dollar locked sat in
  $10–50/day pools, so the scan now covers 3,000 markets instead of 500.
* **Dead ends at €100:** extreme-price markets (crowded, need about $190), taker-delay
  sports (min sizes 500–1,000), RFQ/combos (no reward pools), builder codes (need a
  separate account), crypto TWAP rewards (ended). Sponsored and holding rewards are
  cents a day.

---

## 1. Where a small, slow player loses

| Game | Who wins | Why you lose |
|---|---|---|
| Latency: requoting crypto up/down, live sports, breaking news | Co-located bots on direct data feeds | They see the move milliseconds to seconds before you and take your stale quote |
| Size: big pools on popular markets | Firms quoting thousands of shares at the touch | Your 40 shares are a rounding error in the score |
| Information: big scheduled events (elections, Fed, earnings) | Specialists and insiders | Your fills are their profits |
| Taking liquidity | Nobody, after fees | Taker fees up to 1.75¢/share plus the spread |

The bot avoids all four. Fast markets are excluded by keyword, it ranks markets by
*your* share rather than pool size, it stops quoting before scheduled events and end
dates, and it only places post-only maker orders.

## 2. Where a small, slow player can win

**1. Get paid for patience, not speed.** Liquidity rewards are paid for *resting*
orders, sampled once a minute. A minute is an eternity in trading, so speed doesn't
earn rewards. Being present, two-sided and inside the band does.

**2. Go where the money is too small for firms.** A $10–30/day pool is not worth a
firm's attention or risk budget, but 5–10% of it is real money on a €100 account.
`pmm scan` ranks by expected $/day per dollar locked against the *current* book, which
is exactly this ratio. Re-scan every hour, because these pockets open and close.

**3. Be there when others aren't.** Manual liquidity providers sleep, take weekends
off and leave during holidays, and every minute they are gone your share of the
sample is larger. A 24/7 bot on a cheap always-on machine collects that for free.

**4. Prefer slow-information markets.** Long-dated questions (months out) that move
on scheduled news rather than live feeds: politics far from the vote, policy, culture,
long-range science and tech. When news is scheduled, add a blackout window and the bot
steps aside.

**5. Don't be the stale quote.** You don't need to be fast to *take*, only reasonably
fast to *leave*. Three layers handle that:
* quotes sit away from the touch (`band_fraction`), so faster traders hit other
  makers' orders first;
* the WebSocket guard cancels within a fraction of a second when top-of-book jumps;
* the heartbeat dead-man switch cancels everything if the bot itself goes silent.

**6. Measure adverse selection and prune.** This is what professional desks do, and
it costs nothing. Every fill is journaled with the midpoint at the time, and
`pmm report` shows the markout 1 minute, 10 minutes and 1 hour later. A market whose
1-hour markouts eat its rewards gets dropped or quoted wider. After a few weeks your
journal knows which market types pay you specifically. A new competitor doesn't have
that data.

**7. Specialise where you know more.** The top winners in the video combine skill with
market making. If you follow a niche (a local league, your country's politics, a
music or film scene, weather where you live), restrict the bot to it with
`include_keywords`. You will spot mispricings and upcoming news that the generic
crowd misses, both to avoid quoting into it and later to lean your quotes (open end
O6).

**8. Compound and stay alive.** Rewards come in as cash every day. Leave them in, and
when the balance passes the next min-size threshold the bot can afford better
markets. All the risk limits exist so that one bad day can't end the account: a
50%-down account needs +100% just to get back.

**9. Keep costs near zero.** Run on hardware you own, deposit once, and withdraw
rarely and in bulk. At €100, €5 a month of costs is 5% a month that the strategy has
to earn first.

**10. Adapt when the platform changes.** Fees, reward programs and the SDK all
changed in 2026. Check Polymarket's changelog monthly. If the SDK contract test fails
after an upgrade, the bot's assumptions have changed. New programs (sponsored
rewards, rebates in new categories) are new pockets, and early movers get the
thinnest competition.

---

## 3. The weekly loop

1. `python -m pmm report`: rewards paid vs estimated, fills, markouts, advice per
   market.
2. For each market the bot quoted:
   * markouts more negative than rewards → raise `band_fraction` for it, or exclude it
     with a keyword;
   * paid rewards far below the estimate → check the `not_scoring` events in the
     journal and open end O1;
   * no fills and rewards above $1/day → you can try quoting a bit closer (lower
     `band_fraction`) or larger (`size_multiplier`).
3. `python -m pmm scan`: is the market mix still the best available?
4. Add blackouts for the coming week's scheduled events.
5. Write down what you changed. One change per week, so you can tell what worked.

To compare quote distances on a specific market before risking money:

```bash
python -m pmm sim <market-slug> --days 14 --bands 0.2,0.4,0.6,0.8
```

It replays two weeks of prices and shows, for each distance, fills per day, trading
P&L per day (spread minus adverse selection) and the relative reward score. It is a
ranking tool, not a forecast: no queue and no real book.

---

## 4. Every open end

### 4.1 Parameters (all in `config.toml`)

| Setting | Trade-off | Start | How to tune it |
|---|---|---|---|
| `quoting.band_fraction` / `band_choices` | Closer to mid = more reward score **and** more (often toxic) fills | 0.6, or 0.4 per market where 7 days of real trades (≥ 50 prints over ≥ 5 days) show it nets more (research/OPTIMIZATIONS.md: net $8.2 → $18.4/day summed over 30 markets) | `pmm sim` per market, then the 1 h markouts in `pmm report`. Raise until markouts stop eating rewards |
| `quoting.size_multiplier` | Bigger = more score, more capital locked, bigger bad fills | 1.0 | Raise only when cash allows and markouts are positive |
| `capital.max_markets` | Diversification vs thinner slices | 4 | Four min-size-20 quotes fit $88. Only the day's total has to reach $1 |
| `selection.max_book_width` | Skip books much wider than the reward band | 3.0 | Wider books traded 7× worse on real data |
| `selection.measure_limit`, `unmeasured_cost_per_day` | Trade-tape replay per scan; prior cost for markets without trades | 10 / $0.25 | Raise the prior if unmeasured markets keep losing |
| `selection.calm_minutes` | Skip a market we don't quote yet if it moved `risk.vol_move_limit` this recently | 30 min | Jumps cluster: 32% are followed by another within 30 min vs 2.8% at random (2026-11-10 review) |
| `selection.max_daily_rate`, `max_volume_24h` | Skip big pools / busy markets | 0 (off) | Pools ≥ $50/day were 9 of 9 jumpy and no market trading > $1k/day was calm (7 days, 304 markets); on test in the strict40 paper run |
| `selection.newcomer_factor` | How much of a not-yet-quoted market's estimate to believe | 0.5, then the bot's own median of its last 20 picks | Picks paid 0.29–0.62 of their estimate in the next 30 min (r6–r8). 1 turns it off |
| `capital.max_cash_usd` | How much of the wallet the bot may use | 0 (all) | Set it to the amount you mean to test with (43 in `config.small.toml`), so a larger deposit doesn't change the bot's behaviour |
| `capital.reserve_fraction` | Safety cash vs reward-earning capital | 0.2 | Keep ≥ 0.15. The reserve lets the bot exit and requote after fills |
| `quoting.max_inventory_usd` / `capital.max_total_inventory_usd` | How much one-sided risk you accept | $30 / $60 | Lower it if you see repeated one-sided fills in one market |
| `quoting.skew_ticks_per_clip`, `max_skew_ticks` | How hard quotes lean to shed inventory | 1 / 3 | Raise if inventory lingers. Lower if exits fill at bad prices |
| `quoting.requote_ticks` | Precision vs order churn and rate limits | 1 | 2 if logs show constant cancel/replace for one-tick moves |
| `runtime.refresh_seconds` | Reaction time vs API load | 10 | The guard handles speed; 5–15 is fine |
| `risk.vol_move_limit`, `vol_window_seconds`, `cooldown_seconds` | Missed reward minutes vs being run over | 3¢ / 120 s / 600 s | Check `pull` events against later markouts. Too many pulls on noise → raise the limit |
| `risk.guard_move` | Same, but real-time | 3¢ | Must exceed normal top-of-book flicker in your markets |
| `risk.max_daily_loss_usd` | Survival vs stopping on noise | $10 | ~10% of equity. Recompute as the account grows |
| `selection.min_hours_to_end` | Reward time vs resolution-jump risk | 72 h | Longer for markets that resolve on a single announcement |
| `selection.max_one_day_change` | Avoiding news-driven markets vs pool access | 10¢ | Tighten if fills cluster in recently moving markets |
| `selection.exclude_keywords` / `include_keywords` | Avoiding fast markets / specialising | crypto, sports | Add every category that loses in `pmm report` |
| `selection.min_expected_daily_reward` / `min_total_daily_reward` | Per-market floor / the $1 payout rule (per day, all markets) | $0.25 / $1.00 | Confirmed per day by the help center |
| `selection.reselect_minutes` | Chasing better pools vs churn | 60 | Markets with inventory are kept until flat either way |
| `runtime.merge_minutes` | Capital recycled sooner vs relayer calls | 10 | Fine as is |

### 4.2 Questions only live data can settle

| # | Open question | Why it matters | How to settle it |
|---|---|---|---|
| O1 | Does the bot's reward estimate match Polymarket's real scoring (adjusted midpoint, per-order min size)? | Market ranking depends on it | The bot asks Polymarket every 5 minutes whether each order scores and logs `not_scoring`. Compare paid rewards per market with `est_daily` after a few days |
| O2 | ~~Is the $1 minimum per market or per day?~~ **Settled: per day, summed across markets** (help center) | — | Implemented as `min_total_daily_reward` |
| O3 | ~~Unified book?~~ **Settled: yes**, NO bids mirror YES asks exactly | — | — |
| O4 | Are fills inferred from balance changes accurate enough? | Markouts and the report depend on fill prices | Compare the journal's fills with your trade history on polymarket.com. If they differ, switch fill detection to the account-trades endpoint |
| O5 | How pessimistic is the paper fill model? | Paper results are the go/no-go signal | After two live weeks, compare live fill counts and markouts with a paper run on the same markets |
| O6 | Quoting around the market mid vs your own fair value | In your niche you may know better than the mid | Next feature: a per-market fair-value override that centres (and skews) quotes. Only worth it once your journal shows where your judgment beats the mid |
| O7 | Event calendar | Manual blackouts are easy to forget | Automate from market metadata (sports game start times are already in the API) or from a calendar file |
| O8 | Multi-outcome (negative-risk) events | Each outcome is quoted as a separate binary | Polymarket can convert across a whole event. Could free capital later; ignore at €100 |
| O9 | Rebates and sponsored pools in ranking | Selection counts only reward pools | Add expected rebate = fee rate × your expected fill volume once fills are measured |
| O10 | Hosting | Uptime vs cost vs location rules | Home hardware first. A server only when the account is large enough that €5/month is under ~1% |
| O11 | SDK upgrades | Polymarket ships breaking changes | Upgrade deliberately: bump the pin, run the tests (contract test included), paper-run a day |
| O12 | Withdrawals and taxes | Fixed costs and paperwork | Withdraw rarely and in bulk. Keep the journal and Polymarket's accounting export |
| O13 | **New-pool sniping (best next build)** | New pools pay a lone maker the whole pool, mostly in their first ~6 h | Detect pools by reward start time, quote them first with tight limits, and measure their adverse selection. Steps in MAKER_PLAYBOOK.md |
| O14 | Date-specific news markets ("… on Oct 30?") | The paper run picked them after the AI-release excludes | Add an exclude or a "resolves within days on a single event" rule |
| O15 | The 50% planning cap for uncontested pools | Our assumption; the docs name no per-maker cap | Calibrate against the first real payouts |
| O16 | Time-of-day competition | Nights and weekends may pay more | Run a 48 h in-band competition sampler (outlined in MAKER_PLAYBOOK.md) |
| O17 | When new pools appear | 79% of the last week's 819 new pools were created on Tue/Wed, mostly at 04:00 and 21:00-23:00 UTC | Rescan every 5 min inside those windows; recurring weekly series pay a median ~$0.80/day |
| O18 | Noisy reward estimates | Single-scan spikes up to x7 cause needless market switches | Use the median of the last 3 scans and a 30% margin before switching (research/OPTIMIZATIONS.md) |
| O19 | Reward terms change within minutes | On 2026-11-12 about 630 listed pool rates changed every 4 minutes; pools were raised from $2 to $20-27/day and cut again within 3-30 minutes, some with the minimum size raised from 20 to 50 | Done: quoted markets' terms are re-read every minute (worse terms: rescan at once) and a pool is valued at its lowest rate of the last 3 scans (`rate_stable_scans`). Open: what triggers a raise, and whether our own live orders end one (HANDOFF §7l) |

### 4.3 When to scale, and when to stop

* **Scale** (more capital, `max_markets` up, `size_multiplier` up) only after **four
  consecutive weeks** where paid rewards exceed the 1-hour markout losses and the
  account is above its starting value.
* **Stop and rethink** if two weeks in a row lose more than the daily loss limit, or
  if paid rewards stay far below the estimate even after fixing the cause (O1).
* **Quit** if after two months the account is down and `pmm report` shows no market
  type that pays. That is valuable information too, and it cost €100 rather than
  €10,000.
