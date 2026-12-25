"""The spend cap. Nothing is sent to a provider until the cap check passes.

Every case gets an upper bound in USD at published prices. The bound counts
one token per character of prompt, which a tokenizer cannot exceed, and the
full max_output_tokens. Two inputs are not bounded by the request itself and
get a fixed allowance instead: the provider's hidden instructions and the
content a web search returns.
"""

from decimal import Decimal

from .cases import CASES, Case, Corner, call_context
from .tables import load_published

OVERHEAD_TOKENS = 2_000  # question, tool definitions, hidden instructions
WEB_SEARCH_TOKENS = 50_000  # allowance for search results fed back to the model
INPUT_SIDE = ("input", "cache_read", "cache_write_short", "cache_write_long")
MILLION = Decimal(1_000_000)


def calls_in(case: Case) -> int:
    """A case that reads the cache makes two requests: one writes, one reads."""
    return 2 if "cache_read" in case.components else 1


def bound(case: Case) -> Decimal:
    """The most this case can cost, in USD."""
    return _cost(case, worst=True)


def estimate(case: Case) -> Decimal:
    """What this case probably costs, in USD. For the status file, not the cap."""
    return _cost(case, worst=False)


def _cost(case: Case, worst: bool) -> Decimal:
    published, _ = load_published()

    def price(component: str) -> Decimal | None:
        return published.get(Corner(case.provider, case.model, case.tier, case.context, component))

    searching = "web_search" in case.components
    prompt = case.prompt_chars if worst else case.prompt_chars // 4
    prompt += OVERHEAD_TOKENS if worst else 100
    if searching:
        prompt += WEB_SEARCH_TOKENS if worst else WEB_SEARCH_TOKENS // 5
    output = case.max_output_tokens if worst else case.max_output_tokens // 2

    if worst:
        dearest = max(price(c) for c in INPUT_SIDE if price(c) is not None)
        per_call = [dearest] * calls_in(case)
    else:  # the first call pays the cache write if there is one, the second the read
        written = [c for c in ("cache_write_long", "cache_write_short") if c in case.components]
        per_call = [price(written[0] if written else "input"), price("cache_read")]
        per_call = per_call[: calls_in(case)]

    usd = sum(prompt * p + output * price("output") for p in per_call) / MILLION
    if searching:
        usd += price("web_search") / 1000
    return usd


def actual(case: Case, units: dict[str, int]) -> Decimal:
    """What one finished call cost at published prices, in USD. Usage that has
    no published price for this case is counted at the case's dearest price."""
    published, _ = load_published()
    context = call_context(case.provider, units)
    known = [p for corner, p in published.items() if corner in case.corners()]
    usd = Decimal(0)
    for component, count in units.items():
        corner = Corner(case.provider, case.model, case.tier, context, component)
        per = 1000 if component == "web_search" else MILLION
        usd += count * published.get(corner, max(known)) / per
    return usd


def check_cap(cap: Decimal, cases: list[Case], spent: Decimal = Decimal(0)) -> None:
    """Stop the program unless the cases still fit under the cap."""
    needed = sum(bound(c) for c in cases)
    if spent + needed > cap:
        raise SystemExit(
            f"spend cap: ${spent:.4f} spent, the rest needs up to ${needed:.4f}, cap is ${cap}. "
            "Nothing more was sent."
        )


def itemised() -> list[tuple[Case, Decimal, Decimal]]:
    """(case, estimate, upper bound) for every case."""
    return [(c, estimate(c), bound(c)) for c in CASES]
