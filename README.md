# strategy-backtests (private)

Backtests of the day-trader-skill pack (github.com/Jakeschincariol/day-trader-skill)
and of other intraday and swing strategies. Work in progress: results land in
`results/` and this README once the runs finish.

- `btk/engine.py`: intraday engine (repo ORB, Stocks-in-Play ORB, costs, portfolio, stats)
- `btk/skills_logic.py`: the skill pack's own rules (scanner setups, Time Machine, budget sizing)
- `btk/strat_index_intraday.py`: SPY/QQQ intraday strategies from the literature
- `btk/strat_daily.py`: daily swing/position strategies
- `tests/`: the engine reproduces the skill repo's own numbers (TSLA: 33 trades, 13/15/5, -0.070R)

Data is not committed (`data/` is ignored).
