"""The billed side: make each case's request, read the usage, read the bill.

One function per provider for each of three steps:

  send     make the requests of one case, return one call record per response
  collect  fetch the results of batch requests sent earlier
  bill     read the provider's own cost report for the run

A call record is {"case", "provider", "model", "tier", "usage", "units"}.
usage is what the API returned, untouched. units is the same usage sorted into
the components that prices exist for.

Request shapes and report fields come from these pages:
  https://platform.claude.com/docs/en/build-with-claude/prompt-caching
  https://platform.claude.com/docs/en/build-with-claude/batch-processing
  https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api
  https://developers.openai.com/api/reference/resources/responses/methods/create
  https://developers.openai.com/api/docs/guides/prompt-caching
  https://developers.openai.com/api/docs/guides/batch
  https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs
"""

import json
import os
from datetime import datetime
from decimal import Decimal

from .cases import Case

QUESTION = "Reply with the single word: ok"
SEARCH_QUESTION = "Search the web once for today's date in UTC. Reply with the date only."
SENTENCE = "The quick brown fox jumps over the lazy dog near the river bank. "


def filler(nonce: str, chars: int) -> str:
    """Plain text of exactly `chars` characters. The nonce makes each run's text new,
    so a cache entry left by an earlier run is never read by accident."""
    text = f"Run {nonce}. " + SENTENCE * (chars // len(SENTENCE) + 1)
    return text[:chars]


def record(case: Case, usage: dict, units: dict) -> dict:
    return {
        "case": case.id,
        "provider": case.provider,
        "model": case.model,
        "tier": case.tier,
        "usage": usage,
        "units": units,
    }


def run_model(billed_model: str, run_models: set[str]) -> str:
    """A cost report may name a dated snapshot of the model that was requested.
    Map it back to the longest requested model ID that it starts with."""
    matches = [m for m in run_models if billed_model.startswith(m)]
    return max(matches, key=len) if matches else billed_model


# --- Anthropic ---------------------------------------------------------------


def anthropic_request(case: Case, nonce: str) -> dict:
    prefix = {"type": "text", "text": filler(nonce + case.id, case.prompt_chars)}
    question = {"type": "text", "text": QUESTION}
    if "cache_write_long" in case.components:
        prefix["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    elif "cache_write_short" in case.components:
        prefix["cache_control"] = {"type": "ephemeral"}  # 5 minutes is the default
    request = {
        "model": case.model,
        "max_tokens": case.max_output_tokens,
        "output_config": {"effort": "low"},
        "messages": [{"role": "user", "content": [prefix, question]}],
    }
    if case.tier == "geo_us":
        request["inference_geo"] = "us"
    if case.tier == "fast":
        request["speed"] = "fast"
    if "web_search" in case.components:
        question["text"] = SEARCH_QUESTION
        request["tools"] = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 1}]
    return request


def anthropic_units(usage: dict) -> dict:
    written = usage.get("cache_creation") or {}
    return {
        "input": usage["input_tokens"],
        "output": usage["output_tokens"],
        "cache_read": usage.get("cache_read_input_tokens") or 0,
        "cache_write_short": written.get("ephemeral_5m_input_tokens", 0),
        "cache_write_long": written.get("ephemeral_1h_input_tokens", 0),
        "web_search": (usage.get("server_tool_use") or {}).get("web_search_requests", 0),
    }


def anthropic_send(client, case: Case, nonce: str, calls: int) -> tuple[list[dict], str | None]:
    """Returns (call records, batch id). A batch case returns no records yet."""
    request = anthropic_request(case, nonce)
    if case.tier == "batch":
        batch = client.messages.batches.create(requests=[{"custom_id": case.id, "params": request}])
        return [], batch.id
    records = []
    for _ in range(calls):
        usage = client.messages.create(**request).usage.model_dump(mode="json")
        records.append(record(case, usage, anthropic_units(usage)))
    return records, None


def anthropic_collect(client, case: Case, batch_id: str) -> list[dict] | None:
    """Call records for a finished batch, or None while it is still running."""
    if client.messages.batches.retrieve(batch_id).processing_status != "ended":
        return None
    records = []
    for entry in client.messages.batches.results(batch_id):
        if entry.result.type == "succeeded":
            usage = entry.result.message.usage.model_dump(mode="json")
            records.append(record(case, usage, anthropic_units(usage)))
    return records


ANTHROPIC_DIMENSIONS = ["model", "service_tier", "speed", "inference_geo"]
ANTHROPIC_TOKEN_TYPES = {
    "uncached_input_tokens": "input",
    "output_tokens": "output",
    "cache_read_input_tokens": "cache_read",
    "cache_creation.ephemeral_5m_input_tokens": "cache_write_short",
    "cache_creation.ephemeral_1h_input_tokens": "cache_write_long",
}


def _anthropic_tier(group: dict) -> str:
    if group.get("service_tier") == "batch":
        return "batch"
    if group.get("speed") == "fast":
        return "fast"
    if group.get("inference_geo") == "us":
        return "geo_us"
    return "standard"


def anthropic_bill(admin, start: datetime, end: datetime, models: set[str]) -> tuple[dict, dict]:
    """Returns (billed lines, raw report rows).

    Reads the cost report and the usage report for one workspace, with the same
    grouping, so each line has both the dollars charged and the units they were
    charged for. Amounts in the cost report are cents as decimal strings.
    """
    window = {
        "starting_at": start.isoformat(),
        "ending_at": end.isoformat(),
        "workspace_ids": [os.environ["ANTHROPIC_WORKSPACE_ID"]],
        "limit": 1000,
    }
    analytics = admin.beta.organization.analytics
    cost_rows = [
        row.model_dump(mode="json")
        for row in analytics.cost.list(
            group_by=[*ANTHROPIC_DIMENSIONS, "cost_type", "token_type"], **window
        )
    ]
    usage_rows = [
        row.model_dump(mode="json")
        for row in analytics.usage.list(group_by=ANTHROPIC_DIMENSIONS, **window)
    ]

    lines: dict[tuple, dict] = {}

    def line(group: dict, component: str) -> dict:
        model = run_model(group["model"] or "-", models)  # some fee rows have no model
        key = ("anthropic", model, _anthropic_tier(group), component)
        return lines.setdefault(key, {"units": 0, "usd": Decimal(0)})

    for row in cost_rows:
        group = row["group"]
        if group["cost_type"] == "tokens":
            component = ANTHROPIC_TOKEN_TYPES.get(group["token_type"], group["token_type"])
        else:
            component = group["cost_type"]  # web_search, code_execution, session_usage
        if Decimal(row["cost"]["amount"]) != 0:
            line(group, component)["usd"] += Decimal(row["cost"]["amount"]) / 100
    for row in usage_rows:
        units = anthropic_units_from_report(row["usage"])
        for component, count in units.items():
            if count:
                line(row["group"], component)["units"] += count
    return lines, {"cost": cost_rows, "usage": usage_rows}


def anthropic_units_from_report(usage: dict) -> dict:
    written = usage.get("cache_creation") or {}
    return {
        "input": usage.get("uncached_input_tokens", 0),
        "output": usage.get("output_tokens", 0),
        "cache_read": usage.get("cache_read_input_tokens", 0),
        "cache_write_short": written.get("ephemeral_5m_input_tokens", 0),
        "cache_write_long": written.get("ephemeral_1h_input_tokens", 0),
        "web_search": (usage.get("server_tool_use") or {}).get("web_search_requests", 0),
    }


# --- OpenAI ------------------------------------------------------------------


def openai_request(case: Case, nonce: str) -> dict:
    prefix = {"type": "input_text", "text": filler(nonce + case.id, case.prompt_chars)}
    question = {"type": "input_text", "text": QUESTION}
    request = {
        "model": case.model,
        "max_output_tokens": case.max_output_tokens,
        "input": [{"role": "user", "content": [prefix, question]}],
    }
    # GPT-5.6 and later charge for cache writes and write implicitly by default.
    # Explicit mode writes only at the breakpoints set here, so a plain case
    # stays plain. Earlier models cache implicitly, with no write charge.
    if case.model.startswith(("gpt-5.6", "gpt-6")):
        request["prompt_cache_options"] = {"mode": "explicit"}
        if "cache_write_long" in case.components:
            prefix["prompt_cache_breakpoint"] = {"mode": "explicit", "ttl": "12h"}
        elif "cache_write_short" in case.components:
            prefix["prompt_cache_breakpoint"] = {"mode": "explicit", "ttl": "30m"}
    if case.tier in ("flex", "priority"):
        request["service_tier"] = case.tier
    if "web_search" in case.components:
        question["text"] = SEARCH_QUESTION
        request["tools"] = [{"type": "web_search"}]
        request["max_tool_calls"] = 1
    return request


def openai_units(response: dict) -> dict:
    """Units from a Responses API response body. input_tokens includes cached
    and cache-write tokens, so plain input is what is left after both."""
    usage = response["usage"]
    details = usage.get("input_tokens_details") or {}
    cached = details.get("cached_tokens", 0)
    written = details.get("cache_write_tokens", 0)
    by_lifetime = details.get("cache_write_tokens_details") or {}
    searches = [item for item in response.get("output", []) if item["type"] == "web_search_call"]
    return {
        "input": usage["input_tokens"] - cached - written,
        "output": usage["output_tokens"],
        "cache_read": cached,
        "cache_write_short": by_lifetime.get("ttl_30m_tokens", 0),
        "cache_write_long": by_lifetime.get("ttl_12h_tokens", 0),
        "web_search": len(searches),
    }


def openai_send(client, case: Case, nonce: str, calls: int) -> tuple[list[dict], str | None]:
    request = openai_request(case, nonce)
    if case.tier == "batch":
        line = {"custom_id": case.id, "method": "POST", "url": "/v1/responses", "body": request}
        upload = client.files.create(
            file=("batch.jsonl", (json.dumps(line) + "\n").encode()), purpose="batch"
        )
        batch = client.batches.create(
            input_file_id=upload.id, endpoint="/v1/responses", completion_window="24h"
        )
        return [], batch.id
    records = []
    for _ in range(calls):
        response = client.responses.create(**request).model_dump(mode="json")
        records.append(record(case, response["usage"], openai_units(response)))
    return records, None


def openai_collect(client, case: Case, batch_id: str) -> list[dict] | None:
    batch = client.batches.retrieve(batch_id)
    if batch.status != "completed":
        return None
    records = []
    for text in client.files.content(batch.output_file_id).text.splitlines():
        body = json.loads(text)["response"]["body"]
        records.append(record(case, body["usage"], openai_units(body)))
    return records


OPENAI_TOKEN_TYPES = {
    "input": "input",
    "output": "output",
    "input_cached": "cache_read",
    "input_cache_write_30m": "cache_write_short",
    "input_cache_write_12h": "cache_write_long",
}


def openai_bill(admin, start: datetime, end: datetime, tiers: dict[str, str]) -> tuple[dict, dict]:
    """Returns (billed lines, raw report rows) for one project.

    The cost report is daily. A row has a model and a token type but nothing
    documented for tier, so the tier of a line is the tier the run used that
    model with (tiers). A row with no token type, such as a tool fee, keeps
    its line_item name as the component, because those names are not
    documented and are not guessed here.
    """
    day_start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    report = admin.admin.organization.usage.costs(
        start_time=int(day_start.timestamp()),
        end_time=int(end.timestamp()) + 1,
        project_ids=[os.environ["OPENAI_PROJECT_ID"]],
        group_by=["line_item"],
        limit=31,  # one bucket per day, far more than a run spans
    )
    rows = [result.model_dump(mode="json") for bucket in report.data for result in bucket.results]

    lines: dict[tuple, dict] = {}
    for row in rows:
        model = run_model(row.get("model") or "", set(tiers))
        component = OPENAI_TOKEN_TYPES.get(row.get("token_type")) or row["line_item"] or "unnamed"
        key = ("openai", model or "-", tiers.get(model, "-"), component)
        line = lines.setdefault(key, {"units": 0, "usd": Decimal(0)})
        line["usd"] += Decimal(str(row["amount"]["value"]))
        quantity = Decimal(str(row.get("quantity") or 0))
        if row.get("quantity_unit") == "1000_tokens":
            quantity *= 1000
        line["units"] += int(quantity)
    return lines, {"cost": rows}
