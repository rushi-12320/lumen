"""Dashboards, custom evaluators, the prompt playground and comments."""
import os
import tempfile

import pytest

os.environ.setdefault("LUMEN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from fastapi.testclient import TestClient  # noqa: E402

from lumen import custom_evals, dashboards, promptlab  # noqa: E402
from lumen.app import app  # noqa: E402

PID = "PRJ-SUPPORT"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def q(client, **w):
    r = client.post("/api/dashboards/query", json={"project": PID, "widget": w})
    assert r.status_code == 200, r.text
    return r.json()


def test_every_template_chart_runs(client):
    tpl = next(d for d in client.get("/api/dashboards", params={"project": PID}).json() if d["id"] == "template")
    for w in tpl["widgets"]:
        r = q(client, **w)
        assert r["kind"] in ("series", "breakdown")
        assert r.get("series") or r.get("rows"), w["title"]


def test_widget_numbers_match_the_traces(client):
    n = client.get("/api/traces", params={"project": PID, "hours": 24, "limit": 1}).json()["total"]
    assert q(client, metric="traces", agg="count", chart="number", hours=24)["total"] == n
    by_route = q(client, metric="traces", agg="count", group_by="name", chart="table", hours=24)
    assert sum(r["n"] for r in by_route["rows"]) == n
    rag = client.get("/api/traces", params={"project": PID, "hours": 24, "limit": 1, "query": "name:rag_answer"}).json()["total"]
    assert q(client, metric="traces", agg="count", chart="number", hours=24, query="name:rag_answer")["total"] == rag
    series = q(client, metric="traces", agg="count", chart="bars", hours=24)
    assert sum(v or 0 for s in series["series"] for v in s["values"]) == n


def test_widget_validation(client):
    for bad in ({"metric": "latency", "agg": "count"}, {"metric": "nope"}, {"metric": "traces", "group_by": "password"},
                {"metric": "traces", "query": "latency:>abc"}, {"metric": "traces", "hours": -1}, {"metric": "score:a b"}):
        assert client.post("/api/dashboards/query", json={"project": PID, "widget": bad}).status_code == 400, bad


def test_save_edit_delete_dashboard(client):
    w = {"metric": "latency", "agg": "p95", "group_by": "model", "chart": "line", "hours": 24}
    d = client.post("/api/dashboards", json={"project": PID, "name": "Latency", "widgets": [w], "by": "ana"}).json()
    assert d["id"].startswith("DSH-") and d["widgets"][0]["agg"] == "p95"
    d2 = client.post("/api/dashboards", json={"project": PID, "id": d["id"], "name": "Latency v2", "widgets": [w, w], "by": "ana"}).json()
    assert d2["id"] == d["id"] and len(d2["widgets"]) == 2 and d2["name"] == "Latency v2"
    assert client.post("/api/dashboards", json={"project": PID, "name": "x", "widgets": [], "by": ""}).status_code == 400
    assert client.post(f"/api/dashboards/{d['id']}/delete", json={"project": PID, "by": "ana"}).status_code == 200
    assert client.get(f"/api/dashboards/{d['id']}", params={"project": PID}).status_code == 404


def test_seeded_evaluators_tell_the_prompt_story(client):
    ev = {e["name"]: e for e in client.get("/api/evaluators", params={"project": PID}).json()["custom"]}
    assert {"no_unverified_promises", "classify_json"} <= set(ev)
    assert ev["no_unverified_promises"]["scored"] > 100
    by_version = {r["group"]: r["value"] for r in q(client, metric="score:no_unverified_promises", agg="avg", group_by="prompt_version",
                                                       chart="table", hours=48)["rows"]}
    assert by_version["2"] == 1.0 and by_version["3"] < 0.8      # v3 promises things the help center doesn't offer


def test_custom_evaluator_test_create_and_score_new_traces(client):
    body = {"project": PID, "name": "fast_enough", "kind": "latency", "config": {"max_ms": 3000}, "query": "name:chat"}
    t = client.post("/api/evaluators/test", json=body).json()
    assert t["tested"] == 20 and all(r["value"] in (0, 1) for r in t["results"])
    e = client.post("/api/evaluators", json={**body, "by": "ana"}).json()
    assert e["backfill"]["evaluated"] > 0
    assert client.post("/api/evaluators", json={**body, "by": "ana"}).status_code == 400          # same name twice
    before = e["backfill"]["evaluated"]
    client.post("/api/sim/tick", json={"project": PID, "n": 30})
    after = next(x for x in client.get("/api/evaluators", params={"project": PID}).json()["custom"] if x["name"] == "fast_enough")
    assert after["scored"] > before, "new matching traces are scored on arrival"
    fails = client.get("/api/traces", params={"project": PID, "query": "scores.fast_enough:<1", "hours": 0, "limit": 1}).json()["total"]
    assert 0 < fails < after["scored"]
    client.post(f"/api/evaluators/{e['id']}/toggle", json={"project": PID, "enabled": False, "by": "ana"})
    client.post("/api/sim/tick", json={"project": PID, "n": 30})
    paused = next(x for x in client.get("/api/evaluators", params={"project": PID}).json()["custom"] if x["name"] == "fast_enough")
    assert paused["scored"] == after["scored"] and not paused["enabled"]
    assert client.post(f"/api/evaluators/{e['id']}/delete", json={"project": PID, "by": "ana"}).status_code == 200


def test_evaluator_rules():
    t = {"input": "hi", "output": '{"category": "billing"}', "latency_ms": 900, "cost": 0.001}
    J = lambda kind, config: custom_evals.judge(custom_evals.clean({"name": "x", "kind": kind, "config": config}), t)[0]  # noqa: E731
    assert J("json", {"required_keys": ["category"]}) == 1 and J("json", {"required_keys": "category, team"}) == 0
    assert J("contains", {"words": "BILLING"}) == 1 and J("not_contains", {"words": ["billing"]}) == 0
    assert J("contains", {"words": ["billing", "refund"], "mode": "all"}) == 0
    assert J("regex", {"pattern": r"\"category\"", "should_match": True}) == 1
    assert J("length", {"min": 5, "max": 10}) == 0 and J("latency", {"max_ms": 1000}) == 1 and J("cost", {"max_usd": 0.0005}) == 0
    for kind, cfg in (("regex", {"pattern": "(a+)+$"}), ("regex", {"pattern": "["}), ("length", {"min": 9, "max": 1}),
                      ("contains", {"words": []}), ("nope", {})):
        with pytest.raises(ValueError):
            custom_evals.clean({"name": "x", "kind": kind, "config": cfg})
    with pytest.raises(ValueError):
        custom_evals.clean({"name": "bad name!", "kind": "length", "config": {}})


def test_prompt_playground_compares_versions(client):
    v2 = "You are a support assistant. Answer ONLY from the context.\nContext: {context}\nQuestion: {input}\nAnswer:"
    v3 = ("You are a friendly, upbeat support assistant. Use the context and add helpful extra information about our services.\n"
          "Context: {context}\nQuestion: {input}\nAnswer:")
    run = lambda tpl, inp: client.post("/api/lab/run", json={"project": PID, "template": tpl, "values": {"input": inp}}).json()  # noqa: E731
    a, b = run(v2, "How do I reset my password?"), run(v3, "How do I reset my password?")
    assert a["passed"] and a["context_from_search"] and a["articles"]
    assert not b["passed"] and any(c["name"] == "groundedness" and not c["passed"] for c in b["checks"])
    nf = run(v2, "Do you have an office in Pune?")
    assert "couldn't find" in nf["answer"]
    j = client.post("/api/lab/run", json={"project": PID, "template": 'Classify. Reply JSON {{"category": ...}}.\n{input}',
                                          "values": {"input": "I was charged twice, refund please"}}).json()
    assert j["answer"] == '{"category": "billing"}'
    tr = client.get(f"/api/traces/{a['trace_id']}").json()["trace"]
    assert tr["name"] == "prompt-playground"
    assert client.post("/api/lab/run", json={"project": PID, "template": "   "}).status_code == 400
    assert promptlab.variables("Hi {name}, {{literal}} {input} {name}") == ["name", "input"]
    assert promptlab.render('{a} {{"k": 1}}', {"a": "x"}) == 'x {"k": 1}'


def test_comments_are_masked_and_listed(client):
    tid = client.get("/api/traces", params={"project": PID, "limit": 1}).json()["items"][0]["id"]
    r = client.post("/api/comments", json={"project": PID, "trace_id": tid, "text": "email me at a@b.com", "by": "ana"})
    assert r.status_code == 200 and "a@b.com" not in r.json()["text"]
    assert [c["created_by"] for c in client.get(f"/api/traces/{tid}").json()["comments"]] == ["ana"]
    assert client.post("/api/comments", json={"project": PID, "trace_id": "nope", "text": "x", "by": "ana"}).status_code == 404
    assert client.post("/api/comments", json={"project": PID, "trace_id": tid, "text": " ", "by": "ana"}).status_code == 400


def test_dashboard_meta_lists_scores(client):
    ids = {m["id"] for m in client.get("/api/dashboards/meta", params={"project": PID}).json()["metrics"]}
    assert {"traces", "latency", "check:groundedness", "score:user_feedback", "score:no_unverified_promises"} <= ids
    assert "p95" in dashboards.METRICS["latency"]["aggs"]
