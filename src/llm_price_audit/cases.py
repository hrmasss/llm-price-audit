"""The case list. One case per pricing corner, about ten per provider.

A corner is one price: a provider, a model, a service tier, a context size and
a component (input, output, cache read, and so on). A case is one small request
that should be billed at a few corners.

OpenAI's cost report splits by model and token type but has no documented field
for tier or context size, so every OpenAI case that uses a non-standard tier or
long context gets a model that no other case uses.
"""

from dataclasses import dataclass

# A request whose prompt is longer than this pays the long context prices.
# Anthropic: https://platform.claude.com/docs/en/about-claude/pricing#long-context-pricing
# OpenAI: https://developers.openai.com/api/docs/pricing ("Above 272,000 input tokens")
LONG_CONTEXT_TOKENS = {"anthropic": 100_000, "openai": 272_000}

TOKEN_COMPONENTS = ("input", "output", "cache_read", "cache_write_short", "cache_write_long")
# cache_write_short is the 5 minute write on Anthropic and the 30 minute write on OpenAI.
# cache_write_long is the 1 hour write on Anthropic and the 12 hour write on OpenAI.
# web_search is a fee per search call, not a token price.


@dataclass(frozen=True)
class Corner:
    provider: str
    model: str
    tier: str  # standard, batch, flex, priority, fast, geo_us
    context: str  # short, long
    component: str

    @property
    def label(self) -> str:
        return f"{self.model} {self.tier} {self.context} {self.component}"


@dataclass(frozen=True)
class Case:
    id: str
    provider: str
    model: str
    components: tuple[str, ...]
    what: str
    tier: str = "standard"
    context: str = "short"
    prompt_chars: int = 200  # size of the filler text sent as the prompt prefix
    max_output_tokens: int = 256

    def corners(self) -> list[Corner]:
        return [
            Corner(self.provider, self.model, self.tier, self.context, c) for c in self.components
        ]


# Filler sizes. English filler runs at roughly 4 characters per token.
CACHEABLE = 24_000  # about 6,000 tokens, above every minimum cacheable prefix
LONG_ANTHROPIC = 520_000  # about 130,000 tokens, above the 100,000 threshold
LONG_OPENAI = 1_400_000  # about 300,000 to 350,000 tokens, above the 272,000 threshold

IO = ("input", "output")

CASES: tuple[Case, ...] = (
    # Anthropic. Prices: https://platform.claude.com/docs/en/about-claude/pricing
    Case("a-base", "anthropic", "claude-haiku-5-5", IO, "plain request"),
    Case(
        "a-cache-5m",
        "anthropic",
        "claude-haiku-5-5",
        ("cache_write_short", "cache_read"),
        "write a 5 minute cache entry, then read it",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "a-cache-1h",
        "anthropic",
        "claude-haiku-5-5",
        ("cache_write_long",),
        "write a 1 hour cache entry",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "a-long",
        "anthropic",
        "claude-haiku-5-5",
        ("input", "output", "cache_write_short", "cache_read"),
        "prompt over 100,000 tokens, cached then read",
        context="long",
        prompt_chars=LONG_ANTHROPIC,
    ),
    Case(
        "a-batch",
        "anthropic",
        "claude-haiku-5-5",
        ("input", "output", "cache_write_short"),
        "Message Batches request with a cache write",
        tier="batch",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "a-read-sonnet",
        "anthropic",
        "claude-sonnet-5-6",
        ("input", "output", "cache_write_short", "cache_read"),
        "cache read priced at 0.05x input",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "a-read-fable",
        "anthropic",
        "claude-fable-5-2",
        ("input", "output", "cache_write_short", "cache_read"),
        "cache read priced at 0.025x input",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "a-geo-us",
        "anthropic",
        "claude-haiku-5-5",
        IO,
        "US-only inference, 1.1x on every token price",
        tier="geo_us",
    ),
    Case(
        "a-fast",
        "anthropic",
        "claude-opus-5-5",
        IO,
        "fast mode",
        tier="fast",
    ),
    Case(
        "a-web-search",
        "anthropic",
        "claude-haiku-5-5",
        ("web_search",),
        "one web search call",
        max_output_tokens=512,
    ),
    # OpenAI. Prices: https://developers.openai.com/api/docs/pricing
    Case("o-base", "openai", "gpt-6-luna", IO, "plain request"),
    Case(
        "o-cache-30m",
        "openai",
        "gpt-6-luna",
        ("cache_write_short", "cache_read"),
        "write a 30 minute cache entry, then read it",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "o-cache-12h",
        "openai",
        "gpt-6-luna",
        ("cache_write_long",),
        "write a 12 hour cache entry",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "o-read-terra",
        "openai",
        "gpt-6.1-terra",
        ("input", "output", "cache_write_short", "cache_read"),
        "cache read priced at 0.05x input",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "o-long",
        "openai",
        "gpt-5.6-luna",
        IO,
        "prompt over 272,000 tokens",
        context="long",
        prompt_chars=LONG_OPENAI,
    ),
    Case("o-batch", "openai", "gpt-5.4-nano", IO, "Batch API request", tier="batch"),
    Case("o-flex", "openai", "gpt-5.4-mini", IO, "Flex processing", tier="flex"),
    Case("o-priority", "openai", "gpt-4.1-mini", IO, "Fast mode (priority)", tier="priority"),
    Case(
        "o-legacy-cached",
        "openai",
        "gpt-4o-mini",
        ("input", "output", "cache_read"),
        "older model, implicit cache read at 0.5x input",
        prompt_chars=CACHEABLE,
    ),
    Case(
        "o-web-search",
        "openai",
        "gpt-6-luna",
        ("web_search",),
        "one web search call",
        max_output_tokens=512,
    ),
)


def all_corners() -> list[Corner]:
    """Every distinct corner in the case list, in case order."""
    seen: dict[Corner, None] = {}
    for case in CASES:
        for corner in case.corners():
            seen.setdefault(corner)
    return list(seen)


def call_context(provider: str, units: dict[str, int]) -> str:
    """Long or short, from the prompt size the provider reported for one call."""
    prompt = sum(units.get(c, 0) for c in TOKEN_COMPONENTS if c != "output")
    return "long" if prompt > LONG_CONTEXT_TOKENS[provider] else "short"
