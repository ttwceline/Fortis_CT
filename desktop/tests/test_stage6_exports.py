"""Stage 6 regression tests: path hardening, scoped chat filters, rich Markdown export,
async report jobs, and artifact retention cleanup."""
import os
import time
import zipfile

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from core import store
from core.config import settings
from core.reports.chat_export import filter_turns
from core.routers.report import _safe_report_path
from server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "fortis.db"))
    monkeypatch.setattr(settings, "report_dir", str(tmp_path / "reports"))
    store.init_db()
    with TestClient(app) as c:
        yield c


def test_safe_report_path_blocks_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "report_dir", str(tmp_path / "reports"))
    for bad in ["../secret.txt", "..\\secret.txt", "sub/file.docx", "C:evil.docx", "a\x00.pdf", ""]:
        with pytest.raises(HTTPException) as exc:
            _safe_report_path(bad)
        assert exc.value.status_code == 400


def test_filter_turns_scopes():
    turns = [
        {"role": "user", "content": "Q1"},
        {"role": "assistant", "content": "A1"},
        {"role": "user", "content": "Q2"},
        {"role": "assistant", "content": "A2"},
    ]
    assert len(filter_turns(turns, scope="all")) == 4
    assistant_only = filter_turns(turns, scope="assistant_only")
    assert [t["content"] for t in assistant_only] == ["A1", "A2"]
    last_two = filter_turns(turns, scope="last_n", last_n=2)
    assert [t["content"] for t in last_two] == ["Q2", "A2"]


def test_export_chat_rich_markdown_and_scope(client, tmp_path):
    eng = store.create_engagement("Acme Corp", "Cloud Audit")
    rich_reply = (
        "### Findings Summary\n\n"
        "Enforce **MFA** using `aws iam`:\n\n"
        "- Enable virtual MFA\n"
        "- Rotate root keys\n\n"
        "| Control | Status |\n"
        "| --- | --- |\n"
        "| CIS 6.3 | Gap |\n\n"
        "```bash\n"
        "aws iam list-virtual-mfa-devices\n"
        "```"
    )
    history = [
        {"role": "user", "content": "Audit MFA controls."},
        {"role": "assistant", "content": rich_reply},
    ]

    for fmt in ("docx", "pdf", "md"):
        res = client.post(
            "/report/export-chat",
            json={
                "engagement_id": eng["id"],
                "format": fmt,
                "scope": "assistant_only",
                "history": history,
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["turns_count"] == 1
        assert data["scope"] == "assistant_only"

        dl = client.get(data["download_url"])
        assert dl.status_code == 200
        assert len(dl.content) > 100

        if fmt == "docx":
            saved = tmp_path / "reports" / data["filename"]
            with zipfile.ZipFile(saved) as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
            assert "CIS 6.3" in doc_xml
            assert "list-virtual-mfa-devices" in doc_xml


def test_async_report_job_lifecycle(client, monkeypatch):
    eng = store.create_engagement("Beta Corp", "SOC2 Readiness")

    async def _fake_generate(engagement_id, fmt, focus_text="", allow_stub=False):
        return {
            "download_url": f"/report/download/{engagement_id}_report.{fmt}",
            "filename": f"{engagement_id}_report.{fmt}",
            "format": fmt,
            "findings_count": 2,
            "overall_risk_rating": "Medium",
            "engagement": {"client_name": "Beta Corp", "engagement_name": "SOC2 Readiness"},
        }

    monkeypatch.setattr("core.routers.report.generate_report_result", _fake_generate)

    create_res = client.post(
        "/report/jobs",
        json={
            "engagement_id": eng["id"],
            "format": "docx",
            "allow_stub": True,
        },
    )
    assert create_res.status_code == 202, create_res.text
    job_id = create_res.json()["job_id"]

    final = None
    for _ in range(30):
        poll = client.get(f"/report/jobs/{job_id}")
        assert poll.status_code == 200
        body = poll.json()
        if body["status"] in ("completed", "failed"):
            final = body
            break
        time.sleep(0.05)

    assert final is not None
    assert final["status"] == "completed", final
    assert final["result"]["download_url"].startswith("/report/download/")


def test_artifact_retention_cleanup(client, tmp_path):
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    old_file = reports_dir / "old_report.pdf"
    fresh_file = reports_dir / "fresh_report.pdf"
    old_file.write_bytes(b"%PDF-1.4 old")
    fresh_file.write_bytes(b"%PDF-1.4 fresh")

    forty_five_days_ago = time.time() - (45 * 86400)
    os.utime(old_file, (forty_five_days_ago, forty_five_days_ago))

    res = client.post("/report/cleanup", json={"max_age_days": 30})
    assert res.status_code == 200
    payload = res.json()
    assert payload["deleted"] == ["old_report.pdf"]
    assert payload["deleted_count"] == 1
    assert payload["retained_count"] == 1
    assert not old_file.exists()
    assert fresh_file.exists()