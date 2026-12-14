"""Environments, releases, tags, the observations table and CSV / JSON export."""
import csv
import io
import os
import tempfile

import pytest

os.environ.setdefault("LUMEN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from fastapi.testclient import TestClient  # noqa: E402

from lumen import observations  # noqa: E402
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


def test_environment_release_and_tag_filters(client):
    f = client.get("/api/traces/facets", params={"project": PID}).json()
    envs = {x["value"]: x["n"] for x in f["environment"]}
    assert set(envs) >= {"production", "staging"}
    assert total(client, query="env:staging") == envs["staging"] == total(client, environments="staging")
    assert total(client, query="-env:staging") == total(client) - envs["staging"]
    tags = {x["value"]: x["n"] for x in f["tag"]}
    assert total(client, query="tag:enterprise") == tags["enterprise"] == total(client, tags="enterprise")
    assert total(client, tags="enterprise,free") == tags["enterprise"] + tags["free"]       # a trace has one plan tag
    assert total(client, query="release:1.3.0") == total(client, query="version:3 name:rag_answer") + \
        total(client, query="release:1.3.0 -name:rag_answer")


def test_sdk_environment_and_release_are_stored(client):
    key = client.post("/api/keys", json={"project": PID, "name": "env-test", "by": "t"}).json()["key"]
    r = client.post("/v1/traces", headers={"X-Lumen-Key": key}, json={"traces": [
        {"id": "env-t1", "name": "chat", "environment": "dev", "release": "9.9.9", "tags": ["beta"], "input": "hi", "output": "hello"}]})
    assert r.status_code == 200, r.text
    md = client.get("/api/traces/env-t1").json()["trace"]["metadata"]
    assert md["environment"] == "dev" and md["release"] == "9.9.9"
    assert total(client, query="env:dev tag:beta release:9.9.9") == 1


def test_observations_list_filters_and_facets(client):
    r = client.get("/api/observations", params={"project": PID, "types": "llm", "limit": 5, "sort": "cost"}).json()
    assert r["total"] > 0 and all(s["type"] == "llm" for s in r["items"])
    costs = [s["cost"] for s in r["items"]]
    assert costs == sorted(costs, reverse=True)
    f = client.get("/api/observations/facets", params={"project": PID}).json()
    assert {"llm", "agent", "retrieval"} <= {x["value"] for x in f["type"]}
    staging = client.get("/api/observations", params={"project": PID, "query": "env:staging", "limit": 3}).json()
    assert staging["items"] and all(s["environment"] == "staging" for s in staging["items"])
    assert client.get("/api/observations", params={"project": PID, "query": "nope:1"}).status_code == 400


def test_demo_traces_have_nested_steps(client):
    tid = client.get("/api/traces", params={"project": PID, "query": "name:rag_answer env:production", "limit": 1}).json()["items"][0]["id"]
    spans = client.get(f"/api/traces/{tid}").json()["spans"]
    root = [s for s in spans if not s["parent_id"]]
    assert [s["type"] for s in root] == ["agent"]
    assert {s["type"] for s in spans if s["parent_id"] == root[0]["id"]} == {"retrieval", "llm"}


def test_exports(client):
    r = client.get("/api/traces/export", params={"project": PID, "fmt": "csv", "query": "env:staging", "limit": 7})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 7 and all(x["environment"] == "staging" for x in rows)
    j = client.get("/api/observations/export", params={"project": PID, "fmt": "json", "types": "llm", "limit": 4}).json()
    assert len(j) == 4 and all(x["type"] == "llm" for x in j) and set(observations.OBS_COLS) == set(j[0])


def test_csv_cells_cannot_run_as_formulas():
    body, _ = observations.render([{"id": "=HYPERLINK(\"x\")", "cost": -0.5}], ["id", "cost"], "csv")
    assert body.splitlines()[1] == "\"'=HYPERLINK(\"\"x\"\")\",-0.5"
