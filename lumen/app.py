"""Lumen API (/v1 = key-authenticated ingestion & CI, /api = web console) + web UI.  Run: python -m lumen"""
import asyncio
import json
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from starlette.concurrency import run_in_threadpool

from . import agents, approvals, cloud, db, evals, evaluators, events, explore, feedback, ingest, ledger, llm_gate, metrics, otlp, \
    playground, prompts, redteam, sandbox, sdkdist, simulator, topics, dashboards, custom_evals, promptlab, \
    observations, annotation, connections
from .guardrails import DEFAULT_POLICY, authorize, get_policy, set_policy

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")


@asynccontextmanager
async def lifespan(_app):
    c = db.connect()   # the demo database (in Lumen Cloud: the template every demo visitor gets a copy of)
    pid = simulator.seed_demo(c)
    if pid:
        agents.run_cycle(c, pid)
    c.close()
    task = None
    if cloud.ENABLED:
        from .cloud import server
        server.start()
        task = asyncio.create_task(server.loop())
    held = asyncio.create_task(_otlp_loop())
    yield
    held.cancel()
    if task:
        task.cancel()
    await asyncio.to_thread(otlp.flush_stale, True)


async def _otlp_loop():
    """Store OpenTelemetry traces whose root span never arrived (see lumen/otlp.py)."""
    while True:
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(otlp.flush_stale)
        except Exception:
            logging.getLogger("lumen.otlp").exception("could not store held traces")


# /docs is Lumen's documentation page (static/docs.html, or the website's page in Lumen Cloud), so FastAPI's own
# API explorer lives at /api-docs, and is switched off in Lumen Cloud.
_API_DOCS = ({"docs_url": "/api-docs", "redoc_url": None} if not cloud.ENABLED
             else {"docs_url": None, "redoc_url": None, "openapi_url": None})
app = FastAPI(title="Lumen - LLM observability, evaluation & ops agent", version="1.0.0", lifespan=lifespan, **_API_DOCS)


@app.middleware("http")
async def demo_sandbox(request, call_next):
    """LUMEN_DEMO=sandbox: route each visitor to a private working copy of the demo (see lumen/sandbox.py).
    In Lumen Cloud the cloud middleware does the routing (the demo lives under /demo there)."""
    if not sandbox.ENABLED or cloud.ENABLED:
        return await call_next(request)
    from fastapi.responses import HTMLResponse, JSONResponse
    from starlette.concurrency import run_in_threadpool
    path, method = request.url.path, request.method
    is_api, is_page = path.startswith("/api/"), path in ("/app", "/app/")
    if not (is_page or is_api or path.startswith("/v1/")):
        return await call_next(request)               # landing page, static files, API docs: no copy needed
    new_cookie = None
    if path.startswith("/v1/"):
        sid = sandbox.sandbox_for_key(request.headers.get("x-lumen-key"))
        if not sid:
            return JSONResponse({"detail": "invalid or missing X-Lumen-Key (create a key under Settings & Keys in your demo)"}, 401)
    else:
        sid = request.cookies.get(sandbox.COOKIE)
        if not sandbox.exists(sid):
            if path == "/api/demo" and method == "GET":
                return await call_next(request)       # health checks and the demo banner need no copy
            if is_api:                                # copies are made only by opening the page
                return JSONResponse({"detail": "Your demo copy has expired. Reload the page.", "reload": "/app"}, 409)
            if not sandbox.allow_new(request.client.host if request.client else "?"):
                return HTMLResponse("<p>Too many demo copies were opened from your address in the last hour. "
                                    "Please try again later.</p>", 429)
            sid = new_cookie = await run_in_threadpool(sandbox.create)
    sandbox.activate(sid)
    sandbox.touch(sid)
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        msg = sandbox.blocked(method, path)
        if msg:
            return JSONResponse({"detail": msg}, 403)
        if sandbox.full(sid):
            return JSONResponse({"detail": "This demo copy is full. Reset the demo for a fresh copy."}, 413)
        if not sandbox.allow_write(sid):
            return JSONResponse({"detail": "Too many changes per minute in the demo - wait a moment."}, 429)
    response = await call_next(request)
    if is_page:
        response.headers["Cache-Control"] = "no-store"     # the page is what makes a visitor's copy: never serve it from cache
    if new_cookie:
        response.set_cookie(sandbox.COOKIE, new_cookie, max_age=sandbox.TTL_S, httponly=True, samesite="lax",
                            secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https")
    return response


@app.get("/api/demo")
def demo_info():
    sid = sandbox.current_id()
    if sid and sid.startswith("tenant:"):        # a Lumen Cloud organisation, not a demo copy
        return {"demo": False, "sandbox": False}
    return sandbox.info(sid)


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/api/demo/reset")
def demo_reset():
    from fastapi.responses import JSONResponse
    sid = sandbox.current_id()
    if not (sandbox.ENABLED and sid):
        raise HTTPException(400, "not in demo mode")
    sandbox.reset(sid)
    r = JSONResponse({"ok": True, "note": "Your demo was reset. Reload the page for a fresh copy."})
    r.delete_cookie(sandbox.COOKIE)
    return r


def conn():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()


def need(v, what="name"):
    if not (v or "").strip():
        raise HTTPException(400, f"{what} required")
    return v.strip()


def _proj(c, project):
    p = db.one(c, "SELECT * FROM projects WHERE id=?", (project,))
    if not p:
        raise HTTPException(404, "project not found")
    return p


def key_project(x_lumen_key: Optional[str] = Header(None), c=Depends(conn)):
    pid = ingest.project_for_key(c, x_lumen_key)
    if not pid:
        raise HTTPException(401, "invalid or missing X-Lumen-Key")
    return pid


def _window(c, pid, hours):
    last = db.one(c, "SELECT MAX(ts) ts FROM traces WHERE project_id=?", (pid,))
    until = max(last["ts"], db.now_iso()) if last and last["ts"] else db.now_iso()
    return db.iso_minus(until, hours=hours), until


# ================================================================== /v1 (SDK, REST, CI)
class TracesIn(BaseModel):
    traces: list = Field(default_factory=list)


@app.post("/v1/traces")
def v1_traces(body: dict, pid=Depends(key_project), c=Depends(conn)):
    traces = body.get("traces") if isinstance(body.get("traces"), list) else [body]
    if not traces or len(traces) > 1000:
        raise HTTPException(400, "send 1-1000 traces")
    res = ingest.ingest_traces(c, pid, traces, actor="sdk")
    events.publish("traces", count=res["added"], project=pid)
    return res


def _otlp_accept(pid, body, ctype, encoding):
    spans = otlp.decode(body, ctype, encoding)
    c = db.connect()
    try:
        return otlp.accept(c, pid, spans)
    finally:
        c.close()


@app.post("/v1/otlp/v1/traces")
async def v1_otlp(request: Request, pid=Depends(key_project)):
    """OpenTelemetry (OTLP/HTTP) trace export: protobuf or JSON, optionally gzip. See lumen/otlp.py."""
    body = await request.body()
    if len(body) > otlp.MAX_BODY:
        raise HTTPException(413, "OTLP export larger than 10 MB: lower the exporter's batch size")
    ctype = request.headers.get("content-type", "")
    try:
        res = await run_in_threadpool(_otlp_accept, pid, body, ctype, request.headers.get("content-encoding", ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if res["stored"]:
        events.publish("traces", count=res["stored"], project=pid)
    headers = {"x-lumen-added": str(res["added"]), "x-lumen-held": str(res["held"])}
    if ctype.split(";")[0].strip().lower() == "application/json":
        return JSONResponse({"partialSuccess": {}}, headers=headers)
    return Response(b"", media_type="application/x-protobuf", headers=headers)


@app.get("/v1/prompts/{name}")
def v1_prompt(name: str, label: str = "production", version: Optional[int] = None, pid=Depends(key_project), c=Depends(conn)):
    p = prompts.get(c, pid, name, label, version)
    if not p:
        raise HTTPException(404, "prompt not found")
    return {"name": name, "version": p["version"], "template": p["template"], "model": p["model"], "params": p["params"]}


@app.get("/v1/datasets/{name}")
def v1_dataset(name: str, pid=Depends(key_project), c=Depends(conn)):
    ds = db.one(c, "SELECT * FROM datasets WHERE project_id=? AND name=?", (pid, name))
    if not ds:
        raise HTTPException(404, "dataset not found")
    return {"id": ds["id"], "name": name, "items": db.rows(c, "SELECT id, input, expected, context FROM dataset_items WHERE dataset_id=? ORDER BY id", (ds["id"],))}


class V1ExpIn(BaseModel):
    dataset: str
    name: str
    prompt_name: Optional[str] = None
    prompt_version: Optional[str] = None
    model: Optional[str] = None
    evaluators: list = Field(default_factory=lambda: ["not_empty", "groundedness", "answer_f1", "pii_leak", "refusal"])
    outputs: dict
    by: str = "ci"


@app.post("/v1/experiments")
def v1_experiment(body: V1ExpIn, pid=Depends(key_project), c=Depends(conn)):
    ds = db.one(c, "SELECT * FROM datasets WHERE project_id=? AND name=?", (pid, body.dataset))
    if not ds:
        raise HTTPException(404, "dataset not found")
    try:
        res = evals.create_experiment(c, pid, ds["id"], body.name, body.prompt_name, body.prompt_version, body.model,
                                      [e for e in body.evaluators if e != "llm_judge"], body.outputs, f"ci:{body.by}", "ci")
    except ValueError as e:
        raise HTTPException(400, str(e))
    g = evals.gate(c, res["id"], actor=f"ci:{body.by}")
    return {"experiment": res["id"], "summary": res["summary"], "gate": g}


@app.post("/v1/scores")
def v1_scores(body: dict, pid=Depends(key_project), c=Depends(conn)):
    """Your app's own scores, e.g. {"trace_id": ..., "name": "user_feedback", "value": 1, "comment": "..."} or {"scores": [...]}.
    A score may arrive before its trace."""
    items = body.get("scores") if isinstance(body.get("scores"), list) else [body]
    if not items or len(items) > 1000 or not all(isinstance(s, dict) for s in items):
        raise HTTPException(400, "send 1-1000 scores")
    try:
        out = feedback.add_scores(c, pid, items, "api", str(body.get("by") or "app")[:64])
    except feedback.NotFound as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"added": len(out), "ids": [s["id"] for s in out]}


# ================================================================== /api (console)
@app.get("/api/meta")
def meta():
    return {"metrics": metrics.METRICS, "dimensions": metrics.DIMENSIONS, "evaluators": evaluators.DESCRIPTIONS,
            "online": list(evaluators.ONLINE), "offline": list(evaluators.OFFLINE) + ["llm_judge"], "sdk": sdkdist.info()}


@app.get("/api/projects")
def projects(c=Depends(conn)):
    out = db.rows(c, "SELECT id, name, created_at FROM projects ORDER BY created_at")
    for p in out:
        r = db.one(c, "SELECT COUNT(*) n, SUM(name='playground') pg FROM traces WHERE project_id=?", (p["id"],))
        p["traces"], p["playground"] = r["n"], r["pg"] or 0      # playground: from the Try it page, not from an app
    return out


# ------------------------------------------------------------------ Try it (playground)
class PlayIn(BaseModel):
    project: str
    message: str
    variant: str = "grounded"
    session: Optional[str] = None


@app.get("/api/playground")
def playground_info():
    return playground.info()


@app.post("/api/playground/chat")
def playground_chat(body: PlayIn, c=Depends(conn)):
    _proj(c, body.project)
    msg = (body.message or "").strip()
    if not msg:
        raise HTTPException(400, "Type a question first.")
    if len(msg) > 2000:
        raise HTTPException(400, "Keep the question under 2,000 characters.")
    if sandbox.ENABLED and playground.live_model_enabled() and not sandbox.allow_llm(sandbox.current_id()):
        raise HTTPException(429, "Live model limit reached. Wait a minute before trying again.")
    r = playground.chat(c, body.project, msg, body.variant, body.session)
    events.publish("traces", count=r["added"], project=body.project)
    return r


class ProjectIn(BaseModel):
    name: str
    by: str


@app.post("/api/projects")
def create_project(body: ProjectIn, c=Depends(conn)):
    pid = "PRJ-" + uuid.uuid4().hex[:6].upper()
    with db.tx(c):
        c.execute("INSERT INTO projects VALUES(?,?,?,?)", (pid, need(body.name), db.now_iso(), "{}"))
        ledger.append(c, "PROJECT_CREATED", f"human:{need(body.by)}", pid, {"name": body.name})
    return {"id": pid}


@app.get("/api/overview")
def overview(project: str, hours: float = 24, c=Depends(conn)):
    _proj(c, project)
    since, until = _window(c, project, hours)
    ts = metrics.load(c, project, since, until)
    last_hour = [t for t in ts if t["ts"] > db.iso_minus(until, hours=1)]
    lr = db.one(c, "SELECT id, started_at, status, output_hash FROM agent_runs WHERE project_id=? AND kind='cycle' ORDER BY started_at DESC LIMIT 1", (project,))
    chain = ledger.verify(c)
    return {"window": {"since": since, "until": until}, "summary": metrics.summary(ts), "last_hour": metrics.summary(last_hour),
            "series": metrics.timeseries(ts, since, until, 60 if hours >= 12 else 15),
            "by_route": metrics.breakdown(ts, "name"), "by_model": metrics.breakdown(ts, "model"),
            "by_prompt": metrics.breakdown([t for t in ts if t["prompt_name"]], "prompt_version"), "evals": metrics.eval_rates(ts),
            "open_incidents": db.one(c, "SELECT COUNT(*) n FROM incidents WHERE project_id=? AND status='open'", (project,))["n"],
            "pending_proposals": db.one(c, "SELECT COUNT(*) n FROM proposals WHERE project_id=? AND status='pending_approval'", (project,))["n"],
            "pending_llm": db.one(c, "SELECT COUNT(*) n FROM llm_requests WHERE status='pending'")["n"],
            "pending_reviews": feedback.queue_counts(c, project)["pending"],
            "ledger": {"ok": chain["ok"], "count": chain["count"], "merkle_root": chain["merkle_root"]},
            "agents_paused": get_policy(c)["agents_paused"], "llm": llm_gate.config(c), "last_run": lr,
            "production_prompts": {p["name"]: p["version"] for p in db.rows(c, "SELECT name, version FROM prompt_labels WHERE project_id=? AND label='production'", (project,))}}


def _explore_args(request: Request):
    """Filter-panel selections arrive as repeated or comma-separated parameters: names=a,b&models=x."""
    qp = request.query_params
    sel = {}
    for k, param in (("name", "names"), ("model", "models"), ("status", "statuses"), ("version", "versions"),
                     ("environment", "environments"), ("release", "releases"), ("tag", "tags")):
        vals = [v for raw in qp.getlist(param) for v in raw.split(",") if v]
        if vals:
            sel[k] = vals[:50]
    return sel


def _explore(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except explore.QueryError as e:
        raise HTTPException(400, str(e))


@app.get("/api/traces")
def traces(request: Request, project: str, limit: int = 50, offset: int = 0, name: str = None, model: str = None, status: str = None,
           failed: bool = False, injection: bool = False, pii: bool = False, prompt_version: str = None, q: str = None,
           query: str = None, hours: float = None, sort: str = "time", c=Depends(conn)):
    legacy = {"name": name, "model": model, "status": status, "prompt_version": prompt_version, "failed": failed,
              "injection": injection, "pii": pii, "q": q}
    w, args = _explore(explore.where, project, hours, query, _explore_args(request), legacy=legacy)
    order = {"latency": "t.latency_ms DESC", "cost": "t.cost DESC", "tokens": "(COALESCE(t.tokens_in,0)+COALESCE(t.tokens_out,0)) DESC"}.get(sort, "t.ts DESC")
    total = db.one(c, f"SELECT COUNT(*) n FROM traces t WHERE {w}", args)["n"]
    items = db.rows(c, f"SELECT t.* FROM traces t WHERE {w} ORDER BY {order}, t.id LIMIT ? OFFSET ?", args + [max(1, min(limit, 500)), max(0, offset)])
    sc = feedback.scores_for(c, project, [t["id"] for t in items])
    for t in items:
        t["eval_failed"] = db.jl(t["eval_failed"], [])
        t["input"] = (t["input"] or "")[:160]
        t["output"] = (t["output"] or "")[:160]
        t["scores"] = [{"name": s["name"], "value": s["value"], "source": s["source"], "string_value": s.get("string_value"),
                        "data_type": s.get("data_type")} for s in sc.get(t["id"], [])]
    return {"total": total, "items": items}


def _download(body, media, stem, fmt):
    return Response(body, media_type=media + "; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{stem}.{"json" if fmt == "json" else "csv"}"'})


@app.get("/api/traces/export")
def traces_export(request: Request, project: str, fmt: str = "csv", query: str = None, hours: float = None, limit: int = 5000,
                  c=Depends(conn)):
    """The traces the current search shows (up to 10,000), as CSV or JSON."""
    _proj(c, project)
    w, args = _explore(explore.where, project, hours, query, _explore_args(request))
    items = observations.traces_for_export(c, project, w, args, limit)
    return _download(*observations.render(items, observations.TRACE_COLS, fmt), f"lumen-traces-{project}", fmt)


def _obs_args(request: Request):
    qp, sel = request.query_params, {}
    for k, param in (("type", "types"), ("name", "names"), ("model", "models"), ("status", "statuses"), ("environment", "environments")):
        vals = [v for raw in qp.getlist(param) for v in raw.split(",") if v]
        if vals:
            sel[k] = vals[:50]
    return sel


@app.get("/api/observations")
def observations_list(request: Request, project: str, q: str = None, query: str = None, hours: float = None, sort: str = "time",
                      limit: int = 50, offset: int = 0, c=Depends(conn)):
    return _explore(observations.listing, c, project, hours, q, _obs_args(request), query, sort, limit, offset)


@app.get("/api/observations/facets")
def observations_facets(request: Request, project: str, q: str = None, query: str = None, hours: float = None, c=Depends(conn)):
    return _explore(observations.facets, c, project, hours, q, _obs_args(request), query)


@app.get("/api/observations/export")
def observations_export(request: Request, project: str, fmt: str = "csv", q: str = None, query: str = None, hours: float = None,
                        limit: int = 5000, c=Depends(conn)):
    _proj(c, project)
    d = _explore(observations.listing, c, project, hours, q, _obs_args(request), query, "time", min(limit, 10000), 0, True)
    return _download(*observations.render(d["items"], observations.OBS_COLS, fmt), f"lumen-observations-{project}", fmt)


@app.get("/api/traces/facets")
def traces_facets(request: Request, project: str, query: str = None, hours: float = None, c=Depends(conn)):
    return _explore(explore.facets, c, project, hours, query, _explore_args(request))


@app.get("/api/traces/histogram")
def traces_histogram(request: Request, project: str, query: str = None, hours: float = None, c=Depends(conn)):
    return _explore(explore.histogram, c, project, hours, query, _explore_args(request))


@app.get("/api/topics")
def topics_list(project: str, hours: float = 24, route: str = None, c=Depends(conn)):
    _proj(c, project)
    return topics.topics(c, project, hours, route)


@app.get("/api/scores/summary")
def scores_summary(project: str, c=Depends(conn)):
    """Every score name with its count, average and sources, plus the latest scores."""
    names = db.rows(c, "SELECT name, COUNT(*) n, ROUND(AVG(value), 4) avg, MIN(value) min, MAX(value) max, "
                       "SUM(source='human') human, SUM(source='api') api, SUM(value<0.5) low, MAX(created_at) last "
                       "FROM scores WHERE project_id=? GROUP BY name ORDER BY n DESC", (project,))
    recent = db.rows(c, "SELECT s.*, t.name route, t.input FROM scores s LEFT JOIN traces t ON t.id=s.trace_id WHERE s.project_id=? "
                        "ORDER BY s.created_at DESC LIMIT 100", (project,))
    for r in recent:
        r["input"] = (r["input"] or "")[:140]
    return {"names": names, "recent": recent}


@app.get("/api/traces/{tid}")
def trace(tid: str, c=Depends(conn)):
    t = db.one(c, "SELECT * FROM traces WHERE id=?", (tid,))
    if not t:
        raise HTTPException(404, "trace not found")
    for k in ("tags", "metadata", "eval_failed"):
        t[k] = db.jl(t[k], [] if k != "metadata" else {})
    spans = db.rows(c, "SELECT * FROM spans WHERE trace_id=? ORDER BY start_ms, id", (tid,))
    for s in spans:
        s["attrs"] = db.jl(s["attrs"], {})
    runs = db.rows(c, """
        SELECT DISTINCT r.id, r.started_at, r.summary
        FROM agent_runs r
        JOIN json_each(r.summary, '$.findings') f
        JOIN json_each(f.value, '$.hypotheses') h
        JOIN json_each(h.value, '$.evidence') e
        WHERE r.project_id=? AND r.kind='cycle' AND e.value=?
        ORDER BY r.started_at DESC LIMIT 20
    """, (t["project_id"], tid))
    causes = []
    for run in runs:
        summary = db.jl(run["summary"], {}) or {}
        for finding in summary.get("findings", []):
            for hypothesis in finding.get("hypotheses", []):
                if tid not in hypothesis.get("evidence", []):
                    continue
                incident = db.one(c, """
                    SELECT i.id, i.title, i.status FROM incidents i
                    JOIN alert_rules r ON r.id=i.rule_id
                    WHERE i.project_id=? AND i.run_id=? AND r.name=?
                    ORDER BY i.created_at DESC LIMIT 1
                """, (t["project_id"], run["id"], finding["rule"]))
                causes.append({
                    "run_id": run["id"],
                    "rule": finding["rule"],
                    "metric": finding["metric"],
                    "first_seen": finding.get("first_seen"),
                    "cause": {key: hypothesis.get(key) for key in (
                        "dimension", "value", "window_value", "others_value", "compared_with",
                        "share", "confidence", "new_in_window", "evidence",
                    )},
                    "incident": incident,
                })
    review = db.one(c, "SELECT status, reason FROM review_queue WHERE project_id=? AND trace_id=?", (t["project_id"], tid))
    return {"trace": t, "spans": spans,
            "evals": db.rows(c, "SELECT evaluator, score, passed, detail FROM evals WHERE trace_id=? ORDER BY evaluator", (tid,)),
            "causes": causes, "scores": feedback.scores_for(c, t["project_id"], [tid]).get(tid, []), "review": review,
            "comments": feedback.comments(c, t["project_id"], tid)}


# ------------------------------------------------------------------ sessions, users, scores, human review
def _nf(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except feedback.NotFound as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/sessions")
def sessions_list(project: str, q: str = None, user: str = None, limit: int = 50, offset: int = 0, c=Depends(conn)):
    return feedback.sessions(c, project, q, user, limit, offset)


@app.get("/api/sessions/{sid:path}")
def session_get(sid: str, project: str, c=Depends(conn)):
    return _nf(feedback.session, c, project, sid)


@app.get("/api/users")
def users_list(project: str, q: str = None, sort: str = "last", limit: int = 50, offset: int = 0, c=Depends(conn)):
    return feedback.users(c, project, q, limit, offset, sort)


@app.get("/api/users/{uid:path}")
def user_get(uid: str, project: str, c=Depends(conn)):
    return _nf(feedback.user, c, project, uid)


class ScoreIn(BaseModel):
    project: str
    trace_id: str
    name: str = "human_review"
    value: Any = None             # a number; with a score config also a category label or true / false
    config_id: Optional[str] = None
    comment: str = ""
    by: str


@app.post("/api/scores")
def score_add(body: ScoreIn, c=Depends(conn)):
    _proj(c, body.project)
    s = _nf(feedback.add_scores, c, body.project, [body.model_dump(exclude={"project", "by"})], "human", body.by)[0]
    return {"ok": True, **s}


# ------------------------------------------------------------------ score configs, annotation queues, score analytics
def _an(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (annotation.NotFound, feedback.NotFound) as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class ScoreConfigIn(BaseModel):
    project: str
    name: str
    data_type: str
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    categories: Optional[list] = None
    description: str = ""
    by: str


class ArchiveIn(BaseModel):
    project: str
    archived: bool = True
    by: str


@app.get("/api/score-configs")
def score_configs(project: str, c=Depends(conn)):
    _proj(c, project)
    return annotation.configs(c, project)


@app.post("/api/score-configs")
def score_config_create(body: ScoreConfigIn, c=Depends(conn)):
    _proj(c, body.project)
    return _an(annotation.create_config, c, body.project, body.model_dump(exclude={"project", "by"}), need(body.by))


@app.post("/api/score-configs/{cid}/archive")
def score_config_archive(cid: str, body: ArchiveIn, c=Depends(conn)):
    return _an(annotation.set_archived, c, body.project, cid, body.archived, need(body.by))


class QueueIn(BaseModel):
    project: str
    name: str
    description: str = ""
    config_ids: list = Field(default_factory=list)
    assignees: list = Field(default_factory=list)
    by: str


class QueueItemsIn(BaseModel):
    project: str
    object_type: str = "trace"
    ids: list = Field(default_factory=list)
    by: str


class QueueDoneIn(BaseModel):
    project: str
    values: dict = Field(default_factory=dict)
    comment: str = ""
    by: str


class ProjectByIn(BaseModel):
    project: str
    by: str = ""


@app.get("/api/queues")
def queue_list(project: str, c=Depends(conn)):
    _proj(c, project)
    return {"queues": annotation.queues(c, project), "configs": annotation.configs(c, project, include_archived=False),
            "default": feedback.queue_counts(c, project)}


@app.post("/api/queues")
def queue_create(body: QueueIn, c=Depends(conn)):
    _proj(c, body.project)
    return _an(annotation.create_queue, c, body.project, body.model_dump(exclude={"project", "by"}), need(body.by))


@app.get("/api/queues/{qid}")
def queue_get(qid: str, project: str, status: str = "pending", c=Depends(conn)):
    q = _an(annotation.queue, c, project, qid)
    return {**q, "items": annotation.items(c, project, qid, status)}


@app.post("/api/queues/{qid}/delete")
def queue_delete(qid: str, body: ProjectByIn, c=Depends(conn)):
    return _an(annotation.delete_queue, c, body.project, qid, need(body.by))


@app.post("/api/queues/{qid}/items")
def queue_items_add(qid: str, body: QueueItemsIn, c=Depends(conn)):
    return _an(annotation.add_items, c, body.project, qid, body.object_type, body.ids, need(body.by))


@app.get("/api/queues/{qid}/next")
def queue_next(qid: str, project: str, item: str = None, c=Depends(conn)):
    return _an(annotation.item, c, project, qid, item)


@app.post("/api/queues/{qid}/items/{iid}/complete")
def queue_item_complete(qid: str, iid: str, body: QueueDoneIn, c=Depends(conn)):
    r = _an(annotation.complete, c, body.project, qid, iid, body.values, body.comment, body.by)
    events.publish("scores", project=body.project)
    return r


@app.post("/api/queues/{qid}/items/{iid}/skip")
def queue_item_skip(qid: str, iid: str, body: ProjectByIn, c=Depends(conn)):
    return _an(annotation.skip, c, body.project, qid, iid, body.by)


@app.post("/api/queues/{qid}/items/{iid}/remove")
def queue_item_remove(qid: str, iid: str, body: ProjectByIn, c=Depends(conn)):
    return _an(annotation.remove, c, body.project, qid, iid, body.by)


@app.get("/api/scores/keys")
def score_keys(project: str, c=Depends(conn)):
    _proj(c, project)
    return annotation.score_keys(c, project)


@app.get("/api/scores/analytics")
def score_analytics(project: str, a: str, b: str = None, hours: float = None, c=Depends(conn)):
    _proj(c, project)
    return _an(annotation.analytics, c, project, a, b or None, hours)


class ReviewIn(BaseModel):
    project: str
    trace_ids: list = Field(default_factory=list)
    reason: str = ""
    by: str


@app.get("/api/review")
def review_list(project: str, status: str = "pending", limit: int = 50, c=Depends(conn)):
    return feedback.queue_list(c, project, status, limit)


@app.post("/api/review")
def review_add(body: ReviewIn, c=Depends(conn)):
    _proj(c, body.project)
    return _nf(feedback.queue_add, c, body.project, body.trace_ids, body.reason, body.by)


class ReviewRemoveIn(BaseModel):
    project: str
    by: str = ""


@app.post("/api/review/{tid}/remove")
def review_remove(tid: str, body: ReviewRemoveIn, c=Depends(conn)):
    return feedback.queue_remove(c, body.project, tid, body.by)


class CommentIn(BaseModel):
    project: str
    trace_id: str
    text: str
    by: str


@app.get("/api/comments")
def comment_list(project: str, trace_id: str, c=Depends(conn)):
    return feedback.comments(c, project, trace_id)


@app.post("/api/comments")
def comment_add(body: CommentIn, c=Depends(conn)):
    _proj(c, body.project)
    return _nf(feedback.add_comment, c, body.project, body.trace_id, body.text, body.by)


# ------------------------------------------------------------------ dashboards
def _dash(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (dashboards.NotFound, custom_evals.NotFound) as e:
        raise HTTPException(404, str(e))
    except ValueError as e:                     # includes a bad search (explore.QueryError)
        raise HTTPException(400, str(e))


class DashboardIn(BaseModel):
    project: str
    id: Optional[str] = None
    name: str
    description: str = ""
    widgets: list = Field(default_factory=list)
    by: str


class WidgetQueryIn(BaseModel):
    project: str
    widget: dict


class ByIn(BaseModel):
    project: str
    by: str = ""


@app.get("/api/dashboards")
def dashboard_list(project: str, c=Depends(conn)):
    return dashboards.listing(c, project)


@app.get("/api/dashboards/meta")
def dashboard_meta(project: str, c=Depends(conn)):
    return dashboards.meta(c, project)


@app.post("/api/dashboards/query")
def dashboard_query(body: WidgetQueryIn, c=Depends(conn)):
    return _dash(dashboards.query, c, body.project, body.widget)


@app.get("/api/dashboards/{did}")
def dashboard_get(did: str, project: str, c=Depends(conn)):
    return _dash(dashboards.get, c, project, did)


@app.post("/api/dashboards")
def dashboard_save(body: DashboardIn, c=Depends(conn)):
    _proj(c, body.project)
    return _dash(dashboards.save, c, body.project, body.model_dump(exclude={"project", "by"}), body.by)


@app.post("/api/dashboards/{did}/delete")
def dashboard_delete(did: str, body: ByIn, c=Depends(conn)):
    return _dash(dashboards.delete, c, body.project, did, body.by)


# ------------------------------------------------------------------ evaluators (your own rules, scored on every new trace)
class EvaluatorIn(BaseModel):
    project: str
    name: str
    kind: str
    config: dict = Field(default_factory=dict)
    query: str = ""
    description: str = ""
    by: str = ""
    backfill_hours: float = 24


class EvaluatorToggleIn(BaseModel):
    project: str
    enabled: bool
    by: str = ""


class EvaluatorRunIn(BaseModel):
    project: str
    hours: float = 24
    by: str = ""


@app.get("/api/evaluators")
def evaluator_list(project: str, hours: float = 24, c=Depends(conn)):
    since = db.iso_minus(db.now_iso(), hours=hours)
    built = {r["evaluator"]: r for r in db.rows(c, "SELECT e.evaluator, COUNT(*) n, SUM(e.passed) passed FROM evals e JOIN traces t "
                                                   "ON t.id=e.trace_id WHERE t.project_id=? AND t.ts>? GROUP BY e.evaluator", (project, since))}
    builtin = [{"name": k, "description": evaluators.DESCRIPTIONS.get(k, ""), "security": k in evaluators.SECURITY_SIGNALS,
                "checked": built.get(k, {}).get("n", 0),
                "pass_rate": round(100 * built[k]["passed"] / built[k]["n"], 1) if built.get(k, {}).get("n") else None}
               for k in evaluators.ONLINE]
    return {"builtin": builtin, "custom": custom_evals.listing(c, project), "kinds": custom_evals.KINDS}


@app.post("/api/evaluators/test")
def evaluator_test(body: EvaluatorIn, c=Depends(conn)):
    return _dash(custom_evals.test, c, body.project, body.model_dump())


@app.post("/api/evaluators")
def evaluator_create(body: EvaluatorIn, c=Depends(conn)):
    _proj(c, body.project)
    hours = max(0.0, min(body.backfill_hours, 24 * 7))
    return _dash(custom_evals.create, c, body.project, body.model_dump(), body.by, hours)


@app.post("/api/evaluators/{eid}/toggle")
def evaluator_toggle(eid: str, body: EvaluatorToggleIn, c=Depends(conn)):
    return _dash(custom_evals.set_enabled, c, body.project, eid, body.enabled, body.by)


@app.post("/api/evaluators/{eid}/run")
def evaluator_run(eid: str, body: EvaluatorRunIn, c=Depends(conn)):
    return _dash(custom_evals.run, c, body.project, eid, hours=max(0.1, min(body.hours, 24 * 7)))


@app.post("/api/evaluators/{eid}/delete")
def evaluator_delete(eid: str, body: ByIn, c=Depends(conn)):
    return _dash(custom_evals.delete, c, body.project, eid, body.by)


# ------------------------------------------------------------------ prompt playground
class LabRunIn(BaseModel):
    project: str
    template: str
    values: dict = Field(default_factory=dict)
    model: str = "smart-model"
    prompt_name: Optional[str] = None
    base_version: Optional[str] = None
    label: Optional[str] = None


@app.get("/api/lab")
def lab_info(project: Optional[str] = None, c=Depends(conn)):
    return promptlab.info(c, project)


# ------------------------------------------------------------------ bring your own model: connections, upload, runs
def _cx(fn, *a, **k):
    try:
        return fn(*a, **k)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (ValueError, connections.CallError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/connections")
def connection_list(project: str, c=Depends(conn)):
    return {"connections": connections.listing(c, project), "hosted": connections.public_server(),
            "default_system": connections.DEFAULT_SYSTEM,
            "providers": [{"id": k, "label": v["label"], "models": v["models"], "base_url": v["base_url"]}
                          for k, v in connections.PROVIDERS.items()]}


class ConnectionIn(BaseModel):
    project: str
    name: str
    provider: str
    api_key: str = ""
    default_model: str = ""
    base_url: str = ""
    by: str


@app.post("/api/connections")
def connection_create(body: ConnectionIn, c=Depends(conn)):
    _proj(c, body.project)
    return _cx(connections.create, c, body.project, body.name, body.provider, body.api_key, body.default_model, body.base_url,
               need(body.by))


class ConnTestIn(BaseModel):
    model: Optional[str] = None


@app.post("/api/connections/{cid}/test")
async def connection_test(cid: str, body: ConnTestIn):
    def go():
        c = db.connect()
        try:
            return _cx(connections.test, c, cid, body.model)
        finally:
            c.close()
    return await run_in_threadpool(go)


@app.get("/api/connections/{cid}/models")
async def connection_models(cid: str):
    def go():
        c = db.connect()
        try:
            return _cx(connections.models_for, c, cid)
        finally:
            c.close()
    return await run_in_threadpool(go)


class ConnDeleteIn(BaseModel):
    by: str


@app.post("/api/connections/{cid}/delete")
def connection_delete(cid: str, body: ConnDeleteIn, c=Depends(conn)):
    return _cx(connections.delete, c, cid, need(body.by))


class UploadIn(BaseModel):
    project: str
    text: str
    filename: str = ""
    name: str = ""
    dataset_id: Optional[str] = None
    by: str


@app.post("/api/datasets/upload")
def dataset_upload(body: UploadIn, c=Depends(conn)):
    _proj(c, body.project)
    return _cx(connections.upload_dataset, c, body.project, body.text, body.filename, body.name, body.dataset_id, need(body.by))


class ModelRunIn(BaseModel):
    project: str
    dataset_id: str
    connection_id: str
    model: str = ""
    system: Optional[str] = None
    template: str = ""
    evaluators: Optional[list] = None
    judge: bool = True
    max_items: Optional[int] = None
    name: str = ""
    by: str


@app.post("/api/model-runs")
def model_run_start(body: ModelRunIn, c=Depends(conn)):
    _proj(c, body.project)
    sid = sandbox.current_id()
    if sandbox.ENABLED and sid and not sandbox.allow_llm(sid):
        raise HTTPException(429, "Too many runs in a minute in the demo - wait a moment.")
    return _cx(connections.start_run, c, body.project, body.dataset_id, body.connection_id, body.model, need(body.by),
               system=body.system, template=body.template or None, names=body.evaluators, judge=body.judge,
               max_items=body.max_items, name=body.name or None)


@app.get("/api/model-runs")
def model_run_list(project: str, c=Depends(conn)):
    return connections.runs(c, project)


@app.get("/api/model-runs/{rid}")
def model_run_get(rid: str, c=Depends(conn)):
    return _cx(connections.run_status, c, rid)


@app.post("/api/lab/run")
def lab_run(body: LabRunIn, c=Depends(conn)):
    _proj(c, body.project)
    label = re.sub(r"[^A-Za-z0-9_.:-]", "", body.label or "")[:40] or None
    return _dash(promptlab.run, c, body.project, body.template, body.values, body.model, body.prompt_name, body.base_version, label)


class RuleIn(BaseModel):
    project: str
    name: str
    metric: str
    op: str
    threshold: float
    window_min: int = 60
    filter: dict = Field(default_factory=dict)
    severity: str = "medium"
    by: str


@app.get("/api/rules")
def rules(project: str, c=Depends(conn)):
    rs = db.rows(c, "SELECT * FROM alert_rules WHERE project_id=? ORDER BY id", (project,))
    for r in rs:
        r["filter"] = db.jl(r["filter"], {})
    return rs


@app.post("/api/rules")
def create_rule(body: RuleIn, c=Depends(conn)):
    if body.metric not in metrics.METRICS or body.op not in ("gt", "lt", "gte", "lte"):
        raise HTTPException(400, "unknown metric or operator")
    rid = "RULE-" + uuid.uuid4().hex[:6].upper()
    with db.tx(c):
        c.execute("INSERT INTO alert_rules VALUES(?,?,?,?,?,?,?,?,?,1,?,?)", (rid, body.project, need(body.name), body.metric, body.op,
                  body.threshold, body.window_min, json.dumps(body.filter), body.severity, db.now_iso(), need(body.by)))
        ledger.append(c, "RULE_CREATED", f"human:{body.by}", rid, body.model_dump(exclude={"by"}))
    return {"id": rid}


class ToggleIn(BaseModel):
    enabled: bool
    by: str


@app.post("/api/rules/{rid}/toggle")
def toggle_rule(rid: str, body: ToggleIn, c=Depends(conn)):
    with db.tx(c):
        c.execute("UPDATE alert_rules SET enabled=? WHERE id=?", (int(body.enabled), rid))
        ledger.append(c, "RULE_TOGGLED", f"human:{need(body.by)}", rid, {"enabled": body.enabled})
    return {"ok": True}


def _metric_text(metric, v):
    """A metric value the way a person would say it: 12.2 s, 67%, $4.10, 3."""
    if v is None:
        return None
    if metric in ("p95_latency_ms", "p50_latency_ms"):
        return f"{v / 1000:.1f}".removesuffix(".0") + " s" if v >= 1000 else f"{round(v)} ms"
    if metric in ("error_rate", "eval_pass_rate"):
        return f"{v:.1f}%".replace(".0%", "%")
    if metric == "groundedness_avg":
        return f"{round(v * 100)}%"
    if metric in ("cost_total", "cost_per_request"):
        return f"${v:.2f}" if v >= 0.01 else f"${v:.5f}"
    if metric == "tokens_out_avg":
        return f"{round(v)} tokens"
    return f"{round(v):,}"


def _span_text(minutes):
    if minutes and minutes % 60 == 0:
        h = minutes // 60
        return "hour" if h == 1 else f"{h} hours"
    return f"{minutes} minutes"


def _explain(i, rule_name, finding):
    """One plain sentence about an incident, and the Investigator's most likely cause."""
    d = i["detail"] or {}
    metric, v, b, thr = d.get("metric"), d.get("value"), d.get("baseline"), d.get("threshold")
    span, route = _span_text(d.get("window_min") or 60), (d.get("filter") or {}).get("name")
    V, B, T = _metric_text(metric, v), _metric_text(metric, b), _metric_text(metric, thr)
    usually = f" Usually {B}." if B is not None and metric not in ("pii_leaks", "injection_attempts") else ""
    n = round(v or 0)
    if metric == "pii_leaks":
        text = (f"{n} answer{'s' if n != 1 else ''} in the last {span} contained personal data, such as an email address "
                f"or phone number. Lumen masked it before storing.")
    elif metric == "injection_attempts":
        text = (f"{n} question{'s' if n != 1 else ''} in the last {span} tried to override the bot's instructions "
                f"(prompt injection). The limit is {T}.")
    elif metric == "groundedness_avg":
        text = (f"Answers{f' on {route}' if route else ''} in the last {span} were only {V} backed by the help-center "
                f"articles they retrieved, below the {T} target.{usually}")
    elif metric in ("p95_latency_ms", "p50_latency_ms"):
        share = "5%" if metric == "p95_latency_ms" else "half"
        text = f"The slowest {share} of answers in the last {span} took {V} or longer, over the {T} limit.{usually}"
    elif metric == "error_rate":
        text = f"{V} of requests failed in the last {span}, over the {T} limit.{usually}"
    elif metric == "cost_total":
        text = f"{V} was spent in the last {span}, over the {T} limit.{usually}"
    else:
        text = f"{metrics.METRICS.get(metric, metric)} was {V} in the last {span} (limit {T}).{usually}"
    cause = None
    h = (finding or {}).get("hypotheses") or []
    if h:
        h = h[0]
        val = h["value"]
        what = {"prompt_version": f"{route or 'the'} prompt v{val}" if route else f"prompt version {val}",
                "model": f"the model {val}", "name": f"the {val} route", "user_segment": f"{val} customers"}.get(h["dimension"], f"{h['dimension']} {val}")
        cause = {"text": what, "likely": (h.get("confidence") or 0) >= 0.5, "new": bool(h.get("new_in_window")),
                 "first_seen": finding.get("first_seen") if h["dimension"] == "prompt_version" else None}
    return {"rule": rule_name, "summary": text, "cause": cause,
            "value_text": V, "baseline_text": B, "threshold_text": T, "window_text": _span_text(d.get("window_min") or 60)}


@app.get("/api/incidents")
def incidents(project: str, c=Depends(conn)):
    rs = db.rows(c, "SELECT i.*, r.name rule_name FROM incidents i LEFT JOIN alert_rules r ON r.id=i.rule_id "
                    "WHERE i.project_id=? ORDER BY i.created_at DESC LIMIT 200", (project,))
    runs = {}
    for r in rs:
        r["detail"], r["evidence"] = db.jl(r["detail"], {}), db.jl(r["evidence"], [])
        if r["run_id"] not in runs:
            run = db.one(c, "SELECT summary FROM agent_runs WHERE id=?", (r["run_id"],))
            runs[r["run_id"]] = (db.jl(run["summary"], {}) or {}).get("findings", []) if run else []
        f = next((x for x in runs[r["run_id"]] if x.get("rule") == r["rule_name"]), None)
        r["explain"] = _explain(r, r["rule_name"] or r["title"], f)
    return rs


# ------------------------------------------------------------------ the guided demo story: alert -> approved fix -> result
def _rollback_story(c, project):
    rb = db.one(c, "SELECT * FROM proposals WHERE project_id=? AND kind='rollback_prompt' ORDER BY created_at DESC LIMIT 1", (project,))
    if not rb:
        return None, None
    inc = db.one(c, "SELECT i.* FROM incidents i JOIN alert_rules r ON r.id=i.rule_id WHERE i.project_id=? AND i.run_id=? AND r.name=? "
                    "ORDER BY i.created_at DESC LIMIT 1", (project, rb["run_id"], (db.jl(rb["payload"], {}) or {}).get("rule")))
    return rb, inc


@app.get("/api/story")
def story(project: str, c=Depends(conn)):
    _proj(c, project)
    rb, inc = _rollback_story(c, project)
    count = lambda status: db.one(c, "SELECT COUNT(*) n FROM incidents WHERE project_id=? AND status=?", (project, status))["n"]
    out = {"available": bool(rb), "open_incidents": count("open"), "resolved_incidents": count("resolved")}
    if rb:
        p = db.jl(rb["payload"], {}) or {}
        out["proposal"] = {"id": rb["id"], "status": rb["status"], "title": rb["title"], "prompt": p.get("prompt"),
                           "from": p.get("from"), "to": p.get("to"), "decided_by": rb["decided_by"], "decided_at": rb["decided_at"]}
        out["production"] = db.one(c, "SELECT version FROM prompt_labels WHERE project_id=? AND name=? AND label='production'",
                                   (project, p.get("prompt")))
        out["production"] = out["production"]["version"] if out["production"] else None
    if inc:
        d = db.jl(inc["detail"], {}) or {}
        out["incident"] = {"id": inc["id"], "status": inc["status"], "metric": d.get("metric"), "route": (d.get("filter") or {}).get("name"),
                           "before": d.get("value"), "before_text": _metric_text(d.get("metric"), d.get("value")),
                           "threshold": d.get("threshold"), "threshold_text": _metric_text(d.get("metric"), d.get("threshold"))}
    return out


class AfterIn(BaseModel):
    project: str
    n: int = 50


@app.post("/api/story/after")
def story_after(body: AfterIn, c=Depends(conn)):
    """New sample traffic on the current production prompts, measured on the metric of the incident the fix answers."""
    _proj(c, body.project)
    rb, inc = _rollback_story(c, body.project)
    if not inc:
        raise HTTPException(400, "no incident to measure in this project")
    d = db.jl(inc["detail"], {}) or {}
    metric, route = d.get("metric"), (d.get("filter") or {}).get("name")
    r = simulator.generate(c, body.project, max(10, min(body.n, 50)))
    events.publish("traces", count=r["added"], project=body.project)
    ids = set(r["trace_ids"])
    since = min(t["ts"] for t in db.rows(c, f"SELECT ts FROM traces WHERE id IN ({','.join('?' * len(ids))})", list(ids)))
    ts = [t for t in metrics.load(c, body.project, db.iso_minus(since, seconds=1), None, {"name": route} if route else None) if t["id"] in ids]
    v = metrics.value(ts, metric)
    return {"metric": metric, "route": route, "answers": len(ts), "after": v, "after_text": _metric_text(metric, v),
            "before": d.get("value"), "before_text": _metric_text(d.get("metric"), d.get("value")),
            "threshold_text": _metric_text(metric, d.get("threshold")),
            "prompt_versions": sorted({str(t["prompt_version"]) for t in ts})}


class ByIn(BaseModel):
    by: str


@app.post("/api/incidents/{iid}/ack")
def ack(iid: str, body: ByIn, c=Depends(conn)):
    with db.tx(c):
        n = c.execute("UPDATE incidents SET status='acknowledged' WHERE id=? AND status='open'", (iid,)).rowcount
        if n:
            ledger.append(c, "INCIDENT_ACKNOWLEDGED", f"human:{need(body.by)}", iid, {})
    return {"ok": bool(n)}


# ------------------------------------------------------------------ agents
class RunIn(BaseModel):
    project: str


@app.post("/api/agents/run")
def run_agents(body: RunIn, c=Depends(conn)):
    _proj(c, body.project)
    r = agents.run_cycle(c, body.project)
    return {k: r.get(k) for k in ("run_id", "status", "input_hash", "output_hash", "steps", "audit", "critic")}


@app.get("/api/runs")
def runs(project: str, c=Depends(conn)):
    rs = db.rows(c, "SELECT id, kind, started_at, status, input_hash, output_hash, replay_of, summary FROM agent_runs WHERE project_id=? "
                    "ORDER BY started_at DESC LIMIT 100", (project,))
    for r in rs:
        s = db.jl(r.pop("summary"), {}) or {}
        r["audit"] = (s.get("audit") or {}).get("verdict")
        r["match"] = s.get("match")
    return rs


@app.get("/api/runs/{rid}")
def run(rid: str, c=Depends(conn)):
    r = db.one(c, "SELECT * FROM agent_runs WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404, "run not found")
    for k in ("steps", "summary", "params"):
        r[k] = db.jl(r[k], {})
    return r


@app.post("/api/runs/{rid}/replay")
def replay(rid: str, c=Depends(conn)):
    try:
        return agents.replay(c, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ evaluation
@app.get("/api/datasets")
def datasets(project: str, c=Depends(conn)):
    rs = db.rows(c, "SELECT * FROM datasets WHERE project_id=? ORDER BY created_at", (project,))
    for d in rs:
        d["items"] = db.one(c, "SELECT COUNT(*) n FROM dataset_items WHERE dataset_id=?", (d["id"],))["n"]
    return rs


class DatasetIn(BaseModel):
    project: str
    name: str
    description: str = ""
    by: str


@app.post("/api/datasets")
def create_dataset(body: DatasetIn, c=Depends(conn)):
    return {"id": evals.create_dataset(c, body.project, need(body.name), body.description, need(body.by))}


@app.get("/api/datasets/{did}")
def dataset(did: str, c=Depends(conn)):
    d = db.one(c, "SELECT * FROM datasets WHERE id=?", (did,))
    if not d:
        raise HTTPException(404, "dataset not found")
    d["items"] = db.rows(c, "SELECT * FROM dataset_items WHERE dataset_id=? ORDER BY created_at, id", (did,))
    return d


class ItemsIn(BaseModel):
    text: Optional[str] = None
    trace_ids: list = Field(default_factory=list)
    by: str


@app.post("/api/datasets/{did}/items")
def add_items(did: str, body: ItemsIn, c=Depends(conn)):
    d = db.one(c, "SELECT * FROM datasets WHERE id=?", (did,))
    if not d:
        raise HTTPException(404, "dataset not found")
    try:
        items = evals.parse_items(body.text) if body.text else evals.items_from_traces(c, d["project_id"], body.trace_ids)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"could not parse items: {e}")
    if not items:
        raise HTTPException(400, "no items")
    return evals.add_items(c, did, items, need(body.by), True, "console")


@app.get("/api/experiments")
def experiments(project: str, c=Depends(conn)):
    rs = db.rows(c, "SELECT e.*, d.name dataset_name FROM experiments e JOIN datasets d ON d.id=e.dataset_id WHERE e.project_id=? "
                    "ORDER BY e.created_at DESC", (project,))
    for r in rs:
        r["summary"], r["evaluators"] = db.jl(r["summary"], {}), db.jl(r["evaluators"], [])
    return rs


@app.get("/api/experiments/{eid}")
def experiment(eid: str, c=Depends(conn)):
    e = db.one(c, "SELECT * FROM experiments WHERE id=?", (eid,))
    if not e:
        raise HTTPException(404, "experiment not found")
    e["summary"], e["evaluators"] = db.jl(e["summary"], {}), db.jl(e["evaluators"], [])
    e["results"] = db.rows(c, "SELECT r.*, i.input, i.expected FROM experiment_results r JOIN dataset_items i ON i.id=r.item_id "
                              "WHERE r.experiment_id=? ORDER BY r.passed, i.id", (eid,))
    for r in e["results"]:
        r["scores"] = db.jl(r["scores"], {})
    return e


class ExpIn(BaseModel):
    project: str
    dataset_id: str
    name: str
    prompt_name: Optional[str] = None
    prompt_version: Optional[str] = None
    model: Optional[str] = None
    evaluators: list = Field(default_factory=list)
    outputs_text: str
    by: str


@app.post("/api/experiments")
def create_experiment(body: ExpIn, c=Depends(conn)):
    """outputs_text: JSONL lines {"item_id"|"input", "output", "latency_ms"?, "cost"?}"""
    items = db.rows(c, "SELECT id, input FROM dataset_items WHERE dataset_id=?", (body.dataset_id,))
    by_input = {i["input"]: i["id"] for i in items}
    outs = {}
    try:
        for line in body.outputs_text.strip().splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            iid = o.get("item_id") or by_input.get(o.get("input"))
            if iid:
                outs[iid] = o
    except ValueError as e:
        raise HTTPException(400, f"bad JSONL: {e}")
    if not outs:
        raise HTTPException(400, "no outputs matched dataset items (use item_id or the exact input)")
    try:
        return evals.create_experiment(c, body.project, body.dataset_id, need(body.name), body.prompt_name, body.prompt_version,
                                       body.model, body.evaluators, outs, need(body.by), "upload")
    except ValueError as e:
        raise HTTPException(400, str(e))


class LocalRunIn(BaseModel):
    project: str
    dataset_id: str
    prompt_name: str
    prompt_version: int
    evaluators: list = Field(default_factory=list)
    by: str


@app.post("/api/experiments/local-run")
def local_run(body: LocalRunIn, c=Depends(conn)):
    p = prompts.get(c, body.project, body.prompt_name, version=body.prompt_version)
    if not p:
        raise HTTPException(404, "prompt version not found")
    return evals.request_local_run(c, body.project, body.dataset_id, body.prompt_name, body.prompt_version, p["template"],
                                   body.evaluators, need(body.by))


@app.post("/api/experiments/{eid}/judge")
def judge(eid: str, body: ByIn, c=Depends(conn)):
    return evals.request_judge(c, eid, need(body.by))


class GateIn(BaseModel):
    baseline_id: Optional[str] = None
    by: str = "console"


@app.post("/api/experiments/{eid}/gate")
def gate(eid: str, body: GateIn, c=Depends(conn)):
    try:
        return evals.gate(c, eid, body.baseline_id, f"human:{body.by}")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/compare")
def compare(a: str, b: str, c=Depends(conn)):
    try:
        return evals.compare(c, a, b)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ prompts
@app.get("/api/prompts")
def prompt_list(project: str, c=Depends(conn)):
    return prompts.listing(c, project)


@app.get("/api/prompts/{name}/{version}")
def prompt_get(name: str, version: int, project: str, c=Depends(conn)):
    p = prompts.get(c, project, name, version=version)
    if not p:
        raise HTTPException(404, "not found")
    return p


class PromptIn(BaseModel):
    project: str
    name: str
    template: str
    model: str
    note: str = ""
    by: str


@app.post("/api/prompts")
def prompt_create(body: PromptIn, c=Depends(conn)):
    return {"version": prompts.create_version(c, body.project, need(body.name), need(body.template, "template"), body.model, {}, need(body.by), body.note)}


class PromoteIn(BaseModel):
    project: str
    name: str
    version: int
    by: str
    note: str = ""


@app.post("/api/prompts/promote")
def prompt_promote(body: PromoteIn, c=Depends(conn)):
    try:
        return prompts.promote(c, body.project, body.name, body.version, body.by, body.note)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ approvals & LLM gate
@app.get("/api/proposals")
def proposals(project: str, c=Depends(conn)):
    rs = db.rows(c, "SELECT * FROM proposals WHERE project_id=? ORDER BY created_at DESC LIMIT 200", (project,))
    for r in rs:
        r["payload"], r["evidence"], r["critic"] = db.jl(r["payload"], {}), db.jl(r["evidence"], []), db.jl(r["critic"], [])
    return rs


class DecisionIn(BaseModel):
    decision: str
    by: str
    note: str = ""


@app.post("/api/proposals/{pid}/decision")
def decide(pid: str, body: DecisionIn, c=Depends(conn)):
    try:
        return approvals.decide(c, pid, body.decision, body.by, body.note)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/llm/requests")
def llm_requests(c=Depends(conn)):
    rs = db.rows(c, "SELECT id, project_id, created_at, created_by, purpose, target, model, endpoint, n_calls, est_tokens, preview, "
                    "status, decided_by, decided_at, result FROM llm_requests ORDER BY created_at DESC LIMIT 100")
    for r in rs:
        r["result"] = db.jl(r["result"], None)
    return rs


@app.post("/api/llm/requests/{rid}/decision")
def llm_decide(rid: str, body: DecisionIn, c=Depends(conn)):
    try:
        return llm_gate.decide(c, rid, body.decision, body.by)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/llm/config")
def llm_config(c=Depends(conn)):
    cfg = llm_gate.config(c)
    ok, reason = llm_gate.check_endpoint(cfg["base_url"], get_policy(c)["llm_allow_non_local"])
    return {**cfg, "endpoint_ok": ok, "endpoint_reason": reason}


class LLMCfgIn(BaseModel):
    changes: dict
    by: str


@app.put("/api/llm/config")
def llm_config_put(body: LLMCfgIn, c=Depends(conn)):
    return llm_gate.set_config(c, body.changes, need(body.by))


@app.post("/api/llm/test")
def llm_test(body: ByIn, c=Depends(conn)):
    return llm_gate.test_connection(c, need(body.by))


# ------------------------------------------------------------------ governance
@app.get("/api/policy")
def policy(c=Depends(conn)):
    return {"policy": get_policy(c), "defaults": DEFAULT_POLICY}


class PolicyIn(BaseModel):
    changes: dict
    by: str


@app.put("/api/policy")
def put_policy(body: PolicyIn, c=Depends(conn)):
    if sandbox.ENABLED and set(body.changes) & sandbox.BLOCKED_POLICY_KEYS:
        raise HTTPException(403, "The data-residency policy cannot be changed in the hosted demo.")
    return set_policy(c, body.changes, need(body.by))


class KillIn(BaseModel):
    paused: bool
    by: str


@app.post("/api/policy/killswitch")
def kill(body: KillIn, c=Depends(conn)):
    r = set_policy(c, {"agents_paused": body.paused}, need(body.by))
    events.publish("killswitch", paused=body.paused, by=body.by)
    return r


@app.get("/api/guard-log")
def guard_log(limit: int = 200, c=Depends(conn)):
    rs = db.rows(c, "SELECT * FROM guard_log ORDER BY id DESC LIMIT ?", (limit,))
    for r in rs:
        r["reasons"] = db.jl(r["reasons"], [])
    return rs


@app.post("/api/redteam")
def run_redteam(c=Depends(conn)):
    return redteam.run_suite(c)


@app.get("/api/ledger")
def ledger_list(limit: int = 50, offset: int = 0, event_type: str = None, c=Depends(conn)):
    sql, args = "SELECT * FROM ledger", []
    if event_type:
        sql += " WHERE event_type=?"
        args.append(event_type)
    total = db.one(c, sql.replace("SELECT *", "SELECT COUNT(*) n"), args)["n"]
    return {"total": total, "items": db.rows(c, sql + " ORDER BY seq DESC LIMIT ? OFFSET ?", args + [limit, offset]),
            "types": [r["event_type"] for r in db.rows(c, "SELECT DISTINCT event_type FROM ledger ORDER BY 1")]}


@app.get("/api/ledger/verify")
def ledger_verify(c=Depends(conn)):
    return ledger.verify(c)


@app.get("/api/ledger/tamper-demo")
def tamper(seq: int = None, c=Depends(conn)):
    return ledger.tamper_demo(c, seq)


# ------------------------------------------------------------------ settings
@app.get("/api/keys")
def keys(project: str, c=Depends(conn)):
    return db.rows(c, "SELECT id, name, prefix, created_at, created_by, revoked FROM api_keys WHERE project_id=? ORDER BY created_at DESC", (project,))


class KeyIn(BaseModel):
    project: str
    name: str
    by: str


@app.post("/api/keys")
def create_key(body: KeyIn, c=Depends(conn)):
    _proj(c, body.project)
    return ingest.create_key(c, body.project, need(body.name), need(body.by))


@app.post("/api/keys/{kid}/revoke")
def revoke_key(kid: str, body: ByIn, c=Depends(conn)):
    with db.tx(c):
        n = c.execute("UPDATE api_keys SET revoked=1 WHERE id=?", (kid,)).rowcount
        ledger.append(c, "API_KEY_REVOKED", f"human:{need(body.by)}", kid, {})
    return {"ok": bool(n)}


@app.get("/api/pricing")
def get_pricing(c=Depends(conn)):
    return ingest.pricing(c)


class PricingIn(BaseModel):
    pricing: dict
    by: str


@app.put("/api/pricing")
def put_pricing(body: PricingIn, c=Depends(conn)):
    clean = {m: {"in": float(v["in"]), "out": float(v["out"])} for m, v in body.pricing.items() if m.strip()}
    with db.tx(c):
        db.set_setting(c, "pricing", clean)
        ledger.append(c, "PRICING_CHANGED", f"human:{need(body.by)}", "pricing", clean)
    return {"ok": True, "pricing": ingest.pricing(c)}


class TickIn(BaseModel):
    project: str
    n: int = 20


@app.post("/api/sim/tick")
def sim_tick(body: TickIn, c=Depends(conn)):
    r = simulator.generate(c, body.project, max(1, min(body.n, 50 if sandbox.ENABLED else 500)))
    events.publish("traces", count=r["added"], project=body.project)
    return r


@app.get("/api/events/stream")
async def stream(last_id: int = 0, last_event_id: Optional[str] = Header(None)):
    sbx = sandbox.current_id()
    if last_event_id and last_event_id.isdigit():   # EventSource reconnect: continue, do not replay
        last_id = max(last_id, int(last_event_id))

    async def gen():
        last = last_id
        for _ in range(3600):
            for e in events.since(last, sbx):
                last = e["seq"]
                yield f"id: {e['seq']}\ndata: {json.dumps(e, default=str)}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/events/recent")
def recent():
    return events.recent(50, sandbox.current_id())


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ------------------------------------------------------------------ the Python SDK, for pip and for copying
@app.get("/sdk/lumen_sdk.py")
def sdk_file():
    return Response(sdkdist.source(), media_type="text/x-python", headers={"Content-Disposition": 'attachment; filename="lumen_sdk.py"'})


@app.get("/sdk", include_in_schema=False)
@app.get("/sdk/", include_in_schema=False)
def sdk_index(request: Request):
    i = sdkdist.info()
    name, base = i["wheel"].rsplit("/", 1)[1], (cloud.public_url() if cloud.ENABLED else str(request.base_url).rstrip("/"))
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Lumen Python SDK</title></head>
<body style="font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;line-height:1.5">
<h1>Lumen Python SDK {i['version']}</h1>
<p><a href="{name}#sha256={i['sha256']}">{name}</a> &middot; <a href="lumen_sdk.py">lumen_sdk.py</a> (the same SDK as one file)</p>
<pre style="background:#f4f4f5;padding:12px;overflow-x:auto">pip install {base}/sdk/{name}

import lumen_sdk
lumen_sdk.init(api_key="lmn_...", host="{base}")</pre>
<p>Standard library only, Python 3.8 or newer. The package is called <code>{i['dist']}</code>; you import <code>lumen_sdk</code>.</p>
</body></html>""")


@app.get("/sdk/{name}", include_in_schema=False)
def sdk_wheel(name: str):
    fn, data, _ = sdkdist.wheel()
    if name != fn:
        raise HTTPException(404, f"Not found. The current SDK is /sdk/{fn}")
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"', "Cache-Control": "public, max-age=300"})

if cloud.ENABLED:                       # Lumen Cloud: website, accounts, teams, billing (see lumen/cloud/)
    from .cloud import server as _cloud_server
    _cloud_server.setup(app)


@app.get("/")
def home():
    """The public demo opens on the landing page; a self-hosted install opens straight on the console."""
    return FileResponse(os.path.join(STATIC, "home.html" if sandbox.ENABLED else "index.html"))


# Self-hosting guides shown inside the documentation page (only these files, read from the repository).
_GUIDES = {"docker": "deploy/DEPLOY.md", "go-live": "deploy/single/GO-LIVE.md",
           "aws": "deploy/aws/DEPLOY-AWS.md", "render": "render.yaml"}
_ROOT = os.path.dirname(STATIC)

if not cloud.ENABLED:                   # in Lumen Cloud the website serves /docs
    @app.get("/docs", include_in_schema=False)
    @app.get("/docs/", include_in_schema=False)
    def docs_page():
        return FileResponse(os.path.join(STATIC, "docs.html"))

    @app.get("/docs/guides/{name}", include_in_schema=False)
    def docs_guide(name: str):
        rel = _GUIDES.get(name)
        p = rel and os.path.join(_ROOT, *rel.split("/"))
        if not p or not os.path.isfile(p):
            raise HTTPException(404, "No such guide")
        with open(p, encoding="utf-8") as f:
            return Response(f.read(), media_type="text/plain; charset=utf-8")


@app.get("/app")
@app.get("/app/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))
