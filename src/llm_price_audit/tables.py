"""Readers for the open price tables.

Each reader answers one question: what does this table say the price of this
corner is? The answer is USD per million tokens (per 1,000 calls for
web_search), or None when the table has no price for the corner.

The readers look at the table data only. They do not run any project's cost
calculator, so a table that leaves a discount to its calculator shows up here
as "absent".
"""

import json
import re
import tomllib
from datetime import date
from decimal import Decimal
from functools import cache
from importlib import resources

import httpx

from .cases import LONG_CONTEXT_TOKENS, Corner

MILLION = Decimal(1_000_000)

# Where each table lives. {ref} is a branch name or a commit hash.
GITHUB_TABLES = {
    "litellm": ("BerriAI/litellm", "model_prices_and_context_window.json"),
    "genai-prices": ("pydantic/genai-prices", "prices/new_data/v3/data.json"),
    "langfuse": ("langfuse/langfuse", "worker/src/constants/default-model-prices.json"),
}
MODELS_DEV_URL = "https://models.dev/api.json"
TABLE_NAMES = (*GITHUB_TABLES, "models.dev")


def fetch_tables(pins: dict[str, str] | None = None) -> tuple[dict, dict[str, str]]:
    """Download every table. Returns (tables, sources).

    sources maps each table name to the exact URL that was read. For the GitHub
    tables that URL contains a commit hash, so the same bytes can be read again
    later by passing sources back in as pins.
    """
    tables, sources = {}, {}
    with httpx.Client(follow_redirects=True, timeout=60) as http:
        for name, (repo, path) in GITHUB_TABLES.items():
            url = (pins or {}).get(name)
            if url is None:
                commits = http.get(
                    f"https://api.github.com/repos/{repo}/commits",
                    params={"path": path, "per_page": 1},
                )
                commits.raise_for_status()
                sha = commits.json()[0]["sha"]
                url = f"https://raw.githubusercontent.com/{repo}/{sha}/{path}"
            sources[name] = url
            tables[name] = _get_json(http, url)
        sources["models.dev"] = MODELS_DEV_URL  # built file, no commit to pin
        tables["models.dev"] = _get_json(http, MODELS_DEV_URL)
    return tables, sources


def _get_json(http: httpx.Client, url: str):
    response = http.get(url)
    response.raise_for_status()
    # Decimal keeps 1.3e-07 as exactly that, with no float rounding.
    return json.loads(response.text, parse_float=Decimal)


@cache
def load_published() -> tuple[dict[Corner, Decimal], str]:
    """Read published.toml. Returns (price per corner, retrieval date)."""
    text = resources.files(__package__).joinpath("published.toml").read_text()
    data = tomllib.loads(text, parse_float=Decimal)
    skip = {"provider", "model", "tier", "context", "source", "derived"}
    prices = {}
    for row in data["price"]:
        for component, value in row.items():
            if component not in skip:
                corner = Corner(
                    row["provider"], row["model"], row["tier"], row["context"], component
                )
                prices[corner] = Decimal(value)
    return prices, data["retrieved"]


def table_price(name: str, table, corner: Corner, today: date | None = None) -> Decimal | None:
    if name == "genai-prices":  # the only table with dated prices
        return _genai(table, corner, today or date.today())
    return {"litellm": _litellm, "langfuse": _langfuse, "models.dev": _models_dev}[name](
        table, corner
    )


# --- LiteLLM -----------------------------------------------------------------
# One flat dict per model. The key names carry the corner, for example
# cache_creation_input_token_cost_above_12hr_above_272k_tokens_batches.

_LITELLM_BASE = {
    "input": "input_cost_per_token",
    "output": "output_cost_per_token",
    "cache_read": "cache_read_input_token_cost",
    "cache_write_short": "cache_creation_input_token_cost",
}
_LITELLM_LONG_WRITE = {"anthropic": "_above_1hr", "openai": "_above_12hr"}
_LITELLM_TIER = {"standard": "", "batch": "_batches", "flex": "_flex", "priority": "_priority"}
# Anthropic fast mode and US-only inference are stored as multipliers.
_LITELLM_MULTIPLIER = {"fast": "fast", "geo_us": "us"}


def _litellm(table: dict, corner: Corner) -> Decimal | None:
    entry = table.get(corner.model)
    if not entry or entry.get("litellm_provider") != corner.provider:
        return None
    if corner.component == "web_search":
        per_query = entry.get("search_context_cost_per_query", {}).get("search_context_size_medium")
        return None if per_query is None else Decimal(per_query) * 1000

    if corner.component == "cache_write_long":
        key = _LITELLM_BASE["cache_write_short"] + _LITELLM_LONG_WRITE[corner.provider]
    else:
        key = _LITELLM_BASE[corner.component]
    if corner.context == "long":
        key += f"_above_{LONG_CONTEXT_TOKENS[corner.provider] // 1000}k_tokens"

    multiplier = Decimal(1)
    if corner.tier in _LITELLM_MULTIPLIER:
        multiplier = entry.get("provider_specific_entry", {}).get(_LITELLM_MULTIPLIER[corner.tier])
        if multiplier is None:
            return None
    else:
        key += _LITELLM_TIER[corner.tier]

    price = entry.get(key)
    return None if price is None else Decimal(price) * Decimal(multiplier) * MILLION


# --- genai-prices ------------------------------------------------------------
# The v3 data file. prices/data.json in the same repo is a frozen v1 copy.
# {"providers": [{"id", "models": [{"match", "prices", "price_variants"}]}]}.
# A price is a number, or {"base": n, "tiers": [{"start": tokens, "price": n}]}.
# prices can be a list of dated entries. A price variant holds the prices for
# one request context, such as batch. Keys a variant leaves out keep their
# standard price. Format notes: prices/README.md in the genai-prices repo.

_GENAI_KEY = {
    "input": "input_mtok",
    "output": "output_mtok",
    "cache_read": "cache_read_mtok",
    "cache_write_short": "cache_write_mtok",
    "web_search": "web_searches_kcount",
}
_GENAI_LONG_WRITE = {"anthropic": "cache_write_1h_mtok"}  # no 12 hour key for OpenAI
_GENAI_WHEN = {
    "batch": {"processing": "batch"},
    "flex": {"service_tier": "flex"},
    "priority": {"service_tier": "priority"},
    "fast": {"speed": "fast"},
}


def _genai(table: dict, corner: Corner, today: date) -> Decimal | None:
    if corner.component == "cache_write_long":
        key = _GENAI_LONG_WRITE.get(corner.provider)
    else:
        key = _GENAI_KEY[corner.component]
    provider = next((p for p in table["providers"] if p["id"] == corner.provider), None)
    if key is None or provider is None:
        return None
    model = next((m for m in provider["models"] if _genai_match(m["match"], corner.model)), None)
    if model is None:
        return None

    def active(entry: dict) -> bool:
        constraint = entry.get("constraint") or {}
        if set(constraint) - {"start_date"}:
            return False  # a kind of constraint this reader does not know
        return (
            "start_date" not in constraint or date.fromisoformat(constraint["start_date"]) <= today
        )

    standard = model["prices"]
    if isinstance(standard, list):  # dated entries, the last active one applies
        standard = ([{}] + [e["prices"] for e in standard if active(e)])[-1]
    price = standard.get(key)
    if corner.tier != "standard":
        when = _GENAI_WHEN.get(corner.tier)
        variants = [
            v for v in model.get("price_variants", []) if when and v["when"] == when and active(v)
        ]
        if not variants:
            return None  # the table has no price for this tier
        price = next((v["prices"][key] for v in variants if key in v["prices"]), price)

    if isinstance(price, dict):
        tiers = [t for t in price["tiers"] if t["start"] <= LONG_CONTEXT_TOKENS[corner.provider]]
        if corner.context == "long" and tiers:
            price = max(tiers, key=lambda t: t["start"])["price"]
        else:
            price = price["base"]
    return None if price is None else Decimal(price)


def _genai_match(rule: dict, model: str) -> bool:
    if "or" in rule:
        return any(_genai_match(r, model) for r in rule["or"])
    if "and" in rule:
        return all(_genai_match(r, model) for r in rule["and"])
    if "equals" in rule:
        return model == rule["equals"]
    if "starts_with" in rule:
        return model.startswith(rule["starts_with"])
    if "ends_with" in rule:
        return model.endswith(rule["ends_with"])
    if "contains" in rule:
        return rule["contains"] in model
    if "regex" in rule:
        return re.search(rule["regex"], model) is not None
    return False


# --- Langfuse ----------------------------------------------------------------
# A list of models, each matched by a regex. A model has pricing tiers. A tier
# applies when all of its conditions hold: a request parameter has one of some
# values, or a token count is above a number. Prices are USD per token. There
# are no batch prices.

_LANGFUSE_KEYS = {
    "input": ("input",),
    "output": ("output",),
    "cache_read": ("input_cache_read", "input_cached_tokens"),
    "cache_write_short": ("input_cache_creation_5m", "input_cache_write_30m_tokens"),
    "cache_write_long": ("input_cache_creation_1h", "input_cache_write_12h_tokens"),
}
_LANGFUSE_PARAMS = {
    "standard": {},
    "flex": {"service_tier": "flex"},
    "priority": {"service_tier": "priority"},
    "fast": {"speed": "fast"},
    "geo_us": {"inference_geo": "us"},
}


def _langfuse(table: list, corner: Corner) -> Decimal | None:
    if corner.tier not in _LANGFUSE_PARAMS or corner.component not in _LANGFUSE_KEYS:
        return None
    # Langfuse patterns start with an inline (?i), which Python accepts there.
    model = next((m for m in table if re.search(m["matchPattern"], corner.model)), None)
    if model is None:
        return None
    params = _LANGFUSE_PARAMS[corner.tier]
    prompt_tokens = LONG_CONTEXT_TOKENS[corner.provider] + 1 if corner.context == "long" else 1

    def holds(condition: dict) -> bool:
        if condition.get("source") == "model_parameters":
            return params.get(condition["key"]) in condition["values"]
        if "usageDetailPattern" in condition and condition["operator"] == "gt":
            return prompt_tokens > condition["value"]
        return False

    chosen = None
    for tier in sorted(model["pricingTiers"], key=lambda t: t["priority"]):
        if tier["isDefault"]:
            chosen = chosen or tier
        elif all(holds(c) for c in tier["conditions"]):
            chosen = tier
            break
    # A request with a tier parameter that no tier asks for would be priced by
    # the default tier. That is the standard price, not a price for this corner.
    if chosen is None or (params and chosen["isDefault"]):
        return None
    for key in _LANGFUSE_KEYS[corner.component]:
        if key in chosen["prices"]:
            return Decimal(chosen["prices"][key]) * MILLION
    return None


# --- models.dev --------------------------------------------------------------
# {provider: {"models": {id: {"cost": {...}}}}}. Prices are USD per million
# tokens. Long context prices sit in cost["tiers"]. Standard tier only.

_MODELS_DEV_KEY = {
    "input": "input",
    "output": "output",
    "cache_read": "cache_read",
    "cache_write_short": "cache_write",
}


def _models_dev(table: dict, corner: Corner) -> Decimal | None:
    if corner.tier != "standard" or corner.component not in _MODELS_DEV_KEY:
        return None
    cost = table.get(corner.provider, {}).get("models", {}).get(corner.model, {}).get("cost")
    if not cost:
        return None
    if corner.context == "long":
        threshold = LONG_CONTEXT_TOKENS[corner.provider]
        tiers = [
            t
            for t in cost.get("tiers", [])
            if t["tier"]["type"] == "context" and t["tier"]["size"] <= threshold
        ]
        if tiers:
            cost = max(tiers, key=lambda t: t["tier"]["size"])
    price = cost.get(_MODELS_DEV_KEY[corner.component])
    return None if price is None else Decimal(price)
