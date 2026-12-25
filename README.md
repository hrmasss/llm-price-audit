# llm-price-audit

Do the open LLM price tables match what providers charge?

Several open projects keep a table of LLM prices. They check those tables
against the providers' pricing pages. This tool checks two things instead:

1. **Tables against published prices**, for the awkward corners: cache writes
   and reads, batch, long context, fast and flex tiers, tool fees. Free. No key.
2. **Tables against the bill.** It makes one small real request per corner,
   records the usage the API returned, reads what the provider charged from the
   provider's own cost report, and puts that next to what each table says the
   same usage should cost. Costs about 37 US cents per run.

Tables read: [LiteLLM](https://github.com/BerriAI/litellm),
[genai-prices](https://github.com/pydantic/genai-prices),
[Langfuse](https://github.com/langfuse/langfuse) and
[models.dev](https://models.dev). Providers: Anthropic and OpenAI.

## Status

Part 1 runs and has a record. Part 2 is written and tested against hand-made
responses, but **it has never been run against a live API**. See Limits.

## What the first run found

Nothing wrong. On 2026-12-25 the tool compared 46 prices:

| table | same as published | differs | no price for the corner |
| --- | --- | --- | --- |
| LiteLLM | 46 | 0 | 0 |
| genai-prices | 43 | 0 | 3 |
| Langfuse | 37 | 0 | 9 |
| models.dev | 29 | 0 | 17 |

The full table is in [TABLE.md](TABLE.md). The record is
[records/2026-12-25T0551Z-tables.json](records/2026-12-25T0551Z-tables.json).
It stores the commit of each table file it read, so you can check it again:

```
uv run llm-price-audit tables --repeat records/2026-12-25T0551Z-tables.json
```

"No price" means the table has no entry for that corner. Examples: models.dev
has no batch prices, and only LiteLLM carries the 1.1x price for US-only
inference on Anthropic.

## Quick start

You need [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run llm-price-audit tables      # downloads the tables, writes a record and TABLE.md
uv run llm-price-audit estimate    # what a billed run would cost, case by case
uv run pytest
```

## The billed run

Nothing is billed unless you run `run`. It needs, per provider:

| variable | what it is |
| --- | --- |
| `ANTHROPIC_API_KEY` | an API key in a workspace used for nothing else |
| `ANTHROPIC_ADMIN_KEY` | an Admin API key, to read the cost and usage reports |
| `ANTHROPIC_WORKSPACE_ID` | the ID of that workspace |
| `OPENAI_API_KEY` | an API key in a project used for nothing else |
| `OPENAI_ADMIN_KEY` | an admin key, to read the costs report |
| `OPENAI_PROJECT_ID` | the ID of that project |

```
uv run llm-price-audit run --cap 2.50
# wait for the cost reports to catch up, a few hours at least
uv run llm-price-audit settle records/<the file run printed>
```

`--provider anthropic` or `--provider openai` runs one side only.

`run` sends the requests and writes a record with the usage of every call.
`settle` collects the batch results, reads the bill, and writes the comparison
into the same record and into TABLE.md. You can run `settle` again; it reads
the bill fresh each time.

### The spend cap

`--cap` is required. Before any request is sent, the tool adds up an upper
bound for every case at published prices and refuses to start if the total is
over the cap. It checks again before each case, using what the finished calls
actually used. The bound counts one token per character of prompt and the full
output limit. The upper bound for a full run is $2.08; `estimate` prints the
bound for each case.

Two inputs are outside the request's control and use a fixed allowance: hidden
provider instructions (2,000 tokens) and the content a web search returns
(50,000 tokens). Set a spend limit on the workspace and the project as well.
That limit is the hard stop; this one is a guard.

## How it works

- `cases.py` lists the cases. A case is one small request aimed at a few
  *corners*. A corner is one price: provider, model, tier, context size,
  component.
- `published.toml` holds the published price of every corner, copied by hand
  from the two pricing pages, each with its source.
- `tables.py` downloads the four tables and reads a corner's price out of each.
- `calls.py` builds each request, turns the API's usage into units per
  component, and reads the provider's cost report.
- `spend.py` is the cap.
- `compare.py` builds both comparisons and prints the table.

### How billed lines are matched

A cost report does not list requests. It lists totals. So the comparison is
made per billed line: provider, model, tier, component.

- Anthropic's report splits cost by model, service tier, speed, inference
  region and token type. That separates every case except one pair: Haiku 5.5
  short and long prompts land on the same lines. The expected cost of those
  lines prices each call at its own rate, then adds them up.
- OpenAI's report is daily and has a model and a token type per row, but no
  documented field for tier or context size. So each OpenAI case with a
  non-standard tier or a long prompt uses a model that no other case uses.

Each line also shows the units billed next to the units the API returned. If
those differ, the bill is not complete yet or holds other traffic, and the
dollar comparison for that line means nothing.

## Limits

- The billed path has not been run against a live API. Request shapes and
  report fields come from the provider documentation linked in `calls.py`.
  Expect to fix details on the first real run.
- OpenAI's names for tool fee lines are not documented, so they are not
  guessed. A web search fee shows up as its own billed line, next to an
  expected line with no charge. Match them by eye.
- A billed amount is what was charged. If the account has a discount, every
  line will differ by that discount.
- A billed line within 0.5% of the expected cost counts as the same. Providers
  round, and how OpenAI rounds very small amounts is not documented.
- Cost reports lag. Anthropic says its data usually arrives within 4 hours and
  can take 24. Run `settle` again if units do not match yet.
- Use one run per OpenAI project per UTC day. The OpenAI report is daily, so
  two runs on one day are added together.
- The readers read table data, not each project's cost calculator. A table
  that leaves a discount to its calculator shows as "no price" here.
- A "differs" cell is a lead, not a verdict. A reader can misread a table's
  format. Check the project's own calculator before reporting anything.
- `published.toml` is copied by hand and dated. Prices change; the copy does
  not update itself. Three of its numbers are a stated multiplier applied to a
  stated price, and are marked `derived`.
- models.dev serves one built file with no commit to pin, so `--repeat` reads
  whatever it serves today.
- Twenty cases, 46 prices. This is a spot check of corners, not a full audit
  of any table.

## Licence

MIT. See [LICENSE](LICENSE).
