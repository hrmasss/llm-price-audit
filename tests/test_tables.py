from datetime import date
from decimal import Decimal as D

import pytest
from fixtures import HAIKU, LUNA, TABLES, corner

from llm_price_audit import spend
from llm_price_audit.cases import CASES
from llm_price_audit.compare import compare_tables, render, summarize, verdict
from llm_price_audit.tables import load_published, table_price

TODAY = date(2026, 12, 25)


def price(name, *args, today=TODAY, **kwargs):
    return table_price(name, TABLES[name], corner(*args, **kwargs), today)


@pytest.mark.parametrize(
    ("component", "tier", "context", "expected"),
    [
        ("input", "standard", "short", "0.1"),
        ("cache_write_long", "standard", "short", "0.2"),  # the _above_1hr key
        ("input", "standard", "long", "0.5"),  # the _above_100k_tokens key
        ("input", "batch", "short", "0.05"),  # the _batches key
        ("input", "geo_us", "short", "0.11"),  # base price times the "us" multiplier
        ("web_search", "standard", "short", "10"),  # 0.01 per query is 10 per 1,000
        ("output", "batch", "short", None),  # no batch output key in the fixture
        ("input", "fast", "short", None),  # no "fast" multiplier in the fixture
    ],
)
def test_litellm_keys(component, tier, context, expected):
    got = price("litellm", "anthropic", HAIKU, component, tier=tier, context=context)
    assert got == (None if expected is None else D(expected))


def test_litellm_stacks_long_write_long_context_and_tier_in_one_key():
    got = price("litellm", "openai", LUNA, "cache_write_long", tier="batch", context="long")
    assert got == D("0.25")


def test_litellm_ignores_an_entry_from_another_provider():
    assert price("litellm", "openai", HAIKU, "input") is None


def test_genai_dated_prices_and_prefix_match():
    assert price("genai-prices", "anthropic", "claude-sonnet-5-6", "input") == D(3)
    before = date(2026, 8, 31)
    assert price("genai-prices", "anthropic", "claude-sonnet-5-6", "input", today=before) == D(2)


def test_genai_tiers():
    assert price("genai-prices", "openai", "gpt-5.6-luna", "input") == D(1)
    assert price("genai-prices", "openai", "gpt-5.6-luna", "input", context="long") == D(2)
    assert price("genai-prices", "openai", "gpt-5.6-luna", "output", context="long") == D(6)
    assert price("genai-prices", "openai", "gpt-5.6-luna", "web_search") == D(10)
    assert price("genai-prices", "openai", "gpt-unknown", "input") is None


def test_genai_variants():
    batch = {"tier": "batch"}
    # the variant dated 2027 is not active yet, so the undated one answers
    assert price("genai-prices", "openai", "gpt-5.6-luna", "input", **batch) == D("0.5")
    later = date(2027, 1, 2)
    assert price("genai-prices", "openai", "gpt-5.6-luna", "input", today=later, **batch) == D(
        "0.4"
    )
    # a key the variant leaves out keeps its standard price
    assert price("genai-prices", "openai", "gpt-5.6-luna", "output", **batch) == D(6)
    # no variant for the tier means no price for the tier
    assert price("genai-prices", "openai", "gpt-5.6-luna", "input", tier="flex") is None
    assert price("genai-prices", "anthropic", "claude-sonnet-5-6", "input", **batch) is None


def test_langfuse_picks_the_tier_whose_conditions_all_hold():
    assert price("langfuse", "openai", LUNA, "input") == D("0.1")
    assert price("langfuse", "openai", LUNA, "input", context="long") == D("0.2")
    assert price("langfuse", "openai", LUNA, "input", tier="flex") == D("0.05")
    assert price("langfuse", "openai", LUNA, "input", tier="flex", context="long") == D("0.1")
    assert price("langfuse", "openai", LUNA, "cache_write_long") == D("0.25")


def test_langfuse_has_no_price_when_only_the_default_tier_would_answer():
    assert price("langfuse", "openai", LUNA, "input", tier="priority") is None
    assert price("langfuse", "openai", LUNA, "input", tier="batch") is None


def test_models_dev_base_and_context_tier():
    assert price("models.dev", "openai", LUNA, "input") == D("0.1")
    assert price("models.dev", "openai", LUNA, "input", context="long") == D("0.2")
    assert price("models.dev", "openai", LUNA, "cache_write_long") is None
    assert price("models.dev", "openai", LUNA, "input", tier="flex") is None


def test_verdict():
    assert verdict("0.1", "0.10", D(0)) == "same"
    assert verdict("0.1", "0.3", D(0)) == "differs"
    assert verdict("0.1", None, D(0)) == "absent"
    assert verdict("1.000", "1.004", D("0.005")) == "same"
    assert verdict("1.000", "1.006", D("0.005")) == "differs"


def test_table_record_marks_differences_in_bold():
    record = {"kind": "tables", "rows": compare_tables(TABLES, TODAY)}
    sonnet = next(
        r for r in record["rows"] if r["line"] == "claude-sonnet-5-6 standard short input"
    )
    assert sonnet["published"] == "2" and sonnet["genai-prices"] == "3"
    assert "| 2 | - | **3** | - | - |" in render(record)
    assert summarize(record)["genai-prices"]["differs"] >= 1


def test_every_case_has_a_published_price_for_every_corner():
    published, _ = load_published()
    missing = [c.label for case in CASES for c in case.corners() if c not in published]
    assert missing == []


def test_spend_cap():
    assert all(spend.bound(c) >= spend.estimate(c) > 0 for c in CASES)
    total = sum(spend.bound(c) for c in CASES)
    spend.check_cap(total, list(CASES))
    with pytest.raises(SystemExit, match="spend cap"):
        spend.check_cap(total - D("0.01"), list(CASES))
    with pytest.raises(SystemExit, match="spend cap"):
        spend.check_cap(total, list(CASES), spent=D("0.01"))
