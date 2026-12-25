# Table

Written by `llm-price-audit`. Do not edit by hand.

Bold means the cell differs from the first number column. `-` means no price or no
charge. In a tables record the numbers are prices: USD per million tokens, or per
1,000 calls for web_search. In a billed record they are USD for the units shown.

## tables: `records/2026-12-25T0551Z-tables.json`

| line | published | litellm | genai-prices | langfuse | models.dev |
| --- | --- | --- | --- | --- | --- |
| anthropic claude-haiku-5-5 standard short input | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 |
| anthropic claude-haiku-5-5 standard short output | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| anthropic claude-haiku-5-5 standard short cache_write_short | 0.125 | 0.125 | 0.125 | 0.125 | 0.125 |
| anthropic claude-haiku-5-5 standard short cache_read | 0.01 | 0.01 | 0.01 | 0.01 | 0.01 |
| anthropic claude-haiku-5-5 standard short cache_write_long | 0.2 | 0.2 | 0.2 | 0.2 | - |
| anthropic claude-haiku-5-5 standard long input | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| anthropic claude-haiku-5-5 standard long output | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |
| anthropic claude-haiku-5-5 standard long cache_write_short | 0.625 | 0.625 | 0.625 | 0.625 | 0.625 |
| anthropic claude-haiku-5-5 standard long cache_read | 0.05 | 0.05 | 0.05 | 0.05 | 0.05 |
| anthropic claude-haiku-5-5 batch short input | 0.05 | 0.05 | 0.05 | - | - |
| anthropic claude-haiku-5-5 batch short output | 0.25 | 0.25 | 0.25 | - | - |
| anthropic claude-haiku-5-5 batch short cache_write_short | 0.0625 | 0.0625 | 0.0625 | - | - |
| anthropic claude-sonnet-5-6 standard short input | 2 | 2 | 2 | 2 | 2 |
| anthropic claude-sonnet-5-6 standard short output | 10 | 10 | 10 | 10 | 10 |
| anthropic claude-sonnet-5-6 standard short cache_write_short | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |
| anthropic claude-sonnet-5-6 standard short cache_read | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 |
| anthropic claude-fable-5-2 standard short input | 8 | 8 | 8 | 8 | 8 |
| anthropic claude-fable-5-2 standard short output | 40 | 40 | 40 | 40 | 40 |
| anthropic claude-fable-5-2 standard short cache_write_short | 10 | 10 | 10 | 10 | 10 |
| anthropic claude-fable-5-2 standard short cache_read | 0.2 | 0.2 | 0.2 | 0.2 | 0.2 |
| anthropic claude-haiku-5-5 geo_us short input | 0.11 | 0.11 | - | - | - |
| anthropic claude-haiku-5-5 geo_us short output | 0.55 | 0.55 | - | - | - |
| anthropic claude-opus-5-5 fast short input | 8 | 8 | 8 | 8 | - |
| anthropic claude-opus-5-5 fast short output | 40 | 40 | 40 | 40 | - |
| anthropic claude-haiku-5-5 standard short web_search | 10 | 10 | 10 | - | - |
| openai gpt-6-luna standard short input | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 |
| openai gpt-6-luna standard short output | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| openai gpt-6-luna standard short cache_write_short | 0.125 | 0.125 | 0.125 | 0.125 | 0.125 |
| openai gpt-6-luna standard short cache_read | 0.01 | 0.01 | 0.01 | 0.01 | 0.01 |
| openai gpt-6-luna standard short cache_write_long | 0.25 | 0.25 | - | 0.25 | - |
| openai gpt-6.1-terra standard short input | 1 | 1 | 1 | 1 | 1 |
| openai gpt-6.1-terra standard short output | 5 | 5 | 5 | 5 | 5 |
| openai gpt-6.1-terra standard short cache_write_short | 1.25 | 1.25 | 1.25 | 1.25 | 1.25 |
| openai gpt-6.1-terra standard short cache_read | 0.05 | 0.05 | 0.05 | 0.05 | 0.05 |
| openai gpt-5.6-luna standard long input | 0.4 | 0.4 | 0.4 | 0.4 | 0.4 |
| openai gpt-5.6-luna standard long output | 1.8 | 1.8 | 1.8 | 1.8 | 1.8 |
| openai gpt-5.4-nano batch short input | 0.1 | 0.1 | 0.1 | - | - |
| openai gpt-5.4-nano batch short output | 0.625 | 0.625 | 0.625 | - | - |
| openai gpt-5.4-mini flex short input | 0.375 | 0.375 | 0.375 | 0.375 | - |
| openai gpt-5.4-mini flex short output | 2.25 | 2.25 | 2.25 | 2.25 | - |
| openai gpt-4.1-mini priority short input | 0.7 | 0.7 | 0.7 | 0.7 | - |
| openai gpt-4.1-mini priority short output | 2.8 | 2.8 | 2.8 | 2.8 | - |
| openai gpt-4o-mini standard short input | 0.15 | 0.15 | 0.15 | 0.15 | 0.15 |
| openai gpt-4o-mini standard short output | 0.6 | 0.6 | 0.6 | 0.6 | 0.6 |
| openai gpt-4o-mini standard short cache_read | 0.075 | 0.075 | 0.075 | 0.075 | 0.075 |
| openai gpt-6-luna standard short web_search | 10 | 10 | 10 | - | - |
