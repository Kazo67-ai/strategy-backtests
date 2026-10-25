"""Runs inside GitHub Actions (open internet). Downloads daily OHLCV from Yahoo
via yfinance for every ticker that was in the S&P 500 at any point since START
(point-in-time lists from github.com/fja05680/sp500), plus ETFs and indices.
Writes data-out/daily/<TICKER>.csv.gz (split- and dividend-adjusted OHLC plus the
raw close), data-out/sp500_membership.csv and data-out/daily_manifest.csv."""
import io, os, sys, time, urllib.request
import pandas as pd
import yfinance as yf

START = os.environ.get("START", "2015-01-01")
OUT = "data-out/daily"
os.makedirs(OUT, exist_ok=True)

MEMBERS_URL = ("https://raw.githubusercontent.com/fja05680/sp500/master/"
               "S%26P%20500%20Historical%20Components%20%26%20Changes(01-17-2026).csv")
ETFS = ["SPY", "QQQ", "IWM", "DIA", "EFA", "EEM", "TLT", "IEF", "SHY", "GLD", "DBC", "GSG", "VNQ",
        "LQD", "HYG", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "TQQQ", "BIL"]
INDICES = ["^VIX", "^IRX", "^GSPC"]


def membership():
    # the file name carries a date; fall back to listing the repo if it changed
    try:
        raw = urllib.request.urlopen(MEMBERS_URL, timeout=60).read().decode()
    except Exception:
        import json
        api = json.load(urllib.request.urlopen("https://api.github.com/repos/fja05680/sp500/contents/", timeout=60))
        name = sorted(x["name"] for x in api if x["name"].startswith("S&P 500 Historical Components"))[-1]
        raw = urllib.request.urlopen("https://raw.githubusercontent.com/fja05680/sp500/master/" +
                                     urllib.request.quote(name), timeout=60).read().decode()
    df = pd.read_csv(io.StringIO(raw))
    df.columns = ["date", "tickers"]
    df["date"] = pd.to_datetime(df["date"])
    df.to_csv("data-out/sp500_membership.csv", index=False)
    since = df[df["date"] >= pd.Timestamp(START) - pd.Timedelta(days=400)]
    names = set()
    for t in since["tickers"]:
        names.update(x.strip() for x in t.split(","))
    return sorted(names)


def yahoo_symbol(t):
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


if __name__ == "__main__":
    names = membership()
    print("S&P 500 names since", START, ":", len(names), flush=True)
    rows = fetch(sorted(set(names) | set(ETFS) | set(INDICES)))
    m = pd.DataFrame(rows, columns=["ticker", "rows", "first", "last"])
    m.to_csv("data-out/daily_manifest.csv", index=False)
    ok = (m["rows"] > 0).sum()
    print(f"saved {ok} of {len(m)} tickers", flush=True)
    sys.exit(0 if ok > 100 else 1)
