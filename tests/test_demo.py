"""Public demo mode (LUMEN_DEMO=sandbox): every visitor gets a private working copy."""
import os
import tempfile
import time

import pytest

os.environ.setdefault("LUMEN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from fastapi.testclient import TestClient  # noqa: E402

from lumen import db, prompts, sandbox  # noqa: E402
from lumen.app import app  # noqa: E402

PID = "PRJ-SUPPORT"


@pytest.fixture()
def demo(monkeypatch):
    monkeypatch.setattr(sandbox, "ENABLED", True)
    monkeypatch.setattr(sandbox, "WRITES_PER_MIN", 1000)
    monkeypatch.setattr(sandbox, "NEW_PER_HOUR", 1000)
    monkeypatch.setattr(sandbox, "_new", {})
    with TestClient(app) as warm:        # runs startup: seeds the template once
        warm.get("/api/projects")
    yield


def visitor():
    c = TestClient(app)
    assert c.get("/app").status_code == 200      # opening the page makes the visitor's copy
    return c


def template_count():
    c = db.connect(db.DB_PATH)
    try:
        return db.one(c, "SELECT COUNT(*) n FROM traces WHERE project_id=?", (PID,))["n"]
    finally:
        c.close()


def traces(cl):
    return next(p for p in cl.get("/api/projects").json() if p["id"] == PID)["traces"]


def test_each_visitor_gets_a_private_working_copy(demo):
    a, b = visitor(), visitor()
    base = template_count()
    assert traces(a) == base and traces(b) == base
    assert sandbox.COOKIE in a.cookies and a.cookies[sandbox.COOKIE] != b.cookies[sandbox.COOKIE]
    r = a.post("/api/sim/tick", json={"project": PID, "n": 7})
    assert r.status_code == 200, r.text
    assert traces(a) == base + 7
    assert traces(b) == base, "another visitor must not see A's changes"
    assert template_count() == base, "the shared template is never written"
    assert a.get("/api/demo").json()["demo"] is True


def test_landing_page_makes_no_copy(demo):
    c = TestClient(app)
    r = c.get("/")
    assert r.status_code == 200 and "Agent Evals" in r.text and "/app" in r.text
    assert sandbox.COOKIE not in c.cookies, "reading the landing page must not create a demo copy"
    assert c.get("/api/projects").json()["reload"] == "/app"
    assert c.get("/app").status_code == 200 and sandbox.COOKIE in c.cookies


def test_rollback_approval_works_and_stays_private(demo):
    a, b = visitor(), visitor()
    rb = next(p for p in a.get(f"/api/proposals?project={PID}").json() if p["kind"] == "rollback_prompt")
    r = a.post(f"/api/proposals/{rb['id']}/decision", json={"decision": "approve", "by": "Demo visitor"}).json()
    assert r["ok"] and r["production"] == 2
    assert a.get(f"/api/proposals?project={PID}").json()[0]  # still readable
    other = next(p for p in b.get(f"/api/proposals?project={PID}").json() if p["id"] == rb["id"])
    assert other["status"] == "pending_approval"
    c = db.connect(db.DB_PATH)
    assert prompts.label_version(c, PID, "rag_answer", "production") == 3
    c.close()


def test_incidents_are_explained_in_plain_words(demo):
    a = visitor()
    incs = {i["explain"]["rule"]: i["explain"] for i in a.get(f"/api/incidents?project={PID}").json()}
    g = incs["RAG groundedness"]
    assert "67%" in g["summary"] and "75%" in g["summary"] and "2 hours" in g["summary"]
    assert g["cause"]["text"] == "rag_answer prompt v3" and g["cause"]["likely"] and g["cause"]["first_seen"]
    lat = incs["p95 latency"]["summary"]
    assert " s or longer" in lat and "12163" not in lat and "6 s limit" in lat
    assert "24 hours" in incs["PII leak in output"]["summary"]


def test_approving_the_rollback_resolves_its_incident_and_shows_the_result(demo):
    a = visitor()
    before = a.get(f"/api/story?project={PID}").json()
    assert before["available"] and before["incident"]["status"] == "open" and before["proposal"]["status"] == "pending_approval"
    open_before = a.get(f"/api/overview?project={PID}").json()["open_incidents"]
    r = a.post(f"/api/proposals/{before['proposal']['id']}/decision", json={"decision": "approve", "by": "Demo visitor"}).json()
    assert r["incidents"] == [{"id": before["incident"]["id"], "status": "resolved"}]
    assert a.get(f"/api/overview?project={PID}").json()["open_incidents"] == open_before - 1
    after = a.get(f"/api/story?project={PID}").json()
    assert after["incident"]["status"] == "resolved" and after["production"] == 2 and after["resolved_incidents"] == 1
    m = a.post("/api/story/after", json={"project": PID}).json()
    assert m["answers"] > 0 and m["prompt_versions"] == ["2"] and m["after"] > m["before"]
    assert any(e["event_type"] == "INCIDENT_RESOLVED" for e in a.get("/api/ledger?event_type=INCIDENT_RESOLVED").json()["items"])


def test_accepting_an_advisory_only_acknowledges_its_incident(demo):
    a = visitor()
    adv = next(p for p in a.get(f"/api/proposals?project={PID}").json() if p["kind"] == "advisory")
    r = a.post(f"/api/proposals/{adv['id']}/decision", json={"decision": "approve", "by": "Demo visitor"}).json()
    assert r["ok"] and [i["status"] for i in r["incidents"]] == ["acknowledged"]


def test_sdk_key_routes_to_the_visitors_sandbox(demo):
    a, b = visitor(), visitor()
    key = a.post("/api/keys", json={"project": PID, "name": "my app", "by": "Demo visitor"}).json()["key"]
    sdk = TestClient(app)  # no cookie, like a real SDK
    before_a, before_b = traces(a), traces(b)
    r = sdk.post("/v1/traces", headers={"X-Lumen-Key": key},
                 json={"name": "chat", "input": "hi, mail me at a@b.com", "output": "hello", "model": "m"})
    assert r.status_code == 200 and r.json()["added"] == 1 and r.json()["pii_redacted"] >= 1
    assert traces(a) == before_a + 1 and traces(b) == before_b
    assert sdk.post("/v1/traces", headers={"X-Lumen-Key": "lmn_wrong"}, json={"name": "x"}).status_code == 401
    assert sdk.get("/v1/prompts/rag_answer", headers={"X-Lumen-Key": key}).status_code == 200


def test_unsafe_actions_are_blocked(demo):
    a = visitor()
    r = a.put("/api/llm/config", json={"changes": {"base_url": "http://169.254.169.254"}, "by": "x"})
    assert r.status_code == 403
    assert a.put("/api/policy", json={"changes": {"llm_allow_non_local": True}, "by": "x"}).status_code == 403
    assert a.post("/api/llm/requests/whatever/decision", json={"decision": "approve", "by": "x"}).status_code == 403


def test_live_demo_model_is_rate_limited_per_visitor(demo, monkeypatch):
    monkeypatch.setenv("LUMEN_DEMO_LLM_URL", "http://ollama.internal:11434")
    monkeypatch.setattr(sandbox, "LLM_PER_MIN", 1)
    monkeypatch.setattr("lumen.llm_gate.ollama_generate",
                        lambda *args, **kwargs: {"text": "Use Settings to reset your password."})
    a = visitor()
    body = {"project": PID, "message": "How do I reset my password?"}
    assert a.post("/api/playground/chat", json=body).status_code == 200
    response = a.post("/api/playground/chat", json=body)
    assert response.status_code == 429 and "limit" in response.json()["detail"]


def test_activity_feed_is_per_visitor(demo):
    a, b = visitor(), visitor()
    a.post("/api/sim/tick", json={"project": PID, "n": 3})
    assert any(e["kind"] == "traces" for e in a.get("/api/events/recent").json())
    assert not any(e.get("sbx") == a.cookies[sandbox.COOKIE] for e in b.get("/api/events/recent").json())


def test_reset_gives_a_fresh_copy(demo):
    a = visitor()
    base = traces(a)
    a.post("/api/sim/tick", json={"project": PID, "n": 5})
    old = a.cookies[sandbox.COOKIE]
    assert a.post("/api/demo/reset").json()["ok"]
    a.cookies.clear()
    a.get("/app")
    assert traces(a) == base
    assert a.cookies[sandbox.COOKIE] != old and not sandbox.exists(old)


def test_rate_limit(demo, monkeypatch):
    monkeypatch.setattr(sandbox, "WRITES_PER_MIN", 3)
    a = visitor()
    codes = [a.post("/api/sim/tick", json={"project": PID, "n": 1}).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[-1] == 429


def test_old_sandboxes_expire(demo, monkeypatch):
    a = visitor()
    old = a.get("/api/demo") and a.cookies[sandbox.COOKIE]
    past = time.time() - 10 * 3600
    os.utime(sandbox._path(old), (past, past))
    visitor().get("/api/projects")  # creating a new sandbox cleans up
    assert not sandbox.exists(old)


def test_demo_off_by_default():
    assert sandbox.ENABLED is False or os.environ.get("LUMEN_DEMO") == "sandbox"
    with TestClient(app) as c:
        assert sandbox.COOKIE not in c.get("/api/projects").cookies


def test_only_the_page_makes_copies_and_copies_are_bounded(demo, monkeypatch):
    c = TestClient(app)
    r = c.get("/api/projects")                          # an API call never makes a copy
    assert r.status_code == 409 and r.json()["reload"] == "/app" and sandbox.COOKIE not in c.cookies
    h = c.get("/api/demo")                              # health checks work without one
    assert h.status_code == 200 and sandbox.COOKIE not in h.cookies
    monkeypatch.setattr(sandbox, "NEW_PER_HOUR", 3)
    monkeypatch.setattr(sandbox, "_new", {})
    codes = []
    for _ in range(5):
        c.cookies.clear()
        codes.append(c.get("/app").status_code)
    assert codes == [200, 200, 200, 429, 429]           # new copies per address per hour


def test_full_copies_refuse_writes_and_tick_is_capped(demo, monkeypatch):
    a = visitor()
    r = a.post("/api/sim/tick", json={"project": PID, "n": 500})
    assert r.status_code == 200 and r.json()["added"] <= 50
    monkeypatch.setattr(sandbox, "MAX_BYTES", 1024)
    r = a.post("/api/sim/tick", json={"project": PID, "n": 1})
    assert r.status_code == 413 and "full" in r.json()["detail"]
    assert a.get("/api/projects").status_code == 200    # reading still works


def test_copies_have_a_maximum_age_and_a_key_limit(demo, monkeypatch):
    a = visitor()
    sid = a.cookies[sandbox.COOKIE]
    assert sandbox._born(sid) and abs(sandbox._born(sid) - time.time()) < 60
    keys = [a.post("/api/keys", json={"project": PID, "name": f"k{i}", "by": "v"}).json()["key"] for i in range(sandbox.KEYS_PER_SANDBOX + 3)]
    assert sum(1 for s_ in sandbox._load_index().values() if s_ == sid) == sandbox.KEYS_PER_SANDBOX
    assert sandbox.sandbox_for_key(keys[-1]) == sid and sandbox.sandbox_for_key(keys[0]) is None
    monkeypatch.setattr(sandbox, "MAX_AGE_S", 0)
    assert not sandbox.exists(sid)                      # in use or not, it ends
