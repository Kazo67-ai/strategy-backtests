# Strategy specs from the source papers: Stocks in Play ORB, SPY intraday momentum, QQQ ORB, and swing strategies

The rules below come from the papers' full PDFs, not summaries, except where noted. Most papers do not state how fills work, so they leave those parts of the backtest open. The independent tests disagree with the papers: the two ORB papers' results mostly vanish once realistic fill costs are added, and the SPY momentum strategy holds up in-sample but has been about flat since 2024 in two replications. Anything a paper does not state is marked "not stated". All math is in plain text.

---

## 1. Zarattini, Barbon, Aziz (2024), "A Profitable Day Trading Strategy for the U.S. Equity Market" (Stocks in Play ORB)

**Sources**
- Full PDF ("First Version: February 16, 2024"): https://www.alexandria.unisg.ch/server/api/core/bitstreams/3c2989c4-688d-4d78-8a71-f02690990d51/content
- The concretum-hosted copy is the same version: https://concretumgroup.com/wp-content/uploads/2026/02/A-Profitable-Day-Trading-Strategy-For-The-U.S.-Equity-Market.pdf
- SSRN abstract 4729284.

**Universe**
- All NYSE and Nasdaq stocks, about 7,000, with delisted names included. The paper says it is "free from survivorship bias" and cites Twitter (delisted Oct 2022) as an example.
- Daily data from CRSP, intraday data from IQFeed. The intraday data is not adjusted for splits or dividends. The bar size is not stated.

**Base filters** (all four required)
- Opening price above $5.
- Average volume over the previous 14 days of at least 1,000,000 shares.
- ATR over the previous 14 days above $0.50.
- Relative Volume of at least 100%.

**Relative Volume**
- RVOL(t,j) = volume of stock j in the first 5 minutes (9:30–9:35 ET) of day t, divided by the average first-5-minute volume over the previous 14 trading days.
- For the n-minute variants, the first n minutes are used.

**Selection**
- Take the top 20 stocks by RVOL among those passing the filters.
- Tie handling: not stated.
- Other top-N sizes: not tested. Top 20 is the only portfolio reported.

**Direction**
- First 5-minute candle green (close above open): long only.
- Red: short only.
- Doji (open equals close): "no order was placed."

**Entry**
- A stop order at the 5-minute high (long) or low (short), placed after 9:35.
- Fill assumptions (gaps through the stop level, fill price): not stated.

**Stop loss**
- Placed at 10% of the 14-day ATR from the executed entry price.

**Exit**
- No profit target.
- Positions not stopped out are closed at 4:00 pm ET.

**Sizing**
- Each position is sized so that a stop-out loses 1% of "the capital deployed for that position."
- Maximum leverage is 4x. The paper notes the cap can make the loss on some trades less than 1%.
- How capital is split across the 20 names is not stated. Replicators used 1/20 slots.
- No share-count formula is given.

**Costs**
- Commission of $0.0035 per share (IBKR Pro Tiered entry level).
- Slippage: not stated (not modeled).
- Short borrow: not stated.
- Starting capital $25,000. Software: MATLAB R2023a.

**Period**
- January 1, 2016 to December 31, 2023.

**Results** (net of commissions; Tables 1–3)

| Variant | Total | IRR | Vol | Sharpe | Hit | MDD | Alpha | Beta |
|---|---|---|---|---|---|---|---|---|
| Base 5m ORB, all filtered stocks, no RVOL filter | 29% | 3.2% | 6.6% | 0.48 | 41.4% | 13% | 3.3% | 0.01 |
| 5m ORB + RVOL, top 20 | 1,637% | 41.6% | 14.8% | 2.81 | 48.4% | 12% | 35.8% | 0.00 |
| 15m | 272% | 17.4% | 12.2% | 1.43 | 44.7% | 11% | 16.9% | -0.01 |
| 30m | 21% | 2.3% | 11.1% | 0.21 | 42.4% | 35% | 2.8% | 0.01 |
| 60m | 39% | 4.1% | 10.2% | 0.40 | 42.3% | 21% | 4.4% | 0.01 |
| COMBO (equal-weight of 5/15/30/60m) | 234% | 15.8% | 7.9% | 1.99 | 47.3% | 7% | 15.0% | 0.00 |
| S&P 500 buy-and-hold | 198% | 14.2% | 18.3% | 0.78 | n/a | 34% | n/a | n/a |

- A 1-minute opening range was not tested.
- Worst day for the ORB+RVOL portfolio was -1.61%.

**Notes on the variants and robustness**
- **Section 5 variants:** the paper only says that RVOL uses the first n minutes. The 10% ATR stop and top-20 rule for the 15/30/60-minute versions are implied by reference to Section 4, not restated.
- **Direction rule wording:** Section 4 says direction comes from "the initial movement of the opening range," while Section 2 uses the candle color. These may differ for n greater than 5.
- **By RVOL bucket** (Fig. 4, average net PnL per trade):
  - RVOL below 100%: -0.02R
  - RVOL above 100%: +0.08R
  - RVOL above 30x: +0.38R
  - Other buckets appear only in the chart.
- **By year:** not reported.
- **Small inconsistencies:** base alpha is 3.26% in the text and 3.3% in the table; base total return is "30%" in the text and 29% in the table.

---

## 2. Zarattini, Aziz, Barbon (2024/25), "Beat the Market: An Effective Intraday Momentum Strategy for SPY"

**Sources**
- PDF: https://concretumgroup.com/wp-content/uploads/2026/02/Beat-the-Market.pdf. My fetch of it reported a version date of Sep 22, 2025.
- The Alexandria repository copy is dated "This Version: February 3, 2025": https://alexandria.unisg.ch/server/api/core/bitstreams/a99aba00-f967-49b3-aceb-f544dc386e0b/content
- SSRN 4824172.

**Data**
- SPY, 1-minute OHLCV from IQFeed. VIX is also used.
- May 2007 to April 2024.
- Starting capital $100,000.

**Noise area** (Section 3, as printed)
- move(t-i, HH:MM) = abs( Close(t-i, HH:MM) / Open(t-i, 9:30) - 1 ), for i = 1..14.
- sigma(t, HH:MM) = (1/14) × sum over i=1..14 of move(t-i, HH:MM). This is computed separately for each minute of the day, using only prior days.
- UpperBound(t, HH:MM) = max( Open(t, 9:30), Close(t-1, 16:00) ) × (1 + VM × sigma)
- LowerBound(t, HH:MM) = min( Open(t, 9:30), Close(t-1, 16:00) ) × (1 - VM × sigma)
- This is how the gap enters: after a gap down, the prior close lifts the upper band; after a gap up, it lowers the lower band.
- VM = 1 in all headline results. Section 4.4 shows risk-adjusted results are best near VM = 1.5.

**Check times**
- The strategy checks only at HH:00 and HH:30. The first position is at 10:00.
- A last-entry cutoff is not stated.
- Stops are also only checked at the semi-hourly times.
- Whether the signal uses the close of the HH:00 bar, and whether the fill is at that bar or the next one: not stated in the paper.
  - The paper's example: "trades are executed at 10:30, even though the price had moved outside the Noise Area a few minutes earlier."

**How the authors' own Python code handles it**
- Source: https://concretumgroup.com/python-backtesting-beat-the-market-an-effective-intraday-momentum-strategy-for-the-sp500-etf-spy/
- Checks run on bars where min_from_open % 30 == 0, so the first check is the bar stamped 9:59 (closing at 10:00).
- The signal uses that bar's close, and the position earns from the next bar.
- Sigma is a rolling 14-day mean per minute-of-day, shifted by one day.
- The previous close used in the bands is adjusted for dividends (prev_close - dividend). Strategy P&L is not credited with dividends.
- Long entry requires close > UB **and** close > VWAP. Short requires close < LB and close < VWAP.
- VWAP is cumulative over the session, using (H+L+C)/3 weighted by volume.

**Entry and exit**
- Long when price is above the upper band, short when below the lower band.
- Base version: exit on a cross of the opposite band (which also flips the position) or at the 16:00 close.
- Refined version (headline): stop at the current band and VWAP.
  - Long stop = max(UB, VWAP). Short stop = min(LB, VWAP).
  - "As soon as the price crosses either the current band or the VWAP, the position is closed."
  - VWAP uses market hours only. Everything is flat at the close.
  - Re-entry after a stop on the same day is not explicitly addressed. The authors' code re-enters if the condition holds at a later check.

**Sizing**
- Base: Shares = AUM(t-1) / Open(t, 9:30).
- Volatility-targeted (headline): Shares = AUM(t-1) × min(4, 0.02 / sigma_SPY,t) / Open(t, 9:30).
  - sigma_SPY,t is the sample standard deviation of the previous 14 daily returns, with a divide-by-13 normalization.
  - Whether "returns" are close-to-close: not stated.
  - The code uses 14 returns ending at t-2, i.e. iloc[d-15:d-1].
- Leverage cap 4x.

**Costs**
- Commission $0.0035 per share, falling to $0.0020 per share above 300,000 shares per month (estimated to apply on about 20% of days).
- Slippage $0.001 per share. This is based on a live test of over 1,000 trades (about $50M notional), where the mean was about $0.001 and the median about $0.0005.
- FAQ Q15, using the I-Star impact model (a1 = 687, a2 = 0.70, a3 = 0.72): Sharpe falls from 1.33 to 1.17, and alpha stays above 15%.

**Results** (Tables 2–4)

| Variant | Total | IRR | Vol | Sharpe | Hit | MDD | Alpha | Beta |
|---|---|---|---|---|---|---|---|---|
| Opposite-band stop | 178% | 6.2% | 10.9% | 0.61 | 54% | 21% | 7.1% | -0.05 |
| Current band + VWAP | 380% | 9.7% | 7.7% | 1.24 | 43% | 12% | 9.9% | -0.03 |
| Current band + VWAP, vol-targeted (headline) | 1,985% | 19.6% | 14.3% | 1.33 | 43% (Table 4 says 37%) | 25% | 19.6% | -0.07 |
| SPY buy-and-hold | 227% | 7.2% | 20.2% | 0.45 | 54% | 56% | n/a | n/a |

- **Trade counts:** 7,668 trades, about 1.8 per day, average PnL $0.09 per share. The FAQ gives 7,964.
- **FAQ Q22 (May 2007 to Dec 2024):** 2,382% total, IRR 19.9%, Sharpe 1.35, MDD 25%.
- **Calendar-year returns (FAQ):**
  - 2008: +63.4%
  - 2016: -12.8%
  - 2017: -6.9%
  - 2018: +61.1%
  - 2022: +24.4%
  - 2023: +37.2%
  - 2024: +32.2%
- **Lookback sensitivity (Q6), Sharpe by window:**
  - 5 days: 1.31
  - 14 days: 1.35
  - 20 days: 1.33
  - 90 days: 1.50
- **VIX regimes:** Sharpe about 3.5 when VIX is above 40.
- **Day of week:** Wednesday is best at 18 bps per trade (Sharpe 2.4). Monday is not significant.

---

## 3. Zarattini & Aziz (2023), "Can Day Trading Really Be Profitable?" (QQQ/TQQQ 5-minute ORB)

**Sources**
- PDF: https://concretumgroup.com/wp-content/uploads/2026/02/Can-Day-Trading-Really-Be-Profitable.pdf
- SSRN: https://papers.ssrn.com/abstract=4416622

**Rules**
- **Direction:** from the first 5-minute candle; bullish is long, bearish is short, doji is no trade.
- **Entry:** at the "Open of the second 5-minute candle." The order type and exact clock time are not stated.
- **Stop:** at the low of the first candle for longs, or its high for shorts. The distance from entry to stop is R.
- **Target:** 10R or the end of day, "whichever happens first." The exact EOD time is not stated.

**Sizing**
- Shares = int( min( A × 0.01 / R, 4 × A / P ) ), where A is the account, P is the entry price, and R = P - stop price.
- Starting capital $25,000.

**Costs**
- Commission $0.0005 per share.
- "We assumed no slippage in fills."

**Data and period**
- January 1, 2016 to February 17, 2023.
- "Aggregated data were provided by Interactive Brokers." MATLAB R2022.

**Signal source for TQQQ**
- Ambiguous. The paper says only "we ran the 5-minute ORB strategy on TQQQ," and Table 1 lists the underlying as "QQQ or TQQQ."

**Results** (Table 2)

| Strategy | Total | Yearly | Vol | Sharpe | MDD |
|---|---|---|---|---|---|
| ORB TQQQ | 1,484% | 48% | 39% | 1.19 | 28% |
| ORB QQQ | 676% | 33% | 29% | 1.13 | 22% |
| Buy-and-hold TQQQ | 438% | 27% | 69% | 0.69 | 82% |
| Buy-and-hold QQQ | 169% | 15% | 23% | 0.73 | 36% |

- **Alpha:** 33% for QQQ (p = 0.0025) and 48% for TQQQ.
- **Beta:** "not statistically different from zero."
- **Per-trade stats:** QQQ hit ratio 24%, average 0.13R per trade. TQQQ average 0.18R per trade.
- **Optimized variant (Section 4):** stop at 5% of the 14-day ATR, hold to EOD, on TQQQ gives 9,350% total and 93% alpha. These parameters were chosen on the same sample, so they are fitted in-sample.
- **By year:** not reported.

---

## 4. Gao, Han, Li, Zhou (JFE 2018), "Market intraday momentum"

**Sources**
- Working paper, June 2017 version: https://assets.super.so/e46b77e7-ee08-445e-b43f-4ffd88ae0a0e/files/ee7dac49-530b-4950-b5d0-e0b5eee08f2e.pdf
- Dec 2015 version: https://c.mql5.com/forextsd/forum/173/intraday_momentum_-_the_first_half-hour_return_predicts_the_last_half-hour_return.pdf
- DOI 10.1016/j.jfineco.2018.05.009. I did not read the final published JFE version, so its numbers may differ slightly.

**Data**
- SPY from TAQ, February 1, 1993 to December 31, 2013.
- Days with fewer than 500 trades are excluded.

**Variables**
- r1 = return from the previous day's 16:00 close to 10:00 ET (it includes the overnight move).
- r12 = the second-to-last half-hour.
- r13 = the last half-hour, ending at 16:00. The transaction-cost section uses 3:30 pm prices.

**R-squared**
- In-sample: r1 1.6% (slope 6.94, t = 4.08); r12 1.1%; both together 2.6%.
- Out-of-sample: r1 1.4%; r12 0.9%; both 2.0%. The Dec 2015 version gives 1.2 / 0.7 / 1.8.

**Market timing**
- eta(r1): long the last half-hour if r1 > 0, otherwise short; flat at the close. 6.67% per year, std 6.19%, Sharpe 1.08, success rate 54.4%.
- eta(r1, r12): trade only when r1 and r12 have the same sign. 4.39% per year, Sharpe 0.98, success rate 77.1%.
- Always long in the last half-hour: -1.11% per year.

**After costs** (bid/ask at 3:30 pm)
- After July 2001: eta(r1) 4.46% per year, Sharpe 0.73.
- After January 2005: 6.52%, Sharpe 1.00.

**Post-publication evidence**
- **Rosa (2022), J. Futures Markets 42(12):** "The predictability disappears in the out-of-sample period." Trading only when the signal is strong does better than always trading. https://ideas.repec.org/a/wly/jfutmk/v42y2022i12p2218-2234.html
- **QuantConnect, SPY/IWM/IYR, 2015–Aug 2020:** Sharpe -0.63 (it was positive only in the 2020 crash). https://www.quantconnect.com/research/15348/intraday-etf-momentum/
- **QuantRocket (2019):** with the r1 & r12 filter, the profits were "confined to the 2008 financial crisis." It only worked with a VIX > 20 filter, which was chosen after seeing the results. https://www.quantrocket.com/blog/hedging-long-term-risk-intraday-strategy
- **CXO, Aug 2012 to May 2014 (441 days):** correlation 0.12, R² 0.014. CXO judged it too small to exploit after costs. https://cxoadvisory.com/calendar-effects/first-and-last-half-hours-of-trading-linked
- **Eran Raviv, 250 days of SPY to Oct 2012:** R² 0.047, but the significance disappears if the top and bottom 3% of observations are trimmed. https://eranraviv.com/market-intraday-momentum
- **Baltussen, Da, Lammers, Martens (JFE 2021):**
  - Over 60 futures, 1974–2020.
  - Their predictor is different: the "rest of day" return, from the previous close to 30 minutes before the close (ON+FH+M+SLH). It predicts the last 30 minutes.
  - Asset-class Sharpe ratios are 0.87 to 1.73. The effect reverses over the next few days and is concentrated on days when options dealers are short gamma.
  - Sources: https://repub.eur.nl/pub/131621 and https://alphaarchitect.com/hot-topic-does-gamma-hedging-actually-affect-stock-prices/
  - I could not get a post-2013 subperiod breakdown from it (the PDF was not fetchable).

---

## 5. Swing and other short-horizon strategies

**Connors RSI(2) on SPY**

The commonly cited rules come from Connors & Alvarez, *Short Term Trading Strategies That Work* (2008/09); I did not read the book itself.
- Long only when close is above the 200-day SMA.
- Buy when RSI(2) is below 5. Sources vary between 5 and 10, and secondary sources disagree on which the book uses.
- Exit on a close above the 5-day SMA.
- No stop. The book's tests use daily data from 1995 to 2007.
- Sources: https://www.cxoadvisory.com/technical-trading/a-few-notes-on-short-term-trading-strategies-that-work/ and https://oxfordstrat.com/?p=16240

Out-of-sample evidence:
- **CXO, SPY variant, 2007 to Mar 2009:** 12 trades, average +0.69% gross. Evidence is "limited." https://www.cxoadvisory.com/technical-trading/out-of-sample-tests-of-bullish-regime-2-day-rsi-signals
- **Oxford Strat, 5 equity-index futures, 1980 to Apr 2016, $50 per round turn:** RSI below 5 with a 5-day exit gave Sharpe 0.28 and profit factor 1.40; RSI below 10 with a 10-day exit gave Sharpe 0.56. A post-2009 split is not given.
- **Backtrex, SPX, Oct 2016 to Oct 2026, 0.02% per side:** CAGR 1.7% against 13.5% for buy-and-hold, 73 trades, 71% win rate, profit factor 1.43. https://backtrex.com/en/backtests/connors-rsi-2-sp-500

Taken together: the hit rate is high, but the edge since publication is small. Its value is low exposure, not beating the index.

**Turn of the month (TOM)**
- **Standard window:** the last trading day of the month plus the first three trading days of the next, i.e. buy at the close on day -2, sell at the close on day +3. Data 1926–2005, with focus on 1987–2005.
  - Value-weighted average daily excess return: 0.14% on TOM days against -0.01% on other days.
  - Sources: McConnell & Xu, FAJ 64(2), 2008 (https://rpc.cfainstitute.org/research/financial-analysts-journal/2008/equity-returns-at-the-turn-of-the-month), summarized at https://www.cxoadvisory.com/calendar-effects/the-turn-of-the-month-effect/
  - Quantpedia implementation: 7.2% per year, Sharpe 1.04, no costs. https://quantpedia.com/strategies/turn-of-the-month-in-equity-indexes
- **Chen & Chua (JFP 2011), data to Apr 2010:** since ETFs were introduced, the S&P 500 effect is concentrated on day +1 only, and a T-bill/SPY switching strategy underperforms buy-and-hold in raw return. https://www.financialplanningassociation.org/article/journal/APR11-turn-month-anomaly-age-etfs-reexamination-return-enhancement-strategies
- **ETF Trends replication, S&P 500, 1980 to Q3 2024:** TOM returned 0.89% per year less than the non-TOM days. https://www.etftrends.com/etf-strategist-channel/turn-month-effect/
- **QuantifiedStrategies, last 4 + first 3 days, since 1960:** 7% CAGR against 7.5% buy-and-hold, about 33% time in market, MDD 27% against 56%. https://quantifiedstrategies.substack.com/p/turn-of-the-month-strategy
- **Waggoner & Maberly (2000):** the effect disappears after 1990 in S&P futures. https://fedinprint.org/item/fedawp/13394/original
- **CXO 2024 update (to Jan 2024):** the findings are paywalled.

**Overnight vs intraday returns**
- **Cliff, Cooper, Gulen (2007/08), data 1993–2006:**
  - Overnight-minus-intraday spread per day: SPY about 0.068%, QQQQ 0.18%.
  - Daytime returns were negative for 12 of 14 ETFs.
  - Whether costs are considered: not stated in the summary.
  - Source: https://cxoadvisory.com/?p=1377
- **Lou, Polk, Skouras (JFE 2019), data 1993–2013:**
  - Market monthly return: overnight 0.55%, intraday 0.38%.
  - Momentum CAPM alpha: overnight 0.98% per month (t = 3.84), intraday -0.02%.
  - Most other anomalies earn their premium intraday.
  - "Open" is defined as the 9:30–10:00 VWAP. No transaction costs are modeled.
  - Source: https://personal.lse.ac.uk/polk/research/TugOfWar.pdf
- **Tradability:**
  - SPY 1993–2020 (Bartolini/SSGA): overnight cumulative return +717% gross becomes about -32% after historical spreads plus $0.01 per share. https://alphaarchitect.com/trading-costs-wipe-out-the-overnight-return-anomaly/
  - The live NightShares ETFs (NSPY, NIWM) lost 6.9% while the S&P 500 gained 22% (June 2022 to July 2023) and were closed. https://www.wealthmanagement.com/etfs/-night-effect-etfs-to-shut-down-with-overnight-stock-returns-elusive
  - Verdict: it is not tradable as a daily close-to-open round trip.

**12-1 momentum in large caps after 2010**
- **Robeco:** US WML returned 3.45% per year in 2010–2019 against 13.49% in the 1990s and 1.00% in 2000–2009. Global ex-US was 8.74%. This is a 50/50 blend of large and small caps; large caps are not reported separately. https://robeco.com/files/docm/docu-robeco-factor-performance-2010-2019-a-lost-decade.pdf
- **Novy-Marx & Velikov (1963–2012):**
  - Value-weighted decile momentum: gross 1.33% per month, costs 0.65% per month, net 0.68%.
  - With a buy/hold buffer: net 0.85% per month, turnover cut in half.
  - Source: https://www.nber.org/papers/w20721.pdf
- **Frazzini, Israel, Moskowitz:** based on live institutional trades from 1998 to 2013, UMD's break-even fund size is about $52B. https://alphaarchitect.com/surprise-the-size-value-and-momentum-anomalies-survive-after-trading-costs/
- **Israel & Moskowitz (JFE 2013):** "momentum profits exhibit no reliable relation with size." https://www.aqr.com/Insights/Research/Journal-Article/The-Role-of-Shorting-Firm-Size-and-Time-on-Market-Anomalies
- **Gap:** I found no clean post-2010 large-cap-only long-short number. The Alpha Architect figure (large-cap winners long-only, 16.0% against 14.0% for the market over the 5 years to Sep 2018) is the closest. https://hedgefundalpha.com/strategies/factor-investing-fact-check-are-value-and-momentum-dead/

**Short-term reversal in large caps after costs**
- **de Groot, Huij, Zhou, US 1990–2009:**
  - Signal: past 5-day return, skip one day, long the bottom 20% and short the top 20%, equal-weighted.
  - Net of Nomura cost estimates, weekly long-short return:
    - 100 largest stocks: 31.5 bp per week (standard) or 53.1 bp (smart rebalancing).
    - 500 largest: -3.0 bp (standard) or 30.5 bp (smart).
    - 1,500 largest: -103.7 bp (standard).
  - Source: https://efmaefm.org/0EFMAMEETINGS/EFMA%20ANNUAL%20MEETINGS/2011-Braga/papers/0259_update.pdf
- **Novy-Marx & Velikov, monthly reversal:** net -1.28% per month (-0.72% with a buffer).
- **Blitz et al. (2023):** the classic effect has "steadily weakened" and "vanished entirely in most regions." A version enhanced with industry and factor momentum survives. https://www.robeco.com/en-uk/insights/2023/10/reversing-the-trend-of-short-term-reversal

---

## 6. Independent replications and critiques

**Stocks in Play ORB (strategy 1)**
- **js3872 "Pricing-the-Fill"** (QuantConnect, top 500 by dollar volume, top 5 by RVOL; pre-registered):
  - In-sample 2016–19: net +0.0025R per trade.
  - Out-of-sample 2020 to June 2026: -0.0855R per trade (t = -2.16, 5,294 trades), Sharpe -0.69.
  - The author's adverse-selection assumption (0.025 × ATR) is never measured and accounts for 0.125R per trade of the cost.
  - The paper's own spec out-of-sample: +0.07R with 2-cent fills, -0.073R once re-priced.
  - https://github.com/js3872/Pricing-the-Fill
- **QuantConnect** (top 1,000 universe, 2016 only): Sharpe 2.40. Costs not described. https://www.quantconnect.com/research/18444/opening-range-breakout-for-stocks-in-play/

**QQQ/TQQQ ORB (strategy 3)**
- **MQL5 blog** (NQ, SPX, Dow, DAX, FTSE, 2015 to June 2026, with spread and slippage):
  - NQ gross +0.131R reproduces the paper; net +0.002R.
  - Four of five markets are negative net.
  - Every market was negative in 2015–2017.
  - https://www.mql5.com/en/blogs/post/776235
- **Luca Girlando** (QQQ 2004–2024, 2 cents slippage on entry and 4 cents on exit): profitable before costs, a net loss after. https://portfoliolucagirlando.odoo.com/p16
- **Concretum's own Polygon notebook** (TQQQ 2016 to Feb 2025): CAGR 41.9%, Sharpe 1.07, MDD -37%, no slippage. https://concretumgroup.com/backtesting-the-opening-range-breakout-orb-strategy-using-polygon-io/

**Beat the Market (strategy 2)**
- **codecat-ops** (SPY via Alpaca/IEX from 2020, ES futures from 2024):
  - In-sample Sharpe 1.11 against the paper's 1.33.
  - Sharpe 1.4–2.0 each year 2020–2024.
  - Recent Sharpe about 0 on both instruments.
  - https://github.com/codecat-ops/zarattini-2024-momentum-spy
- **VigorTas** (micro futures, $1.75 per round trip plus 1 tick slippage, next-bar fills):
  - NQ 2010–2026: t = 2.74.
  - ES 2013–2026: -$867 per contract, t = -0.20.
  - After publication: NQ t = 1.37, ES t = -1.21.
  - https://github.com/VigorTas/beat-the-market-replication
- **Quantitativo** (ES 2010–2025, 14-day lookback, 2% target, 4x cap): Sharpe 0.91, 8.1% per year. About flat 2010–2017. https://www.quantitativo.com/p/intraday-momentum-for-es-and-nq
- **Serpa (SSRN 7290621, June 2026):**
  - In-sample replication: 19.8% per year, Sharpe 1.34.
  - Out-of-sample May 2024 to March 2026: numbers paywalled in the Swedroe summary.
  - https://larryswedroe.substack.com/p/when-beat-the-market-meets-the-real

---

## Pitfalls for the implementation

1. **Survivorship.** Strategy 1 relies on CRSP data that includes delisted stocks. A universe built from today's listed tickers (as in PR #12, https://github.com/patrickobirmingham-eng/POB-CL-DT/pull/12) is biased.
2. **Look-ahead in RVOL and filters.**
   - The 14-day averages for volume, ATR and opening-range volume must exclude day t.
   - Ranking can only happen at 9:35. Daily volume or ATR that includes today must not leak in.
   - Strategy 1's intraday data is unadjusted, so the ATR, price and opening-range levels must all be on the same split basis.
3. **Fill modeling is not specified anywhere.** None of strategies 1–3 states:
   - how a gap through the stop level fills;
   - what happens when the entry bar also touches the stop;
   - whether Beat the Market's signal bar and fill bar are the same.

   Use next-bar fills and test a slippage sensitivity sweep. This is where the replications that failed lost the edge.
4. **Costs the papers omit.**
   - Strategy 1: slippage and short-borrow / locate costs; small-cap shorts are often hard to borrow.
   - Strategy 3: assumes zero slippage.
   - Strategy 2 does model $0.001 per share slippage.
   - The overnight anomaly, monthly reversal, and broad-universe weekly reversal are all killed by the spread.
5. **Capital allocation ambiguity (strategy 1).** "1% of the capital deployed for that position" across up to 20 names, with a 4x cap, is undefined. Pick a convention (1/20 slots) and report it.
6. **In-sample tuning.** All Concretum papers have no held-out period, and the optimized variants (5% ATR on TQQQ, VM 1.5, 90-day lookback) were picked on the full sample. Gao et al.'s predictability is driven by a small number of extreme days.
7. **Internal inconsistencies to watch when matching numbers.**
   - Beat the Market: hit ratio 43% vs 37%, trade count 7,668 vs 7,964, and the FAQ's 14-day row (2,108%) vs the main text (1,985%).
   - Stocks in Play ORB: base return 29% vs 30%.
8. **Dividends.** In strategy 2's code the dividend only adjusts the previous close used for the bands; P&L is computed from price only.
9. **Regime dependence.**
   - Beat the Market lost money in 2016 and 2017, and its Sharpe rises with VIX.
   - The ORB rules were negative in 2015–2017 in the MQL5 replication.
   - Long-short momentum had a large crash in 2009.

Sources that could not be fetched: the SSRN abstract pages other than 4416622, the Baltussen et al. PDF, ScienceDirect, and StockCharts ChartSchool. The CXO 2024 TOM and live-overnight results are paywalled.