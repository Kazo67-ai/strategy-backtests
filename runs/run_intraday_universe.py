"""Intraday tests on Yahoo's last 60 days of 5-minute bars for the whole
trader-scanner universe (data-intraday branch).

1. The repo's own ORB (trader-scanner orb + trader-entry + trader-exit
   defaults) on every liquid stock that triggered.
2. Stocks-in-Play ORB (Zarattini, Barbon, Aziz 2024) adapted to 5-minute
   bars: first-bar direction, stop order at the first bar's high/low,
   stop 10 % of ATR14, flat at the close, top N by relative volume.
3. Time Machine calibration on the repo-ORB trades.
4. A small account run through trader-budget / trader-risk rules.

Usage: python runs/run_intraday_universe.py [DATA_DIR]
"""
import glob
import os
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from btk import engine as bt  # noqa: E402
from btk.tm_calibration import calibrate_symbol  # noqa: E402

DATA = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data-intraday")
OUT = os.path.join(ROOT, "results")
COSTS = {"commission": 0.0035, "slip_cents": 0.01, "slip_bps": 5.0}
ZERO = {"commission": 0.0, "slip_cents": 0.0, "slip_bps": 0.0}


def load5(sym):
    df = pd.read_csv(os.path.join(DATA, "intraday5m", f"{sym}.csv.gz"))
    df.index = pd.to_datetime(df.pop("ts"), unit="s", utc=True)
    return df


def load_daily(sym):
    p = os.path.join(DATA, "daily1y", f"{sym}.csv.gz")
    if not os.path.exists(p):
        return None
    d = pd.read_csv(p, parse_dates=["date"], index_col="date").dropna()
    return d[~d.index.duplicated(keep="last")]


def one(sym):
    try:
        dm = bt.day_matrix(load5(sym), 5)
        daily = load_daily(sym)
        if dm is None or daily is None or len(dm["dates"]) < 16 or len(daily) < 30:
            return None
        # prior-day ATR14 / avg volume / close from the daily file
        atr = pd.Series(bt.atr_prior(daily, 14), index=daily.index.date)
        avgv = daily["volume"].rolling(14).mean().shift(1)
        avgv.index = daily.index.date
        pclose = daily["close"].shift(1)
        pclose.index = daily.index.date
        f = bt.sip_features(dm, or_minutes=1)
        f["atr14"] = atr.reindex(f.index).values
        f["avgvol14"] = avgv.reindex(f.index).values
        f["prev_close"] = pclose.reindex(f.index).values
        liquid = (f["prev_close"] >= 5) & (f["avgvol14"] >= 1e6)
        sip_ok = (liquid & (f["atr14"] >= 0.5) & (f["rvol"] >= 1.0)).fillna(False).values
        out = {"sym": sym}
        for tag, same in (("worst", "worst"), ("best", "best")):
            out[f"sip_{tag}"] = bt.sim_sip(dm, f, sym, or_minutes=1, stop_atr=0.10, same_bar=same,
                                           costs=COSTS, cand_mask=sip_ok)
        out["sip_long_only"] = bt.sim_sip(dm, f, sym, or_minutes=1, stop_atr=0.10, allow_short=False,
                                          costs=COSTS, cand_mask=sip_ok)
        # wider stops: 5-min bars cannot resolve a 10 %-ATR stop inside the entry bar
        for k in (0.25, 0.5):
            out[f"sip_stop{k}"] = bt.sim_sip(dm, f, sym, or_minutes=1, stop_atr=k, same_bar="worst",
                                             costs=COSTS, cand_mask=sip_ok)
        # repo ORB: liquid names only (scanner defaults: $5 floor, daily scan 1M volume)
        rep = bt.sim_repo_orb(dm, sym, costs=COSTS)
        lq = dict(zip(f.index, liquid.values))
        rep = rep[rep["date"].map(lambda d: bool(lq.get(d, False)))]
        out["repo"] = rep
        if len(rep) and sym in TM_SET:
            cal = calibrate_symbol(dm, sym, replays=800, costs=COSTS)
            if len(cal):
                cal = cal[cal["date"].map(lambda d: bool(lq.get(d, False)))]
            out["tm"] = cal
        return out
    except Exception as e:  # bad file: skip
        return {"sym": sym, "error": str(e)[:80]}


TM_SET = set()


def compute(syms, out_dir, tag=""):
    """Per-symbol simulations -> csv.gz files in out_dir (one per result type)."""
    global TM_SET
    all_syms = sorted(os.path.basename(p)[:-7] for p in glob.glob(os.path.join(DATA, "intraday5m", "*.csv.gz")))
    dv = {}
    for s_ in all_syms:  # global top-400 by dollar volume, identical in every shard
        d = load_daily(s_)
        if d is not None and len(d) > 20:
            dv[s_] = float((d["close"] * d["volume"]).tail(20).mean())
    TM_SET = set(sorted(dv, key=dv.get, reverse=True)[:400])
    print("symbols in this run:", len(syms), flush=True)
    with Pool(max(1, os.cpu_count() or 1)) as pool:
        res = [r for r in pool.imap_unordered(one, syms, chunksize=10) if r]
    print("errors:", sum(1 for r in res if "error" in r), flush=True)
    os.makedirs(out_dir, exist_ok=True)
    for k in NAMES:
        parts = [r[k] for r in res if k in r and len(r[k])]
        df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        df.to_csv(os.path.join(out_dir, f"{k}{tag}.csv.gz"), index=False)


NAMES = ["repo", "sip_worst", "sip_best", "sip_long_only", "sip_stop0.25", "sip_stop0.5", "tm"]


def load_parts(dirs):
    out = {}
    for k in NAMES:
        files = []
        for d in dirs:
            files += glob.glob(os.path.join(d, "**", f"{k}*.csv.gz"), recursive=True)
        parts = []
        for f in files:
            try:
                parts.append(pd.read_csv(f))
            except pd.errors.EmptyDataError:
                pass
        df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        if "date" in df:
            df["date"] = pd.to_datetime(df["date"]).dt.date
        out[k] = df
    return out


def report(r):
    repo, sipw, sipb, sipl = r["repo"], r["sip_worst"], r["sip_best"], r["sip_long_only"]
    sip25, sip50, tm = r["sip_stop0.25"], r["sip_stop0.5"], r["tm"]
    days = sorted(set(repo["date"]) | set(sipw["date"]))
    print("sessions:", len(days), days[0], "->", days[-1])

    def topn(t, n):
        t = t.sort_values(["date", "rvol"], ascending=[True, False])
        return t.groupby("date").head(n)

    rows = [{"test": "repo ORB, every liquid trigger", **bt.r_stats(repo)},
            {"test": "repo ORB, gross (no costs)", **bt.r_stats(repo, col="R_gross")}]
    for n in (5, 20, 50):
        for lab, t in (("worst-case fills", sipw), ("best-case fills", sipb), ("long only, worst", sipl),
                       ("stop 0.25 ATR, worst", sip25), ("stop 0.5 ATR, worst", sip50)):
            if len(t):
                rows.append({"test": f"Stocks-in-Play top {n} ({lab})", **bt.r_stats(topn(t, n))})
    tab = pd.DataFrame(rows)
    pd.set_option("display.width", 200)
    print(tab.round(3).to_string(index=False))
    os.makedirs(OUT, exist_ok=True)
    tab.to_csv(os.path.join(OUT, "intraday_yahoo60_R.csv"), index=False)
    for lab, t in (("worst", sipw), ("best", sipb), ("stop0.5", sip50)):
        if len(t):
            d = bt.portfolio_daily(topn(t, 20), risk_pct=0.01, max_lev=4.0, n_slots=20)
            print(f"SIP top20 portfolio ({lab}):", {k: round(float(v), 3) for k, v in bt.perf(d, days).items()})
    if len(tm):
        from btk.tm_calibration import calibration_table
        ct = calibration_table(tm, bins=5)
        print("\nTime Machine forecast avg R (quintiles) vs realised:")
        print(ct.round(3).to_string())
        ct.to_csv(os.path.join(OUT, "intraday_yahoo60_tm_calibration.csv"))
        print("corr(forecast avg R, realised R):", round(tm["tm_avg_R"].corr(tm["R_gross"]), 3), "n =", len(tm))


def main():
    import argparse
    global DATA
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="?", default=DATA)
    ap.add_argument("--shard", type=int)
    ap.add_argument("--nshards", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(OUT, "cache", "yahoo60"))
    ap.add_argument("--combine", nargs="*", help="directories holding shard outputs: just report")
    a = ap.parse_args()
    DATA = a.data
    if a.combine:
        report(load_parts(a.combine))
        return
    syms = sorted(os.path.basename(p)[:-7] for p in glob.glob(os.path.join(DATA, "intraday5m", "*.csv.gz")))
    if a.shard is not None:
        syms = syms[a.shard::a.nshards]
        compute(syms, a.out, tag=f"_shard{a.shard}")
        return
    compute(syms, a.out)
    report(load_parts([a.out]))


if __name__ == "__main__":
    main()
