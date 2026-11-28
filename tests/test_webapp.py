import copy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from botanical_mcp.webapp.auth import Auth
from botanical_mcp.webapp.gitsync import GitSync
from botanical_mcp.webapp.server import State, create_app
from tests.conftest import make_jpeg


class FakeClaude:
    """Stand-in for AsyncAnthropic: answers every question with a fixed text and records requests."""

    def __init__(self, answer="Die Zungenblüten sind weiß, die Röhrenblüten gelb."):
        self.answer = answer
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.answer)], stop_reason="end_turn")


@pytest.fixture
def make_client(tmp_path, monkeypatch, mock_apis):
    monkeypatch.delenv("HERBARIUM_GIT_URL", raising=False)
    monkeypatch.setenv("BOTANICAL_HERBARIUM_DIR", str(tmp_path / "herbarium"))
    monkeypatch.setenv("BOTANICAL_CACHE_ENABLED", "false")
    monkeypatch.setenv("PLANTNET_API_KEY", "test-key")

    def factory(password="geheim", client="fake"):
        fake = FakeClaude() if client == "fake" else None
        state = State(data_dir=tmp_path, client=fake, auth=Auth(password), git=GitSync(tmp_path / "repo", None))
        return TestClient(create_app(state)), fake, state

    return factory


def login(client):
    return {"Authorization": "Bearer " + client.post("/api/login", json={"password": "geheim"}).json()["token"]}


def test_login_required(make_client):
    client, _, _ = make_client()
    with client:
        assert client.get("/api/herbarium").status_code == 401
        assert client.post("/api/login", json={"password": "falsch"}).status_code == 401
        h = login(client)
        assert client.get("/api/herbarium", headers=h).status_code == 200
        assert client.get("/").status_code == 200
        assert "inaturalist" in client.get("/").headers["Content-Security-Policy"]
        assert client.get("/manifest.webmanifest").json()["display"] == "standalone"


def test_scan_page_question_and_save(make_client):
    client, fake, state = make_client()
    with client:
        h = login(client)
        r = client.post(
            "/api/finds",
            headers=h,
            files=[("photos", ("a.jpg", make_jpeg(), "image/jpeg"))],
            data={"organs": "flower", "latitude": "48.15", "longitude": "11.58", "note": "am Weg"},
        )
        assert r.status_code == 200, r.text
        find = r.json()
        # identification ran directly against the engines – no Claude call for a scan
        assert fake.requests == []
        top = find["identification"]["candidates"][0]
        assert top["scientific_name"] == "Bellis perennis"
        assert any(e["provider"] == "plantnet" and e["status"] == "ok" for e in find["identification"]["engines"])
        assert {o["organ"] for o in find["missing_organs"]} >= {"leaf", "fruit"}
        assert "flower" not in {o["organ"] for o in find["missing_organs"]}
        fid = find["id"]

        # species page parts come from the data sources
        q = "name=Bellis%20perennis&lat=48.15&lon=11.58"
        over = client.get(f"/api/species/overview?{q}", headers=h).json()
        assert over["family"] == "Asteraceae" and "Gänseblümchen" in over["common_names"]
        phen = client.get(f"/api/species/phenology?{q}", headers=h).json()
        assert len(phen["flowering"]["histogram"]) == 12
        stories = client.get(f"/api/species/stories?{q}", headers=h).json()
        assert stories["sections"] and stories["warning"]
        looks = client.get(f"/api/species/lookalikes?{q}", headers=h).json()
        assert looks["lookalikes"][0]["scientific_name"] == "Leucanthemum vulgare"
        assert client.get(f"/api/species/distribution?{q}", headers=h).status_code == 200
        assert client.get(f"/api/species/nope?{q}", headers=h).status_code == 404

        # an extra detail photo re-runs the identification with all photos
        r = client.post(
            f"/api/finds/{fid}/photos",
            headers=h,
            files=[("photos", ("b.jpg", make_jpeg(), "image/jpeg"))],
            data={"organs": "leaf"},
        )
        assert r.status_code == 200 and len(r.json()["photos"]) == 2
        assert "leaf" not in {o["organ"] for o in r.json()["missing_organs"]}

        # the user picks a candidate; unknown names are rejected
        assert client.post(f"/api/finds/{fid}/choose", headers=h, json={"scientific_name": "Rosa canina"}).status_code == 400
        r = client.post(f"/api/finds/{fid}/choose", headers=h, json={"scientific_name": "Bellis perennis"})
        assert r.json()["chosen"]["by_user"] is True

        # a question is the only AI call: one request, with the photos and the sourced card
        r = client.post(f"/api/finds/{fid}/ask", headers=h, json={"question": "Welche Farbe haben die Blüten?"})
        assert r.status_code == 200, r.text
        assert r.json()["qa"][0]["answer"].startswith("Die Zungenblüten")
        assert len(fake.requests) == 1
        req = fake.requests[0]
        assert req["fallbacks"] == "default" and "tools" not in req
        content = req["messages"][0]["content"]
        assert content[0]["type"] == "image" and "Bellis perennis" in content[-1]["text"]

        # saving builds the herbarium page from the data sources, keeps the Q&A and leaves the inbox clean
        r = client.post(f"/api/finds/{fid}/save", headers=h)
        assert r.status_code == 200, r.text
        slug = r.json()["saved"]["slug"]
        assert slug.startswith("bellis-perennis")
        entry = client.get(f"/api/herbarium/{slug}", headers=h).json()
        assert len(entry["sightings"][0]["photos"]) == 2
        assert entry["story"]["edibility"] and "Nichts essen" in entry["story"]["edibility"]
        assert entry["questions"][0]["question"] == "Welche Farbe haben die Blüten?"
        assert entry["sightings"][0]["identification"]["engines"] == ["plantnet"]
        assert not list(state.botanical.herbarium.inbox.glob("*"))
        photo = entry["sightings"][0]["photos"][0]
        assert client.get(f"/api/photo?path={photo}", headers=h).status_code == 200
        assert client.get("/api/photo?path=../../etc/passwd", headers=h).status_code == 404
        assert client.get(f"/api/upload/{find['photos'][0]['name']}", headers=h).status_code == 200

        # later questions go straight to the herbarium page too
        client.post(f"/api/finds/{fid}/ask", headers=h, json={"question": "Blüht sie im Winter?"})
        assert len(client.get(f"/api/herbarium/{slug}", headers=h).json()["questions"]) == 2
        # "Frag Claude" also works on the herbarium page (same single call, answer stored on the page)
        r = client.post(f"/api/herbarium/{slug}/ask", headers=h, json={"question": "Wo wächst sie am liebsten?"})
        assert r.status_code == 200, r.text
        assert r.json()["questions"][-1]["question"] == "Wo wächst sie am liebsten?"
        last = fake.requests[-1]["messages"][0]["content"]
        assert last[0]["type"] == "image" and "Bellis perennis" in last[-1]["text"]
        assert client.post("/api/herbarium/gibt-es-nicht/ask", headers=h, json={"question": "?"}).status_code == 404
        listed = client.get("/api/finds", headers=h).json()["finds"][0]
        assert listed["saved"] and listed["questions"] == 2 and listed["title"] == "Bellis perennis"


def test_rejects_non_images(make_client):
    client, _, _ = make_client()
    with client:
        h = login(client)
        r = client.post("/api/finds", headers=h, files=[("photos", ("a.jpg", b"not an image", "image/jpeg"))])
        assert r.status_code == 400


def test_questions_need_api_key(make_client):
    client, _, _ = make_client(client=None)
    with client:
        h = login(client)
        fid = client.post("/api/finds", headers=h, files=[("photos", ("a.jpg", make_jpeg(), "image/jpeg"))]).json()["id"]
        assert client.post(f"/api/finds/{fid}/ask", headers=h, json={"question": "Hallo?"}).status_code == 503
        assert client.get("/api/status", headers=h).json()["questions"] is False


def test_auth_tokens():
    a = Auth("pw", secret="s")
    t = a.issue()
    assert a.verify(t) and not a.verify(t + "x") and not a.verify(None)
    for _ in range(200):  # random tokens: appended or swapped characters must never verify
        t = a.issue()
        assert a.verify(t)
        assert not a.verify(t + "x") and not a.verify(t + "=") and not a.verify(t[:-1] + ("A" if t[-1] != "A" else "B"))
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
