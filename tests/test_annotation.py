"""Score configs, annotation queues and score analytics."""
import os
import tempfile

import pytest

os.environ.setdefault("LUMEN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from fastapi.testclient import TestClient  # noqa: E402

from lumen import annotation  # noqa: E402
from lumen.app import app  # noqa: E402

PID = "PRJ-SUPPORT"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def cfgs(client):
    return {c["name"]: c for c in client.get("/api/score-configs", params={"project": PID}).json()}


def a_trace(client, query="name:chat"):
    return client.get("/api/traces", params={"project": PID, "query": query, "limit": 1}).json()["items"][0]["id"]


def test_demo_has_configs_and_queues(client):
    assert {"correctness", "hallucination", "helpfulness", "tone"} <= set(cfgs(client))
    q = client.get("/api/queues", params={"project": PID}).json()
    names = {x["name"]: x for x in q["queues"]}
    assert names["Hallucination check"]["done"] == 30 and names["Hallucination check"]["pending"] == 10
    assert names["Tone audit (sessions)"]["pending"] == 6


def test_config_validation(client):
    bad = [{"name": "x y", "data_type": "NUMERIC"}, {"name": "x", "data_type": "TEXTY"},
           {"name": "x", "data_type": "NUMERIC", "min_value": 5, "max_value": 1},
           {"name": "x", "data_type": "CATEGORICAL", "categories": [{"label": "a", "value": 1}]},
           {"name": "x", "data_type": "CATEGORICAL", "categories": [{"label": "a", "value": 1}, {"label": "A", "value": 2}]},
           {"name": "correctness", "data_type": "BOOLEAN"}]
    for b in bad:
        r = client.post("/api/score-configs", json={"project": PID, "by": "t", **b})
        assert r.status_code == 400, b


def test_scores_follow_their_config(client):
    tid, c = a_trace(client), cfgs(client)
    ok = lambda **b: client.post("/api/scores", json={"project": PID, "trace_id": tid, "by": "t", **b})   # noqa: E731
    assert ok(name="correctness", value="Partially Correct").status_code == 200
    assert ok(name="correctness", value=0).status_code == 200
    assert ok(name="correctness", value="maybe").status_code == 400
    assert ok(name="helpfulness", value=7).status_code == 400
    assert ok(config_id=c["hallucination"]["id"], name="hallucination", value=True).status_code == 200
    got = {(s["name"], s["string_value"], s["value"]) for s in client.get(f"/api/traces/{tid}").json()["scores"]}
    assert {("correctness", "partially correct", 0.5), ("correctness", "incorrect", 0.0), ("hallucination", "True", 1.0)} <= got


def test_archived_config_no_longer_applies(client):
    c = client.post("/api/score-configs", json={"project": PID, "name": "temp_cfg", "data_type": "NUMERIC", "min_value": 0, "max_value": 1, "by": "t"}).json()
    tid = a_trace(client)
    assert client.post("/api/scores", json={"project": PID, "trace_id": tid, "name": "temp_cfg", "value": 3, "by": "t"}).status_code == 400
    client.post(f"/api/score-configs/{c['id']}/archive", json={"project": PID, "archived": True, "by": "t"})
    assert client.post("/api/scores", json={"project": PID, "trace_id": tid, "name": "temp_cfg", "value": 3, "by": "t"}).status_code == 200


def test_queue_flow(client):
    c = cfgs(client)
    assert client.post("/api/queues", json={"project": PID, "name": "Q", "config_ids": [], "by": "t"}).status_code == 400
    q = client.post("/api/queues", json={"project": PID, "name": "My queue", "config_ids": [c["tone"]["id"], c["helpfulness"]["id"]], "by": "t"}).json()
    ids = [t["id"] for t in client.get("/api/traces", params={"project": PID, "limit": 3}).json()["items"]]
    r = client.post(f"/api/queues/{q['id']}/items", json={"project": PID, "ids": ids + ids[:1] + ["nope"], "by": "t"}).json()
    assert r == {"added": 3, "already_queued": 0, "not_found": 1}
    assert client.post(f"/api/queues/{q['id']}/items", json={"project": PID, "ids": ids[:1], "by": "t"}).json()["already_queued"] == 1
    first = client.get(f"/api/queues/{q['id']}/next", params={"project": PID}).json()["item"]
    assert first["position"] == 1 and first["object_id"] == ids[0]
    url = f"/api/queues/{q['id']}/items/{first['id']}/complete"
    assert client.post(url, json={"project": PID, "values": {c["tone"]["id"]: "friendly"}, "by": "t"}).status_code == 400   # helpfulness missing
    done = client.post(url, json={"project": PID, "values": {c["tone"]["id"]: "friendly", c["helpfulness"]["id"]: 5}, "comment": "nice", "by": "t"}).json()
    assert len(done["scores"]) == 2 and done["next"]["object_id"] == ids[1]
    s = {x["name"]: x for x in client.get(f"/api/traces/{ids[0]}").json()["scores"] if x["queue_id"] == q["id"]}
    assert s["tone"]["string_value"] == "friendly" and s["helpfulness"]["value"] == 5 and s["tone"]["comment"] == "nice"
    client.post(f"/api/queues/{q['id']}/items/{done['next']['id']}/skip", json={"project": PID})
    assert client.get(f"/api/queues/{q['id']}/next", params={"project": PID}).json()["item"]["object_id"] == ids[2]
    got = client.get(f"/api/queues/{q['id']}", params={"project": PID}).json()
    assert got["pending"] == 2 and got["done"] == 1
    assert client.post(f"/api/queues/{q['id']}/delete", json={"project": PID, "by": "t"}).json()["ok"]
    assert client.get(f"/api/queues/{q['id']}", params={"project": PID}).status_code == 404


def test_session_items_score_the_last_message(client):
    q = next(x for x in client.get("/api/queues", params={"project": PID}).json()["queues"] if x["name"].startswith("Tone"))
    it = client.get(f"/api/queues/{q['id']}/next", params={"project": PID}).json()["item"]
    assert it["object_type"] == "session" and len(it["traces"]) >= 3 and it["score_trace_id"] == it["traces"][-1]["id"]


def test_analytics_compares_people_with_the_evaluator(client):
    d = client.get("/api/scores/analytics", params={"project": PID, "a": "correctness|human", "b": "no_unverified_promises|eval"}).json()
    c = d["compare"]
    assert c["matched"] >= 30 and c["binarized"] and sum(map(sum, c["confusion"]["cells"])) == c["matched"]
    assert 0.3 < c["kappa"] < 1          # people mostly agree with the evaluator, not always
    assert client.get("/api/scores/analytics", params={"project": PID, "a": "nope|human"}).status_code == 404


def test_kappa_and_pearson():
    assert annotation._kappa([("a", "a"), ("b", "b"), ("a", "a"), ("b", "b")]) == 1
    assert annotation._kappa([("a", "b"), ("b", "a")]) < 0
    assert annotation._pearson([1, 2, 3], [2, 4, 6]) == 1
