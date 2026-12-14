"""Bring your own model: model connections, dataset upload, and one-click model runs.

* A connection is a provider (OpenAI, Anthropic, or any OpenAI-compatible endpoint such as Groq, Together, OpenRouter,
  Mistral, vLLM or Ollama), the user's own API key and a default model. The key is stored in the project database, is
  never sent back to the browser (only its last 4 characters) and never written to the audit ledger.
* A model run sends every item of a dataset through the connected model with a prompt template, stores each answer
  as a trace (so it shows in Tracing with real tokens, cost and latency), scores the answers with the built-in
  evaluators, optionally asks the same model to judge each answer (LLM-as-a-judge), and saves it all as an experiment.
* On a public server (hosted demo or Lumen Cloud) a custom endpoint must be https and resolve to a public address, and
  redirects are not followed, so a visitor cannot make the server call its own private network.
"""
import contextvars
import csv
import io
import ipaddress
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

from . import evals, evaluators, events, ingest, ledger, sandbox
from .db import jl, now_iso, one, rows, tx

PROVIDERS = {
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "models": ["gpt-4o-mini", "gpt-4o"]},
    "anthropic": {"label": "Anthropic (Claude)", "base_url": "https://api.anthropic.com",
                  "models": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]},
    "groq": {"label": "Groq (free tier)", "base_url": "https://api.groq.com/openai/v1",
             "models": []},   # chosen from the key's live model list (Groq retires model names often)
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "models": []},
    "gemini": {"label": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "models": []},
    "openai_compatible": {"label": "Other OpenAI-compatible endpoint (Together, Mistral, vLLM, Ollama…)",
                          "base_url": "", "models": []},
}
PRESET_BY_HOST = {"api.groq.com": "groq", "openrouter.ai": "openrouter", "generativelanguage.googleapis.com": "gemini",
                  "api.anthropic.com": "anthropic", "api.openai.com": "openai"}
PRESET_BY_KEY = (("gsk_", "groq"), ("sk-or-", "openrouter"), ("sk-ant-", "anthropic"), ("AIza", "gemini"))


def guess_provider(provider, api_key, base_url):
    """Fix the common mix-up: a Groq/OpenRouter/Gemini key or URL saved under 'OpenAI' (or the reverse)."""
    host = (urlparse(normalize_url(base_url)).hostname or "").lower() if (base_url or "").strip() else ""
    by_host = PRESET_BY_HOST.get(host)
    by_key = next((p for pre, p in PRESET_BY_KEY if (api_key or "").startswith(pre)), None)
    if by_host and by_host != provider and provider in ("openai", "openai_compatible", *PRESET_BY_HOST.values()):
        return by_host
    if by_key and provider in ("openai", "openai_compatible") and not (host and not by_host):
        return by_key
    if host and not by_host and provider == "openai":
        return "openai_compatible"
    return provider
ANTHROPIC_VERSION = "2023-06-01"
TIMEOUT_S = 60
MAX_CONNECTIONS = 20
MAX_UPLOAD_CHARS = 2_000_000
MAX_UPLOAD_ROWS = 5000
WORKERS = 4
DEFAULT_SYSTEM = ("You are a helpful assistant. Answer the user's question clearly and briefly. "
                  "When context is given, answer only from the context and say so if the answer is not in it.")
DEFAULT_TEMPLATE = "{{input}}"
INPUT_COLS = ("input", "question", "prompt", "query", "user_input", "user", "text", "message")
EXPECTED_COLS = ("expected", "expected_answer", "expected_output", "expected_response", "answer", "correct_answer",
                 "reference_answer", "ideal_answer", "ground_truth", "groundtruth", "reference", "ideal", "gold", "target",
                 "label", "output")
CONTEXT_COLS = ("context", "contexts", "document", "documents", "passage", "source", "knowledge")


class CallError(Exception):
    model_missing = False   # the provider says the model does not exist or was retired


def public_server():
    """True when strangers can use this server: then calls may only go to public https endpoints."""
    from . import cloud
    return sandbox.ENABLED or cloud.ENABLED


# ------------------------------------------------------------------ URL safety
KNOWN_BASES = {  # host -> API base path, used when someone pastes just the site address
    "api.groq.com": "/openai/v1", "openrouter.ai": "/api/v1", "api.together.xyz": "/v1", "api.mistral.ai": "/v1",
    "api.openai.com": "/v1", "api.deepseek.com": "/v1", "api.fireworks.ai": "/inference/v1",
    "generativelanguage.googleapis.com": "/v1beta/openai",
}
_SUFFIX = re.compile(r"(/chat/completions|/completions|/chat|/responses|/models|/embeddings)+$", re.I)


def normalize_url(url):
    """People paste the full request URL (…/v1/chat/completions), half of it (…/v1/chat) or just the site
    (https://api.groq.com). Reduce every form to the API base that /chat/completions is added to."""
    url = (url or "").strip().split("?")[0].split("#")[0].rstrip("/")
    try:
        u = urlparse(url)
    except ValueError:
        return url
    path = _SUFFIX.sub("", u.path.rstrip("/")).rstrip("/")
    if not path:   # just the site: the provider's known base, else the usual /v1 (Ollama, vLLM, LM Studio…)
        path = KNOWN_BASES.get((u.hostname or "").lower(), "/v1")
    return u._replace(path=path, query="", fragment="").geturl()


def check_url(url, public=None):
    url = normalize_url(url)
    public = public_server() if public is None else public
    try:
        u = urlparse(url)
    except ValueError:
        raise ValueError("invalid URL")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("the endpoint must be an http(s) URL, e.g. https://api.groq.com/openai/v1")
    if u.username or u.password:
        raise ValueError("put the key in the API key field, not in the URL")
    if not public:
        return url.rstrip("/")
    if u.scheme != "https":
        raise ValueError("on this hosted server the endpoint must use https")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise ValueError(f"cannot resolve {u.hostname}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError(f"{u.hostname} points to a private or reserved address; on this hosted server only public "
                             "endpoints are allowed (run Lumen yourself to use a local model)")
    return url.rstrip("/")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _post(url, headers, body, timeout):
    return _request(url, headers, body, timeout, "POST")


def _request(url, headers, body, timeout, method):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json", "User-Agent": "lumen", **headers})
    try:
        with _opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8", "replace"))
            err = j.get("error") if isinstance(j, dict) else None
            msg = err.get("message") if isinstance(err, dict) else (err if isinstance(err, str) else j.get("message"))
        except Exception:
            msg = None
        hint = {401: "the API key was rejected", 403: "the key has no access to this model", 404: "unknown model or endpoint",
                429: "rate limited or out of credit"}.get(e.code, "")
        err = CallError(f"HTTP {e.code}{': ' + hint if hint else ''}{' - ' + str(msg)[:300] if msg else ''}")
        low = (str(msg) or "").lower()
        err.model_missing = e.code in (400, 404) and "model" in low and any(
            w in low for w in ("does not exist", "not found", "decommission", "no longer", "not supported", "invalid model",
                               "unknown model", "not available", "deprecated"))
        raise err
    except (urllib.error.URLError, OSError) as e:
        raise CallError(f"could not reach the endpoint: {getattr(e, 'reason', e)}")
    except ValueError:
        raise CallError("the endpoint did not answer with JSON")


# ------------------------------------------------------------------ connections
def _mask(c):
    k = c.get("api_key") or ""
    return {"id": c["id"], "name": c["name"], "provider": c["provider"], "provider_label": PROVIDERS[c["provider"]]["label"].split(" (")[0].replace(" endpoint", ""),
            "base_url": c["base_url"], "default_model": c["default_model"], "key_hint": f"…{k[-4:]}" if len(k) >= 8 else ("set" if k else "none"),
            "models": PROVIDERS[c["provider"]]["models"], "created_at": c["created_at"], "created_by": c["created_by"]}


def listing(conn, project_id):
    return [_mask(c) for c in rows(conn, "SELECT * FROM llm_connections WHERE project_id=? ORDER BY created_at", (project_id,))]


def get(conn, cid, project_id=None):
    c = one(conn, "SELECT * FROM llm_connections WHERE id=?" + (" AND project_id=?" if project_id else ""),
            (cid, project_id) if project_id else (cid,))
    if not c:
        raise LookupError("model connection not found")
    return c


def create(conn, project_id, name, provider, api_key, default_model, base_url, by):
    name, api_key, default_model = (name or "").strip()[:60], (api_key or "").strip(), (default_model or "").strip()[:100]
    if provider not in PROVIDERS:
        raise ValueError("choose a provider")
    chosen, provider = provider, guess_provider(provider, api_key, base_url)
    if provider != chosen and default_model in PROVIDERS[chosen]["models"]:
        default_model = ""            # e.g. gpt-4o-mini was left over from 'OpenAI'
    if not name:
        raise ValueError("give the connection a name")
    if provider != "openai_compatible" and not api_key:
        raise ValueError("paste your API key")
    if len(api_key) > 500 or any(ch.isspace() for ch in api_key):
        raise ValueError("that does not look like an API key")
    url = PROVIDERS[provider]["base_url"] if provider != "openai_compatible" else check_url((base_url or "").strip())
    if one(conn, "SELECT COUNT(*) n FROM llm_connections WHERE project_id=?", (project_id,))["n"] >= MAX_CONNECTIONS:
        raise ValueError(f"at most {MAX_CONNECTIONS} connections per project")
    if one(conn, "SELECT 1 x FROM llm_connections WHERE project_id=? AND name=?", (project_id, name)):
        raise ValueError("a connection with that name exists")
    # Ask the provider which models this key can use: model names get retired and renamed, so a typed or suggested
    # name may no longer exist. Listing is best effort - Test and Run still report a wrong key or model.
    note, ids = None, []
    try:
        ids = list_models({"provider": provider, "base_url": url, "api_key": api_key}, timeout=10)
    except (CallError, ValueError):
        pass
    if not default_model:   # the provider's suggested default, when this key has it
        default_model = next((m for m in PROVIDERS[provider]["models"] if not ids or m in ids), "")
    if ids and default_model not in ids:
        new = pick_model(ids, default_model or None)
        if default_model:
            note = f"{default_model} is not offered for this key; using {new}. You can choose another model in the Run step."
        default_model = new
    if not default_model:
        default_model = (PROVIDERS[provider]["models"] or [""])[0]
    if not default_model:
        raise ValueError(f"type the model name for {PROVIDERS[provider]['label']} (copy it from the provider's models page)")
    cid = "LLM-" + uuid.uuid4().hex[:8].upper()
    with tx(conn):
        conn.execute("INSERT INTO llm_connections VALUES(?,?,?,?,?,?,?,?,?)",
                     (cid, project_id, name, provider, url, api_key, default_model, now_iso(), by))
        ledger.append(conn, "LLM_CONNECTION_ADDED", f"human:{by}", cid, {"project": project_id, "provider": provider,
                                                                         "endpoint": url, "model": default_model})
    out = _mask(get(conn, cid))
    out["note"], out["models_available"] = note, len(ids)
    return out

def delete(conn, cid, by):
    c = get(conn, cid)
    with tx(conn):
        conn.execute("DELETE FROM llm_connections WHERE id=?", (cid,))
        ledger.append(conn, "LLM_CONNECTION_REMOVED", f"human:{by}", cid, {"project": c["project_id"]})
    return {"ok": True}


def call(c, model, user, system=None, max_tokens=1024, temperature=None, timeout=TIMEOUT_S):
    """One chat completion. Returns {text, tokens_in, tokens_out, latency_ms}; raises CallError."""
    model = (model or c["default_model"] or "").strip()
    started = time.monotonic()
    if c["provider"] == "anthropic":
        body = {"model": model, "max_tokens": int(max_tokens), "messages": [{"role": "user", "content": user}]}
        if system:
            body["system"] = system
        j = _post(c["base_url"].rstrip("/") + "/v1/messages",
                  {"x-api-key": c["api_key"], "anthropic-version": ANTHROPIC_VERSION}, body, timeout)
        if j.get("stop_reason") == "refusal":
            raise CallError("the model declined to answer")
        text = "".join(b.get("text", "") for b in j.get("content") or [] if isinstance(b, dict) and b.get("type") == "text")
        u = j.get("usage") or {}
        tin, tout = u.get("input_tokens"), u.get("output_tokens")
    else:
        url = c["base_url"] if c["provider"] == "openai" else check_url(c["base_url"])
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
        body = {"model": model, "messages": msgs}
        body["max_completion_tokens" if c["provider"] == "openai" else "max_tokens"] = int(max_tokens)
        if temperature is not None:
            body["temperature"] = float(temperature)
        headers = {"Authorization": f"Bearer {c['api_key']}"} if c["api_key"] else {}
        j = _post(url.rstrip("/") + "/chat/completions", headers, body, timeout)
        ch = (j.get("choices") or [{}])[0] or {}
        content = (ch.get("message") or {}).get("content")
        text = content if isinstance(content, str) else "".join(p.get("text", "") for p in content or [] if isinstance(p, dict))
        u = j.get("usage") or {}
        tin, tout = u.get("prompt_tokens"), u.get("completion_tokens")
    return {"text": (text or "").strip(), "tokens_in": tin, "tokens_out": tout, "model": model,
            "latency_ms": round((time.monotonic() - started) * 1000, 1)}


NOT_CHAT = ("whisper", "tts", "embed", "guard", "moderation", "dall-e", "image", "audio", "transcribe", "rerank",
            "playai", "speech", "realtime", "search", "computer-use", "orpheus", "safeguard")
PREFER = ("instant", "mini", "flash", "haiku", "8b", "small", "lite", "scout")


def list_models(c, timeout=15):
    """The chat models this key can use, as the provider lists them (GET /models)."""
    if c["provider"] == "anthropic":
        j = _request(c["base_url"].rstrip("/") + "/v1/models?limit=100",
                     {"x-api-key": c["api_key"], "anthropic-version": ANTHROPIC_VERSION}, None, timeout, "GET")
    else:
        url = c["base_url"] if c["provider"] == "openai" else check_url(c["base_url"])
        j = _request(url.rstrip("/") + "/models", {"Authorization": f"Bearer {c['api_key']}"} if c["api_key"] else {},
                     None, timeout, "GET")
    data = j.get("data") if isinstance(j, dict) else j
    ids = []
    for m in data or []:
        mid = (m.get("id") or m.get("name") or "") if isinstance(m, dict) else str(m)
        mid = mid.split("models/", 1)[-1] if mid.startswith("models/") else mid
        if mid and not any(w in mid.lower() for w in NOT_CHAT) and (not isinstance(m, dict) or m.get("active", True) is not False):
            ids.append(mid)
    return sorted(dict.fromkeys(ids))


def pick_model(ids, wanted=None):
    """`wanted` if the provider has it, else the cheapest-looking general chat model."""
    if not ids:
        return wanted
    if wanted in ids:
        return wanted
    base = (wanted or "").split("/")[-1].lower()
    close = [m for m in ids if base and (base in m.lower() or m.lower() in base)]
    if close:
        return close[0]
    for word in PREFER:
        hit = [m for m in ids if word in m.lower()]
        if hit:
            return sorted(hit, key=len)[0]
    return ids[0]


def call_resolved(conn, c, model, *a, **k):
    """call(), but when the provider says the model does not exist (renamed or retired), switch to one it does have,
    remember it as the connection's default, and retry once. Returns (result, note or None)."""
    model = (model or c["default_model"] or "").strip()
    try:
        return call(c, model, *a, **k), None
    except CallError as e:
        if not e.model_missing:
            raise
        try:
            ids = list_models(c)
        except CallError:
            raise e
        new = pick_model(ids, model)
        if not new or new == model:
            raise e
        with tx(conn):
            conn.execute("UPDATE llm_connections SET default_model=? WHERE id=?", (new, c["id"]))
        c = {**c, "default_model": new}
        return call(c, new, *a, **k), f"{model} is not available on {PROVIDERS[c['provider']]['label'].split(' (')[0]}; used {new} instead"


def models_for(conn, cid):
    c = get(conn, cid)
    try:
        return {"ok": True, "models": list_models(c), "default": c["default_model"]}
    except CallError as e:
        return {"ok": False, "models": [], "default": c["default_model"], "reason": str(e)}


def test(conn, cid, model=None):
    c = get(conn, cid)
    try:
        r, note = call_resolved(conn, c, model, "Reply with the single word OK.", max_tokens=16, timeout=30)
        return {"ok": True, "model": r["model"], "answer": r["text"][:200], "latency_ms": r["latency_ms"], "note": note}
    except CallError as e:
        return {"ok": False, "reason": str(e)}


# ------------------------------------------------------------------ dataset upload
def _pick(cols, names):
    low = {re.sub(r"[\s-]+", "_", c.lower().strip()): c for c in cols}
    return next((low[n] for n in names if n in low), None)


def parse_upload(text, filename=""):
    """CSV, JSON (a list, or {"items": [...]}) or JSONL. Columns are matched by name: question/prompt/input...,
    answer/expected/ground_truth..., context/document... Returns (items, mapping)."""
    text = (text or "").lstrip("﻿").strip()
    if not text:
        raise ValueError("the file is empty")
    if len(text) > MAX_UPLOAD_CHARS:
        raise ValueError("the file is larger than 2 MB")
    recs = None
    if text[0] in "[{":
        try:
            j = json.loads(text)
            recs = j if isinstance(j, list) else (j.get("items") or j.get("data") or [j]) if isinstance(j, dict) else None
        except ValueError:
            try:
                recs = [json.loads(line) for line in text.splitlines() if line.strip()]
            except ValueError as e:
                raise ValueError(f"not valid JSON or JSONL: {e}")
    else:
        sample = text[:5000]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        recs = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    recs = [r if isinstance(r, dict) else {"input": r} for r in recs or []]
    if not recs:
        raise ValueError("no rows found")
    if len(recs) > MAX_UPLOAD_ROWS:
        raise ValueError(f"at most {MAX_UPLOAD_ROWS} rows per upload")
    cols = list(dict.fromkeys(k for r in recs for k in r if k is not None))
    ci, ce, cc = _pick(cols, INPUT_COLS), _pick(cols, EXPECTED_COLS), _pick(cols, CONTEXT_COLS)
    if not ci:
        ci = next((c for c in cols if c not in (ce, cc)), None)
    if not ci:
        raise ValueError("could not find a question/input column")

    def val(v):
        if v is None:
            return None
        if isinstance(v, (list, tuple)):
            return "\n\n".join(str(x) for x in v)
        return v if isinstance(v, str) else json.dumps(v)

    items = []
    for r in recs:
        inp = (val(r.get(ci)) or "").strip()
        if not inp:
            continue
        items.append({"input": inp[:8000], "expected": (val(r.get(ce)) or "").strip()[:8000] or None if ce else None,
                      "context": (val(r.get(cc)) or "").strip()[:20000] or None if cc else None})
    if not items:
        raise ValueError(f"column '{ci}' is empty in every row")
    return items, {"input": ci, "expected": ce, "context": cc, "columns": cols, "rows": len(recs)}


def upload_dataset(conn, project_id, text, filename, name, dataset_id, by):
    items, mapping = parse_upload(text, filename)
    if dataset_id:
        if not one(conn, "SELECT 1 x FROM datasets WHERE id=? AND project_id=?", (dataset_id, project_id)):
            raise LookupError("dataset not found")
    else:
        name = (name or re.sub(r"\.(csv|jsonl?|tsv|txt)$", "", filename or "", flags=re.I) or "uploaded dataset").strip()[:80]
        dataset_id = evals.create_dataset(conn, project_id, name, f"uploaded from {filename or 'a file'}", by)
    res = evals.add_items(conn, dataset_id, items, by, True, "upload")
    if not res.get("ok"):
        raise ValueError("; ".join(res.get("reasons", [])) or "not allowed")
    return {"dataset_id": dataset_id, "added": res["added"], "mapping": mapping,
            "preview": items[:5]}


# ------------------------------------------------------------------ model runs
def render(template, item):
    vals = {"input": item.get("input") or "", "context": item.get("context") or "", "expected": item.get("expected") or ""}
    out = re.sub(r"\{\{\s*(input|context|expected)\s*\}\}", lambda m: vals[m.group(1)], template)
    out = re.sub(r"(?<!\{)\{(input|context)\}(?!\})", lambda m: vals[m.group(1)], out)
    if vals["context"] and "context" not in template:
        out += "\n\nContext:\n" + vals["context"]
    return out


def _run_row(r):
    r = dict(r)
    r["params"] = jl(r["params"], {})
    r["progress"] = round(r["done"] / r["total"], 3) if r["total"] else 0
    return r


def runs(conn, project_id, limit=20):
    out = []
    for r in rows(conn, "SELECT m.*, e.summary exp_summary FROM model_runs m LEFT JOIN experiments e ON e.id=m.experiment_id "
                        "WHERE m.project_id=? ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?", (project_id, limit)):
        s = jl(r.pop("exp_summary"), {}) or {}
        r = _run_row(r)
        r["summary"] = {"pass_rate": s.get("pass_rate"), "cost_total": s.get("cost_total")}
        out.append(r)
    return out


def run_status(conn, rid):
    r = one(conn, "SELECT * FROM model_runs WHERE id=?", (rid,))
    if not r:
        raise LookupError("run not found")
    return _run_row(r)


def start_run(conn, project_id, dataset_id, connection_id, model, by, system=None, template=None, names=None, judge=True,
              judge_model=None, max_items=None, name=None, max_tokens=512, run_async=True):
    c = get(conn, connection_id, project_id)
    ds = one(conn, "SELECT * FROM datasets WHERE id=? AND project_id=?", (dataset_id, project_id))
    if not ds:
        raise LookupError("dataset not found")
    cap = 25 if public_server() else 1000
    n_items = one(conn, "SELECT COUNT(*) n FROM dataset_items WHERE dataset_id=?", (dataset_id,))["n"]
    if not n_items:
        raise ValueError("the dataset has no items")
    total = min(n_items, max(1, min(int(max_items or cap), cap)))
    if one(conn, "SELECT 1 x FROM model_runs WHERE project_id=? AND status='running'", (project_id,)):
        raise ValueError("a run is already in progress in this project - wait for it to finish")
    model = (model or c["default_model"]).strip()[:100]
    template = (template or DEFAULT_TEMPLATE)[:8000]
    system = DEFAULT_SYSTEM if system is None else system[:8000]
    names = [n for n in (names or ["not_empty", "answer_f1", "groundedness", "pii_leak", "refusal"]) if n in evaluators.OFFLINE]
    rid = "RUN-" + uuid.uuid4().hex[:8].upper()
    params = {"system": system, "template": template, "evaluators": names, "judge": bool(judge),
              "judge_model": (judge_model or model)[:100], "max_tokens": int(max_tokens)}
    name = (name or f"{ds['name']} · {model}").strip()[:120]
    with tx(conn):
        conn.execute("INSERT INTO model_runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (rid, project_id, dataset_id, connection_id, model, name, "running", total, 0, 0, 0, None,
                      json.dumps(params), None, now_iso(), by, None))
        ledger.append(conn, "MODEL_RUN_STARTED", f"human:{by}", rid, {"dataset": dataset_id, "connection": connection_id,
                                                                      "model": model, "items": total, "judge": bool(judge)})
    if run_async:
        ctx = contextvars.copy_context()   # keep this request's database (hosted demo: the visitor's own copy)
        threading.Thread(target=ctx.run, args=(_execute, rid), daemon=True).start()
    else:
        _execute(rid, conn)
    return run_status(conn, rid)


def _execute(rid, conn=None):
    from .db import connect
    own = conn is None
    conn = conn or connect()
    try:
        _do_run(conn, rid)
    except Exception as e:  # never leave a run stuck in "running"
        with tx(conn):
            conn.execute("UPDATE model_runs SET status='failed', error=?, finished_at=? WHERE id=?", (str(e)[:500], now_iso(), rid))
    finally:
        if own:
            conn.close()


def _do_run(conn, rid):
    r = one(conn, "SELECT * FROM model_runs WHERE id=?", (rid,))
    p = jl(r["params"], {})
    c = get(conn, r["connection_id"])
    # one tiny call first: a wrong key fails fast, and a retired model is swapped for one the provider has
    _, note = call_resolved(conn, c, r["model"], "Reply with the single word OK.", None, 8, timeout=30)
    if note:
        new = get(conn, c["id"])["default_model"]
        p["note"] = note
        if p.get("judge_model") == r["model"]:
            p["judge_model"] = new
        with tx(conn):
            conn.execute("UPDATE model_runs SET model=?, name=?, params=? WHERE id=?",
                         (new, r["name"].replace(r["model"], new), json.dumps(p), rid))
        r = one(conn, "SELECT * FROM model_runs WHERE id=?", (rid,))
    items = rows(conn, "SELECT * FROM dataset_items WHERE dataset_id=? ORDER BY created_at, id LIMIT ?", (r["dataset_id"], r["total"]))
    prices = ingest.pricing(conn)
    outs, errors, first_error, traces = {}, 0, None, []

    def one_item(it):
        return it, call(c, r["model"], render(p["template"], it), p["system"] or None, p["max_tokens"])

    with ThreadPoolExecutor(WORKERS) as pool:
        futs = [pool.submit(one_item, it) for it in items]
        for f in as_completed(futs):
            try:
                it, res = f.result()
                cost = ingest.cost_of(prices, res["model"], res["tokens_in"], res["tokens_out"])
                outs[it["id"]] = {"output": res["text"], "latency_ms": res["latency_ms"], "cost": cost}
                traces.append({"id": uuid.uuid4().hex, "name": "model-run", "user_id": r["created_by"], "session_id": rid,
                               "tags": ["model-run"], "input": it["input"], "output": res["text"],
                               "metadata": {"source": "model-run", "run": rid, "dataset": r["dataset_id"], "item": it["id"],
                                            "connection": c["name"], "environment": "evaluation"},
                               "spans": [{"id": "s1", "type": "llm", "name": f"{c['provider']}.chat", "model": res["model"],
                                          "input": render(p["template"], it), "output": res["text"], "tokens_in": res["tokens_in"],
                                          "tokens_out": res["tokens_out"], "latency_ms": res["latency_ms"], "start_ms": 0}]})
            except CallError as e:
                errors += 1
                first_error = first_error or str(e)
            with tx(conn):
                conn.execute("UPDATE model_runs SET done=done+1, errors=? WHERE id=?", (errors, rid))
            if errors >= 3 and not outs:   # the key or model is wrong: stop early instead of failing every item
                for f2 in futs:
                    f2.cancel()
                break
    if traces:
        for i in range(0, len(traces), 200):
            ingest.ingest_traces(conn, r["project_id"], traces[i:i + 200], actor="model-run")
    if not outs:
        raise CallError(first_error or "no answers came back")
    exp = evals.create_experiment(conn, r["project_id"], r["dataset_id"], r["name"], None, None, r["model"], p["evaluators"],
                                  outs, r["created_by"], source=f"model-run:{rid}")
    with tx(conn):
        conn.execute("UPDATE model_runs SET experiment_id=?, error=? WHERE id=?", (exp["id"], first_error, rid))
    judged = _judge(conn, c, exp["id"], p["judge_model"], rid) if p["judge"] else 0
    with tx(conn):
        conn.execute("UPDATE model_runs SET status='completed', judged=?, finished_at=? WHERE id=?", (judged, now_iso(), rid))
        ledger.append(conn, "MODEL_RUN_COMPLETED", "system:model-run", rid, {"experiment": exp["id"], "answers": len(outs),
                                                                            "errors": errors, "judged": judged})
    events.publish("experiment", id=exp["id"], name=r["name"])


def _judge(conn, c, eid, model, rid):
    res = rows(conn, "SELECT r.item_id, r.output, i.input, i.expected, i.context FROM experiment_results r "
                     "JOIN dataset_items i ON i.id=r.item_id WHERE r.experiment_id=?", (eid,))
    with tx(conn):
        conn.execute("UPDATE model_runs SET status='judging' WHERE id=?", (rid,))

    def one_judge(x):
        prompt = evals.JUDGE_PROMPT.format(input=x["input"], context=x["context"] or "-", expected=x["expected"] or "-", output=x["output"])
        return x, call(c, model, prompt, None, 200)

    scored = {}
    with ThreadPoolExecutor(WORKERS) as pool:
        for f in as_completed([pool.submit(one_judge, x) for x in res]):
            try:
                x, out = f.result()
            except CallError:
                continue
            s = evals.parse_judge(out["text"])
            if s is not None:
                scored[x["item_id"]] = (s, out["text"])
    with tx(conn):
        for iid, (s, text) in scored.items():
            row = one(conn, "SELECT scores FROM experiment_results WHERE experiment_id=? AND item_id=?", (eid, iid))
            sc = jl(row["scores"], {}) or {}
            sc["llm_judge"] = {"score": round((s - 1) / 4, 3), "passed": s >= 3, "detail": f"judge {s:g}/5: {text[:160]}"}
            conn.execute("UPDATE experiment_results SET scores=? WHERE experiment_id=? AND item_id=?", (json.dumps(sc), eid, iid))
        names = jl(one(conn, "SELECT evaluators FROM experiments WHERE id=?", (eid,))["evaluators"], [])
        if "llm_judge" not in names:
            conn.execute("UPDATE experiments SET evaluators=? WHERE id=?", (json.dumps(names + ["llm_judge"]), eid))
    s = evals._recompute(conn, eid)
    s["llm_judge"] = {"status": "scored", "model": model, "scored": len(scored), "of": len(res)}
    with tx(conn):
        conn.execute("UPDATE experiments SET summary=? WHERE id=?", (json.dumps(s), eid))
    return len(scored)


def lab_models(conn, project_id):
    """Connected models for the prompt playground: id 'LLM-XXXX::model'."""
    out = []
    for c in rows(conn, "SELECT * FROM llm_connections WHERE project_id=? ORDER BY created_at", (project_id,)):
        for m in dict.fromkeys([c["default_model"]] + PROVIDERS[c["provider"]]["models"]):
            if m:
                out.append({"id": f"{c['id']}::{m}", "label": f"{m} ({c['name']})", "live": True})
    return out
