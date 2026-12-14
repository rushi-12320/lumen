"""Scores, the human review queue, and the per-session and per-user views.

* A score is a number attached to a trace: a person's rating in the console (source "human"), or feedback your app
  sends with the SDK or REST API (source "api"), e.g. user_feedback = 1 for thumbs up and 0 for thumbs down.
* The review queue lists traces waiting for a person to rate them. Rating a queued trace marks it reviewed.
* Sessions group the traces of one conversation (session_id); users group everything one end user did (user_id).
Comments are masked for personal data before storage, like trace text.
"""
import math
import re
import uuid
from datetime import datetime

from . import ledger
from .db import jl, now_iso, one, rows, tx
from .guardrails import get_policy
from .redact import redact

NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
FEEDBACK = "user_feedback"          # the conventional name for end-user thumbs: 1 = up, 0 = down
TEXT_MAX = 4000


class NotFound(LookupError):
    pass


def _cut(v, n=TEXT_MAX):
    return v if v is None or len(v) <= n else v[:n] + "…"


# ------------------------------------------------------------------ scores
def _clean(conn, project_id, s, source):
    """A score may follow a score config (by config_id, or because its name matches one): then its value is checked
    against the config, and categorical / boolean scores keep their label in string_value."""
    from . import annotation
    if not isinstance(s, dict):
        raise ValueError("each score must be an object")
    cfg = None
    if s.get("config_id"):
        try:
            cfg = annotation.config(conn, project_id, str(s["config_id"]))
        except annotation.NotFound:
            raise ValueError(f"score config {s['config_id']} not found") from None
        s = {**s, "name": s.get("name") or cfg["name"]}
    name = str(s.get("name") or "").strip()
    if not NAME.match(name):
        raise ValueError("score name: 1-64 characters, letters, digits and _ . : -")
    if cfg and cfg["name"] != name:
        raise ValueError(f"score config {cfg['id']} is for {cfg['name']}, not {name}")
    cfg = cfg or annotation.config_by_name(conn, project_id, name)
    label, dtype = None, None
    if cfg:
        value, label = annotation.apply_config(cfg, s.get("value"), s.get("string_value"))
        dtype = cfg["data_type"]
    elif str(s.get("data_type") or "").upper() == "CATEGORICAL" and isinstance(s.get("value"), str):
        value, label, dtype = None, s["value"].strip()[:60], "CATEGORICAL"       # a label with no number
        if not label:
            raise ValueError("a categorical score needs a label")
    else:
        v = s.get("value")
        if isinstance(v, bool):
            v, dtype, label = int(v), "BOOLEAN", "True" if v else "False"
        try:
            value = float(v)
        except (TypeError, ValueError):
            raise ValueError("score value must be a number") from None
        if not math.isfinite(value) or abs(value) > 1e6:
            raise ValueError("score value must be a finite number up to 1,000,000")
        dtype = dtype or ("BOOLEAN" if str(s.get("data_type") or "").upper() == "BOOLEAN" and value in (0, 1) else "NUMERIC")
        if dtype == "BOOLEAN" and label is None:
            label = "True" if value else "False"
    tid = str(s.get("trace_id") or "").strip()[:200]
    if not tid:
        raise ValueError("trace_id required")
    t = one(conn, "SELECT project_id FROM traces WHERE id=?", (tid,))
    if t and t["project_id"] != project_id or not t and source == "human":
        raise NotFound(f"trace {tid} not found")          # API scores may arrive before their trace; console ones may not
    comment = str(s.get("comment") or "").strip()[:2000]
    if comment and get_policy(conn).get("redact_pii", True):
        comment = redact(comment)[0]
    return tid, name, value, comment or None, dtype, label, cfg["id"] if cfg else None


def add_scores(conn, project_id, items, source, by, queue_id=None):
    """-> list of {id, trace_id, reviewed}. All or nothing."""
    by = (by or "").strip()
    if not by:
        raise ValueError("a name is required")
    clean = [_clean(conn, project_id, s, source) for s in items]
    out, now = [], now_iso()
    with tx(conn):
        for tid, name, value, comment, dtype, label, cid in clean:
            sid = "SCR-" + uuid.uuid4().hex[:10].upper()
            conn.execute("INSERT INTO scores(id,project_id,trace_id,name,value,comment,source,created_at,created_by,data_type,string_value,"
                         "config_id,queue_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (sid, project_id, tid, name, value, comment, source, now, by, dtype, label, cid, queue_id))
            reviewed = 0
            if source == "human":
                reviewed = conn.execute("UPDATE review_queue SET status='done', done_by=?, done_at=? WHERE project_id=? AND trace_id=? "
                                        "AND status='pending'", (by, now, project_id, tid)).rowcount
                ledger.append(conn, "HUMAN_SCORE", f"human:{by}", tid, {"score": sid, "name": name, "value": value, "label": label})
            out.append({"id": sid, "trace_id": tid, "reviewed": bool(reviewed)})
        if source != "human" and out:
            ledger.append(conn, "SCORES_INGESTED", f"api:{by}", project_id, {"count": len(out)})
    return out


def scores_for(conn, project_id, trace_ids):
    """trace id -> [scores], newest first."""
    ids = list(trace_ids)[:500]
    if not ids:
        return {}
    out = {}
    for s in rows(conn, f"SELECT * FROM scores WHERE project_id=? AND trace_id IN ({','.join('?' * len(ids))}) ORDER BY created_at DESC",
                  [project_id, *ids]):
        out.setdefault(s["trace_id"], []).append(s)
    return out


# ------------------------------------------------------------------ review queue
def queue_add(conn, project_id, trace_ids, reason, by):
    by = (by or "").strip()
    if not by:
        raise ValueError("a name is required")
    ids = list(dict.fromkeys(str(t) for t in trace_ids if t))[:200]
    if not ids:
        raise ValueError("no traces")
    found = {r["id"] for r in rows(conn, f"SELECT id FROM traces WHERE project_id=? AND id IN ({','.join('?' * len(ids))})", [project_id, *ids])}
    reason, now, added = (reason or "").strip()[:200] or "Added by hand", now_iso(), 0
    with tx(conn):
        for tid in [t for t in ids if t in found]:
            added += conn.execute("INSERT INTO review_queue VALUES(?,?,?,?,?, 'pending', NULL, NULL) ON CONFLICT(project_id, trace_id) "
                                  "DO UPDATE SET status='pending', reason=excluded.reason, added_at=excluded.added_at, "
                                  "added_by=excluded.added_by, done_by=NULL, done_at=NULL WHERE review_queue.status<>'pending'",
                                  (project_id, tid, reason, now, by)).rowcount
        if added:
            ledger.append(conn, "REVIEW_QUEUED", f"human:{by}", project_id, {"count": added, "reason": reason})
    return {"added": added, "not_found": len(ids) - len(found)}


def queue_remove(conn, project_id, trace_id, by):
    with tx(conn):
        n = conn.execute("UPDATE review_queue SET status='removed', done_by=?, done_at=? WHERE project_id=? AND trace_id=? AND status='pending'",
                         ((by or "").strip() or "console", now_iso(), project_id, trace_id)).rowcount
    return {"ok": bool(n)}


def queue_counts(conn, project_id):
    r = one(conn, "SELECT SUM(status='pending') pending, SUM(status='done') done FROM review_queue WHERE project_id=?", (project_id,))
    return {"pending": r["pending"] or 0, "done": r["done"] or 0}


def queue_list(conn, project_id, status="pending", limit=50):
    status = status if status in ("pending", "done") else "pending"
    items = rows(conn, "SELECT q.trace_id, q.reason, q.added_at, q.added_by, q.status, q.done_by, q.done_at, t.ts, t.name, t.model, "
                       "t.user_id, t.session_id, t.input, t.output, t.status trace_status, t.eval_failed, t.injection, t.redactions "
                       "FROM review_queue q JOIN traces t ON t.id=q.trace_id WHERE q.project_id=? AND q.status=? "
                       f"ORDER BY {'q.added_at, t.ts' if status == 'pending' else 'q.done_at DESC'} LIMIT ?",
                 (project_id, status, max(1, min(limit, 200))))
    sc = scores_for(conn, project_id, [i["trace_id"] for i in items])
    for i in items:
        i["eval_failed"], i["input"], i["output"] = jl(i["eval_failed"], []), _cut(i["input"]), _cut(i["output"])
        i["scores"] = sc.get(i["trace_id"], [])
    return {"items": items, **queue_counts(conn, project_id)}


# ------------------------------------------------------------------ sessions and users
_AGG = ("COUNT(*) traces, MIN(t.ts) started, MAX(t.ts) ended, ROUND(SUM(COALESCE(t.cost,0)), 6) cost, "
        "SUM(COALESCE(t.tokens_in,0)+COALESCE(t.tokens_out,0)) tokens, SUM(t.status='error') errors, "
        "SUM(t.status='ok' AND t.eval_passed=0) failed, SUM(t.injection) injections")


def _feedback(conn, project_id, col, keys):
    """key -> {n, avg, negative} for user_feedback scores, grouped by session_id or user_id."""
    keys = [k for k in keys if k]
    if not keys:
        return {}
    r = rows(conn, f"SELECT t.{col} k, COUNT(*) n, AVG(s.value) avg, SUM(s.value<0.5) negative FROM scores s JOIN traces t ON t.id=s.trace_id "
                   f"WHERE s.project_id=? AND s.name=? AND t.{col} IN ({','.join('?' * len(keys))}) GROUP BY t.{col}",
             [project_id, FEEDBACK, *keys])
    return {x["k"]: {"n": x["n"], "avg": round(x["avg"], 3), "negative": x["negative"]} for x in r}


def _secs(a, b):
    try:
        return max(0, round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()))
    except (TypeError, ValueError):
        return None


def sessions(conn, project_id, q=None, user=None, limit=50, offset=0):
    where, args = "t.project_id=? AND t.session_id IS NOT NULL AND t.session_id<>''", [project_id]
    if user:
        where += " AND t.user_id=?"
        args.append(user)
    if q:
        where += " AND (t.session_id LIKE ? OR t.user_id LIKE ?)"
        args += [f"%{q}%"] * 2
    total = one(conn, f"SELECT COUNT(DISTINCT t.session_id) n FROM traces t WHERE {where}", args)["n"]
    items = rows(conn, f"SELECT t.session_id id, MAX(t.user_id) user_id, COUNT(DISTINCT t.user_id) users, {_AGG} FROM traces t "
                       f"WHERE {where} GROUP BY t.session_id ORDER BY ended DESC LIMIT ? OFFSET ?",
                 args + [max(1, min(limit, 200)), max(0, offset)])
    fb = _feedback(conn, project_id, "session_id", [i["id"] for i in items])
    for i in items:
        i["duration_s"], i["feedback"] = _secs(i["started"], i["ended"]), fb.get(i["id"])
    return {"total": total, "items": items}


def session(conn, project_id, session_id):
    ts = rows(conn, "SELECT id, ts, name, model, user_id, prompt_name, prompt_version, status, latency_ms, cost, tokens_in, tokens_out, "
                    "input, output, redactions, injection, eval_passed, eval_failed FROM traces WHERE project_id=? AND session_id=? "
                    "ORDER BY ts, id LIMIT 500", (project_id, session_id))
    if not ts:
        raise NotFound("session not found")
    sc = scores_for(conn, project_id, [t["id"] for t in ts])
    for t in ts:
        t["eval_failed"], t["input"], t["output"] = jl(t["eval_failed"], []), _cut(t["input"]), _cut(t["output"])
        t["scores"] = sc.get(t["id"], [])
    users = sorted({t["user_id"] for t in ts if t["user_id"]})
    return {"id": session_id, "users": users, "traces": ts, "started": ts[0]["ts"], "ended": ts[-1]["ts"],
            "duration_s": _secs(ts[0]["ts"], ts[-1]["ts"]), "cost": round(sum(t["cost"] or 0 for t in ts), 6),
            "tokens": sum((t["tokens_in"] or 0) + (t["tokens_out"] or 0) for t in ts),
            "failed": sum(1 for t in ts if t["status"] == "ok" and not t["eval_passed"]), "errors": sum(t["status"] == "error" for t in ts)}


def users(conn, project_id, q=None, limit=50, offset=0, sort="last"):
    where, args = "t.project_id=? AND t.user_id IS NOT NULL AND t.user_id<>''", [project_id]
    if q:
        where += " AND t.user_id LIKE ?"
        args.append(f"%{q}%")
    order = {"cost": "cost DESC", "failed": "failed DESC", "traces": "traces DESC"}.get(sort, "ended DESC")
    total = one(conn, f"SELECT COUNT(DISTINCT t.user_id) n FROM traces t WHERE {where}", args)["n"]
    items = rows(conn, f"SELECT t.user_id id, COUNT(DISTINCT t.session_id) sessions, {_AGG} FROM traces t WHERE {where} "
                       f"GROUP BY t.user_id ORDER BY {order}, id LIMIT ? OFFSET ?", args + [max(1, min(limit, 200)), max(0, offset)])
    fb = _feedback(conn, project_id, "user_id", [i["id"] for i in items])
    for i in items:
        i["feedback"] = fb.get(i["id"])
    return {"total": total, "items": items}


def user(conn, project_id, user_id):
    s = one(conn, f"SELECT COUNT(DISTINCT t.session_id) sessions, {_AGG} FROM traces t WHERE t.project_id=? AND t.user_id=?", (project_id, user_id))
    if not s or not s["traces"]:
        raise NotFound("user not found")
    s["id"], s["feedback"] = user_id, _feedback(conn, project_id, "user_id", [user_id]).get(user_id)
    s["by_route"] = rows(conn, "SELECT name, COUNT(*) traces, SUM(status='ok' AND eval_passed=0) failed FROM traces WHERE project_id=? AND user_id=? "
                               "GROUP BY name ORDER BY traces DESC", (project_id, user_id))
    s["sessions_list"] = sessions(conn, project_id, user=user_id, limit=20)["items"]
    s["comments"] = rows(conn, "SELECT s.trace_id, s.name, s.value, s.comment, s.created_at FROM scores s JOIN traces t ON t.id=s.trace_id "
                               "WHERE s.project_id=? AND t.user_id=? AND s.comment IS NOT NULL ORDER BY s.created_at DESC LIMIT 20",
                         (project_id, user_id))
    return s


# ------------------------------------------------------------------ comments on traces
def comments(conn, project_id, trace_id):
    return rows(conn, "SELECT id, text, created_at, created_by FROM comments WHERE project_id=? AND trace_id=? ORDER BY created_at",
                (project_id, trace_id))


def add_comment(conn, project_id, trace_id, text, by):
    by = (by or "").strip()[:80]
    if not by:
        raise ValueError("a name is required")
    text = str(text or "").strip()
    if not text:
        raise ValueError("write a comment first")
    if len(text) > 2000:
        raise ValueError("a comment can be up to 2000 characters")
    if not one(conn, "SELECT 1 FROM traces WHERE id=? AND project_id=?", (trace_id, project_id)):
        raise NotFound(f"trace {trace_id} not found")
    if get_policy(conn).get("redact_pii", True):
        text = redact(text)[0]
    if (one(conn, "SELECT COUNT(*) n FROM comments WHERE project_id=? AND trace_id=?", (project_id, trace_id)) or {"n": 0})["n"] >= 200:
        raise ValueError("this trace already has 200 comments")
    cid = "CMT-" + uuid.uuid4().hex[:10].upper()
    with tx(conn):
        conn.execute("INSERT INTO comments VALUES(?,?,?,?,?,?)", (cid, project_id, trace_id, text, now_iso(), by))
        ledger.append(conn, "COMMENT_ADDED", f"human:{by}", trace_id, {"comment": cid})
    return {"id": cid, "trace_id": trace_id, "text": text, "created_by": by}
