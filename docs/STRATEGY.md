# Winning long term with retail infrastructure

The video's conclusion is that ordinary users lose to firms with better
infrastructure and far more capital. Its own bot lost $21.50 in a week. That is true
**for the games those firms play**. This document is about choosing different games,
then running a feedback loop that keeps you in the ones that pay. The last part lists
every open end that still needs tuning or deciding, and how to settle each one with
data.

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
| `quoting.band_fraction` | Closer to mid = more reward score **and** more (often toxic) fills | 0.5 | `pmm sim` per market, then the 1 h markouts in `pmm report`. Raise until markouts stop eating rewards |
| `quoting.size_multiplier` | Bigger = more score, more capital locked, bigger bad fills | 1.0 | Raise only when cash allows and markouts are positive |
| `capital.max_markets` | Diversification vs every market clearing the $1 minimum | 2 | Most €100 setups end up at 1. Raise as the account grows |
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
| `selection.min_expected_daily_reward` | Matches the $1 payout rule | $1.00 | Lower only if open end O2 shows the rule is per day, not per market |
| `selection.reselect_minutes` | Chasing better pools vs churn | 60 | Markets with inventory are kept until flat either way |
| `runtime.merge_minutes` | Capital recycled sooner vs relayer calls | 10 | Fine as is |

### 4.2 Questions only live data can settle

| # | Open question | Why it matters | How to settle it |
|---|---|---|---|
| O1 | Does the bot's reward estimate match Polymarket's real scoring (adjusted midpoint, per-order min size)? | Market ranking depends on it | The bot asks Polymarket every 5 minutes whether each order scores and logs `not_scoring`. Compare paid rewards per market with `est_daily` after a few days |
| O2 | Is the $1 minimum per market per day, or for the whole day? | Decides whether 2+ small markets can be worth it | Check your first payouts against the per-market earnings Polymarket reports |
| O3 | Does the order book endpoint include the mirrored NO orders (unified book)? | The competition estimate assumes yes | Fetch one market's YES and NO books once. If one is not the mirror of the other, competition is under-counted and needs both books |
| O4 | Are fills inferred from balance changes accurate enough? | Markouts and the report depend on fill prices | Compare the journal's fills with your trade history on polymarket.com. If they differ, switch fill detection to the account-trades endpoint |
| O5 | How pessimistic is the paper fill model? | Paper results are the go/no-go signal | After two live weeks, compare live fill counts and markouts with a paper run on the same markets |
| O6 | Quoting around the market mid vs your own fair value | In your niche you may know better than the mid | Next feature: a per-market fair-value override that centres (and skews) quotes. Only worth it once your journal shows where your judgment beats the mid |
| O7 | Event calendar | Manual blackouts are easy to forget | Automate from market metadata (sports game start times are already in the API) or from a calendar file |
| O8 | Multi-outcome (negative-risk) events | Each outcome is quoted as a separate binary | Polymarket can convert across a whole event. Could free capital later; ignore at €100 |
| O9 | Rebates and sponsored pools in ranking | Selection counts only reward pools | Add expected rebate = fee rate × your expected fill volume once fills are measured |
| O10 | Hosting | Uptime vs cost vs location rules | Home hardware first. A server only when the account is large enough that €5/month is under ~1% |
| O11 | SDK upgrades | Polymarket ships breaking changes | Upgrade deliberately: bump the pin, run the tests (contract test included), paper-run a day |
| O12 | Withdrawals and taxes | Fixed costs and paperwork | Withdraw rarely and in bulk. Keep the journal and Polymarket's accounting export |

### 4.3 When to scale, and when to stop

* **Scale** (more capital, `max_markets` up, `size_multiplier` up) only after **four
  consecutive weeks** where paid rewards exceed the 1-hour markout losses and the
  account is above its starting value.
* **Stop and rethink** if two weeks in a row lose more than the daily loss limit, or
  if paid rewards stay far below the estimate even after fixing the cause (O1).
* **Quit** if after two months the account is down and `pmm report` shows no market
  type that pays. That is valuable information too, and it cost €100 rather than
  €10,000.
