"""Topics: what users ask about, and which subjects the bot handles worst.

Deterministic, no LLM: each question is reduced to its content words; the word shared by the most still-unassigned
questions becomes a topic, its questions are taken out, and so on. A topic is labelled with that word plus the
words most of its questions share. For each topic: volume, failure rate, failing checks, latency, user feedback and
examples, so the worst subjects come first."""
import json
import re
from collections import Counter

from . import explore, metrics
from .db import rows

STOP = set("""a about above after again all also am an and any are as at be because been before being below between both but by can
could did do does doing don down during each few for from further get got had has have having he her here hers him his how i if in into
is it its just me more most my myself no nor not now of off on once only or other our out over own please same she should so some such than
that the their them then there these they this those through to too under until up very was we were what when where which while who whom
why will with would you your yours hi hello hey thanks thank ok okay want need know tell using use way one new like customer asked agent
replied confirmed worked issue resolved explained still""".split())
WORD = re.compile(r"[a-z][a-z0-9-]{2,}")


def _stem(w):
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("s") and len(w) > 3 and not w.endswith(("ss", "us")):
        return w[:-1]
    return w


def terms(text):
    text = re.sub(r"\[[A-Z_]+\]", " ", (text or "").lower())             # masked personal data is not a topic
    return {_stem(w) for w in WORD.findall(text) if w not in STOP}


def topics(conn, project, hours=24, route=None, max_topics=12, min_size=3):
    w, a = explore.where(project, hours, None, {"name": [route]} if route else None)
    ts = rows(conn, f"SELECT t.id, t.name, t.input, t.status, t.eval_passed, t.eval_failed, t.latency_ms FROM traces t "
                    f"WHERE {w} AND t.input IS NOT NULL AND t.input<>'' ORDER BY t.ts DESC LIMIT 20000", a)
    docs = [terms(t["input"]) for t in ts]
    n_all = len(ts)
    if not n_all:
        return {"traces": 0, "topics": []}
    df = Counter(x for d in docs for x in d)
    cand = {x for x, n in df.items() if n >= min_size and n <= max(min_size, 0.35 * n_all)}
    left, found = set(range(n_all)), []
    while left and len(found) < max_topics:
        cover = Counter(x for i in left for x in docs[i] if x in cand)
        if not cover:
            break
        word, n = max(cover.items(), key=lambda kv: (kv[1], kv[0]))
        if n < min_size:
            break
        members = sorted(i for i in left if word in docs[i])
        left -= set(members)
        cand.discard(word)
        found.append((word, members))
    fb = {r["trace_id"]: r["value"] for r in rows(conn, "SELECT trace_id, value FROM scores WHERE project_id=? AND name='user_feedback'", (project,))}
    out = [_describe(word, members, ts, docs, fb, n_all) for word, members in found]
    if left:
        out.append(_describe(None, sorted(left), ts, docs, fb, n_all))
    out.sort(key=lambda t: (t["label"] == "Other", -t["problems"], -t["n"]))
    return {"traces": n_all, "topics": out}


def _describe(word, members, ts, docs, fb, n_all):
    group = [ts[i] for i in members]
    if word:
        co = Counter(x for i in members for x in docs[i] if x != word)
        extra = [x for x, c in co.most_common(3) if c >= 0.5 * len(members)][:2]
        label = " · ".join([word, *extra])
    else:
        label = "Other"
    failed = [t for t in group if t["status"] == "ok" and not t["eval_passed"]]
    errors = sum(t["status"] == "error" for t in group)
    checks = Counter(e for t in failed for e in json.loads(t["eval_failed"] or "[]"))
    votes = [fb[t["id"]] for t in group if t["id"] in fb]
    questions = Counter(t["input"].strip() for t in group)
    short = [q for q, _ in sorted(questions.items(), key=lambda kv: (-kv[1], len(kv[0]))) if len(q) <= 120]
    examples = (short + [q[:117] + "…" for q, _ in questions.most_common() if len(q) > 120])[:3]
    return {"label": label, "keyword": word, "n": len(group), "share": round(len(group) / n_all, 4),
            "failed": len(failed), "errors": errors, "problems": len(failed) + errors,
            "fail_rate": round((len(failed) + errors) / len(group), 4),
            "checks": [{"name": k, "n": v} for k, v in checks.most_common(4)],
            "p95_latency_ms": metrics.pctl([t["latency_ms"] or 0 for t in group], 0.95),
            "feedback": {"n": len(votes), "avg": round(sum(votes) / len(votes), 3)} if votes else None,
            "routes": [{"name": k, "n": v} for k, v in Counter(t["name"] for t in group).most_common(3)],
            "examples": examples,
            "failing_traces": [t["id"] for t in failed[:8]]}
