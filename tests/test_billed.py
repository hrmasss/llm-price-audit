"""The billed path, driven by hand-made provider responses. No network, no keys."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from llm_price_audit import calls, cli, spend
from llm_price_audit.cases import CASES, call_context
from llm_price_audit.compare import compare_bill, expected_costs, render, summarize

CASE = {c.id: c for c in CASES}
TODAY = date(2026, 12, 25)
NO_TABLES = {"litellm": {}, "genai-prices": {"providers": []}, "langfuse": [], "models.dev": {}}


class Dumpable(SimpleNamespace):
    """Stands in for an SDK object: attributes plus model_dump()."""

    def model_dump(self, mode="json"):
        return self.data


def test_filler_is_exact_and_new_each_run():
    assert len(calls.filler("abc", 24_000)) == 24_000
    assert calls.filler("abc", 500) != calls.filler("abd", 500)


def test_anthropic_request_shapes():
    one_hour = calls.anthropic_request(CASE["a-cache-1h"], "n")
    assert one_hour["messages"][0]["content"][0]["cache_control"] == {
        "type": "ephemeral",
        "ttl": "1h",
    }
    assert (
        "cache_control"
        not in calls.anthropic_request(CASE["a-base"], "n")["messages"][0]["content"][0]
    )
    assert calls.anthropic_request(CASE["a-geo-us"], "n")["inference_geo"] == "us"
    assert calls.anthropic_request(CASE["a-fast"], "n")["speed"] == "fast"
    assert calls.anthropic_request(CASE["a-web-search"], "n")["tools"][0]["max_uses"] == 1


def test_openai_request_shapes():
    plain = calls.openai_request(CASE["o-base"], "n")
    assert plain["prompt_cache_options"] == {"mode": "explicit"}
    assert "prompt_cache_breakpoint" not in plain["input"][0]["content"][0]
    twelve = calls.openai_request(CASE["o-cache-12h"], "n")["input"][0]["content"][0]
    assert twelve["prompt_cache_breakpoint"] == {"mode": "explicit", "ttl": "12h"}
    assert "prompt_cache_options" not in calls.openai_request(CASE["o-legacy-cached"], "n")
    assert calls.openai_request(CASE["o-flex"], "n")["service_tier"] == "flex"
    assert calls.openai_request(CASE["o-web-search"], "n")["max_tool_calls"] == 1


def test_anthropic_units():
    usage = {
        "input_tokens": 105,
        "output_tokens": 239,
        "cache_read_input_tokens": 7123,
        "cache_creation_input_tokens": 7345,
        "cache_creation": {"ephemeral_5m_input_tokens": 7245, "ephemeral_1h_input_tokens": 100},
        "server_tool_use": {"web_search_requests": 1},
    }
    assert calls.anthropic_units(usage) == {
        "input": 105,
        "output": 239,
        "cache_read": 7123,
        "cache_write_short": 7245,
        "cache_write_long": 100,
        "web_search": 1,
    }


def test_openai_units_match_the_worked_example_in_the_caching_guide():
    # https://developers.openai.com/api/docs/guides/prompt-caching, "Monitor cache performance":
    # 12,000 input tokens of which 4,000 cached and 7,000 written leaves 1,000 plain.
    response = {
        "usage": {
            "input_tokens": 12000,
            "output_tokens": 50,
            "input_tokens_details": {
                "cached_tokens": 4000,
                "cache_write_tokens": 7000,
                "cache_write_tokens_details": {"ttl_30m_tokens": 3000, "ttl_12h_tokens": 4000},
            },
        },
        "output": [{"type": "web_search_call"}, {"type": "message"}],
    }
    assert calls.openai_units(response) == {
        "input": 1000,
        "output": 50,
        "cache_read": 4000,
        "cache_write_short": 3000,
        "cache_write_long": 4000,
        "web_search": 1,
    }


def call(case_id, **units):
    case = CASE[case_id]
    return calls.record(case, {}, units)


def test_expected_cost_uses_long_prices_only_for_the_long_call():
    short = call("a-base", input=1_000, output=100)
    long = call("a-long", input=2_000, cache_write_short=120_000, output=100)
    assert call_context("anthropic", long["units"]) == "long"
    lines = expected_costs([short, long], NO_TABLES, TODAY)
    haiku = ("anthropic", "claude-haiku-5-5", "standard")
    # 1,000 at 0.10 plus 2,000 at 0.50, per million
    assert lines[(*haiku, "input")]["published"] == D("0.0011")
    assert lines[(*haiku, "cache_write_short")]["published"] == D("0.075")
    assert lines[(*haiku, "input")]["litellm"] is None
    assert spend.actual(CASE["a-long"], long["units"]) == D("0.07625")


def test_bill_rows_show_match_mismatch_and_strays():
    done = [call("o-base", input=100_000, output=100_000, web_search=2)]
    billed = {
        ("openai", "gpt-6-luna", "standard", "input"): {"units": 100_000, "usd": D("0.01")},
        ("openai", "gpt-6-luna", "standard", "output"): {"units": 100_000, "usd": D("0.075")},
        ("openai", "-", "-", "web search tool calls"): {"units": 2, "usd": D("0.02")},
    }
    record = {"kind": "billed", "rows": compare_bill(done, billed, NO_TABLES, TODAY)}
    by_line = {row["line"]: row for row in record["rows"]}
    assert by_line["gpt-6-luna standard input"]["billed"] == "0.01"
    assert by_line["gpt-6-luna standard web_search"]["billed"] is None
    assert by_line["- - web search tool calls"]["published"] is None
    assert summarize(record)["published"] == {"same": 1, "differs": 1, "absent": 2}
    assert "| 0.075 | **0.05** |" in render(record)


def test_anthropic_bill_reads_cents_tiers_and_units():
    def group(**values):
        base = {"model": "claude-haiku-5-5", "service_tier": None, "speed": "standard"}
        return {**base, "inference_geo": "global", **values}

    cost = [
        {"group": group(cost_type="tokens", token_type="uncached_input_tokens"),
         "cost": {"amount": "0.010000"}},
        {"group": group(service_tier="batch", cost_type="tokens", token_type="output_tokens"),
         "cost": {"amount": "0.002500"}},
        {"group": group(cost_type="web_search", token_type=None), "cost": {"amount": "1.000000"}},
        {"group": group(model=None, cost_type="code_execution", token_type=None),
         "cost": {"amount": "0.500000"}},
    ]  # fmt: skip
    usage = [
        {"group": group(), "usage": {"uncached_input_tokens": 1000,
                                     "server_tool_use": {"web_search_requests": 1}}},
        {"group": group(service_tier="batch"), "usage": {"output_tokens": 100}},
    ]  # fmt: skip
    seen = {}

    def lister(rows):
        def list_(**kwargs):
            seen.update(kwargs)
            return [Dumpable(data=row) for row in rows]

        return SimpleNamespace(list=list_)

    admin = SimpleNamespace(
        beta=SimpleNamespace(
            organization=SimpleNamespace(
                analytics=SimpleNamespace(cost=lister(cost), usage=lister(usage))
            )
        )
    )
    start = datetime(2026, 12, 25, 6, tzinfo=UTC)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ANTHROPIC_WORKSPACE_ID", "wrkspc_test")
        lines, raw = calls.anthropic_bill(admin, start, start, {"claude-haiku-5-5"})
    assert seen["workspace_ids"] == ["wrkspc_test"]
    haiku = ("anthropic", "claude-haiku-5-5")
    assert lines == {
        (*haiku, "standard", "input"): {"units": 1000, "usd": D("0.0001")},
        (*haiku, "batch", "output"): {"units": 100, "usd": D("0.000025")},
        (*haiku, "standard", "web_search"): {"units": 1, "usd": D("0.01")},
        ("anthropic", "-", "standard", "code_execution"): {"units": 0, "usd": D("0.005")},
    }
    assert len(raw["cost"]) == 4


def test_openai_bill_maps_snapshots_units_and_keeps_unknown_lines():
    rows = [
        {"line_item": "gpt-5.4-nano, input", "model": "gpt-5.4-nano-2026-03-17",
         "token_type": "input", "quantity": 1.5, "quantity_unit": "1000_tokens",
         "amount": {"value": 0.00015}},
        {"line_item": "web search tool calls", "model": None, "token_type": None,
         "quantity": 1, "quantity_unit": None, "amount": {"value": 0.01}},
    ]  # fmt: skip
    bucket = SimpleNamespace(results=[Dumpable(data=row) for row in rows])
    costs = lambda **kwargs: SimpleNamespace(data=[bucket])  # noqa: E731
    admin = SimpleNamespace(
        admin=SimpleNamespace(organization=SimpleNamespace(usage=SimpleNamespace(costs=costs)))
    )
    start = datetime(2026, 12, 25, 6, tzinfo=UTC)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("OPENAI_PROJECT_ID", "proj_test")
        lines, _ = calls.openai_bill(admin, start, start, {"gpt-5.4-nano": "batch"})
    assert lines == {
        ("openai", "gpt-5.4-nano", "batch", "input"): {"units": 1500, "usd": D("0.00015")},
        ("openai", "-", "-", "web search tool calls"): {"units": 1, "usd": D("0.01")},
    }


def test_run_then_settle_end_to_end(tmp_path, monkeypatch, capsys):
    """A whole OpenAI run against a fake client: cap, calls, batch, bill, table."""
    monkeypatch.chdir(tmp_path)
    for key in cli.KEYS["openai"]:
        monkeypatch.setenv(key, "test")

    def respond(**request):
        cached = 5000 if "gpt-4o-mini" in request["model"] else 0
        body = {
            "usage": {
                "input_tokens": 300_000 if request["model"] == "gpt-5.6-luna" else 6000,
                "output_tokens": 10,
                "input_tokens_details": {"cached_tokens": cached},
            },
            "output": [],
        }
        return Dumpable(data=body)

    batch_line = json.dumps({"response": {"body": respond(model="gpt-5.4-nano").data}})
    client = SimpleNamespace(
        responses=SimpleNamespace(create=respond),
        files=SimpleNamespace(
            create=lambda **kwargs: SimpleNamespace(id="file_1"),
            content=lambda file_id: SimpleNamespace(text=batch_line + "\n"),
        ),
        batches=SimpleNamespace(
            create=lambda **kwargs: SimpleNamespace(id="batch_1"),
            retrieve=lambda batch_id: SimpleNamespace(status="completed", output_file_id="out_1"),
        ),
    )
    # The fake bill charges every line at the published price, except flex input at double.
    bill = {}

    def fake_bill(admin, start, end, tiers):
        record = json.loads(next((tmp_path / "records").glob("*-billed.json")).read_text())
        sent = record["calls"] + calls.openai_collect(client, CASE["o-batch"], "batch_1")
        for key, line in expected_costs(sent, NO_TABLES, TODAY).items():
            double = 2 if key[1:] == ("gpt-5.4-mini", "flex", "input") else 1
            bill[key] = {"units": line["units"], "usd": line["published"] * double}
        return bill, {"cost": []}

    monkeypatch.setattr(cli, "clients_for", lambda provider: (client, client))
    monkeypatch.setattr(cli, "fetch_tables", lambda: (NO_TABLES, {}))
    monkeypatch.setattr(calls, "openai_bill", fake_bill)

    with pytest.raises(SystemExit, match="spend cap"):
        cli.cmd_run(SimpleNamespace(cap=D("0.01"), provider="openai"))
    assert not (tmp_path / "records").exists()  # refused before anything was sent or written

    cli.cmd_run(SimpleNamespace(cap=D("5"), provider="openai"))
    path = next((tmp_path / "records").glob("*-billed.json"))
    record = json.loads(path.read_text())
    assert record["batches"] == {"o-batch": "batch_1"} and record["errors"] == {}
    assert len(record["calls"]) == 12  # ten cases: three make two calls, the batch reports later

    cli.cmd_settle(SimpleNamespace(record=path))
    record = json.loads(path.read_text())
    assert record["batches"] == {} and len(record["calls"]) == 13
    assert record["summary"]["published"] == {"same": len(bill) - 1, "differs": 1, "absent": 0}
    table = (tmp_path / "TABLE.md").read_text()
    assert "gpt-5.4-mini flex input | 6000 | 6000 | 0.0045 | **0.00225** |" in table
