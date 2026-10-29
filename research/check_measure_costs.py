"""Which markets does the implemented selector put on band 0.4, and is its reward rescaling right?

    python research/check_measure_costs.py

Runs pmm.selector.scan (which calls measure_costs with quoting.band_choices), then for
every measured candidate re-prices its live book with the selector's own `evaluate` at
band 0.6 and at 0.4. The 0.4 share from `evaluate` includes tick rounding, the
min_ticks_from_mid floor and the never-cross clamp. It is compared with
`rescale_share(share@0.6, 0.6, 0.4)`, the quadratic shortcut measure_costs uses. Read-only.
"""

from __future__ import annotations

import asyncio
import dataclasses
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import load_settings  # noqa: E402
from pmm.exchange import fetch_books  # noqa: E402
from pmm.quoting import quote_prices  # noqa: E402
from pmm.models import Inventory  # noqa: E402
from pmm.selector import evaluate, rescale_share, scan  # noqa: E402


async def main() -> None:
    s = load_settings(Path("config.toml"))
    s4 = dataclasses.replace(s, quoting=dataclasses.replace(s.quoting, band_fraction=0.4))
    async with AsyncPublicClient() as client:
        chosen, evaluated = await scan(client, s, Decimal("110"))
        measured = [c for c in evaluated if c.measured]
        books = await fetch_books(client, [c.market.yes_asset for c in measured])
    print(f"{len(measured)} measured candidates; chosen: {[c.market.question[:30] for c in chosen]}")
    print(" band  sh@.6   sh@.4 eval  sh@.4 rescale  eval/resc  dist@.6 dist@.4 (ticks; v)  trading  net  market")
    for c in measured:
        m = dataclasses.replace(c.market, band_fraction=None)
        book = books.get(m.yes_asset)
        if book is None:
            continue
        e6, e4 = evaluate(m, book, s, Decimal(88)), evaluate(m, book, s4, Decimal(88))
        resc = rescale_share(e6.share, 0.6, 0.4)
        d = []
        for st in (s, s4):
            qp = quote_prices(dataclasses.replace(m, tick=book.tick), book, Inventory(), st.quoting.params())
            d.append(f"{float(qp[0] - qp[1]) / float(book.tick):.1f}" if qp else "-")
        ratio = e4.share / resc if resc > 0 else float("nan")
        print(f" {c.market.band_fraction or 0.6:.1f}  {e6.share:6.3f}  {e4.share:10.3f}  {resc:13.3f}  {ratio:9.2f}  "
              f"{d[0]:>7} {d[1]:>7} ({float(m.reward_max_spread) / float(book.tick):.1f})  "
              f"{c.trading_daily or 0:+7.2f} {c.net_daily:+6.2f}  {m.question[:50]}")


if __name__ == "__main__":
    asyncio.run(main())
