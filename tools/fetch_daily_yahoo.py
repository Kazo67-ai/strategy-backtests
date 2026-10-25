"""Runs inside GitHub Actions (open internet). Downloads daily OHLCV from Yahoo
via yfinance for every ticker that was in the S&P 500 at any point since START
(point-in-time lists from github.com/fja05680/sp500), plus ETFs and indices.
Writes data-out/daily/<TICKER>.csv.gz (split- and dividend-adjusted OHLC plus the
raw close), data-out/sp500_membership.csv and data-out/daily_manifest.csv."""
import os, sys, time
import pandas as pd
import yfinance as yf

START = os.environ.get("START", "2015-01-01")
OUT = "data-out/daily"
os.makedirs(OUT, exist_ok=True)

MEMBERS_DIR = os.environ.get("MEMBERS_DIR", "/tmp/sp500")  # git clone of github.com/fja05680/sp500
ETFS = ["SPY", "QQQ", "IWM", "DIA", "EFA", "EEM", "TLT", "IEF", "SHY", "GLD", "DBC", "GSG", "VNQ",
        "LQD", "HYG", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "TQQQ", "BIL"]
INDICES = ["^VIX", "^IRX", "^GSPC"]


def membership():
    import glob
    files = glob.glob(os.path.join(MEMBERS_DIR, "S&P 500 Historical Components*.csv"))
    upd = [f for f in files if "(Updated)" in f]
    if not upd and not files:
        raise SystemExit("membership file not found in " + MEMBERS_DIR)
    # the "(Updated)" file runs to the present; the plain one stops in 2019
    path = upd[0] if upd else max(files, key=lambda f: pd.read_csv(f)["date"].max())
    df = pd.read_csv(path)
    df.columns = ["date", "tickers"]
    df["date"] = pd.to_datetime(df["date"])
    print("membership file:", os.path.basename(path), df["date"].min().date(), df["date"].max().date(), flush=True)
    df.to_csv("data-out/sp500_membership.csv", index=False)
    since = df[df["date"] >= pd.Timestamp(START) - pd.Timedelta(days=400)]
    names = set()
    for t in since["tickers"]:
        names.update(x.strip() for x in t.split(","))
    return sorted(names)


def yahoo_symbol(t):
    import re
    t = re.sub(r"-\d{6}$", "", t)  # fja05680 marks removed tickers as TICKER-YYYYMM
    return t.replace(".", "-")


def fetch(symbols, tries=4):
    rows = []
    for i in range(0, len(symbols), 50):
        chunk = symbols[i:i + 50]
        for attempt in range(tries):
            try:
                adj = yf.download([yahoo_symbol(s) for s in chunk], start=START, auto_adjust=True,
                                  group_by="ticker", threads=True, progress=False)
                raw = yf.download([yahoo_symbol(s) for s in chunk], start=START, auto_adjust=False,
                                  group_by="ticker", threads=True, progress=False)
                break
            except Exception as e:  # rate limits from cloud IPs
                print("retry", i, attempt, e, flush=True)
                time.sleep(30 * (attempt + 1))
        else:
            continue
        for s in chunk:
            ys = yahoo_symbol(s)
            try:
                d = adj[ys].dropna(how="all")
                if d.empty:
                    rows.append((s, 0, "", "")); continue
                d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
                d["close_raw"] = raw[ys]["Close"].reindex(d.index)
                d.index.name = "date"
                d.to_csv(f"{OUT}/{s}.csv.gz", float_format="%.6g")
                rows.append((s, len(d), d.index[0].date(), d.index[-1].date()))
            except Exception as e:
                rows.append((s, 0, "", str(e)[:60]))
        print(f"{min(i + 50, len(symbols))}/{len(symbols)}", flush=True)
        time.sleep(2)
    return rows


def fetch_with_retry(symbols):
    rows = fetch(symbols)
    failed = [r[0] for r in rows if r[1] == 0]
    if failed:
        print("retrying", len(failed), "empty tickers in small chunks", flush=True)
        time.sleep(20)
        good = [r for r in rows if r[1] > 0]
        again = []
        for i in range(0, len(failed), 10):
            again += fetch_chunked(failed[i:i + 10])
            time.sleep(3)
        rows = good + again
    return rows


def fetch_chunked(chunk):
    global_rows = []
    for s in chunk:
        try:
            h = yf.Ticker(yahoo_symbol(s)).history(start=START, auto_adjust=True)
            if h is None or h.empty:
                global_rows.append((s, 0, "", "")); continue
            raw = yf.Ticker(yahoo_symbol(s)).history(start=START, auto_adjust=False)
            d = h.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
            d.index = d.index.tz_localize(None)
            d["close_raw"] = raw["Close"].reindex(h.index).values
            d.index.name = "date"
            d.to_csv(f"{OUT}/{s}.csv.gz", float_format="%.6g")
            global_rows.append((s, len(d), d.index[0].date(), d.index[-1].date()))
        except Exception as e:
            global_rows.append((s, 0, "", str(e)[:60]))
    return global_rows


if __name__ == "__main__":
    tickers_file = os.environ.get("TICKERS_FILE", "")
    have = set(os.environ.get("HAVE", "").split()) if os.environ.get("SKIP_EXISTING") == "1" else set()
    names = set(membership()) | set(ETFS) | set(INDICES)
    print("S&P 500 names since", START, "+ ETFs/indices:", len(names), flush=True)
    if tickers_file:
        extra = {x.strip() for x in open(tickers_file) if x.strip()}
        print("plus extra list:", len(extra), flush=True)
        names |= extra
    todo = sorted(n for n in names if n not in have)
    print("to fetch (skipping files already on the data branch):", len(todo), flush=True)
    rows = fetch_with_retry(todo)
    manifest = "data-out/daily_manifest_run.csv"
    m = pd.DataFrame(rows, columns=["ticker", "rows", "first", "last"])
    m.to_csv(manifest, index=False)
    ok = (m["rows"] > 0).sum()
    print(f"saved {ok} of {len(m)} tickers", flush=True)
    sys.exit(0 if ok > 50 else 1)
