"""Observations: every step of every trace (LLM calls, retrievals, tools, agents...) as one searchable table, plus CSV / JSON export
for both traces and observations."""
import csv
import io
import json

from .db import iso_minus, jl, now_iso, one, rows
from . import explore

FILTERS = {"type": "s.type", "name": "s.name", "model": "s.model", "status": "s.status",
           "environment": explore.ENV}


def where(project, hours=None, q=None, selected=None, skip=None, trace_query=None):
    """Observation filters. trace_query is the trace search language (env:production, tag:x...), applied to each step's trace."""
    sql, args = ["s.project_id=?"], [project]
    if hours:
        sql.append("t.ts>?")
        args.append(iso_minus(now_iso(), hours=float(hours)))
    if q:
        sql.append("(s.name LIKE ? OR s.input LIKE ? OR s.output LIKE ? OR s.trace_id LIKE ?)")
        args += [f"%{q}%"] * 4
    if trace_query:
        tq, ta = explore.parse(trace_query)
        if tq:
            sql.append(tq)
            args += ta
    for k, vals in (selected or {}).items():
        if k in FILTERS and k != skip and vals:
            sql.append(f"COALESCE({FILTERS[k]},'–') IN ({','.join('?' * len(vals))})")
            args += list(vals)
    return " AND ".join(sql), args


FROM = "FROM spans s JOIN traces t ON t.id=s.trace_id AND t.project_id=s.project_id"
ORDER = {"latency": "s.latency_ms DESC", "cost": "s.cost DESC", "tokens": "(COALESCE(s.tokens_in,0)+COALESCE(s.tokens_out,0)) DESC"}


def listing(conn, project, hours=None, q=None, selected=None, trace_query=None, sort="time", limit=50, offset=0, full=False):
    w, a = where(project, hours, q, selected, trace_query=trace_query)
    total = one(conn, f"SELECT COUNT(*) n {FROM} WHERE {w}", a)["n"]
    order = ORDER.get(sort, "t.ts DESC, s.start_ms DESC")
    items = rows(conn, f"SELECT s.*, t.ts trace_ts, t.name trace_name, t.user_id, t.session_id, {explore.ENV} environment "
                       f"{FROM} WHERE {w} ORDER BY {order}, s.trace_id, s.id LIMIT ? OFFSET ?",
                 a + [max(1, min(int(limit), 10000 if full else 500)), max(0, int(offset))])
    for s in items:
        s["attrs"] = jl(s["attrs"], {})
        if not full:
            s["input"] = (s["input"] or "")[:160]
            s["output"] = (s["output"] or "")[:160]
    return {"total": total, "items": items}


def facets(conn, project, hours=None, q=None, selected=None, trace_query=None):
    out = {}
    for k, col in FILTERS.items():
        w, a = where(project, hours, q, selected, skip=k, trace_query=trace_query)
        out[k] = rows(conn, f"SELECT COALESCE({col},'–') value, COUNT(*) n {FROM} WHERE {w} GROUP BY 1 ORDER BY n DESC LIMIT 50", a)
    return out


# ------------------------------------------------------------------ export
TRACE_COLS = ["id", "ts", "name", "environment", "release", "tags", "user_id", "session_id", "model", "prompt_name", "prompt_version",
              "status", "latency_ms", "tokens_in", "tokens_out", "cost", "eval_failed", "scores", "input", "output", "metadata"]
OBS_COLS = ["id", "trace_id", "parent_id", "trace_ts", "trace_name", "environment", "type", "name", "model", "status", "error",
            "start_ms", "latency_ms", "tokens_in", "tokens_out", "cost", "input", "output", "attrs"]


def traces_for_export(conn, project, where_sql, args, limit=5000):
    from . import feedback
    items = rows(conn, f"SELECT t.* FROM traces t WHERE {where_sql} ORDER BY t.ts DESC, t.id LIMIT ?", args + [max(1, min(limit, 10000))])
    sc = feedback.scores_for(conn, project, [t["id"] for t in items])
    for t in items:
        md = jl(t["metadata"], {}) or {}
        t["metadata"], t["tags"], t["eval_failed"] = md, jl(t["tags"], []), jl(t["eval_failed"], [])
        t["environment"], t["release"] = md.get("environment") or "default", md.get("release")
        t["scores"] = {s["name"]: s["value"] for s in sc.get(t["id"], [])}
    return items


def render(items, cols, fmt):
    """-> (body, media type). CSV cells that look like formulas are prefixed with ' so spreadsheets don't run them."""
    if fmt == "json":
        return json.dumps([{k: r.get(k) for k in cols} for r in items], indent=1, default=str), "application/json"
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in items:
        row = []
        for k in cols:
            v = r.get(k)
            v = json.dumps(v) if isinstance(v, (dict, list)) else "" if v is None else str(v)
            row.append("'" + v if v[:1] in ("=", "+", "-", "@") and not _is_number(v) else v)
        w.writerow(row)
    return buf.getvalue(), "text/csv"


def _is_number(v):
    try:
        float(v)
        return True
    except ValueError:
        return False
