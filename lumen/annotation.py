"""Score configs, annotation queues and score analytics.

* A score config defines one kind of score so everyone uses it the same way: NUMERIC (with an optional range),
  CATEGORICAL (named categories, each with a number) or BOOLEAN (true / false). Scores whose name matches a config are
  checked against it, whether a person gives them in the console or your app sends them with the API.
* An annotation queue is a named to-do list of traces or sessions for people to score with a chosen set of configs,
  one item after another (keyboard: 1-9 picks a category, Ctrl+Enter completes and opens the next).
* Analytics: the distribution and trend of one score, and how well two scores agree on the same traces
  (for example a person's verdict vs an automatic evaluator): matched count, correlation, mean difference,
  agreement and Cohen's kappa with a confusion matrix.
"""
import json
import math
import re
import uuid
from collections import Counter, defaultdict

from . import ledger
from .db import iso_minus, jl, now_iso, one, rows, tx

NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
TYPES = ("NUMERIC", "CATEGORICAL", "BOOLEAN")
BOOL_CATS = [{"label": "False", "value": 0}, {"label": "True", "value": 1}]
MAX_CONFIGS, MAX_QUEUES = 100, 50


class NotFound(LookupError):
    pass


# ------------------------------------------------------------------ score configs
def _out_config(r):
    r = dict(r)
    r["categories"] = jl(r["categories"], None)
    r["archived"] = bool(r["archived"])
    return r


def configs(conn, project, include_archived=True):
    q = "SELECT * FROM score_configs WHERE project_id=?" + ("" if include_archived else " AND archived=0") + " ORDER BY archived, name"
    return [_out_config(r) for r in rows(conn, q, (project,))]


def config(conn, project, cid):
    r = one(conn, "SELECT * FROM score_configs WHERE project_id=? AND id=?", (project, cid))
    if not r:
        raise NotFound("score config not found")
    return _out_config(r)


def config_by_name(conn, project, name):
    r = one(conn, "SELECT * FROM score_configs WHERE project_id=? AND name=? AND archived=0", (project, name))
    return _out_config(r) if r else None


def _num(v, what):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if not math.isfinite(f) or abs(f) > 1e6:
        raise ValueError(f"{what} must be a finite number up to 1,000,000")
    return f


def clean_config(body):
    name = str(body.get("name") or "").strip()
    if not NAME.match(name):
        raise ValueError("name: 1-64 characters, letters, digits and _ . : -")
    dt = str(body.get("data_type") or "").upper()
    if dt not in TYPES:
        raise ValueError("data_type must be NUMERIC, CATEGORICAL or BOOLEAN")
    lo = hi = cats = None
    if dt == "NUMERIC":
        lo = None if body.get("min_value") in (None, "") else _num(body.get("min_value"), "minimum")
        hi = None if body.get("max_value") in (None, "") else _num(body.get("max_value"), "maximum")
        if lo is not None and hi is not None and lo >= hi:
            raise ValueError("the minimum must be below the maximum")
    elif dt == "BOOLEAN":
        cats = BOOL_CATS
    else:
        raw = body.get("categories")
        if not isinstance(raw, list) or not 2 <= len(raw) <= 20:
            raise ValueError("a categorical score needs 2-20 categories")
        cats, labels, values = [], set(), set()
        for c in raw:
            if not isinstance(c, dict):
                raise ValueError("each category needs a label and a value")
            label = str(c.get("label") or "").strip()[:40]
            value = _num(c.get("value"), f"the value of '{label}'")
            if not label:
                raise ValueError("each category needs a label")
            if label.lower() in labels or value in values:
                raise ValueError("category labels and values must be unique")
            labels.add(label.lower())
            values.add(value)
            cats.append({"label": label, "value": value})
    return {"name": name, "data_type": dt, "min_value": lo, "max_value": hi, "categories": cats,
            "description": str(body.get("description") or "").strip()[:300] or None}


def create_config(conn, project, body, by):
    c = clean_config(body)
    if (one(conn, "SELECT COUNT(*) n FROM score_configs WHERE project_id=?", (project,)) or {"n": 0})["n"] >= MAX_CONFIGS:
        raise ValueError(f"a project can have up to {MAX_CONFIGS} score configs")
    if one(conn, "SELECT 1 FROM score_configs WHERE project_id=? AND name=?", (project, c["name"])):
        raise ValueError(f"a score config named {c['name']} already exists")
    cid = "SC-" + uuid.uuid4().hex[:8].upper()
    with tx(conn):
        conn.execute("INSERT INTO score_configs VALUES(?,?,?,?,?,?,?,?,0,?,?)",
                     (cid, project, c["name"], c["data_type"], c["min_value"], c["max_value"],
                      json.dumps(c["categories"]) if c["categories"] else None, c["description"], now_iso(), by))
        ledger.append(conn, "SCORE_CONFIG_CREATED", f"human:{by}", project, {"id": cid, "name": c["name"], "type": c["data_type"]})
    return config(conn, project, cid)


def set_archived(conn, project, cid, archived, by):
    config(conn, project, cid)
    with tx(conn):
        conn.execute("UPDATE score_configs SET archived=? WHERE project_id=? AND id=?", (int(bool(archived)), project, cid))
        ledger.append(conn, "SCORE_CONFIG_ARCHIVED" if archived else "SCORE_CONFIG_RESTORED", f"human:{by}", cid, {})
    return config(conn, project, cid)


def apply_config(cfg, value, string_value=None):
    """-> (number or None, label or None). Raises ValueError with a message a person can act on."""
    dt = cfg["data_type"]
    if dt == "NUMERIC":
        v = _num(value, cfg["name"])
        if cfg["min_value"] is not None and v < cfg["min_value"] or cfg["max_value"] is not None and v > cfg["max_value"]:
            lo = "" if cfg["min_value"] is None else f"{cfg['min_value']:g}"
            hi = "" if cfg["max_value"] is None else f"{cfg['max_value']:g}"
            raise ValueError(f"{cfg['name']} must be between {lo or '-∞'} and {hi or '∞'}")
        return v, None
    cats = cfg["categories"] or []
    if dt == "BOOLEAN" and isinstance(value, bool):
        value = int(value)
    want = string_value if string_value not in (None, "") else value
    for c in cats:
        if isinstance(want, str) and want.strip().lower() == c["label"].lower():
            return float(c["value"]), c["label"]
    try:
        f = float(want)
        for c in cats:
            if f == c["value"]:
                return float(c["value"]), c["label"]
    except (TypeError, ValueError):
        pass
    raise ValueError(f"{cfg['name']} must be one of: {', '.join(c['label'] for c in cats)}")


# ------------------------------------------------------------------ annotation queues
def _out_queue(conn, q):
    q = dict(q)
    q["config_ids"], q["assignees"] = jl(q["config_ids"], []), jl(q["assignees"], [])
    c = one(conn, "SELECT SUM(status='pending') pending, SUM(status='done') done FROM queue_items WHERE queue_id=?", (q["id"],))
    q["pending"], q["done"] = c["pending"] or 0, c["done"] or 0
    return q


def queues(conn, project):
    return [_out_queue(conn, q) for q in rows(conn, "SELECT * FROM annotation_queues WHERE project_id=? ORDER BY created_at, name", (project,))]


def queue(conn, project, qid):
    q = one(conn, "SELECT * FROM annotation_queues WHERE project_id=? AND id=?", (project, qid))
    if not q:
        raise NotFound("annotation queue not found")
    q = _out_queue(conn, q)
    q["configs"] = [c for c in configs(conn, project) if c["id"] in q["config_ids"]]
    q["configs"].sort(key=lambda c: q["config_ids"].index(c["id"]))
    return q


def create_queue(conn, project, body, by):
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("give the queue a name")
    ids = [str(x) for x in (body.get("config_ids") or [])][:10]
    known = {c["id"] for c in configs(conn, project, include_archived=False)}
    if not ids or any(i not in known for i in ids):
        raise ValueError("pick at least one score config (Scores → Configs) for people to fill in")
    assignees = [str(a).strip()[:60] for a in (body.get("assignees") or []) if str(a).strip()][:20]
    if (one(conn, "SELECT COUNT(*) n FROM annotation_queues WHERE project_id=?", (project,)) or {"n": 0})["n"] >= MAX_QUEUES:
        raise ValueError(f"a project can have up to {MAX_QUEUES} queues")
    if one(conn, "SELECT 1 FROM annotation_queues WHERE project_id=? AND name=?", (project, name)):
        raise ValueError(f"a queue named {name} already exists")
    qid = "AQ-" + uuid.uuid4().hex[:8].upper()
    with tx(conn):
        conn.execute("INSERT INTO annotation_queues VALUES(?,?,?,?,?,?,?,?)",
                     (qid, project, name, str(body.get("description") or "").strip()[:300] or None, json.dumps(ids),
                      json.dumps(assignees), now_iso(), by))
        ledger.append(conn, "QUEUE_CREATED", f"human:{by}", project, {"id": qid, "name": name})
    return queue(conn, project, qid)


def delete_queue(conn, project, qid, by):
    queue(conn, project, qid)
    with tx(conn):
        conn.execute("DELETE FROM queue_items WHERE queue_id=?", (qid,))
        conn.execute("DELETE FROM annotation_queues WHERE id=?", (qid,))
        ledger.append(conn, "QUEUE_DELETED", f"human:{by}", qid, {})
    return {"ok": True}


def add_items(conn, project, qid, object_type, ids, by):
    queue(conn, project, qid)
    if object_type not in ("trace", "session"):
        raise ValueError("object_type must be trace or session")
    ids = list(dict.fromkeys(str(i) for i in ids if i))[:500]
    if not ids:
        raise ValueError("nothing to add")
    col = "id" if object_type == "trace" else "session_id"
    found = {r["k"] for r in rows(conn, f"SELECT DISTINCT {col} k FROM traces WHERE project_id=? AND {col} IN ({','.join('?' * len(ids))})",
                                  [project, *ids])}
    added, now = 0, now_iso()
    with tx(conn):
        for oid in [i for i in ids if i in found]:
            added += conn.execute("INSERT OR IGNORE INTO queue_items VALUES(?,?,?,?,?,'pending',?,?,NULL,NULL)",
                                  ("QI-" + uuid.uuid4().hex[:10].upper(), qid, project, object_type, oid, now, by)).rowcount
        if added:
            ledger.append(conn, "QUEUE_ITEMS_ADDED", f"human:{by}", qid, {"count": added, "type": object_type})
    return {"added": added, "already_queued": len(found) - added, "not_found": len(ids) - len(found)}


def _payload(conn, project, item, cfg_names):
    if item["object_type"] == "trace":
        ts = rows(conn, "SELECT id, ts, name, model, user_id, session_id, status, latency_ms, cost, input, output, eval_failed "
                        "FROM traces WHERE project_id=? AND id=?", (project, item["object_id"]))
    else:
        ts = rows(conn, "SELECT id, ts, name, model, user_id, session_id, status, latency_ms, cost, input, output, eval_failed "
                        "FROM traces WHERE project_id=? AND session_id=? ORDER BY ts, id LIMIT 100", (project, item["object_id"]))
    for t in ts:
        t["eval_failed"] = jl(t["eval_failed"], [])
    target = ts[-1]["id"] if ts else None
    existing = rows(conn, f"SELECT name, value, string_value, comment, created_by, created_at FROM scores WHERE project_id=? AND trace_id=? "
                          f"AND name IN ({','.join('?' * len(cfg_names)) or 'NULL'}) ORDER BY created_at DESC",
                    [project, target, *cfg_names]) if target else []
    return {"traces": ts, "score_trace_id": target, "existing": existing}


def items(conn, project, qid, status="pending", limit=100):
    queue(conn, project, qid)
    status = status if status in ("pending", "done") else "pending"
    out = rows(conn, "SELECT * FROM queue_items WHERE queue_id=? AND status=? ORDER BY "
                     + ("rowid" if status == "pending" else "done_at DESC") + " LIMIT ?", (qid, status, max(1, min(limit, 500))))
    return out


def item(conn, project, qid, item_id=None):
    """The item to annotate: the given one, or the oldest pending. None when the queue is done."""
    q = queue(conn, project, qid)
    if item_id:
        it = one(conn, "SELECT * FROM queue_items WHERE queue_id=? AND id=?", (qid, item_id))
        if not it:
            raise NotFound("queue item not found")
    else:
        it = one(conn, "SELECT * FROM queue_items WHERE queue_id=? AND status='pending' ORDER BY rowid LIMIT 1", (qid,))
    if not it:
        return {"queue": q, "item": None}
    pos = one(conn, "SELECT COUNT(*) n FROM queue_items WHERE queue_id=? AND status='pending' AND rowid<(SELECT rowid FROM queue_items WHERE id=?)",
              (qid, it["id"]))["n"]
    return {"queue": q, "item": {**it, **_payload(conn, project, it, [c["name"] for c in q["configs"]]), "position": pos + 1}}


def complete(conn, project, qid, item_id, values, comment, by):
    """values: {config_id: value or label}. Every config of the queue must be filled. Scores go on the trace
    (for a session: on its last message), with source human and this queue's id."""
    from . import feedback
    by = (by or "").strip()
    if not by:
        raise ValueError("a name is required")
    q = queue(conn, project, qid)
    it = one(conn, "SELECT * FROM queue_items WHERE queue_id=? AND id=?", (qid, item_id))
    if not it:
        raise NotFound("queue item not found")
    values = values if isinstance(values, dict) else {}
    missing = [c["name"] for c in q["configs"] if values.get(c["id"]) in (None, "")]
    if missing:
        raise ValueError(f"fill in: {', '.join(missing)}")
    target = _payload(conn, project, it, [])["score_trace_id"]
    if not target:
        raise NotFound("the trace or session of this item no longer exists")
    scores = [{"trace_id": target, "name": c["name"], "value": values[c["id"]], "config_id": c["id"],
               "comment": comment if i == 0 else None} for i, c in enumerate(q["configs"])]
    out = feedback.add_scores(conn, project, scores, "human", by, queue_id=qid)
    with tx(conn):
        conn.execute("UPDATE queue_items SET status='done', done_at=?, done_by=? WHERE id=?", (now_iso(), by, item_id))
    return {"scores": out, "next": item(conn, project, qid)["item"]}


def skip(conn, project, qid, item_id, by):
    queue(conn, project, qid)
    with tx(conn):
        it = one(conn, "SELECT * FROM queue_items WHERE queue_id=? AND id=? AND status='pending'", (qid, item_id))
        n = 0
        if it:                                     # re-inserted, so it goes to the back of the line
            conn.execute("DELETE FROM queue_items WHERE id=?", (item_id,))
            conn.execute("INSERT INTO queue_items VALUES(:id,:queue_id,:project_id,:object_type,:object_id,:status,:added_at,:added_by,"
                         ":done_at,:done_by)", it)
            n = 1
    return {"ok": bool(n)}


def remove(conn, project, qid, item_id, by):
    queue(conn, project, qid)
    with tx(conn):
        n = conn.execute("DELETE FROM queue_items WHERE queue_id=? AND id=?", (qid, item_id)).rowcount
    return {"ok": bool(n)}


# ------------------------------------------------------------------ analytics
def score_keys(conn, project):
    """Every (name, source) that has scores, with its type: the things you can analyse or compare."""
    r = rows(conn, "SELECT name, source, MAX(data_type) data_type, COUNT(*) n, SUM(string_value IS NOT NULL) labelled "
                   "FROM scores WHERE project_id=? GROUP BY name, source ORDER BY n DESC", (project,))
    for k in r:
        k["data_type"] = k["data_type"] or ("CATEGORICAL" if k["labelled"] == k["n"] else "NUMERIC")
        k["key"] = f"{k['name']}|{k['source']}"
    return r


def _latest(conn, project, key, hours):
    name, _, source = key.partition("|")
    sql = ("SELECT s.trace_id, s.value, s.string_value, s.created_at FROM scores s WHERE s.project_id=? AND s.name=?"
           + (" AND s.source=?" if source else "") + (" AND s.created_at>?" if hours else "") + " ORDER BY s.created_at")
    args = [project, name] + ([source] if source else []) + ([iso_minus(now_iso(), hours=float(hours))] if hours else [])
    by = {}
    for r in rows(conn, sql, args):
        by[r["trace_id"]] = r                      # latest per trace wins
    return by


def _label(r):
    if r["string_value"] is not None:
        return r["string_value"]
    v = r["value"]
    return None if v is None else (f"{v:g}")


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), 3)


def _kappa(pairs):
    n = len(pairs)
    if not n:
        return None
    labels = sorted({a for a, _ in pairs} | {b for _, b in pairs})
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[l] * cb[l] for l in labels) / (n * n)
    return None if pe == 1 else round((po - pe) / (1 - pe), 3)


def analytics(conn, project, key_a, key_b=None, hours=None):
    keys = {k["key"]: k for k in score_keys(conn, project)}
    if key_a not in keys:
        raise NotFound("no scores with that name")
    A = _latest(conn, project, key_a, hours)
    ka = keys[key_a]
    out = {"a": {**ka, "n": len(A)}}
    vals = [r["value"] for r in A.values() if r["value"] is not None]
    if ka["data_type"] == "NUMERIC" and vals:
        lo, hi = min(vals), max(vals)
        bins = 10 if hi > lo else 1
        w = (hi - lo) / bins if bins > 1 else 1
        counts = [0] * bins
        for v in vals:
            counts[min(bins - 1, int((v - lo) / w)) if bins > 1 else 0] += 1
        out["a"]["distribution"] = [{"label": f"{lo + i * w:.3g}–{lo + (i + 1) * w:.3g}" if bins > 1 else f"{lo:g}", "n": c}
                                    for i, c in enumerate(counts)]
        out["a"]["mean"] = round(sum(vals) / len(vals), 4)
    else:
        c = Counter(_label(r) for r in A.values())
        out["a"]["distribution"] = [{"label": k, "n": v} for k, v in sorted(c.items(), key=lambda x: -x[1])]
        out["a"]["mean"] = round(sum(vals) / len(vals), 4) if vals else None
    # trend: per day (per hour when looking at a day or less)
    per = 13 if hours and float(hours) <= 24 else 10
    trend = defaultdict(list)
    for r in A.values():
        trend[r["created_at"][:per]].append(r)
    out["a"]["trend"] = [{"t": t, "n": len(rs), "avg": round(sum(x["value"] for x in rs if x["value"] is not None) /
                                                             max(1, sum(x["value"] is not None for x in rs)), 4)}
                         for t, rs in sorted(trend.items())]
    if key_b:
        if key_b not in keys:
            raise NotFound("no scores with the second name")
        B, kb = _latest(conn, project, key_b, hours), keys[key_b]
        both = [t for t in A if t in B]
        cmp = {"b": {**kb, "n": len(B)}, "matched": len(both)}
        nums = [(A[t]["value"], B[t]["value"]) for t in both if A[t]["value"] is not None and B[t]["value"] is not None]
        if nums:
            cmp["pearson"] = _pearson([x for x, _ in nums], [y for _, y in nums])
            cmp["mean_abs_diff"] = round(sum(abs(x - y) for x, y in nums) / len(nums), 4)
            cmp["mean_a"], cmp["mean_b"] = round(sum(x for x, _ in nums) / len(nums), 4), round(sum(y for _, y in nums) / len(nums), 4)
        if ka["data_type"] != "NUMERIC" or kb["data_type"] != "NUMERIC" or all(x in (0, 1) and y in (0, 1) for x, y in nums):
            pairs = [(_label(A[t]), _label(B[t])) for t in both]
            # different label sets (e.g. correct / incorrect vs an evaluator's 0 / 1): compare as pass (>= 0.5) / fail
            if not {a for a, _ in pairs} & {b for _, b in pairs} and len(nums) == len(both) \
                    and all(0 <= x <= 1 and 0 <= y <= 1 for x, y in nums):
                pf = lambda v: "pass" if v >= 0.5 else "fail"                    # noqa: E731
                pairs = [(pf(A[t]["value"]), pf(B[t]["value"])) for t in both]
                cmp["binarized"] = True
            cmp["agreement"] = round(sum(a == b for a, b in pairs) / len(pairs), 4) if pairs else None
            cmp["kappa"] = _kappa(pairs)
            la, lb = sorted({a for a, _ in pairs}), sorted({b for _, b in pairs})
            cm = Counter(pairs)
            cmp["confusion"] = {"rows": la, "cols": lb, "cells": [[cm[(a, b)] for b in lb] for a in la]}
        cmp["disagreements"] = [t for t in both if A[t]["value"] is not None and B[t]["value"] is not None
                                and abs(A[t]["value"] - B[t]["value"]) >= 0.5][:20]
        out["compare"] = cmp
    return out
