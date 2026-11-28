import copy
import re
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from botanical_mcp.webapp.auth import Auth
from botanical_mcp.webapp.gitsync import GitSync
from botanical_mcp.webapp.server import State, create_app
from tests.conftest import make_jpeg


class FakeClaude:
    """Scripted stand-in for AsyncAnthropic: returns queued responses and records requests."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        step = self.script.pop(0)
        first_text = kwargs["messages"][0]["content"][-1].get("text", "")
        names = re.findall(r"`([^`]+\.jpg)`", first_text)
        for b in step["content"]:  # replace the PHOTO placeholder with the real uploaded file name
            if b.get("type") == "tool_use":
                for k in ("image_paths", "photos"):
                    if b["input"].get(k) == ["PHOTO"]:
                        b["input"][k] = names[:1]
        return SimpleNamespace(content=step["content"], stop_reason=step["stop"])


def tool_use(id_, name, input_):
    return {"type": "tool_use", "id": id_, "name": name, "input": input_}


@pytest.fixture
def make_client(tmp_path, monkeypatch, mock_apis):
    monkeypatch.delenv("HERBARIUM_GIT_URL", raising=False)
    monkeypatch.setenv("BOTANICAL_HERBARIUM_DIR", str(tmp_path / "herbarium"))
    monkeypatch.setenv("BOTANICAL_CACHE_ENABLED", "false")

    def factory(script, password="geheim"):
        fake = FakeClaude(script)
        state = State(data_dir=tmp_path, client=fake, auth=Auth(password), git=GitSync(tmp_path / "repo", None))
        return TestClient(create_app(state)), fake, state

    return factory


def wait_idle(client, headers, chat_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        d = client.get(f"/api/finds/{chat_id}", headers=headers).json()
        if d["status"] != "working":
            return d
        time.sleep(0.05)
    raise AssertionError("agent did not finish")


def test_login_required(make_client):
    client, _, _ = make_client([])
    with client:
        assert client.get("/api/herbarium").status_code == 401
        assert client.post("/api/login", json={"password": "falsch"}).status_code == 401
        token = client.post("/api/login", json={"password": "geheim"}).json()["token"]
        assert client.get("/api/herbarium", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        assert client.get("/").status_code == 200
        assert "Content-Security-Policy" in client.get("/").headers
        assert client.get("/manifest.webmanifest").json()["display"] == "standalone"


def test_find_flow_with_question_and_save(make_client):
    script = [
        {
            "stop": "tool_use",
            "content": [
                {"type": "text", "text": "Ich sehe ein Gänseblümchen."},
                tool_use(
                    "t1",
                    "identify_plant",
                    {
                        "image_paths": ["PHOTO"],
                        "claude_visual_assessment": [{"scientific_name": "Bellis perennis", "confidence": 0.8}],
                    },
                ),
            ],
        },
        {
            "stop": "tool_use",
            "content": [
                tool_use(
                    "t2",
                    "ask_user",
                    {
                        "question": "Stehen alle Blätter in einer Grundrosette?",
                        "options": ["ja", "nein"],
                        "hint": "Schau an den Stängel",
                    },
                )
            ],
        },
        {
            "stop": "tool_use",
            "content": [
                tool_use(
                    "t3",
                    "save_to_herbarium",
                    {
                        "scientific_name": "Bellis perennis",
                        "photos": ["PHOTO"],
                        "status": "probable",
                        "fun_facts": ["Die Blüten schließen sich nachts."],
                        "common_names": {"de": ["Gänseblümchen"]},
                    },
                )
            ],
        },
        {"stop": "end_turn", "content": [{"type": "text", "text": "Gespeichert! 🌼"}]},
    ]
    client, fake, _ = make_client(script)
    with client:
        h = {"Authorization": "Bearer " + client.post("/api/login", json={"password": "geheim"}).json()["token"]}
        r = client.post(
            "/api/finds",
            headers=h,
            files=[("photos", ("a.jpg", make_jpeg(), "image/jpeg"))],
            data={"organs": "flower", "latitude": "48.15", "longitude": "11.58", "note": "am Weg"},
        )
        assert r.status_code == 200, r.text
        chat_id = r.json()["id"]
        photo_name = r.json()["photos"][0]
        d = wait_idle(client, h, chat_id)
        assert d["status"] == "waiting", d["events"]
        assert d["pending_question"]["options"] == ["ja", "nein"]
        kinds = [e["kind"] for e in d["events"]]
        assert kinds[:4] == ["user", "assistant", "tool", "question"]
        first = fake.requests[0]
        assert first["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in first["betas"]
        assert first["messages"][0]["content"][0]["type"] == "image"
        assert photo_name in first["messages"][0]["content"][-1]["text"]
        assert {t["name"] for t in first["tools"]} >= {"identify_plant", "ask_user", "save_to_herbarium"}

        # answering the question resumes the loop with a tool_result for ask_user
        r = client.post(f"/api/finds/{chat_id}/messages", headers=h, data={"text": "ja"})
        assert r.status_code == 200
        d = wait_idle(client, h, chat_id)
        assert d["status"] == "idle"
        resumed = fake.requests[2]["messages"][-1]["content"]
        assert resumed[0] == {"type": "tool_result", "tool_use_id": "t2", "content": "ja"}
        assert any(e["kind"] == "saved" for e in d["events"])

        # the identify_plant tool really ran (no engines configured → still a ranked result)
        tool_result = fake.requests[1]["messages"][-1]["content"][0]
        assert tool_result["tool_use_id"] == "t1" and "Bellis perennis" in tool_result["content"]

        herb = client.get("/api/herbarium", headers=h).json()
        assert herb["stats"]["species"] == 1
        entry = client.get("/api/herbarium/bellis-perennis", headers=h).json()
        photo = entry["sightings"][0]["photos"][0]
        assert client.get(f"/api/photo?path={photo}", headers=h).status_code == 200
        assert client.get("/api/photo?path=../../etc/passwd", headers=h).status_code == 404
        assert client.get(f"/api/upload/{photo_name}", headers=h).status_code == 200
        assert client.get("/api/finds", headers=h).json()["finds"][0]["title"] == "Bellis perennis"


def test_rejects_non_images(make_client):
    client, _, _ = make_client([])
    with client:
        h = {"Authorization": "Bearer " + client.post("/api/login", json={"password": "geheim"}).json()["token"]}
        r = client.post("/api/finds", headers=h, files=[("photos", ("a.jpg", b"not an image", "image/jpeg"))])
        assert r.status_code == 400


def test_agent_error_is_visible(make_client):
    client, _, _ = make_client([])  # empty script → create() raises IndexError
    with client:
        h = {"Authorization": "Bearer " + client.post("/api/login", json={"password": "geheim"}).json()["token"]}
        chat_id = client.post("/api/finds", headers=h, files=[("photos", ("a.jpg", make_jpeg(), "image/jpeg"))]).json()["id"]
        d = wait_idle(client, h, chat_id)
        assert d["status"] == "error" and d["events"][-1]["kind"] == "error"


def test_auth_tokens():
    a = Auth("pw", secret="s")
    t = a.issue()
    assert a.verify(t) and not a.verify(t + "x") and not a.verify(None)
    assert Auth("pw", secret="other").verify(t) is False
    for _ in range(10):
        assert a.login("wrong") is None
    assert a.login("pw") is None  # locked after too many failures


async def test_gitsync_roundtrip(tmp_path):
    import subprocess

    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True)
    (seed / "herbarium").mkdir()
    (seed / "herbarium" / "INDEX.md").write_text("# x")
    for cmd in (
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
        ["push", "-q", "origin", "HEAD:main"],
    ):
        subprocess.run(["git", *cmd], cwd=seed, check=True)

    sync = GitSync(tmp_path / "work", str(remote), "main", token=None)
    sync.ensure_clone()
    (sync.workdir / "herbarium" / "new.md").write_text("hello")
    assert await sync.commit_and_push("🌿 test") is True
    assert await sync.commit_and_push("nothing") is False
    log = subprocess.run(["git", "log", "--oneline", "main"], cwd=remote, capture_output=True, text=True).stdout
    assert "🌿 test" in log
