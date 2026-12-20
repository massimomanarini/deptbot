# ADR 0001 — LLM port: async, streaming, tool calling, structured output

Status: Accepted (2026-12-20)

## Context

Today the port is `chat(ChatRequest) -> LLMResponse`, synchronous.

- `ChatRequest.tools` and `LLMResponse.tool_calls` exist but nothing uses
  them, and `Message` cannot represent a tool result, so a tool loop cannot be
  written against the port as it stands.
- Structured output is "pass a dataclass type, get an instance back". Each
  provider must convert the dataclass to its own schema format and parse the
  result itself, so every adapter reimplements validation, differently.
- There is no streaming, no token usage, no error type and no timeout.
- `DESIGN.md` says streaming is "a gateway delivery concern". That is only
  half true. The gateway delivers the stream, but the tokens originate in a
  handler's LLM call, two layers below. If the handler and orchestrator
  interfaces cannot carry a stream, the gateway has nothing to deliver. The
  shape has to be decided before the gateway is built, even if the gateway
  comes later.

The gateway will be FastAPI, which is async. An LLM call is one to ten seconds
of waiting on the network, so a sync port means one blocked worker thread per
open conversation turn.

## Options

**A. Keep the sync port, run it in a thread pool, no streaming.** Smallest
change. Users of an LLM-backed department wait several seconds looking at a
spinner, and concurrency is bounded by the thread pool. Adding streaming
later means changing the port, the handler port and the orchestrator at once,
with more code depending on them.

**B. Async port with `chat()` plus an optional `stream()`.** One required
method for adapter authors. Streaming is a capability an adapter may add; the
core falls back to `chat()` and emits the whole answer as one chunk when it is
missing.

**C. Streaming-only port.** One method yielding events; `chat()` becomes a
core helper that collects them. Elegant, but it forces every adapter, the
mock and every test double to speak in events, including for triage, which is
never streamed.

## Decision

Option B.

```python
class LLMProvider(Protocol):
    async def chat(self, request: ChatRequest) -> LLMResponse: ...

class StreamingLLMProvider(LLMProvider, Protocol):      # optional capability
    def stream(self, request: ChatRequest) -> AsyncIterator[LLMEvent]: ...
```

`stream()` is not a second port: it is an optional method of the same one.
The core helper `stream_chat(llm, request)` uses it when present and otherwise
wraps `chat()`.

### Data model

```python
Message(role, content, tool_calls=[], tool_call_id=None)   # roles: system, user, assistant, tool
ToolCall(id, name, arguments: dict)
ChatRequest(messages, tools=None, tool_choice="auto", schema=None,
            temperature=0.0, max_tokens=None, timeout_s=30)
LLMResponse(content: str, tool_calls: list[ToolCall], usage: Usage, model: str)
Usage(input_tokens, output_tokens)
LLMEvent = TextDelta(text) | ToolCallEvent(ToolCall) | Done(LLMResponse)
LLMError(kind: "timeout" | "rate_limit" | "provider" | "invalid_output", retryable: bool)
```

### Structured output is validated by the core

`schema` becomes a Pydantic model class (see ADR 0006 for the dependency). The
adapter receives `schema.model_json_schema()`, uses the provider's native JSON
mode when it has one, and returns **text**. The core helper

```python
async def chat_structured(llm, request, schema) -> schema
```

parses and validates, retries once with the validation error appended, and
raises `LLMError(kind="invalid_output")` if it still fails. Adapters stay thin
and all providers behave the same way. The orchestrator maps an
`invalid_output` during triage to the low-confidence reply.

### Tool loop is a core helper

An adapter performs exactly one model call per `chat()`. The loop lives in the
core:

```python
async def run_tools(llm, request, tools: ToolSet, *, max_steps=4) -> LLMResponse
```

`ToolSet` executes calls, enforces permissions (ADR 0004) and validates
arguments against the tool's declared schema. `max_steps` bounds cost and
loops. Tool exceptions are returned to the model as an error result, never
raised into the turn.

### Streaming through the layers

- Only the final user-visible answer is streamed. Triage, slot extraction and
  query rewriting are never streamed.
- A handler returns either a complete reply or a reply stream. **Control
  signals are decided before the first chunk is released.** For an
  LLM-backed department that means: if the model's first event is a tool call
  to `transfer_to_triage`, the turn is a transfer; once the first text chunk
  has been emitted the handler is committed to answering and a later transfer
  call in the same turn is ignored. A chunk already shown to a user cannot be
  taken back, so this ordering is the rule that makes transfer and streaming
  compatible.
- The orchestrator exposes `handle()` returning a complete `TurnResult` and
  `stream()` yielding `Delta` events followed by one `Final(TurnResult)`.
  `handle()` is `stream()` collected. The session is committed when the
  stream ends; a client that disconnects mid-stream still gets the full
  assistant message recorded.

### Errors and limits

An `LLMError` never crashes a turn. The orchestrator replies with the
tenant's `texts.error` and leaves the session unchanged. Retries: one
automatic retry for `retryable` errors, inside the adapter. Every turn records
total usage so cost can be reported and capped per tenant (ADR 0008).

### First real adapter

One adapter for the OpenAI-compatible chat completions format, with a
configurable base URL. Several vendors and local servers accept that format,
so a single adapter gives the port its second and third implementations.
Exact compatibility of tool calling and JSON mode differs per vendor and must
be checked against the chosen vendor's current documentation when the adapter
is written. The production vendor must process data in the EU (project
owner's decision); which one is an open question.

## Consequences

- The orchestrator, handlers and tests become async. Tests use
  `pytest-asyncio`; the "run the suite with plain `python`" entry point goes
  away (ADR 0006, ADR 0007).
- `AGENTS.md` rule 7 changes: adapters no longer return schema instances.
- The mock LLM is replaced by a scripted test double (ADR 0007). The keyword
  mock that knows the demo tenant's department ids leaves the core.
- Adapters are small: one HTTP call, a message format mapping, an error
  mapping. That is the kind of task that can be delegated safely.

## Rejected

- **A provider-aggregation library as the port.** It would add a large
  dependency to save one small adapter, and its abstractions would become
  ours.
- **Letting handlers call provider SDKs directly for streaming.** It would
  bypass usage accounting, timeouts and the test double.
