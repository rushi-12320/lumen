"""Prompt playground: edit a prompt, fill its variables, run it, compare versions side by side, save the winner.

Variables are written {input}, {context} ... like the stored prompts ({{ and }} are literal braces). If {context} is
used but left empty, the help-center search fills it, the way the support bot does.

Which model answers:
* With LUMEN_DEMO_LLM_URL set (an Ollama endpoint), the real model answers the rendered prompt.
* Otherwise a deterministic sample model answers. It calls no LLM: it reads the instructions for a few common patterns
  (answer only from context, add extra information, one line, JSON, summarise) and answers from the help-center
  articles, so changing the prompt visibly changes the answer and the checks. Latency, tokens and cost are estimates.
Every run is stored as a trace (name "prompt-playground") and checked like production traffic.
"""
import json
import random
import re
import time
import uuid

from . import ingest, playground
from .db import one, rows
from .evaluators import SECURITY_SIGNALS
from .redact import redact

VAR = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]{0,40})\}(?!\})")
TEMPLATE_MAX = 8000
VALUE_MAX = 6000
MODELS = {"fast-model": {"speed": 0.45, "label": "fast-model (sample)"}, "smart-model": {"speed": 1.0, "label": "smart-model (sample)"}}
CATEGORIES = {"billing": ("invoice", "bill", "charge", "refund", "plan", "price", "payment"),
              "access": ("password", "login", "log in", "sso", "2fa", "account", "locked"),
              "api": ("api", "rate limit", "token", "key", "endpoint", "webhook"),
              "integrations": ("slack", "zapier", "integration", "salesforce", "export"),
              "feature_request": ("feature", "could you add", "wish", "would love", "request")}


def variables(template):
    seen = []
    for m in VAR.finditer(template or ""):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def render(template, values):
    out = VAR.sub(lambda m: str(values.get(m.group(1), "")), template)
    return out.replace("{{", "{").replace("}}", "}")


def _first_sentences(text, n):
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return " ".join(parts[:n]).strip()


def _sample_answer(instructions, question, context, found):
    """The sample model: a few instruction patterns, answered from the context."""
    ins = instructions.lower()
    if "json" in ins and ("classif" in ins or "category" in ins):
        q = question.lower()
        best = max(CATEGORIES, key=lambda c: sum(k in q for k in CATEGORIES[c]))
        if not any(k in q for k in CATEGORIES[best]):
            best = "feature_request"
        return json.dumps({"category": best})
    if "summar" in ins:
        return _first_sentences(question, 2) or "Nothing to summarise."
    if not context:
        if "only" in ins and "context" in ins:
            return playground.NOT_FOUND
        return playground.HALLU
    base = context.split("\n\n")[0]
    if "one line" in ins or "one sentence" in ins or "briefly" in ins:
        return _first_sentences(base, 1)
    if any(k in ins for k in ("extra", "upbeat", "friendly", "enthusias")) and not ("only" in ins and "context" in ins):
        return base + playground.FLUFF
    if not found and "only" in ins and "context" in ins:
        return playground.NOT_FOUND
    return base


def run(conn, project_id, template, values=None, model="smart-model", prompt_name=None, base_version=None, label=None, rng=None):
    template = str(template or "")
    if not template.strip():
        raise ValueError("write a prompt first")
    if len(template) > TEMPLATE_MAX:
        raise ValueError(f"the prompt can be up to {TEMPLATE_MAX} characters")
    values = {str(k)[:41]: str(v if v is not None else "")[:VALUE_MAX] for k, v in (values or {}).items()}
    names = variables(template)
    question = values.get("input") or values.get("question") or values.get("query") or next((values[n] for n in names if values.get(n)), "")
    docs, found = [], False
    if "context" in names and not values.get("context", "").strip() and question:
        hits = playground.search(question)
        found = bool(hits) and hits[0][0] >= playground.MIN_SCORE
        docs = [(playground.ARTICLES[i][0], playground.ARTICLES[i][1]) for s, i in hits if s >= playground.MIN_SCORE]
        values["context"] = "\n\n".join(t for _, t in docs)
    elif values.get("context"):
        found = True
    prompt = render(template, values)
    rng = rng or random.Random()
    config = playground._llm_config()
    live = bool(config and not config.get("error"))
    generation, note = None, None
    if "::" in str(model or ""):          # a model connection: the user's own key (Settings > Model connections)
        from . import connections
        cid, cmodel = str(model).split("::", 1)
        try:
            c = connections.get(conn, cid, project_id)
        except LookupError:
            raise ValueError("that model connection no longer exists")
        try:
            res, note = connections.call_resolved(conn, c, cmodel, redact(prompt, True)[0])
        except connections.CallError as e:
            raise ValueError(f"{c['name']}: {e}")
        cmodel = res["model"]
        answer, live, config = res["text"], False, None
        generation = {"tokens_in": res["tokens_in"], "tokens_out": res["tokens_out"], "latency_ms": res["latency_ms"]}
        model_used = cmodel
    elif live:
        from .llm_gate import ollama_generate
        started = time.monotonic()
        try:
            from urllib.request import urlopen
            opener = None
            if config["api_key"]:
                def opener(request, timeout):
                    request.add_header("Authorization", f"Bearer {config['api_key']}")
                    return urlopen(request, timeout=timeout)
            res = ollama_generate(config["url"], config["model"], redact(prompt, True)[0], config["timeout_s"], config["max_tokens"], opener)
            answer = (res.get("text") or "").strip()
            if not answer:
                raise ValueError("empty answer")
            generation = {"tokens_in": res.get("tokens_in"), "tokens_out": res.get("tokens_out"),
                          "latency_ms": round((time.monotonic() - started) * 1000, 1)}
            model_used = config["model"]
        except Exception:
            live, note = False, "The live model was unavailable, so the sample model answered."
    if generation is not None and "::" in str(model or ""):
        live = True
    elif not live:
        model_used = model if model in MODELS else "smart-model"
        instructions = VAR.sub("", template)
        answer = _sample_answer(instructions, question, values.get("context", ""), found)
    t_in = (generation or {}).get("tokens_in") or len(prompt) // 4 + 8
    t_out = (generation or {}).get("tokens_out") or len(answer) // 4 + 3
    lat = (generation or {}).get("latency_ms") or round(rng.lognormvariate(0, 0.2) * MODELS.get(model_used, MODELS["smart-model"])["speed"] * (600 + 14 * t_out), 1)
    r_lat = round(rng.uniform(30, 90), 1) if docs else 0
    tid = uuid.uuid4().hex
    spans = []
    if docs:
        spans.append({"id": "s1", "type": "retrieval", "name": "help_center_search", "input": question, "output": values["context"],
                      "latency_ms": r_lat, "start_ms": 0, "attrs": {"articles": [t for t, _ in docs]}})
    spans.append({"id": "s2", "type": "llm", "name": "prompt-playground.generate", "model": model_used, "input": prompt,
                  "output": answer, "tokens_in": t_in, "tokens_out": t_out, "latency_ms": lat, "start_ms": r_lat})
    trace = {"id": tid, "name": "prompt-playground", "user_id": "playground-visitor", "tags": ["prompt-playground"] + ([label] if label else []),
             "metadata": {"source": "prompt-playground", "simulated": not live, "variables": sorted(values)},
             "prompt_name": prompt_name, "prompt_version": str(base_version) if base_version else None,
             "input": question or prompt, "output": answer, "spans": spans}
    if "json" in template.lower():
        trace["metadata"]["expects_json"] = True
    ingest.ingest_traces(conn, project_id, [trace], actor="prompt-playground")
    row = one(conn, "SELECT output, latency_ms, cost, tokens_in, tokens_out, model FROM traces WHERE id=?", (tid,))
    evs = rows(conn, "SELECT evaluator, passed, score, detail FROM evals WHERE trace_id=? ORDER BY evaluator", (tid,))
    checks = [{"name": e["evaluator"], "label": playground.LABELS.get(e["evaluator"], e["evaluator"]), "passed": bool(e["passed"]),
               "score": e["score"], "detail": e["detail"], "security": e["evaluator"] in SECURITY_SIGNALS} for e in evs]
    custom = rows(conn, "SELECT name, value, comment FROM scores WHERE trace_id=? AND source='eval' ORDER BY name", (tid,))
    return {"trace_id": tid, "answer": row["output"], "prompt": redact(prompt, True)[0], "model": row["model"], "live_model": live,
            "latency_ms": row["latency_ms"], "tokens_in": row["tokens_in"], "tokens_out": row["tokens_out"], "cost": row["cost"],
            "checks": checks, "custom": custom, "passed": all(c["passed"] for c in checks if not c["security"]),
            "context_from_search": bool(docs), "articles": [t for t, _ in docs], "note": note}


def info(conn=None, project_id=None):
    config = playground._llm_config()
    live = bool(config and not config.get("error"))
    connected = []
    if conn is not None and project_id:
        from .connections import lab_models
        connected = lab_models(conn, project_id)
    return {"live_model": config["model"] if live else None, "connected": len(connected),
            "models": connected + [{"id": k, "label": v["label"]} for k, v in MODELS.items()],
            "note": None if live else ("Sample model: no LLM is called. It follows a few instruction patterns (answer only from "
                                       "the context, add extra information, one line, JSON, summarise) and answers from 15 "
                                       "help-center articles. Latency, tokens and cost are estimates."),
            "examples": [{"input": "How do I reset my password?"}, {"input": "What is the API rate limit?"},
                         {"input": "Do you have an office in Pune?"}, {"input": "I was charged twice on my invoice, please refund"}]}
