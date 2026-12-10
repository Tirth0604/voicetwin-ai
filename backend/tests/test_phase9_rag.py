import io
import json
from pathlib import Path

import pytest

from tests.conftest import make_user

ROOT = Path(__file__).resolve().parents[2]
KB = ROOT / "benchmarks/fixtures/kb"
LABELS = json.loads((ROOT / "benchmarks/datasets/rag_labels.json").read_text())


async def _owner(client, email="owner@example.com"):
    t = await make_user(client, email)
    return {"Authorization": f"Bearer {t['access_token']}"}


async def _ingest(client, h):
    for name, cat in (("resume.md", "resume"), ("projects.md", "project")):
        r = await client.post("/kb/documents", headers=h, data={"category": cat},
                              files={"file": (name, (KB / name).read_bytes())})
        assert r.status_code == 201, r.text


@pytest.fixture(autouse=True)
def _storage(tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_recall_at_5_on_labelled_questions(client):
    h = await _owner(client)
    await _ingest(client, h)
    hits = 0
    misses = []
    for q, needle in LABELS:
        res = (await client.get("/kb/search", headers=h, params={"q": q, "k": 5})).json()
        if any(needle.lower() in r["text"].lower() for r in res):
            hits += 1
        else:
            misses.append(q)
    recall = hits / len(LABELS)
    assert recall >= 0.8, (recall, misses)


async def test_irrelevant_query_returns_nothing(client):
    h = await _owner(client)
    await _ingest(client, h)
    for q in ["What is the boiling point of mercury?", "Who won the 1998 football world cup?"]:
        assert (await client.get("/kb/search", headers=h, params={"q": q})).json() == []


async def test_versioning_incremental_and_delete(client):
    h = await _owner(client)
    await _ingest(client, h)
    same = await client.post("/kb/documents", headers=h, data={"category": "resume"},
                             files={"file": ("resume.md", (KB / "resume.md").read_bytes())})
    assert same.json()["status"] == "unchanged"
    edited = (KB / "resume.md").read_text().replace("Ahmedabad", "Vadodara")
    v2 = (await client.post("/kb/documents", headers=h, data={"category": "resume"},
                            files={"file": ("resume.md", edited.encode())})).json()
    assert v2["version"] == 2
    docs = (await client.get("/kb/documents", headers=h)).json()
    assert len(docs) == 2  # old version replaced, not duplicated
    res = (await client.get("/kb/search", headers=h, params={"q": "Where are you based?"})).json()
    assert any("Vadodara" in r["text"] for r in res), [(r["text"][:60], r["cosine"]) for r in res]
    assert not any("Ahmedabad" in r["text"] for r in res)
    assert (await client.delete(f"/kb/documents/{v2['id']}", headers=h)).status_code == 204
    res = (await client.get("/kb/search", headers=h, params={"q": "Where are you based?"})).json()
    assert all(r["category"] != "resume" for r in res)


async def test_cross_user_isolation(client):
    h1 = await _owner(client, "a@example.com")
    await _ingest(client, h1)
    h2 = await _owner(client, "b@example.com")
    assert (await client.get("/kb/search", headers=h2, params={"q": "Saarthi Labs"})).json() \
        == []
    doc = (await client.get("/kb/documents", headers=h1)).json()[0]
    assert (await client.delete(f"/kb/documents/{doc['id']}", headers=h2)).status_code == 404


async def test_pdf_and_docx_ingestion(client):
    import docx
    from reportlab.pdfgen import canvas
    h = await _owner(client)
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "Certification: AWS Certified Cloud Practitioner, earned in 2025.")
    c.save()
    r = await client.post("/kb/documents", headers=h, data={"category": "academic"},
                          files={"file": ("cert.pdf", buf.getvalue())})
    assert r.status_code == 201 and r.json()["chunks"] == 1
    d = docx.Document()
    d.add_heading("Volunteering", level=1)
    d.add_paragraph("I taught Python to school students every Saturday for one year.")
    b2 = io.BytesIO()
    d.save(b2)
    r = await client.post("/kb/documents", headers=h, data={"category": "experience"},
                          files={"file": ("vol.docx", b2.getvalue())})
    assert r.status_code == 201
    res = (await client.get("/kb/search", headers=h,
                            params={"q": "Do you have any cloud certifications?"})).json()
    assert res and "AWS" in res[0]["text"]
    res = (await client.get("/kb/search", headers=h,
                            params={"q": "Have you done volunteer teaching?"})).json()
    assert res and "Saturday" in res[0]["text"]


async def test_rejects_bad_files(client):
    h = await _owner(client)
    r = await client.post("/kb/documents", headers=h, files={"file": ("x.exe", b"MZ...")})
    assert r.status_code == 415


async def test_second_person_questions_find_the_owner_facts(client):
    """Found by the e2e run: "where did you work" scored low with the cross-encoder."""
    h = await _owner(client)
    await _ingest(client, h)
    jobs = ("Saarthi Labs", "CampusConnect")  # retrieval finds jobs; picking the latest is the LLM's
    for q, needles in [("Where did you work most recently?", jobs),
                       ("Tell me about your internship", ("Saarthi Labs",)),
                       ("What was your last job?", jobs)]:
        res = (await client.get("/kb/search", headers=h, params={"q": q, "k": 4})).json()
        assert any(n in r["text"] for r in res for n in needles), (q, [r["heading"] for r in res])
