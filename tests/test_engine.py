"""Checks that the engine reproduces the day-trader-skill repo's own numbers.
Fixtures are real Yahoo data copied from github.com/Jakeschincariol/day-trader-skill (MIT).
The equivalence tests against the repo's own code run when that repo is cloned next to
this one (or DAY_TRADER_SKILL points at it); otherwise they are skipped."""
import gzip, importlib.util, json, os, sys, unittest
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from btk import engine as bt, skills_logic as sl

FIX = ROOT / "tests" / "fixtures"
REPO = Path(os.environ.get("DAY_TRADER_SKILL", ROOT.parent / "jakeschincariol" / "day-trader-skill"))
ZERO = {"commission": 0, "slip_cents": 0}


def yahoo_df(path):
    d = json.load(gzip.open(path))
    r = d["chart"]["result"][0]; q = r["indicators"]["quote"][0]
    idx = pd.to_datetime(r["timestamp"], unit="s", utc=True)
    return pd.DataFrame({k: q[k] for k in ["open", "high", "low", "close", "volume"]}, index=idx).dropna()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


class TestRepoReproduction(unittest.TestCase):
    def setUp(self):
        dm = bt.day_matrix(yahoo_df(FIX / "TSLA-60d5m.json.gz"), 5)
        keep = dm["dates"] < pd.Timestamp("2026-10-19").date()
        self.dm = {k: v[keep] for k, v in dm.items()}

    def test_tsla_history_matches_readme(self):
        # README: fired 33 times, 13 target, 15 stop, 5 neither, average R -0.070
        t = bt.sim_repo_orb(self.dm, "TSLA", costs=ZERO)
        self.assertEqual(len(t), 33)
        self.assertEqual(t.reason.value_counts().to_dict(), {"stop": 15, "target": 13, "flat": 5})
        self.assertAlmostEqual(t.R.mean(), -0.070, places=3)

    def test_time_machine_vectorised_close_to_repo(self):
        pool = sl.tm_pool(self.dm["O"], self.dm["H"], self.dm["L"], self.dm["C"])
        res = sl.tm_simulate(pool, 364.18, 358.32, 370.04, k=8, last=76, replays=40000, seed=1)
        # repo (seed 19, 10,000 replays, until 15:55): target 29.2 %, stop 24.2 %, avg R +0.045
        self.assertAlmostEqual(res["p_target"], 0.292, delta=0.015)
        self.assertAlmostEqual(res["p_stop"], 0.242, delta=0.015)
        self.assertAlmostEqual(res["avg_R"], 0.045, delta=0.01)


@unittest.skipUnless((REPO / "trader-scanner" / "scan.py").exists(), "day-trader-skill repo not found")
class TestAgainstRepoCode(unittest.TestCase):
    def test_scanner_setups_identical(self):
        scan = load_module("scan", REPO / "trader-scanner" / "scan.py")
        doc = json.load(open(FIX / "spark-3mo-live-2026-10-20.json"))
        checked = 0
        for item in doc["spark"]["result"]:
            try:
                closes = [c for c in item["response"][0]["indicators"]["quote"][0]["close"] if c is not None]
            except (KeyError, IndexError):
                continue
            if len(closes) < 40:
                continue
            mine = sl.scanner_setups(pd.Series(closes))
            for end in range(30, len(closes) + 1):
                tags, _ = scan.find_setups(closes[:end])
                row = mine.iloc[end - 1]
                self.assertEqual(sorted(tags), sorted(k for k in row.index if row[k]))
                checked += 1
        self.assertGreater(checked, 500)


class TestSyntheticSIP(unittest.TestCase):
    def test_long_runs_to_close_short_gets_stopped(self):
        base = np.full(390, 100.0)
        up = base.copy(); up[:5] = [100, 100.2, 100.4, 100.6, 100.8]; up[5:] = np.linspace(100.9, 103, 385)
        dn = base.copy(); dn[:5] = [100, 99.8, 99.6, 99.4, 99.2]
        dn[5:] = np.r_[np.linspace(99.1, 98.8, 30), np.linspace(98.8, 101, 355)]
        C = np.array([base] * 20 + [up, dn]); O = np.c_[C[:, :1], C[:, :-1]]
        dm = {"dates": np.array([pd.Timestamp("2024-01-01").date() + pd.Timedelta(days=i) for i in range(len(C))]),
              "O": O, "H": np.maximum(O, C) + 0.01, "L": np.minimum(O, C) - 0.01, "C": C, "V": np.ones_like(C)}
        f = bt.sip_features(dm); f["atr14"] = 2.0
        t = bt.sim_sip(dm, f, "X", costs=ZERO)
        self.assertEqual(list(t.side), [1, -1])
        self.assertEqual(list(t.reason), ["eod", "stop"])
        self.assertAlmostEqual(t.R.iloc[1], -1.0)


if __name__ == "__main__":
    unittest.main()
