"""Command line. Four commands:

tables    compare the open tables with published prices. Free, needs no key.
estimate  print what a billed run costs, case by case. Free.
run       make the billed calls, under a spend cap. Costs money.
settle    read the bill for an earlier run and compare. Free.
"""

import argparse
import json
import os
import secrets
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import anthropic
import openai

from . import calls, spend
from .cases import CASES
from .compare import compare_bill, compare_tables, render, summarize
from .tables import fetch_tables, load_published

RECORDS = Path("records")
TABLE = Path("TABLE.md")
KEYS = {
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_ADMIN_KEY", "ANTHROPIC_WORKSPACE_ID"),
    "openai": ("OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "OPENAI_PROJECT_ID"),
}
SEND = {"anthropic": calls.anthropic_send, "openai": calls.openai_send}
COLLECT = {"anthropic": calls.anthropic_collect, "openai": calls.openai_collect}


def main() -> None:
    parser = argparse.ArgumentParser(prog="llm-price-audit", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    tables = commands.add_parser("tables", help="compare open tables with published prices")
    tables.add_argument(
        "--repeat", metavar="RECORD", help="re-read the exact table files of RECORD"
    )
    tables.set_defaults(run=cmd_tables)

    commands.add_parser("estimate", help="cost of a billed run by case").set_defaults(
        run=cmd_estimate
    )

    run = commands.add_parser("run", help="make the billed calls")
    run.add_argument("--cap", required=True, type=Decimal, help="most to spend, in USD")
    run.add_argument("--provider", choices=sorted(KEYS), help="only this provider")
    run.set_defaults(run=cmd_run)

    settle = commands.add_parser("settle", help="read the bill for a run and compare")
    settle.add_argument("record", type=Path)
    settle.set_defaults(run=cmd_settle)

    args = parser.parse_args()
    args.run(args)


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def save(record: dict, path: Path) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n")


def write_table() -> None:
    """Rewrite TABLE.md from the newest record of each kind that has rows."""
    parts = [
        "# Table",
        "",
        "Written by `llm-price-audit`. Do not edit by hand.",
        "",
        "Bold means the cell differs from the first number column. `-` means no price or no",
        "charge. In a tables record the numbers are prices: USD per million tokens, or per",
        "1,000 calls for web_search. In a billed record they are USD for the units shown.",
    ]
    for kind in ("tables", "billed"):
        paths = sorted(RECORDS.glob(f"*-{kind}.json"), reverse=True)
        records = ((p, json.loads(p.read_text())) for p in paths)
        newest = next(((p, r) for p, r in records if "rows" in r), None)
        if newest:
            path, record = newest
            parts += ["", f"## {kind}: `{path}`", "", render(record).rstrip()]
    TABLE.write_text("\n".join(parts) + "\n")


def cmd_tables(args) -> None:
    if args.repeat:
        old = json.loads(Path(args.repeat).read_text())
        tables, sources = fetch_tables(old["sources"])
        rows = compare_tables(tables, date.fromisoformat(old["date"]))
        print("same rows as the record" if rows == old["rows"] else "rows differ from the record")
        return
    stamp = now()
    tables, sources = fetch_tables()
    record = {
        "kind": "tables",
        "date": stamp.date().isoformat(),
        "published_retrieved": load_published()[1],
        "sources": sources,
        "rows": compare_tables(tables, stamp.date()),
    }
    record["summary"] = summarize(record)
    path = RECORDS / f"{stamp:%Y-%m-%dT%H%MZ}-tables.json"
    save(record, path)
    write_table()
    print(render(record))
    for source, counts in record["summary"].items():
        print(f"{source}: {counts}")
    print(f"wrote {path} and {TABLE}")


def cmd_estimate(args) -> None:
    print("| case | provider | model | what | estimate USD | upper bound USD |")
    print("| --- | --- | --- | --- | --- | --- |")
    items = spend.itemised()
    for case, estimate, bound in items:
        print(
            f"| {case.id} | {case.provider} | {case.model} | {case.what} "
            f"| {estimate:.4f} | {bound:.4f} |"
        )
    total, worst = sum(i[1] for i in items), sum(i[2] for i in items)
    print(f"| total | | | | {total:.4f} | {worst:.4f} |")


def cmd_run(args) -> None:
    cases = [c for c in CASES if args.provider in (None, c.provider)]
    spend.check_cap(args.cap, cases)  # before any client exists
    providers = sorted({c.provider for c in cases})
    missing = [key for p in providers for key in KEYS[p] if not os.environ.get(key)]
    if missing:
        raise SystemExit(f"missing environment variables: {', '.join(missing)}")
    clients = {p: clients_for(p)[0] for p in providers}

    stamp = now()
    path = RECORDS / f"{stamp:%Y-%m-%dT%H%MZ}-billed.json"
    record = {
        "kind": "billed",
        "started": stamp.isoformat(),
        "cap_usd": str(args.cap),
        "calls": [],
        "batches": {},
        "errors": {},
    }
    nonce, spent = secrets.token_hex(4), Decimal(0)
    for position, case in enumerate(cases):
        spend.check_cap(args.cap, cases[position:], spent)
        try:
            done, batch_id = SEND[case.provider](
                clients[case.provider], case, nonce, spend.calls_in(case)
            )
        except (anthropic.AnthropicError, openai.OpenAIError) as error:
            record["errors"][case.id] = f"{type(error).__name__}: {error}"
            print(f"{case.id}: failed, {record['errors'][case.id]}")
            continue
        record["calls"] += done
        if batch_id:
            record["batches"][case.id] = batch_id
            spent += spend.bound(case)  # not billed yet, so count the most it can be
        spent += sum(spend.actual(case, call["units"]) for call in done)
        save(record, path)  # after every case, so a crash loses nothing
        print(f"{case.id}: sent, about ${spent:.4f} spent so far")
    record["ended"] = now().isoformat()
    save(record, path)
    print(f"wrote {path}. Cost reports lag by hours. Later: llm-price-audit settle {path}")


def clients_for(provider: str):
    """(client for model calls, client for the cost report)."""
    if provider == "anthropic":
        return anthropic.Anthropic(), anthropic.Anthropic(api_key=os.environ["ANTHROPIC_ADMIN_KEY"])
    client = openai.OpenAI()  # reads OPENAI_API_KEY and OPENAI_ADMIN_KEY
    return client, client


def cmd_settle(args) -> None:
    record = json.loads(args.record.read_text())
    cases = {c.id: c for c in CASES}
    providers = sorted(
        {cases[i].provider for i in record["batches"]}
        | {call["provider"] for call in record["calls"]}
    )
    clients = {p: clients_for(p) for p in providers}

    for case_id, batch_id in list(record["batches"].items()):
        case = cases[case_id]
        done = COLLECT[case.provider](clients[case.provider][0], case, batch_id)
        if done is None:
            print(f"{case_id}: batch {batch_id} has no results yet")
        else:
            record["calls"] += done
            del record["batches"][case_id]

    start, end = datetime.fromisoformat(record["started"]), now()
    models = {call["model"] for call in record["calls"]}
    billed, raw = {}, {}
    if "anthropic" in providers:
        lines, raw["anthropic"] = calls.anthropic_bill(clients["anthropic"][1], start, end, models)
        billed |= lines
    if "openai" in providers:
        tiers = {call["model"]: call["tier"] for call in record["calls"]}
        lines, raw["openai"] = calls.openai_bill(clients["openai"][1], start, end, tiers)
        billed |= lines

    tables, sources = fetch_tables()
    record |= {
        "settled": end.isoformat(),
        "published_retrieved": load_published()[1],
        "sources": sources,
        "bill": raw,
        "rows": compare_bill(record["calls"], billed, tables, end.date()),
    }
    record["summary"] = summarize(record)
    save(record, args.record)
    write_table()
    print(render(record))
    for source, counts in record["summary"].items():
        print(f"{source}: {counts}")
    if record["batches"]:
        print("Some batches have no results yet. Run settle again later.")
    print(f"updated {args.record} and {TABLE}")
