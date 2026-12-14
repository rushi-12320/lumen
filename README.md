# Lumen — LLM observability, evaluation & ops agent

A self-hosted, multi-project platform for teams running LLM features in production. It traces every
request, scores quality online, finds the cause of regressions with an ops agent, gates releases with
evaluations, and keeps a tamper-evident audit trail. Agents propose and people approve.

**No hosted LLM key is required by default.** Lumen's optional LLM jobs use Ollama and wait in an approval queue
until a named person approves them. The public demo uses sample responses unless its operator configures
`LUMEN_DEMO_LLM_URL`. When enabled, demo questions are redacted and sent to that Ollama endpoint; do not enter
secrets, and keep the endpoint private or protect it with HTTPS and a server-side bearer token.

## Try it, then connect an app in two lines

The public demo (`LUMEN_DEMO=sandbox`) opens on a landing page at `/` and the console at `/app`; a visitor's private copy
of the sample data is made only when they open `/app`. A self-hosted install opens straight on the console at `/`.

- **Try it** (first page of the console and of the public demo): chat with a support bot. By default it uses sample
  responses; the public demo can use an operator-configured Ollama model. Every answer becomes
  a real trace, so you see Lumen mask personal data, check the answer against the articles the bot used, and flag
  prompt injection. Three bot versions show what it catches (grounded, adds claims, leaks a synthetic contact).
  Configure `LUMEN_DEMO_LLM_URL` in the server environment to enable it; optionally set `LUMEN_DEMO_LLM_MODEL`,
  `LUMEN_DEMO_LLM_API_KEY` (Bearer token; HTTPS required), and `LUMEN_DEMO_LLM_PER_MIN` (default 6). Never expose
  endpoint credentials in browser code.
- **Python, two lines.** Every OpenAI, Anthropic and Google Gemini call (normal, async, streaming) is traced and checked;
  providers used through the `openai` package (Azure OpenAI, Groq, Together, DeepSeek, vLLM, Ollama) too:
  ```
  pip install http://127.0.0.1:8100/sdk/lumen_llm_sdk-0.3.0-py3-none-any.whl      # served by your Lumen
  ```
  ```python
  import lumen_sdk
  lumen_sdk.init(api_key="lmn_...", host="http://127.0.0.1:8100")
  ```
  `lumen_sdk.trace(...)` groups a request (retrieval + LLM call) into one trace; `@lumen_sdk.observe` turns a function
  into one. See `sdk/example_ollama.py` for a complete example with a local model.
- **Any language:** point an OpenTelemetry exporter at `/v1/otlp/v1/traces` with the header `x-lumen-key`. Lumen reads the
  GenAI conventions (`gen_ai.*`), OpenInference, OpenLLMetry and the Vercel AI SDK (protobuf or JSON).

## Two editions

- **Self-hosted** (default): one team, your server, nothing leaves your network. Run it as below.
- **Lumen Cloud** (`LUMEN_MODE=cloud`): the public service with a website, sign-up, organisations with a separate
  database each, roles, plans, Razorpay/Stripe billing, a public demo and an admin page; deployed on AWS Mumbai with
  our own GPU for approved LLM jobs. See [LAUNCH.md](LAUNCH.md) (customer journey, plans, costs, checklist) and
  [deploy/aws/DEPLOY-AWS.md](deploy/aws/DEPLOY-AWS.md) (step by step). Try it locally:
  `LUMEN_MODE=cloud LUMEN_DEMO=sandbox python -m lumen` then open http://127.0.0.1:8100 (emails go to `data/outbox/`).

## Run

```
pip install -r requirements.txt
python -m lumen                 # http://127.0.0.1:8100   (Windows: run.bat)
python -m pytest -q tests       # 42 tests incl. 18 Lumen Cloud flows, fake OpenAI / Anthropic / Gemini / Ollama servers and a
                                # real OpenTelemetry exporter (pip install openai anthropic google-genai opentelemetry-sdk
                                # opentelemetry-exporter-otlp-proto-http to run those; they are skipped otherwise)
```
First start seeds a demo project with 24 h of synthetic traffic and runs the ops agent once.
Delete `data/lumen.db` to start over. Type your name in **Signed in as**, because every decision is signed.

## What the demo shows

Prompt `rag_answer` v3 went to production 6 h ago. It passed the release gate, but on real traffic it adds
unsupported claims, so groundedness drops. At the same time `smart-model` latency spikes, one answer leaks PII,
and users try prompt injections. When the ops agent runs:

- **Monitor** – 4 of 6 alert rules breach (window vs baseline).
- **Investigator** – root causes are `prompt_version=3` for groundedness (first seen at the deploy time) and `model=smart-model` for latency.
- **Curator** – proposes adding 20 failing production traces to a regression dataset, so the golden set no longer misses this case.
- **Remediator** – proposes **rolling back rag_answer v3 → v2**, plus advisories for latency, PII and injection.
- **Critic** – checks evidence, that the target exists, and that v2 actually performed better.
- **Reporter** and **Auditor** – write a cited report (an optional local-LLM summary needs your permission and is number-checked), then verify the ledger and approvals.

Approve the rollback on **Approvals**. New traffic (`+20 live traces` on Traces) then uses v2 and groundedness recovers.
Your app picks up the change because it reads `lumen.get_prompt("rag_answer")`.

## Pieces

| | |
|---|---|
| Ingestion | `sdk/lumen_sdk.py` (stdlib only; `init()` traces OpenAI, Anthropic and Gemini calls by itself; `trace`/`span`, `@observe`, background batching, `get_prompt`), served as a pip wheel at `/sdk/`; `POST /v1/traces`; OpenTelemetry at `POST /v1/otlp/v1/traces` (`lumen/otlp.py`). All with an `X-Lumen-Key` project key (only a SHA-256 hash is stored) |
| Try it | `lumen/playground.py`: a sample bot by default, optionally backed by an operator-configured Ollama endpoint; answers go through normal ingestion and checks |
| Data protection | Email / phone / card (Luhn) / API key / IP redaction **before storage**; prompt-injection detection on inputs |
| Online evaluators | not_empty, json_valid, pii_leak, prompt_injection, refusal, toxicity, groundedness (RAG), latency_slo |
| Tracing explorer | Search language (`env:production release:1.3.0 tag:enterprise latency:>2 model:x failed:groundedness feedback:down scores.name:<0.5 -name:chat`), filter panel with counts, time histogram, preset and saved views, bulk send to review (`lumen/explore.py`). Filters for environment, release and tags. Trace view: Tree, **Timeline** (every step on one time axis) and **Agent graph** (the steps as a flow; repeated steps collapse into one node with a count), Preview / Checks / Scores / Comments / JSON, J/K to move between traces. Send `environment` and `release` with a trace to set them |
| Observations | Every step of every trace (LLM calls, retrievals, tools, agents) in one table with filters, sort by cost or latency (`lumen/observations.py`) |
| Export | CSV or JSON download of whatever the current filters show, for traces and observations (up to 10,000 rows) |
| Sessions & users | Conversations read as a chat; per-user usage, cost, problems and feedback (`lumen/feedback.py`) |
| Topics | What users ask about, grouped without an LLM, ranked by failure rate (`lumen/topics.py`) |
| Dashboards | Build charts from any metric (traces, latency p50/p95/p99, cost, tokens, errors, any check, any score) split by route, model, prompt version, user or status, over any Tracing search; save and share them (`lumen/dashboards.py`) |
| Evaluators | Your own rules (contains / avoids words, pattern, length, JSON keys, latency, cost) on the traces a search matches. Test on recent traffic first; once created, every new matching trace is scored (`lumen/custom_evals.py`) |
| Prompt playground | Edit a prompt, fill `{variables}`, run versions side by side, see the checks, latency and cost, save the winner as a new version (`lumen/promptlab.py`). Uses `LUMEN_DEMO_LLM_URL` (Ollama) when set, otherwise a sample model |
| Score configs | Numeric (with a range), categorical (labels with values) and boolean scores. Scores whose name matches a config are checked against it, from the console and from `POST /v1/scores` (`lumen/annotation.py`) |
| Annotation queues | Named queues of traces or whole sessions, each with its score configs and assignees; a one-item-at-a-time workspace with keys 1-9 and Ctrl+Enter; add items from Tracing or a trace |
| Score analytics | Distribution and trend of any score; compare two (e.g. people vs an evaluator): matched traces, agreement, Cohen's kappa, Pearson correlation, confusion matrix, biggest disagreements |
| Evaluate your model | Connect OpenAI, Anthropic or any OpenAI-compatible endpoint with your own API key (stored server-side, never shown again); upload test questions as CSV / JSON / JSONL (columns recognised by name); one click runs every question through the model, records each answer as a trace, scores it with the built-in checks and an LLM judge, and saves an experiment. On a public server only public https endpoints are allowed and at most 25 questions per run |
| Prompt playground with real models | Connected models appear in the playground's model list and answer for real, with real tokens, cost and latency |
| Comments | Notes on any trace for your team; personal data masked before storage |
| Scores & human review | People rate answers in a review queue; apps send feedback with `lumen_sdk.score(trace_id, "user_feedback", 1)` or `POST /v1/scores` |
| Monitoring | Dashboards by route / model / prompt version / segment, alert rules, incidents with root-cause tables |
| Evaluation | Datasets (JSONL/CSV or from traces), experiments (upload outputs, or generate with the local LLM after approval), A/B compare with bootstrap CI and sign test, LLM judge (local, approval-gated) |
| Release gate | Pass rate, no evaluator regression vs the production baseline, no PII, cost increase limit. `tools/lumen_gate.py` exits 1 in CI when it fails |
| Prompt registry | Versions and labels; promotion only with a passing gate and a named approver; rollbacks only after the Critic passes them |
| Guardrails | Default-deny policy engine, kill switch, rate limits, step budget, data-residency check. Red-team suite: 19 attacks |
| Audit | SHA-256 hash-chained ledger + Merkle root, tamper test, deterministic **replay** of every agent run |

## Local LLM (optional)

Install [Ollama](https://ollama.com), then run `ollama pull llama3.1`. In **Settings**, enable the local LLM (`http://localhost:11434`).
Use **Test connection**, which only lists the installed models. LLM judge and generation jobs then appear on **Approvals**.

## CI example

```
python tools/lumen_gate.py export --key lmn_... --dataset rag-golden > items.jsonl
# run your candidate on each item -> outputs.jsonl lines: {"item_id": "...", "output": "..."}
python tools/lumen_gate.py gate --key lmn_... --dataset rag-golden --name "PR-42" \
    --prompt-name rag_answer --prompt-version 5 --outputs outputs.jsonl
```

## Before production

Add SSO/RBAC (names are self-declared here), put HTTPS in front, move SQLite to Postgres for high volume,
and set your real model prices in Settings. The default prices are examples.

## Public demo

`LUMEN_DEMO=sandbox` turns a hosted instance into a working public demo: each visitor gets a private copy
(see `lumen/sandbox.py` and `render.yaml`).

## Put it live

- **Lumen Cloud on one small server, about ₹1,200 a month:** [deploy/single/GO-LIVE.md](deploy/single/GO-LIVE.md). One
  command installs it on an Ubuntu server: website, sign-up, the public demo, automatic HTTPS, daily backups (no GPU).
- **One team, self-hosted:** [deploy/DEPLOY.md](deploy/DEPLOY.md): Docker + Caddy with automatic HTTPS, a password on
  the web UI, key-protected SDK/CI endpoints, backups and updates.
- **Lumen Cloud with a GPU on AWS:** [deploy/aws/DEPLOY-AWS.md](deploy/aws/DEPLOY-AWS.md).
