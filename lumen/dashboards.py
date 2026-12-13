"""Custom dashboards: charts people build from any metric, split by any dimension, over any trace filter.

A widget is {title, metric, agg, group_by, chart, hours, query}:
    metric   traces | latency | cost | tokens | errors | eval_pass | check:<evaluator> | score:<name>
    agg      count | sum | avg | p50 | p95 | p99 | max | min   (the metric decides which make sense)
    group_by none | name | model | prompt_version | user | status
    chart    line | bars | hbar | number | table
    query    the Tracing search language (latency:>2 model:smart-model ...), so a chart shows exactly what a search finds
"""
import json
import math
import re
import uuid
from datetime import datetime, timedelta, timezone

from . import evaluators, explore, ledger
from .db import iso_minus, now_iso, one, rows, tx

METRICS = {
    "traces":    {"label": "Traces", "expr": "1", "aggs": ["count"], "unit": ""},
    "latency":   {"label": "Latency", "expr": "t.latency_ms", "aggs": ["avg", "p50", "p95", "p99", "max"], "unit": "ms"},
    "cost":      {"label": "Cost", "expr": "t.cost", "aggs": ["sum", "avg", "max"], "unit": "usd"},
    "tokens":    {"label": "Tokens", "expr": "COALESCE(t.tokens_in,0)+COALESCE(t.tokens_out,0)", "aggs": ["sum", "avg", "max"], "unit": ""},
    "errors":    {"label": "Error rate", "expr": "(t.status='error')*100.0", "aggs": ["avg"], "unit": "%"},
    "eval_pass": {"label": "Automatic checks passed", "expr": "t.eval_passed*100.0", "aggs": ["avg"], "unit": "%", "where": "t.status='ok'"},
}
AGG_LABEL = {"count": "count", "sum": "total", "avg": "average", "p50": "median", "p95": "p95", "p99": "p99", "max": "max", "min": "min"}
GROUPS = {"none": None, "name": "t.name", "model": "t.model", "prompt_version": "t.prompt_version", "user": "t.user_id",
          "status": "t.status"}
CHARTS = {"line", "bars", "hbar", "number", "table"}
TOP_GROUPS = 8
MAX_WIDGETS = 24
MAX_ROWS = 200_000
NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


class NotFound(LookupError):
    pass


def metric_spec(metric):
    """-> (label, value expression, join sql, join args, allowed aggs, unit, extra where)"""
    if metric in METRICS:
        m = METRICS[metric]
        return m["label"], m["expr"], "", [], m["aggs"], m["unit"], m.get("where")
    kind, _, name = (metric or "").partition(":")
    if kind == "check" and name in evaluators.ONLINE:
        return (f"Check passed: {name}", "e.passed*100.0", "JOIN evals e ON e.trace_id=t.id AND e.evaluator=?", [name],
                ["avg"], "%", None)
    if kind == "score" and NAME.match(name):
        return (f"Score: {name}", "s.value", "JOIN scores s ON s.trace_id=t.id AND s.name=?", [name],
                ["avg", "sum", "count", "min", "max"], "", None)
    raise ValueError(f"unknown metric '{metric}'")


def meta(conn, project):
    """What the widget editor can offer: metrics (with this project's score names), aggregations, groupings, charts."""
    ms = [{"id": k, "label": v["label"], "aggs": v["aggs"], "unit": v["unit"]} for k, v in METRICS.items()]
    ms += [{"id": f"check:{n}", "label": f"Check passed: {n}", "aggs": ["avg"], "unit": "%"} for n in evaluators.ONLINE]
    for r in rows(conn, "SELECT DISTINCT name FROM scores WHERE project_id=? ORDER BY name LIMIT 100", (project,)):
        ms.append({"id": f"score:{r['name']}", "label": f"Score: {r['name']}", "aggs": ["avg", "sum", "count", "min", "max"], "unit": ""})
    return {"metrics": ms, "aggs": AGG_LABEL, "groups": list(GROUPS), "charts": sorted(CHARTS)}


def clean_widget(w):
    if not isinstance(w, dict):
        raise ValueError("a widget must be an object")
    metric = str(w.get("metric") or "traces")
    _, _, _, _, aggs, _, _ = metric_spec(metric)
    agg = str(w.get("agg") or aggs[0])
    if agg not in aggs:
        raise ValueError(f"'{agg}' does not apply to {metric}; use one of {', '.join(aggs)}")
    group = str(w.get("group_by") or "none")
    if group not in GROUPS:
        raise ValueError(f"group_by must be one of {', '.join(GROUPS)}")
    chart = str(w.get("chart") or "line")
    if chart not in CHARTS:
        raise ValueError(f"chart must be one of {', '.join(sorted(CHARTS))}")
    try:
        hours = float(w.get("hours") or 24)
    except (TypeError, ValueError):
        raise ValueError("hours must be a number") from None
    if not math.isfinite(hours) or hours <= 0 or hours > 24 * 90:
        raise ValueError("hours: between 0 and 2160 (90 days)")
    query = str(w.get("query") or "").strip()[:500]
    explore.parse(query)                                   # raises QueryError (a ValueError) on a bad search
    title = str(w.get("title") or "").strip()[:80]
    return {"title": title, "metric": metric, "agg": agg, "group_by": group, "chart": chart, "hours": hours, "query": query}


def _agg(values, agg):
    if not values:
        return None
    if agg == "count":
        return len(values)
    if agg == "sum":
        return sum(values)
    if agg == "avg":
        return sum(values) / len(values)
    if agg == "max":
        return max(values)
    if agg == "min":
        return min(values)
    v = sorted(values)
    p = {"p50": 0.5, "p95": 0.95, "p99": 0.99}[agg]
    return v[min(len(v) - 1, int(math.ceil(p * len(v))) - 1)]


def _bucket_min(hours):
    return next(m for h, m in ((3, 10), (12, 30), (48, 60), (24 * 7, 360), (10 ** 9, 1440)) if hours <= h)


def query(conn, project, widget):
    """Run one widget. Time charts -> {kind: series}; the others -> {kind: breakdown}."""
    w = clean_widget(widget)
    label, expr, join, jargs, _, unit, extra = metric_spec(w["metric"])
    where, args = explore.where(project, w["hours"], w["query"])
    if extra:
        where += f" AND {extra}"
    gcol = GROUPS[w["group_by"]]
    gsel = f"COALESCE({gcol},'–')" if gcol else "'all'"
    out = {"title": w["title"] or f"{label} ({AGG_LABEL[w['agg']]})" + (f" by {w['group_by'].replace('_', ' ')}" if gcol else ""),
           "unit": unit, "metric_label": label, "agg": w["agg"], "chart": w["chart"], "hours": w["hours"]}
    if w["chart"] in ("line", "bars"):
        size = _bucket_min(w["hours"])
        start = datetime.fromisoformat(iso_minus(now_iso(), hours=w["hours"]))
        start = start.replace(second=0, microsecond=0)
        data = rows(conn, f"SELECT CAST((julianday(t.ts)-julianday(?))*1440/? AS INTEGER) b, {gsel} g, {expr} v "
                          f"FROM traces t {join} WHERE {where} LIMIT {MAX_ROWS}", [start.isoformat(), size, *jargs, *args])
        n = int(w["hours"] * 60 // size) + 1
        counts = {}
        for r in data:
            counts[r["g"]] = counts.get(r["g"], 0) + 1
        keep = [g for g, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:TOP_GROUPS]]
        cells = {}
        for r in data:
            if r["g"] in keep and 0 <= r["b"] < n and r["v"] is not None:
                cells.setdefault((r["g"], r["b"]), []).append(r["v"])
        out.update(kind="series", bucket_min=size,
                   buckets=[(start + timedelta(minutes=size * i)).astimezone(timezone.utc).isoformat() for i in range(n)],
                   series=[{"name": g, "values": [_round(_agg(cells.get((g, i), []), w["agg"]) if w["agg"] != "count"
                                                         else len(cells.get((g, i), [])), unit) for i in range(n)]} for g in keep],
                   rows_scanned=len(data))
        return out
    data = rows(conn, f"SELECT {gsel} g, {expr} v FROM traces t {join} WHERE {where} LIMIT {MAX_ROWS}", [*jargs, *args])
    groups = {}
    for r in data:
        if r["v"] is not None:
            groups.setdefault(r["g"], []).append(r["v"])
    allv = [v for vs in groups.values() for v in vs]
    items = sorted(({"group": g, "value": _round(_agg(vs, w["agg"]), unit), "n": len(vs)} for g, vs in groups.items()),
                   key=lambda r: -(r["value"] or 0))
    out.update(kind="breakdown", rows=items[:50], total=_round(_agg(allv, w["agg"]), unit), n=len(allv))
    return out


def _round(v, unit):
    if v is None:
        return None
    return round(v, 6 if unit == "usd" else 2)


# ------------------------------------------------------------------ saved dashboards
TEMPLATE = {
    "id": "template", "name": "LLM app overview", "template": True,
    "description": "A starting point. Edit it to save your own copy.",
    "widgets": [
        {"title": "Traces by route", "metric": "traces", "agg": "count", "group_by": "name", "chart": "bars", "hours": 24, "query": ""},
        {"title": "Latency p95 by model", "metric": "latency", "agg": "p95", "group_by": "model", "chart": "line", "hours": 24, "query": ""},
        {"title": "Cost by model", "metric": "cost", "agg": "sum", "group_by": "model", "chart": "hbar", "hours": 24, "query": ""},
        {"title": "Answers backed by the articles, by prompt version", "metric": "check:groundedness", "agg": "avg",
         "group_by": "prompt_version", "chart": "line", "hours": 24, "query": "name:rag_answer"},
        {"title": "User feedback (1 = thumbs up)", "metric": "score:user_feedback", "agg": "avg", "group_by": "none", "chart": "number",
         "hours": 24, "query": ""},
        {"title": "Most expensive users", "metric": "cost", "agg": "sum", "group_by": "user", "chart": "table", "hours": 24, "query": ""},
    ],
}


def listing(conn, project):
    saved = rows(conn, "SELECT id, name, description, widgets, updated_at, updated_by FROM dashboards WHERE project_id=? "
                       "ORDER BY updated_at DESC", (project,))
    for d in saved:
        d["widgets"] = json.loads(d["widgets"] or "[]")
    return saved + [TEMPLATE]


def get(conn, project, did):
    if did == "template":
        return TEMPLATE
    d = one(conn, "SELECT id, name, description, widgets, updated_at, updated_by FROM dashboards WHERE project_id=? AND id=?",
            (project, did))
    if not d:
        raise NotFound("dashboard not found")
    d["widgets"] = json.loads(d["widgets"] or "[]")
    return d


def save(conn, project, body, by):
    by = (by or "").strip()
    if not by:
        raise ValueError("a name is required")
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("give the dashboard a name")
    widgets = body.get("widgets") or []
    if not isinstance(widgets, list) or len(widgets) > MAX_WIDGETS:
        raise ValueError(f"up to {MAX_WIDGETS} charts per dashboard")
    widgets = [clean_widget(w) for w in widgets]
    desc = str(body.get("description") or "").strip()[:300]
    did, now = body.get("id"), now_iso()
    with tx(conn):
        if did and did != "template" and one(conn, "SELECT 1 FROM dashboards WHERE project_id=? AND id=?", (project, did)):
            conn.execute("UPDATE dashboards SET name=?, description=?, widgets=?, updated_at=?, updated_by=? WHERE project_id=? AND id=?",
                         (name, desc, json.dumps(widgets), now, by, project, did))
        else:
            if (one(conn, "SELECT COUNT(*) n FROM dashboards WHERE project_id=?", (project,)) or {"n": 0})["n"] >= 50:
                raise ValueError("up to 50 dashboards per project")
            did = "DSH-" + uuid.uuid4().hex[:10].upper()
            conn.execute("INSERT INTO dashboards VALUES(?,?,?,?,?,?,?,?,?)", (did, project, name, desc, json.dumps(widgets), now, by, now, by))
        ledger.append(conn, "DASHBOARD_SAVED", f"human:{by}", did, {"name": name, "widgets": len(widgets)})
    return get(conn, project, did)


def delete(conn, project, did, by):
    with tx(conn):
        n = conn.execute("DELETE FROM dashboards WHERE project_id=? AND id=?", (project, did)).rowcount
        if not n:
            raise NotFound("dashboard not found")
        ledger.append(conn, "DASHBOARD_DELETED", f"human:{by or 'unknown'}", did, {})
    return {"ok": True}
