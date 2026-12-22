# Phase 7 — Optional local language assistance

## Architecture

Narrative → numbered source clauses → field/source-ID JSON from local Ollama + independent deterministic field parser →
editable draft, missing/ambiguous states and evidence → explicit user source
attestation → unchanged Phase 6 AssessmentCreate and persisted-order cutoff check →
frozen predictive ML → stored assessment → optional language presentation plan →
deterministic executive report with exact numerical values and all limitations.

Direct structured entry bypasses the LLM and uses precisely the same review and
assessment APIs. No LLM creates an order, changes a score, chooses a risk threshold,
attests evidence, calls a tool or writes a record. No additional model training,
RAG, embeddings, online LLM provider, database migration or ML dependency change.
The limited validated outcome remains conditional first ERP receipt after 30 days
within the selected observed-within-90-days cohort; not overall procurement risk,
physical delivery, contractual delay, cost, defects, breach or supplier reliability.

## Local model

Initial candidate: installed llama3.2:3b (2 GB model file, not a total RAM estimate).
Ollama binds locally at 127.0.0.1:11434; the adapter will not follow redirects or
use proxy environment settings. Ollama itself must be configured with cloud
disabled and restarted. Use local trusted tags only: llama3.2:1b, llama3.2:3b,
qwen2.5:1.5b, qwen2.5:3b, mistral:7b. No forced model pulls. Benchmark installed
tags, not hypothetical model quality. Use the smallest passing **tested** model,
not a claim about all models. The benchmark is synthetic and exploratory, not a
production security/quality approval. The launch script defaults to disabled; the
operator explicitly enables experimental model assistance after review.

The client uses bounded JSON responses, Pydantic schema, strict duplicate-key
and non-finite rejection, a single inference semaphore, capped input/output,
temperature zero and a fixed seed (not a reproducibility guarantee). It does not
log prompts, model prose or raw errors. Ollama is a separately trusted local
service; disable debug logs, cloud access and external listening. No API tokens,
tenant IDs, or database credentials go into model payloads. Narrative itself may
be sensitive: use synthetic examples for tests and keep your data local.

## Phase 7B — Source references rather than generated quotations

The original Llama pilot on Windows produced valid JSON but accepted evidence for
only 2/38 provided fields. The user chose to keep the installed llama3.2:3b and
improve the protocol rather than pull another candidate. Version
`source_reference_v2` supplies up to 64 numbered exact narrative clauses, without
parser-derived labels, proposed values, or benchmark answers. It asks for a
bounded JSON list of field + integer source IDs, with a field glossary and two
generic examples. The model never supplies a value or quote to be trusted.

Python independently parses both the selected source and the original narrative.
Only matching exact source candidates, or a uniquely anchored complete clause
with an allowed verbose connector, contribute evidence. Contradictions are not
resolved, invalid ranges/currency and out-of-catalog references are rejected,
and duplicate selections are counted. Full narrative parsing remains the
fallback. Model selections are never authoritative evidence of real ERP history.
The API draft exposes original source text and aggregate rejection reason counts,
not raw model output. Inputs remain private and unlogged by this application.
At most 64 source clauses are offered to the LLM; other text remains subject to
the deterministic fallback. Full model recall for arbitrary prose is not claimed.

The 19 known-answer benchmark cases and all qualification thresholds are
unchanged. The report now records the evidence protocol and per-case evidence
coverage plus aggregate rejection reasons. The model task has changed from
verbatim copying to clause classification; the measured portion of explicit
fields corroborated by verified model-selected evidence is still reported, but
the two protocol runs do not measure identical LLM-alone skills. This change
does not constitute model qualification. The executive report planner already
passed, so its rendering and all numeric/limitation safeguards are unchanged.
The test suite uses mocked local responses; the actual Llama runtime and latency
must be measured again on the user's Windows laptop.

## API

All paths below are under /api/v1/language. Existing Phase 6 routes remain
unchanged. Writer = analyst or administrator. Reviewer may view summaries only.

| Endpoint | Role | Result |
| --- | --- | --- |
| GET /status | authenticated | Local candidate status, always experimental |
| POST /extract | writer | `{"narrative":"...","order_id":"UUID"}` (order optional); field-by-field draft; no scoring/write |
| POST /review | writer | Exact Phase 6 AssessmentCreate schema, validates order ownership, cutoff, profile and explicit attestation |
| POST /assessments/{id}/summary | authenticated | `{"style":"executive"}`; reads tenant-owned saved result only, not client-provided scores |

POST /api/v1/assessments remains the only assessment-creation route. Both review
and creation check the selected order and the original 12-field profile. A draft
is not provenance. Missing values and explicit nulls differ; ambiguous or invalid
fields need explicit correction. Rates in unqualified whole-number percentages
are rejected (25% or 0.25 are accepted), dates are ISO only, and currency amounts
are not features and are never converted. The parser supports English explicit
labels, exact field names, and limited natural paraphrases; arbitrary English,
multilingual descriptions, fuzzy category mappings, negation, and all possible
contradictions are not guaranteed. Inspect every draft and verify source records.

Reports render numerical estimates directly from the stored result, with the exact
condition, reference/contributions when available, approved review actions and all
limitations/unavailable dimensions. The language model can select an ordering
plan, not write free-form factual claims; unsupported/incomplete plans or any
outage yield the deterministic report. Distinguish report source from prediction
source. No fake confidence intervals, risk bands, or causal assertions.

## Workbench

GET /language-workbench serves a transitional local browser workbench. Sign in,
select an existing purchase-order item, enter a narrative or complete the form by
hand, review and attest, validate, create an ML assessment, read the report.
Bearer token exists only in page memory. No localStorage, no prompt persistence,
no client-provided report claims. User sign-out revokes session via Phase 6.
The first 100 orders are shown; use existing API to register a supplier/order if
none exists. This is not the complete Phase 8 dashboard or production interface.

## Benchmark and verification

Use the Windows guide. Benchmark outputs aggregate known-answer field accuracy,
fabrication count, validation cases, accepted/rejected responses, report-plan
fidelity, system-wide memory samples, latency, installed model digest/size,
and the smallest tested passing candidate. Includes a deterministic baseline and
a deliberately verbose explicit-evidence case. Thresholds: >=99% field match,
zero wrong provided fields, all validation cases, all Ollama calls valid, at least 80% explicit correct fields corroborated by model evidence,
verbose case exact, report plan exact, p95 <=60s and >=2 GiB minimum available
system RAM. Qualification is a preliminary local pilot and must be interpreted
in context; the comparison is not a representative real procurement corpus.
No direct GPU memory attribution. An outage, malformed response or a failed
gate never disables structured entry or deterministic summaries.

`python -m src.procurement_language.verify --real-model` creates an isolated
disposable PostgreSQL database, applies the existing migrations, runs prior
receipt/enterprise tests and Phase 7 tests including exact real-model parity,
then removes the disposable database. It does not alter application data.
Share only phase7_report.json and phase7_benchmark_report.json; no credentials,
private data, workbench screenshots with real data, or raw narratives.

## Official references

- Ollama structured outputs: https://docs.ollama.com/capabilities/structured-outputs
- Ollama chat API: https://docs.ollama.com/api/chat
- Ollama FAQ (local/cloud controls): https://docs.ollama.com/faq
- Installed model tag information: https://ollama.com/library/llama3.2:3b
- Optional alternative: https://ollama.com/library/qwen2.5:3b
