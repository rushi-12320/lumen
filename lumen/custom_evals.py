"""Custom evaluators: rules your team writes, run automatically on every new trace that matches a search.

Each evaluator writes a score (source "eval") named after itself, so its results show up everywhere scores do: the trace
viewer, Tracing search (scores.<name>:<1), Scores, Dashboards and alerts. No LLM is needed for any of these rules.

Kinds and their settings:
    contains      {"words": [...], "mode": "any"|"all", "field": "output"|"input"}   1 when the text has them
    not_contains  {"words": [...], "field": ...}                                     1 when it has none of them
    regex         {"pattern": "...", "should_match": true, "field": ...}
    length        {"min": 0, "max": 600}                                              1 when the answer length is inside
    json          {"required_keys": [...]}                                            1 when the answer is a JSON object with them
    latency       {"max_ms": 4000}                                                    1 when the trace was at least this fast
    cost          {"max_usd": 0.002}                                                  1 when the trace cost at most this
"""
import hashlib
import json
import re
import uuid

from . import explore, ledger
from .db import now_iso, one, rows, tx
from .feedback import NAME, NotFound

KINDS = {
    "contains": "Answer contains words",
    "not_contains": "Answer avoids words",
    "regex": "Matches a pattern",
    "length": "Answer length",
    "json": "Valid JSON with keys",
    "latency": "Fast enough",
    "cost": "Cheap enough",
}
TEXT_MAX = 20000
MAX_EVALUATORS = 30
BACKFILL_MAX = 5000
NESTED = re.compile(r"\([^)]*[+*][^)]*\)\s*[+*{]")   # (a+)+ style patterns can take forever on some inputs


def _words(v):
    if isinstance(v, str):
        v = [w for w in re.split(r"[,\n]", v)]
    if not isinstance(v, list):
        raise ValueError("words: a list, or text separated by commas")
    out = [str(w).strip()[:80] for w in v if str(w).strip()]
    if not out or len(out) > 50:
        raise ValueError("give between 1 and 50 words or phrases")
    return out


def _field(cfg):
    f = cfg.get("field") or "output"
    if f not in ("output", "input"):
        raise ValueError("field must be output or input")
    return f


def _num(v, what, lo=0.0, hi=1e9):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if not lo <= x <= hi:
        raise ValueError(f"{what} must be between {lo:g} and {hi:g}")
    return x


def clean(body):
    """Validate an evaluator definition -> dict ready to store or test."""
    name = str(body.get("name") or "").strip()
    if not NAME.match(name):
        raise ValueError("name: 1-64 characters, letters, digits and _ . : - (it becomes the score name)")
    kind = str(body.get("kind") or "")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    raw = body.get("config") or {}
    if not isinstance(raw, dict):
        raise ValueError("config must be an object")
    cfg = {}
    if kind in ("contains", "not_contains"):
        cfg = {"words": _words(raw.get("words")), "field": _field(raw)}
        if kind == "contains":
            cfg["mode"] = "all" if raw.get("mode") == "all" else "any"
    elif kind == "regex":
        pat = str(raw.get("pattern") or "")
        if not pat or len(pat) > 200:
            raise ValueError("pattern: 1-200 characters")
        if NESTED.search(pat):
            raise ValueError("nested repeats like (a+)+ are not allowed: they can be extremely slow")
        try:
            re.compile(pat)
        except re.error as e:
            raise ValueError(f"pattern: {e}") from None
        cfg = {"pattern": pat, "should_match": raw.get("should_match", True) is not False, "field": _field(raw)}
    elif kind == "length":
        lo, hi = _num(raw.get("min", 0) or 0, "min", 0, 1e6), _num(raw.get("max", 1e6) or 1e6, "max", 1, 1e6)
        if lo > hi:
            raise ValueError("min must not be more than max")
        cfg = {"min": int(lo), "max": int(hi)}
    elif kind == "json":
        keys = raw.get("required_keys") or []
        cfg = {"required_keys": _words(keys) if keys else []}
    elif kind == "latency":
        cfg = {"max_ms": _num(raw.get("max_ms"), "max_ms", 1, 3.6e6)}
    elif kind == "cost":
        cfg = {"max_usd": _num(raw.get("max_usd"), "max_usd", 0, 1000)}
    q = str(body.get("query") or "").strip()[:500]
    explore.parse(q)
    return {"name": name, "kind": kind, "config": cfg, "query": q, "description": str(body.get("description") or "").strip()[:300]}


def judge(ev, t):
    """-> (value 0/1, reason) for one trace row."""
    kind, cfg = ev["kind"], ev["config"]
    if kind in ("contains", "not_contains", "regex"):
        text = (t.get(cfg["field"]) or "")[:TEXT_MAX]
        if kind == "regex":
            hit = re.search(cfg["pattern"], text, re.I) is not None
            ok = hit == cfg["should_match"]
            return int(ok), ("matches" if hit else "does not match") + " the pattern"
        low = text.lower()
        found = [w for w in cfg["words"] if w.lower() in low]
        if kind == "not_contains":
            return int(not found), (f"contains {', '.join(found[:3])}" if found else "none of the words")
        ok = len(found) == len(cfg["words"]) if cfg["mode"] == "all" else bool(found)
        return int(ok), (f"has {', '.join(found[:3])}" if found else "none of the words")
    if kind == "length":
        n = len(t.get("output") or "")
        return int(cfg["min"] <= n <= cfg["max"]), f"{n} characters"
    if kind == "json":
        try:
            obj = json.loads(t.get("output") or "")
        except ValueError:
            return 0, "not valid JSON"
        if not isinstance(obj, dict):
            return 0, "JSON, but not an object"
        missing = [k for k in cfg["required_keys"] if k not in obj]
        return int(not missing), (f"missing {', '.join(missing)}" if missing else "valid")
    if kind == "latency":
        v = t.get("latency_ms") or 0
        return int(v <= cfg["max_ms"]), f"{v / 1000:.1f} s"
    if kind == "cost":
        v = t.get("cost") or 0
        return int(v <= cfg["max_usd"]), f"${v:.5f}"
    raise ValueError(kind)


def _candidates(conn, project, ev, trace_ids=None, hours=None, limit=BACKFILL_MAX):
    w, a = explore.where(project, hours, ev["query"])
    if trace_ids is not None:
        if not trace_ids:
            return []
        w += f" AND t.id IN ({','.join('?' * len(trace_ids))})"
        a = a + list(trace_ids)
    return rows(conn, f"SELECT t.id, t.input, t.output, t.latency_ms, t.cost FROM traces t WHERE {w} ORDER BY t.ts DESC LIMIT ?",
                a + [limit])


def test(conn, project, body, n=20):
    """Try a definition on recent matching traces without saving anything."""
    ev = clean(body)
    items = _candidates(conn, project, ev, limit=max(1, min(int(n), 50)))
    res = []
    for t in items:
        v, why = judge(ev, t)
        res.append({"trace_id": t["id"], "value": v, "why": why, "input": (t["input"] or "")[:140], "output": (t["output"] or "")[:200]})
    passed = sum(r["value"] for r in res)
    return {"tested": len(res), "passed": passed, "pass_rate": round(100 * passed / len(res), 1) if res else None, "results": res}


def _row(r):
    r["config"] = json.loads(r["config"] or "{}")
    r["enabled"] = bool(r["enabled"])
    return r


def listing(conn, project):
    out = [_row(r) for r in rows(conn, "SELECT * FROM evaluator_defs WHERE project_id=? ORDER BY created_at", (project,))]
    stats = {r["name"]: r for r in rows(conn, "SELECT name, COUNT(*) n, AVG(value) avg, MAX(created_at) last FROM scores "
                                              "WHERE project_id=? AND source='eval' GROUP BY name", (project,))}
    for e in out:
        s = stats.get(e["name"]) or {}
        e["scored"], e["pass_rate"], e["last_run"] = s.get("n", 0), (round(100 * s["avg"], 1) if s.get("avg") is not None else None), s.get("last")
    return out


def get(conn, project, eid):
    r = one(conn, "SELECT * FROM evaluator_defs WHERE project_id=? AND id=?", (project, eid))
    if not r:
        raise NotFound("evaluator not found")
    return _row(r)


def create(conn, project, body, by, backfill_hours=24):
    by = (by or "").strip()
    if not by:
        raise ValueError("a name is required")
    ev = clean(body)
    if one(conn, "SELECT 1 FROM evaluator_defs WHERE project_id=? AND name=?", (project, ev["name"])):
        raise ValueError(f"an evaluator called {ev['name']} already exists")
    if (one(conn, "SELECT COUNT(*) n FROM evaluator_defs WHERE project_id=?", (project,)) or {"n": 0})["n"] >= MAX_EVALUATORS:
        raise ValueError(f"up to {MAX_EVALUATORS} evaluators per project")
    eid = "EVL-" + uuid.uuid4().hex[:10].upper()
    with tx(conn):
        conn.execute("INSERT INTO evaluator_defs VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (eid, project, ev["name"], ev["kind"], json.dumps(ev["config"]), ev["query"], ev["description"], 1, now_iso(), by))
        ledger.append(conn, "EVALUATOR_CREATED", f"human:{by}", eid, {"name": ev["name"], "kind": ev["kind"], "query": ev["query"]})
    res = run(conn, project, eid, hours=backfill_hours) if backfill_hours else {"evaluated": 0}
    return {**get(conn, project, eid), "backfill": res}


def set_enabled(conn, project, eid, enabled, by):
    get(conn, project, eid)
    with tx(conn):
        conn.execute("UPDATE evaluator_defs SET enabled=? WHERE project_id=? AND id=?", (int(bool(enabled)), project, eid))
        ledger.append(conn, "EVALUATOR_" + ("ENABLED" if enabled else "PAUSED"), f"human:{by or 'unknown'}", eid, {})
    return get(conn, project, eid)


def delete(conn, project, eid, by, keep_scores=True):
    ev = get(conn, project, eid)
    with tx(conn):
        conn.execute("DELETE FROM evaluator_defs WHERE project_id=? AND id=?", (project, eid))
        if not keep_scores:
            conn.execute("DELETE FROM scores WHERE project_id=? AND created_by=?", (project, f"evaluator:{eid}"))
        ledger.append(conn, "EVALUATOR_DELETED", f"human:{by or 'unknown'}", eid, {"name": ev["name"], "kept_scores": keep_scores})
    return {"ok": True}


def run(conn, project, eid, trace_ids=None, hours=None):
    """Score matching traces (all within `hours`, or just `trace_ids`). Re-running replaces this evaluator's earlier scores."""
    ev = get(conn, project, eid)
    items = _candidates(conn, project, ev, trace_ids, hours)
    if not items:
        return {"evaluated": 0, "passed": 0}
    now, by = now_iso(), f"evaluator:{eid}"
    passed = 0
    with tx(conn):
        for t in items:
            v, why = judge(ev, t)
            passed += v
            sid = "SCR-E" + hashlib.sha1(f"{eid}:{t['id']}".encode()).hexdigest()[:12].upper()
            conn.execute("INSERT OR REPLACE INTO scores(id,project_id,trace_id,name,value,comment,source,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                         (sid, project, t["id"], ev["name"], float(v), why, "eval", now, by))
        if trace_ids is None:
            ledger.append(conn, "EVALUATOR_RUN", by, project, {"evaluated": len(items), "passed": passed, "hours": hours})
    return {"evaluated": len(items), "passed": passed}


def on_ingest(conn, project, trace_ids):
    """Called after new traces are stored: every enabled evaluator scores the ones its search matches."""
    if not trace_ids:
        return
    ids = list(trace_ids)
    for e in rows(conn, "SELECT id FROM evaluator_defs WHERE project_id=? AND enabled=1", (project,)):
        for i in range(0, len(ids), 500):
            run(conn, project, e["id"], trace_ids=ids[i:i + 500])
