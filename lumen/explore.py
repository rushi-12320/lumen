"""Trace explorer: a small search language, filter counts and a histogram over the same filters.

Search examples (combine freely; a leading - negates):
    latency:>2            slower than 2 seconds (latency:>800ms works too)
    env:production        release:1.3.0     tag:enterprise
    model:smart-model     name:rag_answer   status:error   version:3   prompt:rag_answer
    user:user-042         session:sess-01234
    failed:groundedness   any failing check: failed:any
    scores.user_feedback:<0.5    feedback:down    feedback:up
    cost:>0.01            tokens:>2000        pii:true    injection:true    reviewed:false
    "reset password"      words search the question, the answer and ids
"""
import re
from datetime import datetime, timedelta, timezone

from .db import iso_minus, now_iso, one, rows

ENV = "COALESCE(json_extract(CASE WHEN json_valid(t.metadata) THEN t.metadata END,'$.environment'),'default')"
RELEASE = "json_extract(CASE WHEN json_valid(t.metadata) THEN t.metadata END,'$.release')"
TAGS_OF = "json_each(CASE WHEN json_valid(t.tags) THEN t.tags ELSE '[]' END)"
TAG_SQL = "EXISTS (SELECT 1 FROM " + TAGS_OF + " j WHERE j.value IN ({}))"
TOKEN = re.compile(r'(-?)([A-Za-z_][\w.]*):(>=|<=|>|<|=)?("[^"]*"|\S+)|(-?)"([^"]*)"|(-?)(\S+)')
COLUMNS = {"name": "t.name", "route": "t.name", "model": "t.model", "status": "t.status", "version": "t.prompt_version",
           "prompt": "t.prompt_name", "user": "t.user_id", "session": "t.session_id", "env": ENV, "environment": ENV,
           "release": RELEASE}
KEYS = sorted(set(COLUMNS) | {"tag", "latency", "cost", "tokens", "failed", "pii", "injection", "feedback", "reviewed", "scores.<name>"})
OPS = {">": ">", "<": "<", ">=": ">=", "<=": "<=", "=": "=", None: "="}
FACETS = {"environment": ENV, "name": "t.name", "model": "t.model", "status": "t.status", "version": "t.prompt_version",
          "release": RELEASE}


class QueryError(ValueError):
    pass


def _num(v, key):
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)(ms|s)?", v.strip().lower())
    if not m:
        raise QueryError(f"{key}: expected a number, got '{v}'")
    n = float(m.group(1))
    if key == "latency":
        return n if m.group(2) == "ms" else n * 1000            # seconds unless written in ms
    return n


def _truthy(v):
    return v.lower() in ("true", "yes", "1", "any")


def parse(query):
    """-> (sql fragment, args). Raises QueryError with a message a person can act on."""
    parts, args = [], []
    for m in TOKEN.finditer(query or ""):
        neg, key, op, val, qneg, phrase, wneg, word = m.groups()
        if key is None:
            text = phrase if phrase is not None else word
            neg = qneg if phrase is not None else wneg
            if not text:
                continue
            frag, a = "(t.input LIKE ? OR t.output LIKE ? OR t.id LIKE ?)", [f"%{text}%"] * 3
        else:
            key, val = key.lower(), val.strip('"')
            if key in COLUMNS:
                frag, a = (f"{COLUMNS[key]}=?", [val]) if op in (None, "=") else (f"{COLUMNS[key]} {OPS[op]} ?", [val])
            elif key == "tag":
                frag, a = TAG_SQL.format("?"), [val]
            elif key in ("latency", "cost"):
                frag, a = f"COALESCE(t.{key}{'_ms' if key == 'latency' else ''},0) {OPS[op]} ?", [_num(val, key)]
            elif key == "tokens":
                frag, a = f"(COALESCE(t.tokens_in,0)+COALESCE(t.tokens_out,0)) {OPS[op]} ?", [_num(val, key)]
            elif key == "failed":
                frag, a = (("t.status='ok' AND t.eval_passed=0", []) if _truthy(val) else
                           ("t.id IN (SELECT trace_id FROM evals WHERE evaluator=? AND passed=0)", [val]))
            elif key == "pii":
                frag, a = ("t.id IN (SELECT trace_id FROM evals WHERE evaluator='pii_leak' AND passed=0)" if _truthy(val) else
                           "t.id NOT IN (SELECT trace_id FROM evals WHERE evaluator='pii_leak' AND passed=0)"), []
            elif key == "injection":
                frag, a = f"t.injection={1 if _truthy(val) else 0}", []
            elif key == "feedback":
                if val.lower() not in ("up", "down"):
                    raise QueryError("feedback: use feedback:up or feedback:down")
                frag, a = ("EXISTS (SELECT 1 FROM scores s WHERE s.trace_id=t.id AND s.name='user_feedback' AND s.value "
                           + (">=0.5)" if val.lower() == "up" else "<0.5)")), []
            elif key == "reviewed":
                frag, a = ("EXISTS (SELECT 1 FROM scores s WHERE s.trace_id=t.id AND s.source='human')" if _truthy(val) else
                           "NOT EXISTS (SELECT 1 FROM scores s WHERE s.trace_id=t.id AND s.source='human')"), []
            elif key.startswith("scores.") and len(key) > 7:
                frag, a = f"EXISTS (SELECT 1 FROM scores s WHERE s.trace_id=t.id AND s.name=? AND s.value {OPS[op]} ?)", [key[7:], _num(val, key)]
            else:
                raise QueryError(f"unknown filter '{key}'. Try: {', '.join(KEYS)}")
        parts.append(f"NOT COALESCE(({frag}), 0)" if neg else f"({frag})")   # -model:x keeps traces that have no model
        args += a
    return " AND ".join(parts), args


def where(project, hours=None, query=None, selected=None, skip_facet=None, legacy=None):
    """The WHERE clause shared by the list, the filter counts and the chart.
    selected: {"name": [...], "model": [...], ...} from the filter panel; legacy: the older single-value parameters."""
    sql, args = ["t.project_id=?"], [project]
    if hours:
        sql.append("t.ts>?")
        args.append(iso_minus(now_iso(), hours=float(hours)))
    q, qa = parse(query)
    if q:
        sql.append(q)
        args += qa
    for k, vals in (selected or {}).items():
        if k in FACETS and k != skip_facet and vals:
            sql.append(f"{FACETS[k]} IN ({','.join('?' * len(vals))})")
            args += list(vals)
        elif k == "tag" and k != skip_facet and vals:
            sql.append(TAG_SQL.format(",".join("?" * len(vals))))
            args += list(vals)
    lg = legacy or {}
    for k, col in (("name", "t.name"), ("model", "t.model"), ("status", "t.status"), ("prompt_version", "t.prompt_version")):
        if lg.get(k):
            sql.append(f"{col}=?")
            args.append(lg[k])
    if lg.get("failed"):
        sql.append("t.eval_passed=0 AND t.status='ok'")
    if lg.get("injection"):
        sql.append("t.injection=1")
    if lg.get("pii"):
        sql.append("t.id IN (SELECT trace_id FROM evals WHERE evaluator='pii_leak' AND passed=0)")
    if lg.get("q"):
        sql.append("(t.input LIKE ? OR t.output LIKE ? OR t.id LIKE ? OR t.user_id LIKE ?)")
        args += [f"%{lg['q']}%"] * 4
    return " AND ".join(sql), args


def facets(conn, project, hours=None, query=None, selected=None):
    out = {}
    for k, col in FACETS.items():
        w, a = where(project, hours, query, selected, skip_facet=k)
        out[k] = rows(conn, f"SELECT COALESCE({col},'–') value, COUNT(*) n FROM traces t WHERE {w} GROUP BY 1 ORDER BY n DESC LIMIT 50", a)
    w, a = where(project, hours, query, selected, skip_facet="tag")
    out["tag"] = rows(conn, f"SELECT j.value value, COUNT(*) n FROM traces t, {TAGS_OF} j WHERE {w} GROUP BY 1 ORDER BY n DESC LIMIT 50", a)
    w, a = where(project, hours, query, selected)
    out["failed"] = rows(conn, f"SELECT e.evaluator value, COUNT(*) n FROM evals e JOIN traces t ON t.id=e.trace_id WHERE {w} AND e.passed=0 "
                               "GROUP BY 1 ORDER BY n DESC", a)
    return out


def histogram(conn, project, hours=None, query=None, selected=None):
    w, a = where(project, hours, query, selected)
    span = one(conn, f"SELECT MIN(t.ts) lo, MAX(t.ts) hi FROM traces t WHERE {w}", a)
    if not span or not span["lo"]:
        return {"bucket_min": 60, "buckets": []}
    lo = datetime.fromisoformat(span["lo"])
    hi = max(datetime.fromisoformat(span["hi"]), lo + timedelta(minutes=1))
    total_min = (hi - lo).total_seconds() / 60
    size = next((m for m in (1, 5, 10, 15, 30, 60, 180, 360, 720, 1440) if total_min / m <= 60), 1440)
    start = lo.replace(second=0, microsecond=0)
    start -= timedelta(minutes=start.minute % size if size < 60 else start.minute)
    counts = rows(conn, f"SELECT CAST((julianday(t.ts)-julianday(?))*1440/? AS INTEGER) b, COUNT(*) n, SUM(t.status='error') errors, "
                        f"SUM(t.status='ok' AND t.eval_passed=0) failed FROM traces t WHERE {w} GROUP BY b ORDER BY b",
                  [start.isoformat(), size, *a])
    by = {c["b"]: c for c in counts}
    n = int((hi - start).total_seconds() // 60 // size) + 1
    return {"bucket_min": size, "buckets": [{"ts": (start + timedelta(minutes=size * i)).astimezone(timezone.utc).isoformat(),
                                             "n": by.get(i, {}).get("n", 0), "errors": by.get(i, {}).get("errors", 0) or 0,
                                             "failed": by.get(i, {}).get("failed", 0) or 0} for i in range(n)]}
