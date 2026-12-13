"""Tracing explorer, sessions, users, topics, scores and human review."""
import os
import sys
import tempfile

import pytest

os.environ.setdefault("LUMEN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))

from fastapi.testclient import TestClient  # noqa: E402

from lumen import explore  # noqa: E402
from lumen.app import app  # noqa: E402

PID = "PRJ-SUPPORT"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def total(client, **params):
    r = client.get("/api/traces", params={"project": PID, "limit": 1, **params})
    assert r.status_code == 200, r.text
    return r.json()["total"]


def test_search_language(client):
    everything = total(client)
    slow = total(client, query="latency:>6")
    assert 0 < slow < everything
    assert total(client, query="latency:>6000ms") == slow
    assert total(client, query="latency:>6 -latency:>6") == 0
    smart = total(client, query="model:smart-model")
    assert total(client, query="-model:smart-model") == everything - smart
    assert total(client, query="failed:groundedness version:3") > 0
    assert total(client, query='"reset your password"') > 0
    for bad in ("bogus:1", "latency:fast", "feedback:maybe"):
        r = client.get("/api/traces", params={"project": PID, "query": bad})
        assert r.status_code == 400 and r.json()["detail"]


def test_query_parser_never_puts_values_into_sql():
    sql, args = explore.parse("name:x'); DROP TABLE traces;-- latency:>1")
    assert "DROP" not in sql and "x');" in args[0]


def test_filter_panel_counts_and_histogram(client):
    f = client.get(f"/api/traces/facets?project={PID}&names=chat").json()
    names = {x["value"] for x in f["name"]}
    assert {"chat", "rag_answer"} <= names, "a group's own counts ignore its own selection"
    assert {x["value"] for x in f["model"]} <= {"fast-model", "smart-model", "–"}   # – = traces sent without a model
    assert total(client, names="chat,classify") == total(client, names="chat") + total(client, names="classify")
    h = client.get(f"/api/traces/histogram?project={PID}").json()
    assert sum(b["n"] for b in h["buckets"]) == total(client) and len(h["buckets"]) <= 61


def test_sessions_and_users(client):
    s = client.get(f"/api/sessions?project={PID}&limit=200").json()
    assert s["total"] > 100 and all(x["users"] == 1 for x in s["items"] if x["id"].startswith("sess-"))
    assert max(x["traces"] for x in s["items"]) >= 3, "sample conversations have several messages"
    one = client.get(f"/api/sessions/{s['items'][0]['id']}?project={PID}").json()
    assert [t["ts"] for t in one["traces"]] == sorted(t["ts"] for t in one["traces"])
    assert client.get(f"/api/sessions/nope?project={PID}").status_code == 404
    u = client.get(f"/api/users?project={PID}&sort=failed").json()
    top = u["items"][0]
    fails = [x["failed"] for x in u["items"]]
    assert fails == sorted(fails, reverse=True), "sort=failed puts the users the bot failed most first"
    d = client.get(f"/api/users/{top['id']}?project={PID}").json()
    assert d["traces"] == top["traces"] and d["sessions_list"]


def test_topics_find_what_users_ask(client):
    t = client.get(f"/api/topics?project={PID}&hours=0").json()
    labels = " ".join(x["label"] for x in t["topics"])
    assert "invoice" in labels and "password" in labels
    assert sum(x["n"] for x in t["topics"]) == t["traces"]
    assert all(0 <= x["fail_rate"] <= 1 and x["examples"] for x in t["topics"])


def test_scores_from_people_and_apps_and_the_review_queue(client):
    q = client.get(f"/api/review?project={PID}").json()
    assert q["pending"] >= 1
    tid = q["items"][0]["trace_id"]
    r = client.post("/api/scores", json={"project": PID, "trace_id": tid, "value": 0, "comment": "wrong, write to me at x@y.com", "by": "alice"})
    assert r.status_code == 200 and r.json()["reviewed"]
    assert client.get(f"/api/review?project={PID}").json()["pending"] == q["pending"] - 1
    s = next(x for x in client.get(f"/api/traces/{tid}").json()["scores"] if x["source"] == "human")
    assert s["comment"] == "wrong, write to me at [EMAIL]" and s["source"] == "human"
    assert client.post("/api/scores", json={"project": PID, "trace_id": "nope", "value": 1, "by": "a"}).status_code == 404
    assert client.post("/api/scores", json={"project": PID, "trace_id": tid, "value": 1, "by": ""}).status_code == 400
    added = client.post("/api/review", json={"project": PID, "trace_ids": [tid, "nope"], "reason": "again", "by": "bob"}).json()
    assert added == {"added": 1, "not_found": 1}
    assert client.post(f"/api/review/{tid}/remove", json={"project": PID, "by": "bob"}).json()["ok"]
    assert total(client, query="reviewed:true") >= 1 and total(client, query="feedback:down") >= 1


def test_apps_send_scores_with_their_key(client):
    key = client.post("/api/keys", json={"project": PID, "name": "scores", "by": "alice"}).json()["key"]
    h = {"X-Lumen-Key": key}
    tid = client.get(f"/api/traces?project={PID}&limit=1").json()["items"][0]["id"]
    r = client.post("/v1/scores", headers=h, json={"scores": [{"trace_id": tid, "name": "user_feedback", "value": 1},
                                                              {"trace_id": "not-sent-yet", "name": "user_feedback", "value": 0}]})
    assert r.status_code == 200 and r.json()["added"] == 2, "a score may arrive before its trace"
    assert client.post("/v1/scores", headers=h, json={"trace_id": tid, "name": "bad name!", "value": 1}).status_code == 400
    assert client.post("/v1/scores", headers=h, json={"trace_id": tid, "name": "x", "value": "high"}).status_code == 400
    assert client.post("/v1/scores", json={"trace_id": tid, "name": "x", "value": 1}).status_code == 401
    names = {n["name"]: n for n in client.get(f"/api/scores/summary?project={PID}").json()["names"]}
    assert names["user_feedback"]["api"] >= 2


def test_sdk_sends_scores_after_traces(monkeypatch):
    import lumen_sdk
    lm = lumen_sdk.Lumen(api_key="lmn_x", host="http://lumen.invalid")
    sent = []
    monkeypatch.setattr(lm, "_post", lambda path, payload, n: sent.append((path, payload)))
    with lm.start_trace("chat", input="hi") as t:
        t.output = "hello"
    t.score("user_feedback", 1, comment="nice")
    lm.score(t.id, "latency_ok", "oops")                         # not a number: dropped with a warning, never raised
    lm.flush()
    assert [p for p, _ in sent] == ["/v1/traces", "/v1/scores"]
    assert sent[1][1]["scores"] == [{"trace_id": t.id, "name": "user_feedback", "value": 1.0, "comment": "nice"}]
