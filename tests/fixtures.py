"""Small hand-made copies of each table's shape, with prices chosen for the tests."""

from decimal import Decimal as D

from llm_price_audit.cases import Corner

HAIKU = "claude-haiku-5-5"
LUNA = "gpt-6-luna"


def corner(provider, model, component, tier="standard", context="short"):
    return Corner(provider, model, tier, context, component)


LITELLM = {
    HAIKU: {
        "litellm_provider": "anthropic",
        "input_cost_per_token": D("1e-07"),
        "output_cost_per_token": D("5e-07"),
        "cache_read_input_token_cost": D("1e-08"),
        "cache_creation_input_token_cost": D("1.25e-07"),
        "cache_creation_input_token_cost_above_1hr": D("2e-07"),
        "input_cost_per_token_above_100k_tokens": D("5e-07"),
        "input_cost_per_token_batches": D("5e-08"),
        "provider_specific_entry": {"us": D("1.1")},
        "search_context_cost_per_query": {"search_context_size_medium": D("0.01")},
    },
    LUNA: {
        "litellm_provider": "openai",
        "input_cost_per_token": D("1e-07"),
        "cache_creation_input_token_cost_above_12hr_above_272k_tokens_batches": D("2.5e-07"),
    },
}

GENAI = {
    "providers": [
        {
            "id": "anthropic",
            "models": [
                {
                    "id": "claude-sonnet-5",
                    "match": {"or": [{"starts_with": "claude-sonnet-5"}]},
                    "prices": [
                        {"prices": {"input_mtok": 2, "output_mtok": 10}},
                        {
                            "constraint": {"start_date": "2026-09-01"},
                            "prices": {"input_mtok": 3, "output_mtok": 15},
                        },
                    ],
                }
            ],
        },
        {
            "id": "openai",
            "models": [
                {
                    "id": "gpt-5.6-luna",
                    "match": {"equals": "gpt-5.6-luna"},
                    "prices": {
                        "input_mtok": {"base": 1, "tiers": [{"start": 272000, "price": 2}]},
                        "output_mtok": 6,
                        "web_searches_kcount": 10,
                    },
                    "price_variants": [
                        {"when": {"service_tier": "default"}, "prices": {}},
                        {
                            "when": {"processing": "batch"},
                            "constraint": {"start_date": "2027-01-01"},
                            "prices": {"input_mtok": D("0.4")},
                        },
                        {"when": {"processing": "batch"}, "prices": {"input_mtok": D("0.5")}},
                    ],
                }
            ],
        },
    ]
}

LANGFUSE = [
    {
        "matchPattern": "(?i)^(openai/)?(gpt-6-luna)$",
        "pricingTiers": [
            {
                "isDefault": True,
                "priority": 0,
                "conditions": [],
                "prices": {"input": D("1e-07"), "input_cache_write_12h_tokens": D("2.5e-07")},
            },
            {
                "isDefault": False,
                "priority": 1,
                "conditions": [
                    {
                        "source": "model_parameters",
                        "key": "service_tier",
                        "operator": "in",
                        "values": ["flex"],
                    },
                    {"usageDetailPattern": "(input)", "operator": "gt", "value": 272000},
                ],
                "prices": {"input": D("1e-07")},
            },
            {
                "isDefault": False,
                "priority": 2,
                "conditions": [
                    {"usageDetailPattern": "(input)", "operator": "gt", "value": 272000}
                ],
                "prices": {"input": D("2e-07")},
            },
            {
                "isDefault": False,
                "priority": 3,
                "conditions": [
                    {
                        "source": "model_parameters",
                        "key": "service_tier",
                        "operator": "in",
                        "values": ["flex"],
                    }
                ],
                "prices": {"input": D("5e-08")},
            },
        ],
    }
]

MODELS_DEV = {
    "openai": {
        "models": {
            LUNA: {
                "cost": {
                    "input": D("0.1"),
                    "cache_write": D("0.125"),
                    "tiers": [{"input": D("0.2"), "tier": {"type": "context", "size": 272000}}],
                }
            }
        }
    }
}

TABLES = {"litellm": LITELLM, "genai-prices": GENAI, "langfuse": LANGFUSE, "models.dev": MODELS_DEV}
