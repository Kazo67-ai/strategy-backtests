# polymarket-market-maker

A small, careful market maker for Polymarket, built for a starting balance of about
€100. It earns mainly from Polymarket's **liquidity rewards** by keeping two-sided,
post-only quotes in slow, long-dated markets where the competition is thin. It tries
hard not to be the stale quote that faster traders pick off.

* **[docs/GUIDE.md](docs/GUIDE.md)**: everything needed to become a market maker:
  requirements, account and keys, funding €100, where the money comes from (spread,
  rewards, rebates), what €100 can realistically do, risks, taxes.
* **[docs/STRATEGY.md](docs/STRATEGY.md)**: how to win long term without
  professional infrastructure, the weekly improvement loop, and every open end that
  still needs tuning, with how to settle each one.

> Honest expectations: with €100, the first month is mostly about collecting data and
> learning, and a profit is not guaranteed. The video this project started from shows
> a homemade bot losing $21.50 in a week. The design below answers the reasons it
> lost, but the whole €100 is at risk.

## Quick start (paper trading, no keys needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp config.example.toml config.toml
python -m pmm scan          # rank today's reward markets for a ~$110 bankroll
python -m pmm run           # trade on real order books with a simulated account
python -m pmm report --paper
```

Going live (location check, keys, approvals, first small run) is in
[GUIDE.md §3](docs/GUIDE.md#3-step-by-step).

## Commands

| Command | What it does |
|---|---|
| `pmm check` | Is trading allowed from this IP; wallet type, pUSD balance, approvals, relayer key |
| `pmm scan` | Every reward market priced for your bankroll: pool, min size, cash locked, estimated $/day, and why rejected ones are rejected |
| `pmm costs` | All costs, plus reward vs trading P&L replayed on 7 days of real trades, net per market |
| `pmm run [--live]` | The bot. Paper unless `--live` **and** `live = true` in the config |
| `pmm status [--paper]` | One screen while it runs: alive?, today vs the loss limit, market, reward share |
| `pmm report [--paper]` | Per market: hours quoted, estimated vs paid rewards, fills, spread capture, 1m/10m/1h markouts, advice |
| `pmm sim <slug>` | Replay price history to compare quote distances on one market |
| `pmm setup-approvals` | One-time token approvals (gasless) |
| `pmm cancel-all` | Cancel every open order |
| `pmm merge` | Turn YES+NO pairs back into cash |

Run as `python -m pmm …`, or as `pmm …` after `pip install -e .`.

## How it works

1. **Select.** Every hour, price every reward market against its live book: our
   estimated score share × daily pool, divided by the cash our quotes lock. Skip fast
   markets (crypto up/down, live sports), markets ending within 72 h, markets that
   moved more than 10¢ in a day, and anything under the $1/day payout minimum.
2. **Quote.** Buy YES below the midpoint and buy NO below its own midpoint, which is
   the same as offering YES above the midpoint. That is two-sided with cash only,
   inside the reward band, post-only, never crossing. Held shares are offered back
   first, and quotes lean against inventory.
3. **Protect.**
   * A WebSocket guard pulls quotes on a price jump.
   * A volatility cooldown keeps the bot out of a moving market.
   * Blackout windows cover scheduled news.
   * Per-market and total exposure caps limit one-sided risk.
   * A daily loss limit stops the bot for the day.
   * Polymarket's heartbeat dead-man switch cancels all orders within ~10 s if the
     bot dies.
4. **Recycle.** Merge YES+NO pairs back into cash every 10 minutes. After a
   restart, shares left in markets the bot no longer quotes are offered back until
   the position is flat.
5. **Learn.** Every snapshot, fill, pull and reward goes into a SQLite journal.
   `pmm report` turns it into markouts and per-market advice.

## Layout

```
pmm/rewards.py   reward scoring formula, adjusted midpoint, share estimate
pmm/quoting.py   prices/sizes from book + inventory, order reconciliation
pmm/selector.py  market screening and ranking
pmm/risk.py      loss limit, volatility cooldown, blackouts
pmm/exchange.py  live (official SDK) and paper exchanges
pmm/bot.py       quote loop, heartbeat, WebSocket guard, merges, reward logging
pmm/journal.py   SQLite journal
pmm/report.py    markouts and advice
pmm/sim.py       price-history replay
pmm/cli.py       commands
tests/           offline tests, including a contract test against the installed SDK
```

## Status

* Built on the official SDK `polymarket-client` 0.14 (pinned below 0.15). The older
  `py-clob-client` packages are deprecated.
* 98 offline tests: reward math, quoting, selection, costs, fills, risk, the paper loop
  end to end, the CLI, and the SDK calls the live path depends on (`pytest`).
* Tested on 29 Oct 2026 against Polymarket's real servers: market data, order books,
  live price feed, logged-in read-only calls, paper trading on live books, and replays
  of real trades. Real orders were never placed (the test machine's IP is US, which
  Polymarket blocks), so make the first live run small and watched (GUIDE §3.7).
* Results and next steps: [STRATEGY.md §0](docs/STRATEGY.md),
  [research/BEST_MARKETS.md](research/BEST_MARKETS.md),
  [research/MAKER_PLAYBOOK.md](research/MAKER_PLAYBOOK.md),
  [research/BRIEFING.md](research/BRIEFING.md) (full context for a new session).

Not financial advice. Check that Polymarket is allowed where you live.
