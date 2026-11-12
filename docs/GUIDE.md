# Market making on Polymarket with about €100

This is the full path from zero to a running bot: what market making is, what you
need, how to set it up, where the money comes from, what €100 can and cannot do, and
what can go wrong. How to keep winning over months is in [STRATEGY.md](STRATEGY.md).

Researched October 2026 and then tested against Polymarket's real servers on
29 October 2026 (market data, order books, live price feed, logged-in read-only
calls and paper trading; no real orders). Polymarket changes fast (three Python SDK generations in
2026 alone, new fee rules in July 2026), so every number below that comes from
Polymarket's programs should be rechecked on polymarket.com before you rely on it.
The bot reads the live values itself.

---

## 0. The short version

* A market maker keeps buy and sell orders resting in the book and earns from three
  things: the spread, Polymarket's **liquidity rewards** (paid daily for resting
  orders near the midpoint, filled or not), and **maker rebates** (a share of taker
  fees when your order is filled).
* With €100 the spread is pocket change. The realistic engine is **liquidity rewards
  in markets that professionals ignore**, while keeping losses from bad fills smaller
  than the rewards.
* The main risk is **adverse selection**: your order gets filled exactly when the
  price is about to move against you. One bad fill can erase a week of rewards.
* You cannot beat professional firms on speed or size, so the bot does not try. It
  quotes slow, long-dated markets with thin competition, stays away from the touch,
  and pulls its quotes the moment the price starts moving.
* Expect the first month to be about learning and collecting data, not profit. The
  €100 is fully at risk.

---

## 1. What market making is (and what the video found)

Every trade has a **maker** (whose limit order was already resting in the book) and a
**taker** (who traded against it immediately). Makers supply the liquidity that lets
everyone else trade instantly.

On Polymarket every market has a YES and a NO share, and a YES+NO pair always pays out
exactly $1. So the two books are one book: an offer to **buy YES at 40¢** is the same
as an offer to **sell NO at 60¢**. A maker can therefore quote both sides with cash
alone:

* buy YES at 65¢ and buy NO at 31¢;
* if both fill, you paid 96¢ for a pair that is worth exactly $1 at resolution (or
  right away, if you *merge* the pair back into cash);
* the 4¢ is the spread you captured, whatever the outcome.

Points from the video (an analysis of Polymarket trades) that shape this project:

* Accounts that act as market makers made more than pure "skilled pickers": about
  $11.8k vs $3.2k on average over two years. The top 0.1% of winners make markets
  about half the time.
* The main risk is **one-sided fills**: only one side fills and the price keeps
  going, so you hold a losing position instead of a locked spread.
* The winners are **automated**. The top 0.1% average more than 2,300 trades a day.
* The creators had Claude build a two-sided maker bot for US-city **weather markets**,
  using forecast models for its fair value, with $103. It made +$13 on day one and +$22
  on day two, then lost four days in a row: **−$21.50 after one week**. "A bot is only
  as smart as the strategy behind it."
* They conclude that ordinary users struggle against firms with better infrastructure
  and far more capital. Some platforms even partner with trading firms directly.
* Our real-data testing matches their result: weather markets lose for makers on
  Polymarket's real trade tape, so this bot excludes them by default (STRATEGY.md §0).

The takeaway is not "don't do it". It is: don't play the game the firms are built
for. STRATEGY.md covers how.

---

## 2. What you need

| Requirement | Why | Cost |
|---|---|---|
| Live somewhere Polymarket allows trading | Orders from blocked regions are rejected, and dodging the block breaks the terms | — |
| A polymarket.com account used only by the bot | The bot cancels all of the account's orders on start and stop | free |
| The account's private key and wallet address | The bot signs orders with it | free |
| A Relayer API key (polymarket.com → Settings → API Keys → Relayer API Keys) | Gasless approvals and merging YES+NO pairs back into cash | free |
| ~€100 deposited as pUSD (Polymarket's USD collateral) | Trading capital | deposit fees |
| An always-on computer with Python 3.11+ | Rewards are sampled every minute; offline = earning nothing | €0 if you already own one |
| 15 minutes a day for the first weeks, then ~1 hour a week | Checking the report, blackouts, tuning | your time |

You do **not** need POL for gas with a normal polymarket.com account: approvals and
merges go through Polymarket's relayer.

---

## 3. Step by step

### 3.1 Check you are allowed to trade

Polymarket blocks some countries completely and puts others in **close-only** mode
(you can close positions but not open new ones). The lists change. As of autumn 2026
every list we found includes, among others, the US (served by the separate,
CFTC-regulated Polymarket US, which has a different API and reward program that this
bot does not support), France, Belgium, Germany, Italy and Poland.

```bash
curl https://polymarket.com/api/geoblock
```

Run this from the machine that will run the bot. It must say `"blocked": false`. The
bot runs this check before every live start and refuses to trade if blocked.

Do not use a VPN to get around a block. It breaks Polymarket's terms, and accounts
caught doing it can be restricted with funds inside. The server running the bot must
also sit in an allowed country, so watch this if you rent a cloud server.

### 3.2 Create the account

Sign up on polymarket.com with email or a wallet. Use a separate account for the bot:
at every start it cancels every open order on the account, and Polymarket cancels them
all whenever the bot's heartbeat stops. Positions in markets the bot never quoted are
left alone, but your own orders would not survive next to it.

### 3.3 Fund it with about €100

Cheapest route in most countries:

1. Bank-transfer euros to a regulated crypto exchange available in your country.
2. Buy USDC.
3. Withdraw the USDC **on the Polygon network** to the deposit address polymarket.com
   shows you. Send a small test amount first: the wrong network can mean lost funds.

Card on-ramps are faster but often cost 2–5%. On €100 that is €2–5, which is several
days of realistic reward income. Every deposit and withdrawal costs something, so
move money rarely and in one go.

### 3.4 Keys

* **Private key.** Email/Google accounts: polymarket.com → Settings → export private
  key. Wallet accounts: the key lives in your wallet app (use a fresh wallet for the
  bot, not your main one).
* **Wallet address.** Your Polymarket address from Settings or your profile.
* **Relayer API key.** polymarket.com → Settings → API Keys → Relayer API Keys. Copy
  the key and the address shown with it.

Put them in `.env` (copy `.env.example`). Never commit that file, never paste the
key into a chat or an AI assistant, and never run the bot on a machine you do not
trust. Whoever has the key has the money.

### 3.5 Install and check

```bash
git clone https://github.com/Kazo67-ai/strategy-backtests.git && cd strategy-backtests
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp config.example.toml config.toml
cp .env.example .env        # then fill in the four values
python -m pmm check         # location, wallet type, balance, approvals
python -m pmm setup-approvals   # once, if check says approvals are missing
```

### 3.6 Paper trade for at least a week

```bash
python -m pmm scan          # which markets pay, what they lock up, and why others don't
python -m pmm run           # paper trading on real books, no keys needed
python -m pmm report --paper
```

Paper mode uses real order books but a simulated account. An order fills when a real
trade prints at or through its price, which assumes you were first in the queue, so
paper results are somewhat optimistic about fills. If paper trading looks disastrous,
live will not be better.

### 3.7 Go live, small

1. In `config.toml` set `live = true` under `[runtime]`, and start with
   `max_markets = 1`. Set `max_cash_usd` (under `[capital]`) to the amount you want to
   test with: the bot otherwise trades with everything in the wallet. Money you deposit
   or withdraw while it runs (and the daily reward payout) moves the daily loss limit with
   it, so it neither stops the bot nor hides a loss; a deposit made while a fill is
   settling can still be missed, so prefer depositing before you start.
2. `python -m pmm check` must print `ready` and no `FAILED` line: it also runs every
   account read the bot makes (open orders, positions, fills, rewards), and checks that
   your computer's clock matches Polymarket's (turn on automatic time sync if not).
3. `python -m pmm run --live`. It keeps the computer awake (Windows, macOS) and restarts
   itself after an unexpected error. Run only one bot per account: a second one with the
   same journal refuses to start. If a market settles while the bot holds shares in it,
   the bot values them at what they pay (1 or 0 per share) and collects the payout itself
   (like merges, gasless wallets need the Relayer API key; without it, claim on
   polymarket.com). `python -m pmm status` in a second window shows at a
   glance whether it runs, today's money against the loss limit, the market and the
   reward share.
4. Watch the log for the first hour. Check on polymarket.com that the orders look
   the way the bot says. `not scoring rewards` warnings mean Polymarket does not count
   those orders for rewards. Every 5 minutes a `reward share` line shows Polymarket's own
   share of each market's pool next to the bot's estimate: this is the fastest way to see
   whether the bot's reward estimates are realistic.
5. `pmm report` compares the rewards Polymarket paid with the bot's estimate per UTC
   day (re-read every hour) and shows how often the orders scored. That tells you
   whether the reward model matches reality for your markets.

The live code path was written against the official SDK and is checked by a contract
test, but it could not be exercised against Polymarket from the build environment.
Treat the first live day as a test.

Stop the bot with Ctrl+C or by creating a file named `STOP` in the working directory.
Either way it cancels all orders on the way out. If it crashes or the machine loses
power, Polymarket's heartbeat dead-man switch cancels the orders within about 10
seconds.

### 3.8 Keep it running

Rewards are sampled every minute, so uptime is income. A spare laptop or mini PC that
does not sleep is enough. Run the bot inside `tmux`, or as a `systemd` service that
restarts it. A Raspberry Pi works too. A rented server costs €4–6 a month, which is
4–6% of the bankroll every month, so avoid it until the account is bigger.

---

## 4. Where the money comes from

### 4.1 Spread capture

You earn the spread when both sides fill. A pair can be merged back into $1 at once
(`pmm merge`, and the bot does it every 10 minutes), so captured spread turns
straight back into cash. With 20–50 share orders and 1–4¢ spreads this is cents per
round trip. It is a bonus, not the engine.

### 4.2 Liquidity rewards (the engine)

Many markets have a daily reward pool (from about $1 to several hundred dollars a
day). Polymarket samples the book **every minute** and scores each maker's resting
orders that are:

* at least the market's **min size** (often 20–200 shares), and
* within the market's **max spread** of the midpoint (often 2–5¢).

Each order scores `((max_spread − distance) / max_spread)² × size`, so being twice as
close to the midpoint scores much more than twice as much. Your buy-side and sell-side
scores are combined so that **two-sided quoting is rewarded**. Between 10¢ and 90¢ a
one-sided quote still scores, but at a third. Outside that range only two-sided
quotes score.

The book is sampled once a minute at a random moment, and each sample is split
between the makers present at that moment. A UTC day's samples are added up and
paid at midnight UTC, in USDC.e. **A day pays out only if your earnings across all
markets reach $1** ("Each day stands on its own", Polymarket help center). So
several small markets can add up, and the bot only requires the day's total to reach
$1. Confirmed against the official docs; the bot's formula matches them.

Worked example: a market pays $20/day and the band is ±4¢. Others rest 1,000 shares
3¢ from the mid and 200 shares 1¢ from the mid on each side, scoring
1,000×(1/4)² + 200×(3/4)² = 175 per side.

| Your quote | Score per side | Share | $/day |
|---|---|---|---|
| 40 shares, 2¢ from mid | 40×(2/4)² = 10 | 10/185 = 5.4% | ≈ $1.08 |
| 40 shares, 1¢ from mid | 40×(3/4)² = 22.5 | 22.5/197.5 = 11.4% | ≈ $2.28 |

Closer pays twice as much here, but it also gets filled far more often, and those
fills are not random (see 4.5). Choosing that distance is the central tuning decision
(`band_fraction`).

`pmm scan` runs this calculation for every reward market against the live book and
ranks them by expected dollars per day per dollar your quotes lock up.

### 4.3 Maker rebates

Since 2026 some categories charge **takers** a fee:
`fee = shares × rate × (price × (1 − price))`. That is highest at 50¢ and falls toward
0¢ and $1. Makers pay nothing and get a share of the takers' fees back.
Third-party trackers (October 2026) list these category rates. **But measured on the
150 largest reward markets, almost none charge anything**: 141 had no fee or a zero
rate, and only a few sports-style markets charged 0.03 with a 15% rebate. So for a
reward-focused maker, rebates are negligible:

| Category | Taker rate | Max fee per 100 shares | Maker rebate |
|---|---|---|---|
| Politics, finance, tech, mentions | 0.04 | $1.00 | 25% |
| Sports | 0.05 | $1.25 | 15% |
| Crypto | 0.07 | $1.75 | 20% |
| Geopolitics | 0 | $0 | — |

Every order the bot sends is **post-only**: it can only rest as a maker and is
rejected rather than executed if it would take. The bot never pays a taker fee, and
rebates come automatically on fills in fee markets.

### 4.4 Holding rewards

Polymarket pays about 4% a year on positions held in a small set of long-dated
markets. On €100 that is about a cent a day, so it doesn't matter yet, but it does
make leftover inventory in those markets slightly cheaper to hold.

### 4.5 Costs

* **Adverse selection** (the big one). You get filled because someone knows or reacts
  faster than you. Example: YES drops from 50¢ to 30¢ on news and your 40-share bid at
  48¢ fills on the way down. That is a mark-to-market loss of 40 × 18¢ = $7.20, about a
  week of good reward income. `pmm report` measures this per market as *markouts*.
* **Resolution jumps.** A market that resolves while you hold one side goes straight
  to 0 or $1. The bot stops quoting 72 hours before a market's end date.
* **Deposit, withdrawal and currency costs.** Each one is a fixed slice of a small
  account.
* **Infrastructure.** €0 on your own hardware, 4–6% a month on a rented server.
* **Taxes.** See section 7.

---

## 5. What €100 can and cannot do

**Capital.** €100 is about $110–120. A two-sided quote of N shares locks roughly
N × $0.96 (buy YES at ~48¢ plus buy NO at ~48¢). With 20% kept in reserve you can
lock about $90, which means:

* one market with a min size up to ~90 shares, or
* two markets with min sizes around 20–45 shares.

Markets with a 100+ share minimum are out of reach until the account grows.

**The $1 rule.** A day only pays out if your rewards *across all markets* reach $1.
The bot therefore takes markets earning at least $0.25/day each
(`min_expected_daily_reward`) but only quotes a set whose total reaches $1/day
(`min_total_daily_reward`). With min-size-20 markets (about $18 each), $88 of
deployable cash holds four markets at once (`max_markets = 4`).

**What the real data showed (29 Oct 2026, `research/BEST_MARKETS.md`):** about four
established markets looked able to net $1–2/day each after measured trading losses.
A diversified set of four came to roughly $3.5–4/day on paper, or $1.5–2.5/day after
a haircut for estimate noise. Confidence is low to moderate, and estimates moved a
lot between scans minutes apart. Only real payouts can confirm it, so start small.

**Three illustrative weeks** (not a forecast):

| Week | What happens | Result |
|---|---|---|
| Good | Finds a $20/day pool with thin competition, ~6% share, few fills | +$8 rewards, ±$1 trading ≈ +7% |
| Normal | Shares are lower, a couple of small adverse fills | +$4 rewards, −$3 trading ≈ +1% |
| Bad | News hits a quoted market before the guard reacts | +$3 rewards, −$12 trading ≈ −8% |

Pockets like the "good" week exist. They get competed away, and some weeks you won't
find any. Whether the average comes out positive depends on market choice and on
keeping bad fills rare, which is what the data loop in STRATEGY.md is for. Scale up
only after at least four weeks of `pmm report` showing paid rewards larger than the
1-hour markout losses.

---

## 6. Risks and what the bot does about them

| Risk | Mitigation |
|---|---|
| Adverse selection on news | Away from the touch; WebSocket guard pulls quotes on a 3¢ jump; volatility cooldown; manual blackouts for scheduled events |
| One-sided fills piling up | Inventory skew, per-market and total exposure caps; held shares are offered back first |
| Bot crash, sleep, lost internet | Heartbeat dead-man switch: Polymarket cancels all orders after ~10 s of silence |
| Market resolves while you hold it | No quoting within 72 h of the end date; markets that moved >10¢ in 24 h skipped |
| A bad day | Daily loss limit ($10 by default, $5 in `config.small.toml`) stops all buying until 00:00 UTC; shares already held stay offered at the cheapest other seller's price, then it carries on (`resume_next_day`). One fill can lose more than the limit: a realistic worst day is −$7 to −$10. The extreme: one 20-share fill costs $2–18 depending on the price, and all of it is lost if that market then settles the other way |
| Fast markets (crypto up/down, live sports) | Excluded by keyword; professional latency wins there |
| Disputed or ambiguous resolution (UMA oracle) | Read the rules of every market you quote; avoid vague wording |
| Platform or contract risk | Only deposit what you can lose; withdraw profits occasionally |
| Key theft | Dedicated account, key only in `.env`, trusted machine only |
| Polymarket changes its API | SDK pinned below 0.15; `tests/test_sdk_contract.py` fails if a call we use changes |
| Reward model wrong for a market | Bot asks Polymarket whether each order is scoring and logs any that aren't; compare paid vs estimated rewards |
| Regulation and geoblocking | Check before each live start; close-only or blocked status stops the bot |

---

## 7. Taxes and records

Prediction-market profits and rewards are taxable in many countries, and the
treatment (gambling, capital gains or other income) depends on where you live. This is
not tax advice. Keep the journal (`data/journal.sqlite`) and download Polymarket's
accounting export from your account, which together cover every fill, reward and
balance change.

---

## Sources

* Video: <https://www.youtube.com/watch?v=CTUqmUHvd2Y> (from the summary you provided, 22:25–30:28)
* Official SDK `polymarket-client` 0.14.0 (PyPI, github.com/Polymarket/py-sdk): every API call the bot makes
* Polymarket docs: [Liquidity rewards](https://docs.polymarket.com/market-makers/liquidity-rewards), [Getting started for market makers](https://docs.polymarket.com/market-makers/getting-started), [Wallets and authentication](https://docs.polymarket.com/trading/wallets-auth), [Deposit wallets](https://docs.polymarket.com/trading/deposit-wallets), [Geoblock](https://docs.polymarket.com/api-reference/geoblock), [Holding rewards](https://docs.polymarket.com/polymarket-learn/trading/holding-rewards), [SDK migration](https://docs.polymarket.com/migrate/clob-sdk-to-unified-sdk)
* Polymarket help: [Geographic restrictions](https://help.polymarket.com/en/articles/13364163-geographic-restrictions), [Liquidity rewards](https://help.polymarket.com/en/articles/13364466-liquidity-rewards)
* Fee and rebate rates (third-party, Oct 2026): [startpolymarket.com fees](https://startpolymarket.com/learn/polymarket-fees/), [polymarkettrader.com fee tool](https://polymarkettrader.com/tools/polymarket-fees/)
* This repo's real-data research: [research/BEST_MARKETS.md](../research/BEST_MARKETS.md), [research/MAKER_PLAYBOOK.md](../research/MAKER_PLAYBOOK.md), `research/study*.py`
* Market-making overviews (third-party): [startpolymarket.com market making](https://startpolymarket.com/strategies/market-making/), [reward farming](https://startpolymarket.com/strategies/reward-farming/), [poly-maker (open source)](https://github.com/warproxxx/poly-maker)
