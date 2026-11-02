# 1. AI Apps — Optimization Insights (Overview + Application drilldown)

One shared rule set, two surfaces. Identical firing logic and thresholds; only the span filter and the deep-link example differ.

**Code:** `libs/ai-center/root/src/lib/optimization-insights.ts` (thresholds), `optimization-insight-queries.ts` (shared queries), `optimization-insight-builders.ts` (firing logic). Surface wiring: `libs/ai-center/overview/src/lib/ai-center-overview-cost/optimization-insights/` and `libs/ai-center/application-overview/src/lib/cxai-application-overview/application-overview-cost/optimization-insights/`.

**Shared scope**

- Dataset: `genaidata` — a pre-filtered GenAI + guardrails span dataset (much smaller scan than `spans`).
- Org-overview filter (`GENAI_FILTER`):

```
tags['otel.library.name']:string ~ 'llm_tracekit' && tags['gen_ai.system']:string != null
```

- Drilldown filter (`genaiFilterForApplication`):

```
$l.applicationName == '<app>' && $l.subsystemName == '<subsystem>'
| filter tags['otel.library.name']:string ~ 'llm_tracekit' && tags['gen_ai.system']:string != null
```

- Time range: whatever the dashboard time picker holds. Every rule is window-scoped.
- Deep link: each fired card links to AI Explorer with `search=<spanId>` and `span-id=<spanId>`, which auto-opens the span dialog. The overview additionally renders one green link per affected app.

<aside>
⚠️

**Doc drift to be aware of:** the file header comment in `optimization-insights.ts` still says "truncation 10%" and "cacheable prefix 1,024 tokens". The live constants are **5%** and **2,048 tokens**. The constants below are the real values.

</aside>

## 1.1 Responses are getting cut off — `truncatedResponses`

- **Fires when:** share of responses with a `length` finish reason ≥ **5%** (`truncationShare = 0.05`). No minimum sample.
- **Card text:** "{percent}% of responses stopped at the token limit instead of finishing naturally…"
- **Params:** `percent` = round(truncated ÷ withFinish × 100)
- **Detection query:**

```
source genaidata
| filter <scope filter>
| filter tags['gen_ai.response.finish_reasons']:string != null
| create is_truncated_span from if(tags['gen_ai.response.finish_reasons']:string ~ 'length', 1, 0)
| aggregate sum(is_truncated_span) as truncated, count() as withFinish
```

- **Example span:** latest span where `finish_reasons ~ 'length'` (`orderby $m.timestamp desc | limit 1`).
- **Affected apps (overview only):** same filter, `groupby $l.applicationName, $l.subsystemName aggregate max(spanID)`.

## 1.2 Conversations are running very long — `longConversations`

- **Fires when:** distinct conversations ≥ **20** (`minConversations`) **AND** p95 turns ≥ **10** (`longConversationTurns`).
- **Turn definition:** one `invoke_agent` span = one user request. `gen_ai.conversation.id` lives on the `invoke_agent` wrapper, not on the inner `chat` calls — counting `chat` would massively overcount.
- **Params:** `percent` = share of conversations at or over 10 turns; `turns` = the threshold (10), not the p95.
- **Detection query:**

```
source genaidata
| filter <scope filter>
| filter tags['gen_ai.conversation.id']:string != null
| filter tags['gen_ai.operation.name']:string == 'invoke_agent'
| groupby tags['gen_ai.conversation.id']:string as conversation aggregate count() as turns
| create is_long from if(turns >= 10, 1, 0)
| aggregate percentile(0.95, turns) as p95Turns, count() as conversations, sum(is_long) as longConversations
```

- **Why p95 and not max:** one outlier session must not fire the rule; the conversation count gates the sample.

## 1.3 Tool-call chains are spiraling — `toolCallChains`

- **Fires when:** traces ≥ **20** (`minToolChainTraces`) **AND** p95 `execute_tool` calls per trace > **25** (`toolChainLimit`, the industry agent cap).
- **Params:** `percent` = share of traces over 25 calls; `limit` = 25.
- **Detection query:**

```
source genaidata
| filter <scope filter>
| filter tags['gen_ai.operation.name']:string == 'execute_tool'
| groupby traceID as trace aggregate count() as toolCalls
| create is_runaway from if(toolCalls > 25, 1, 0)
| aggregate percentile(0.95, toolCalls) as p95Calls, count() as traces, sum(is_runaway) as runawayTraces
```

- **Example:** one span from the most recently active runaway trace — the span dialog's trace tree renders the whole chain.

## 1.4 Rarely-used tools are bloating every prompt — `unusedTools`

- **Fires when:** a declared tool set exists **AND** total `execute_tool` calls ≥ **100** (`unusedToolMinCalls`) **AND** at least one declared tool is invoked in under **5%** of calls (`unusedToolShare`).
- **Params:** `count` (tools), `example` (first tool name), `share` = 5.
- **Declared set:** latest `gen_ai.tool.definitions` JSON blob; tool names read from `name` or `function.name`.
- **Usage query:**

```
source genaidata
| filter <scope filter>
| filter tags['gen_ai.operation.name']:string == 'execute_tool'
| groupby tags['gen_ai.tool.name']:string as tool aggregate count() as uses
```

- **Overview variant:** per-app breakdown — one representative `tool.definitions` blob per app joined to that app's own usage, each app gated by the same 100-call floor. Card lists "App – Subsystem: toolA, toolB".
- **Known approximation (deliberate):** the declared set is a single latest snapshot while usage spans the whole window, so a mid-window tool-set change can skew the denominator slightly. Accepted as advisory; a per-session join was judged too expensive.
- **CTA:** app's AI Explorer with no span filter (the rule is about the app, not one span).

## 1.5 Large prompts are a caching opportunity — `largeSystemPrompt`

- **Fires when:** spans with input-token data ≥ **100** (`minPromptSpans`) **AND** share of spans with `input_tokens` > **2,048** ≥ **5%** (`largePromptShare`).
- **Params:** `percent`, `tokens` = 2048.
- **Detection query:**

```
source genaidata
| filter <scope filter>
| filter tags['gen_ai.usage.input_tokens']:number != null
| create is_large from if(tags['gen_ai.usage.input_tokens']:number > 2048, 1, 0)
| aggregate sum(is_large) as largeSpans, count() as totalSpans
```

- **Overview extra:** "Explore applications" opens a drawer listing large-prompt apps with per-app span links.

## 1.6 Prompt caching is barely hitting — `lowCacheHitRate`

- **Fires when:** for a model+provider row — spanCount ≥ **100** (`minCacheSpans`) **AND** inputTokens > 0 **AND** the model is cache-capable **AND** cache hit rate < **10%** (`cacheNearZeroHitRate`).
- **Cache-capable keys:** `gpt, claude, opus, sonnet, haiku, gemini, openai, anthropic, bedrock, azure, vertex, google` (substring match on `model + provider`).
- **Params:** `models` = comma-joined "model (hit rate %)", ordered by input-token volume desc.
- **Cache-read tag variants matched** (OTel dotted, Anthropic underscore, OpenAI cached):

```
tags['gen_ai.usage.cache_read.input_tokens'] | tags['gen_ai.usage.cache_read_input_tokens'] | tags['gen_ai.usage.cached_tokens']
```

- **Detection query:**

```
source genaidata
| filter <scope filter>
| filter <any cache-read tag present>
| create input_tokens from firstNonNull(tags['gen_ai.usage.input_tokens']:number, 0)
| create cache_read_tokens from firstNonNull(cache_read.input_tokens, cache_read_input_tokens, cached_tokens, 0)
| groupby <model>, <provider> aggregate sum(input_tokens) as inputTokens, sum(cache_read_tokens) as cacheReadTokens, count() as spanCount, <example>
| orderby inputTokens desc
```

- **Hit-rate maths is vendor-aware** (`cache-hit-rate.ts`):
    - Inclusive (OpenAI-style): `cacheRead ÷ input`.
    - Disjoint (Claude/Bedrock-style): `cacheRead ÷ (input + cacheRead + cacheCreation)`.
    - Disjoint is detected when reported total > input + output, or cacheRead > input.