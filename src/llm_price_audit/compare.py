"""The two comparisons and the one table they are printed as.

compare_tables: for every corner, the published price next to each open table.
compare_bill: for every billed line, what the provider charged next to what
the published prices and each open table say the same usage should cost.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from .cases import Corner, all_corners, call_context
from .tables import TABLE_NAMES, load_published, table_price

SOURCES = ("published", *TABLE_NAMES)
# Prices are per million tokens, except the web search fee, which is per 1,000 calls.
UNITS_PER_PRICE = defaultdict(lambda: Decimal(1_000_000), web_search=Decimal(1000))


def text(value: Decimal | None) -> str | None:
    """A Decimal as a plain string for JSON, without exponent or trailing zeros."""
    return None if value is None else format(value.normalize(), "f")


def prices_for(corner: Corner, tables: dict, today: date) -> dict[str, Decimal | None]:
    published, _ = load_published()
    prices = {"published": published.get(corner)}
    for name in TABLE_NAMES:
        prices[name] = table_price(name, tables[name], corner, today)
    return prices


def compare_tables(tables: dict, today: date) -> list[dict]:
    rows = []
    for corner in all_corners():
        prices = prices_for(corner, tables, today)
        rows.append(
            {
                "provider": corner.provider,
                "line": corner.label,
                **{source: text(prices[source]) for source in SOURCES},
            }
        )
    return rows


def expected_costs(calls: list[dict], tables: dict, today: date) -> dict[tuple, dict]:
    """Add up the calls of a run into lines the bill can be matched to.

    A line is (provider, model, tier, component). For each line the result has
    the units used and, per source, the cost in USD. A source's cost is None
    when it has no price for some of the usage on that line.
    """
    lines: dict[tuple, dict] = {}
    for call in calls:
        context = call_context(call["provider"], call["units"])
        for component, units in call["units"].items():
            if units == 0:
                continue
            key = (call["provider"], call["model"], call["tier"], component)
            line = lines.setdefault(key, {"units": 0, **{s: Decimal(0) for s in SOURCES}})
            line["units"] += units
            corner = Corner(call["provider"], call["model"], call["tier"], context, component)
            prices = prices_for(corner, tables, today)
            for source in SOURCES:
                if prices[source] is None or line[source] is None:
                    line[source] = None
                else:
                    line[source] += units * prices[source] / UNITS_PER_PRICE[component]
    return lines


def compare_bill(calls: list[dict], billed: dict[tuple, dict], tables: dict, today: date):
    """Rows for the billed table. billed maps a line to {"units": n, "usd": Decimal}.

    Every line from either side gets a row, so a charge with no matching call
    and a call with no matching charge are both visible.
    """
    expected = expected_costs(calls, tables, today)
    rows = []
    for key in sorted(set(expected) | set(billed)):
        want, got = expected.get(key), billed.get(key)
        rows.append(
            {
                "provider": key[0],
                "line": " ".join(key[1:]),
                "units": want and want["units"],
                "billed_units": got and got["units"],
                "billed": text(got and got["usd"]),
                **{source: text(want and want[source]) for source in SOURCES},
            }
        )
    return rows


def verdict(reference: str | None, value: str | None, tolerance: Decimal) -> str:
    """same, differs, or absent, for one cell against the reference column."""
    if value is None or reference is None:
        return "absent"
    ref, val = Decimal(reference), Decimal(value)
    return "same" if abs(val - ref) <= tolerance * abs(ref) else "differs"


def summarize(record: dict) -> dict[str, dict[str, int]]:
    """Count verdicts per source. The reference is the first column after the line."""
    reference, tolerance = _reference(record)
    counts = {s: {"same": 0, "differs": 0, "absent": 0} for s in SOURCES if s != reference}
    for row in record["rows"]:
        for source in counts:
            counts[source][verdict(row[reference], row[source], tolerance)] += 1
    return counts


def _reference(record: dict) -> tuple[str, Decimal]:
    # Table prices must equal the published price exactly. A bill is rounded by
    # the provider, so a billed line may be off by half a percent.
    if record["kind"] == "tables":
        return "published", Decimal(0)
    return "billed", Decimal("0.005")


def render(record: dict) -> str:
    """The record as one markdown table. Cells that differ from the reference are bold."""
    reference, tolerance = _reference(record)
    others = [s for s in SOURCES if s != reference]
    billed = record["kind"] == "billed"
    head = ["line", *(["units", "billed units"] if billed else []), reference, *others]
    out = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    for row in record["rows"]:
        cells = [f"{row['provider']} {row['line']}"]
        if billed:
            cells += [str(row["units"] or "-"), str(row["billed_units"] or "-")]
        cells.append(row[reference] or "-")
        for source in others:
            state = verdict(row[reference], row[source], tolerance)
            value = row[source] or "-"
            cells.append(f"**{value}**" if state == "differs" else value)
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"
