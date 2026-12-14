"""Bring your own model: connections, dataset upload, model runs with an LLM judge, playground with a real model.
A fake OpenAI-compatible / Anthropic server on 127.0.0.1 stands in for the providers."""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

os.environ.setdefault("LUMEN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from fastapi.testclient import TestClient  # noqa: E402

from lumen import connections  # noqa: E402
from lumen.app import app  # noqa: E402

PID = "PRJ-SUPPORT"
SECRET = "sk-test-SECRETKEY-1234567890"
SEEN = []
MODELS = ["fake-1", "fake-2-instant", "whisper-large-v3", "claude-opus-5-5"]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def do_GET(self):
        SEEN.append({"path": self.path, "headers": dict(self.headers), "body": None})
        if self.headers.get("Authorization") == "Bearer bad" or self.headers.get("X-Api-Key") == "bad":
            return self._json(401, {"error": {"message": "Incorrect API key"}})
        self._json(200, {"object": "list", "data": [{"id": m} for m in MODELS]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if body.get("model") not in MODELS:   # like Groq for a retired model
            return self._json(404, {"error": {"message": f"The model `{body.get('model')}` does not exist or you do not have access to it.",
                                              "code": "model_not_found"}})
        if self.headers.get("Authorization") == "Bearer bad" or self.headers.get("X-Api-Key") == "bad":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": "Incorrect API key"}}).encode())
            return
        user = body["messages"][-1]["content"]
        if "strict evaluator" in user:
            text = '{"score": 4, "reason": "mostly right"}'
        else:
            text = "Answer: " + user.splitlines()[0][:80]
        if self.path.endswith("/v1/messages"):
            out = {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                   "usage": {"input_tokens": 20, "output_tokens": 7}}
        else:
            out = {"choices": [{"message": {"role": "assistant", "content": text}}],
                   "usage": {"prompt_tokens": 20, "completion_tokens": 7}}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(out).encode())


@pytest.fixture(scope="module")
def fake():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def add_conn(client, **kw):
    body = {"project": PID, "name": "Fake", "provider": "openai_compatible", "api_key": SECRET, "default_model": "fake-1",
            "base_url": "", "by": "tester", **kw}
    return client.post("/api/connections", json=body)


def wait_run(client, rid, limit=30):
    t = time.time()
    while time.time() - t < limit:
        r = client.get(f"/api/model-runs/{rid}").json()
        if r["status"] in ("completed", "failed"):
            return r
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def test_connection_key_is_never_returned(client, fake):
    r = add_conn(client, name="Fake A", base_url=fake + "/v1")
    assert r.status_code == 200, r.text
    assert SECRET not in r.text and r.json()["key_hint"] == "…7890"
    lst = client.get("/api/connections", params={"project": PID})
    assert SECRET not in lst.text and any(c["name"] == "Fake A" for c in lst.json()["connections"])
    assert SECRET not in client.get("/api/ledger", params={"limit": 50}).text
    t = client.post(f"/api/connections/{r.json()['id']}/test", json={}).json()
    assert t["ok"] and t["answer"].startswith("Answer:")
    assert SEEN[-1]["headers"]["Authorization"] == f"Bearer {SECRET}" and SEEN[-1]["body"]["model"] == "fake-1"


def test_remove_connection(client, fake):
    cid = add_conn(client, name="To remove", base_url=fake + "/v1").json()["id"]
    r = client.post(f"/api/connections/{cid}/delete", json={"by": "Demo visitor"})   # exactly what the Remove button sends
    assert r.status_code == 200, r.text
    assert all(c["id"] != cid for c in client.get("/api/connections", params={"project": PID}).json()["connections"])
    assert client.post(f"/api/connections/{cid}/delete", json={"by": "x"}).status_code == 404
    assert add_conn(client, name="To remove", base_url=fake + "/v1").status_code == 200   # the name is free again


def test_connection_validation(client, fake):
    assert add_conn(client, name="", base_url=fake + "/v1").status_code == 400
    assert add_conn(client, name="x", provider="nope").status_code == 400
    assert add_conn(client, name="y", provider="openai", api_key="").status_code == 400
    assert add_conn(client, name="z", base_url="ftp://example.com").status_code == 400
    bad = add_conn(client, name="Bad key", api_key="bad", base_url=fake + "/v1").json()
    t = client.post(f"/api/connections/{bad['id']}/test", json={}).json()
    assert not t["ok"] and "401" in t["reason"] and "rejected" in t["reason"]


def test_endpoint_url_is_normalized():
    n = connections.normalize_url
    for pasted in ("https://api.groq.com/openai/v1", "https://api.groq.com/openai/v1/", "https://api.groq.com/openai/v1/chat",
                   "https://api.groq.com/openai/v1/chat/completions", "https://api.groq.com/openai/v1/chat/chat/completions",
                   "https://api.groq.com", " https://api.groq.com/openai/v1/models?x=1 "):
        assert n(pasted) == "https://api.groq.com/openai/v1", pasted
    assert n("https://openrouter.ai") == "https://openrouter.ai/api/v1"
    assert n("http://localhost:11434") == "http://localhost:11434/v1"
    assert n("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions") == "https://generativelanguage.googleapis.com/v1beta/openai"


def test_provider_mixup_is_corrected(client, monkeypatch):
    g = connections.guess_provider
    assert g("openai", "gsk_abc", "https://api.groq.com/openai/v1/chat") == "groq"      # the exact form in the screenshot
    assert g("openai", "gsk_abc", "") == "groq"
    assert g("openai_compatible", "", "https://openrouter.ai/api/v1") == "openrouter"
    assert g("openai", "sk-abc", "https://api.together.xyz/v1") == "openai_compatible"
    assert g("openai", "sk-abc", "") == "openai" and g("anthropic", "sk-ant-x", "") == "anthropic"
    monkeypatch.setattr(connections, "list_models", lambda c, timeout=15: ["llama-guard-x", "llama-z-versatile", "llama-y-instant"])
    r = client.post("/api/connections", json={"project": PID, "name": "Groq mixup", "provider": "openai", "api_key": "gsk_" + "x" * 40,
                                              "default_model": "gpt-4o-mini", "base_url": "https://api.groq.com/openai/v1/chat", "by": "t"}).json()
    assert r["provider"] == "groq" and r["base_url"] == "https://api.groq.com/openai/v1" and r["default_model"] == "llama-y-instant"


def test_retired_model_is_replaced(client, fake):
    # on save: the provider's list does not have it -> the closest / cheapest chat model it does have
    r = add_conn(client, name="Retired", base_url=fake + "/v1", default_model="llama-3.1-8b-instant").json()
    assert r["default_model"] == "fake-2-instant" and "not offered" in r["note"]
    assert client.get(f"/api/connections/{r['id']}/models").json()["models"] == ["claude-opus-5-5", "fake-1", "fake-2-instant"]
    # a model retired after saving: Test and Run switch to an available one instead of failing
    from lumen import db
    c = db.connect()
    with db.tx(c):
        c.execute("UPDATE llm_connections SET default_model='old-model' WHERE id=?", (r["id"],))
    c.close()
    t = client.post(f"/api/connections/{r['id']}/test", json={}).json()
    assert t["ok"] and t["model"] == "fake-2-instant" and "old-model is not available" in t["note"]
    did = client.post("/api/datasets/upload", json={"project": PID, "text": "q\nhello\nworld\n", "filename": "r.csv", "by": "t"}).json()["dataset_id"]
    run = client.post("/api/model-runs", json={"project": PID, "dataset_id": did, "connection_id": r["id"], "model": "old-model",
                                               "by": "t", "judge": True}).json()
    done = wait_run(client, run["id"])
    assert done["status"] == "completed" and done["model"] == "fake-2-instant" and done["errors"] == 0 and done["judged"] == 2
    assert "old-model" in done["params"]["note"] and done["params"]["judge_model"] == "fake-2-instant"


def test_saved_bad_url_still_works(client, fake):
    """A connection saved before the fix with '/chat' on the end must work without re-adding it."""
    cid = add_conn(client, name="Old URL", base_url=fake + "/v1").json()["id"]
    from lumen import db
    c = db.connect()
    with db.tx(c):
        c.execute("UPDATE llm_connections SET base_url=? WHERE id=?", (fake + "/v1/chat", cid))
    c.close()
    t = client.post(f"/api/connections/{cid}/test", json={}).json()
    assert t["ok"], t
    assert SEEN[-1]["path"] == "/v1/chat/completions"
    saved = add_conn(client, name="Pasted full URL", base_url=fake + "/v1/chat/completions").json()
    assert saved["base_url"] == fake + "/v1"


def test_public_server_blocks_private_endpoints(monkeypatch):
    monkeypatch.setattr(connections, "public_server", lambda: True)
    for url in ("http://example.com/v1", "https://127.0.0.1/v1", "https://10.1.2.3/v1", "https://169.254.169.254/v1",
                "https://localhost/v1", "https://user:pw@example.com/v1"):
        with pytest.raises(ValueError):
            connections.check_url(url)
    assert connections.check_url("http://127.0.0.1:1234/v1", public=False) == "http://127.0.0.1:1234/v1"


def test_upload_formats(client):
    csv_text = "Question;Ground_Truth;Context\nHow do I reset my password?;Use Forgot password;Click Forgot password.\n;skip;\n"
    r = client.post("/api/datasets/upload", json={"project": PID, "text": csv_text, "filename": "qa.csv", "by": "tester"}).json()
    assert r["added"] == 1 and r["mapping"]["input"] == "Question" and r["mapping"]["expected"] == "Ground_Truth"
    ds = client.get(f"/api/datasets/{r['dataset_id']}").json()
    assert ds["name"] == "qa" and ds["items"][0]["context"] == "Click Forgot password."
    items, m = connections.parse_upload(json.dumps({"items": [{"prompt": "a", "answer": "b", "contexts": ["c1", "c2"]}]}))
    assert items == [{"input": "a", "expected": "b", "context": "c1\n\nc2"}]
    _, m = connections.parse_upload("Question,Expected Answer,context\nq,a,c\n")
    assert m["expected"] == "Expected Answer"
    items, _ = connections.parse_upload('{"query": "x"}\n{"query": "y"}\n')
    assert [i["input"] for i in items] == ["x", "y"] and items[0]["expected"] is None
    assert client.post("/api/datasets/upload", json={"project": PID, "text": "", "by": "t"}).status_code == 400
    r2 = client.post("/api/datasets/upload", json={"project": PID, "text": "input\nmore\n", "dataset_id": r["dataset_id"], "by": "t"}).json()
    assert r2["dataset_id"] == r["dataset_id"] and len(client.get(f"/api/datasets/{r['dataset_id']}").json()["items"]) == 2


def test_model_run_end_to_end(client, fake):
    cid = add_conn(client, name="Fake run", base_url=fake + "/v1").json()["id"]
    csv_text = ("question,expected,context\nHow do I reset my password?,Answer: How do I reset my password?,Use Forgot password.\n"
                "What is the API rate limit?,600 per minute,The limit is 600 requests per minute.\n"
                "Where is the office?,Bengaluru,\n")
    did = client.post("/api/datasets/upload", json={"project": PID, "text": csv_text, "filename": "run.csv", "by": "tester"}).json()["dataset_id"]
    n0 = len(SEEN)
    r = client.post("/api/model-runs", json={"project": PID, "dataset_id": did, "connection_id": cid, "by": "tester",
                                             "template": "Q: {{input}}", "judge": True}).json()
    assert r["status"] == "running" and r["total"] == 3
    done = wait_run(client, r["id"])
    assert done["status"] == "completed", done
    assert done["done"] == 3 and done["errors"] == 0 and done["judged"] == 3
    calls = [c for c in SEEN[n0:] if c["body"] and "single word OK" not in c["body"]["messages"][-1]["content"]]   # skip the pre-flight check
    answers = [c for c in calls if "strict evaluator" not in c["body"]["messages"][-1]["content"]]
    assert len(answers) == 3 and len(calls) == 6
    first = next(c for c in answers if "reset" in c["body"]["messages"][-1]["content"])["body"]["messages"]
    assert first[0]["role"] == "system" and first[-1]["content"].startswith("Q: How do I reset") and "Context:\nUse Forgot password." in first[-1]["content"]
    e = client.get(f"/api/experiments/{done['experiment_id']}").json()
    assert e["summary"]["items"] == 3 and e["summary"]["llm_judge"]["status"] == "scored"
    assert e["summary"]["evaluators"]["llm_judge"]["mean"] == 0.75 and "llm_judge" in e["evaluators"]
    assert all("llm_judge" in x["scores"] for x in e["results"])
    traces = client.get("/api/traces", params={"project": PID, "query": "env:evaluation", "hours": 0, "limit": 50}).json()["items"]
    assert sum(1 for t in traces if t["name"] == "model-run") >= 3
    lst = client.get("/api/model-runs", params={"project": PID}).json()
    assert lst[0]["id"] == r["id"] and lst[0]["summary"]["pass_rate"] is not None


def test_model_run_bad_key_fails_cleanly(client, fake):
    cid = add_conn(client, name="Fake bad run", api_key="bad", base_url=fake + "/v1").json()["id"]
    did = client.post("/api/datasets/upload", json={"project": PID, "text": "q\na\nb\nc\nd\n", "filename": "bad.csv", "by": "t"}).json()["dataset_id"]
    r = client.post("/api/model-runs", json={"project": PID, "dataset_id": did, "connection_id": cid, "by": "t", "judge": False}).json()
    done = wait_run(client, r["id"])
    assert done["status"] == "failed" and "401" in done["error"]


def test_anthropic_provider_and_playground(client, fake, monkeypatch):
    monkeypatch.setitem(connections.PROVIDERS["anthropic"], "base_url", fake)
    c = client.post("/api/connections", json={"project": PID, "name": "Claude", "provider": "anthropic", "api_key": SECRET,
                                              "default_model": "", "by": "tester"}).json()
    assert c["default_model"] == "claude-opus-5-5"
    t = client.post(f"/api/connections/{c['id']}/test", json={}).json()
    assert t["ok"], t
    h, b = {k.lower(): v for k, v in SEEN[-1]["headers"].items()}, SEEN[-1]["body"]
    assert SEEN[-1]["path"] == "/v1/messages" and h["x-api-key"] == SECRET and h["anthropic-version"] == "2023-06-01"
    assert "temperature" not in b and b["max_tokens"] == 16
    info = client.get("/api/lab", params={"project": PID}).json()
    mid = f"{c['id']}::claude-opus-5-5"
    assert info["connected"] >= 1 and any(m["id"] == mid for m in info["models"])
    out = client.post("/api/lab/run", json={"project": PID, "template": "Say hi to {input}", "values": {"input": "Rushi"},
                                            "model": mid}).json()
    assert out["live_model"] and out["model"] == "claude-opus-5-5" and out["answer"].startswith("Answer: Say hi to Rushi")
    assert out["tokens_in"] == 20 and out["cost"] > 0
    bad = client.post("/api/lab/run", json={"project": PID, "template": "x {input}", "values": {"input": "y"}, "model": "LLM-NOPE::m"})
    assert bad.status_code == 400
