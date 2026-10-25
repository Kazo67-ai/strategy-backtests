"""Runs inside GitHub Actions. Universe = trader-scanner's own `scan.py universe`
(US common stocks, ordinary shares and ADRs from Nasdaq Trader), plus ETFs.
Downloads Yahoo 5-minute bars (the last 60 days, Yahoo's limit) and one year of
daily bars for each, in chunks. Writes data-out/intraday5m/<T>.csv.gz (UTC epoch
seconds, open, high, low, close, volume; regular session only) and
data-out/daily1y/<T>.csv.gz."""
import os, sys, time
import pandas as pd
import yfinance as yf

OUT5 = "data-out/intraday5m"
OUTD = "data-out/daily1y"
os.makedirs(OUT5, exist_ok=True)
os.makedirs(OUTD, exist_ok=True)
EXTRA = ["SPY", "QQQ", "IWM", "DIA", "TQQQ"]


def universe(path):
    syms = []
    for line in open(path):
        s = line.split("|")[0].strip()
        if s:
            syms.append(s)
    return syms


def ysym(s):
    return s.replace(".", "-")


def save_intraday(df, s):
    d = df.dropna(how="all")
    if d.empty:
        return 0
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    idx = d.index.tz_convert("America/New_York")
    m = idx.hour * 60 + idx.minute
    d = d[(m >= 570) & (m < 960)]
    if d.empty:
        return 0
    out = d.copy()
    out.insert(0, "ts", (d.index.tz_convert("UTC").astype("int64") // 10**9).astype("int64"))
    out.to_csv(f"{OUT5}/{s}.csv.gz", index=False, float_format="%.6g")
    return len(out)


def save_daily(df, s):
    d = df.dropna(how="all")
    if d.empty:
        return 0
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    d.index = d.index.tz_localize(None) if d.index.tz is not None else d.index
    d.index.name = "date"
    d.to_csv(f"{OUTD}/{s}.csv.gz", float_format="%.6g")
    return len(d)


def run(symbols, chunk=60):
    rows = []
    for i in range(0, len(symbols), chunk):
        c = symbols[i:i + chunk]
        yc = [ysym(s) for s in c]
        for attempt in range(4):
            try:
                m5 = yf.download(yc, period="60d", interval="5m", group_by="ticker", auto_adjust=False,
                                 prepost=False, threads=True, progress=False)
                dd = yf.download(yc, period="1y", interval="1d", group_by="ticker", auto_adjust=False,
                                 threads=True, progress=False)
                break
            except Exception as e:
                print("retry", i, attempt, e, flush=True)
                time.sleep(30 * (attempt + 1))
        else:
            continue
        for s, y in zip(c, yc):
            try:
                n5 = save_intraday(m5[y], s) if y in m5.columns.get_level_values(0) else 0
                nd = save_daily(dd[y], s) if y in dd.columns.get_level_values(0) else 0
            except Exception as e:
                n5, nd = 0, 0
            rows.append((s, n5, nd))
        print(f"{min(i + chunk, len(symbols))}/{len(symbols)}", flush=True)
        time.sleep(1.5)
    return rows


if __name__ == "__main__":
    syms = universe(sys.argv[1])
    syms = sorted(set(syms) | set(EXTRA))
    print("universe:", len(syms), flush=True)
    rows = run(syms)
    m = pd.DataFrame(rows, columns=["ticker", "bars5m", "days1y"])
    m.to_csv("data-out/intraday_manifest.csv", index=False)
    ok = (m["bars5m"] > 0).sum()
    print("with 5-min bars:", ok, "of", len(m), flush=True)
    sys.exit(0 if ok > 500 else 1)
