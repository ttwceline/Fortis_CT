import asyncio
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import report_intent, store
from ..analysis import generate_security_report
from ..config import settings
from ..reports.chat_export import (
    ExportScope,
    filter_turns,
    render_chat_docx as _render_chat_docx,
    render_chat_export,
    render_chat_md as _render_chat_md,
    render_chat_pdf as _render_chat_pdf,
)
from ..reports.docx_report import render_docx
from ..reports.pdf_report import render_pdf
from ..reports.pptx_report import render_pptx
from ..reports.retention import cleanup_stale_artifacts

router = APIRouter(prefix="/report", tags=["report"])

_RENDERERS = {
    "docx": (render_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "pptx": (render_pptx, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "pdf": (render_pdf, "application/pdf"),
}
for _fmt, (_renderer, _media) in _RENDERERS.items():
    report_intent.register_renderer(_fmt, _renderer)

_CHAT_MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "md": "text/markdown; charset=utf-8",
}

_FILE_BASE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_STRICT_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$")

_REPORT_JOBS: dict[str, dict[str, Any]] = {}
_MAX_TRACKED_JOBS = 100


def _media_type_for(fmt: str) -> str:
    if fmt in _RENDERERS:
        return _RENDERERS[fmt][1]
    return _CHAT_MEDIA_TYPES.get(fmt, "application/octet-stream")


def _safe_base(text: str) -> str:
    return _FILE_BASE_RE.sub("-", (text or "report").lower())[:40].strip("-") or "report"


def _safe_report_path(filename: str) -> Path:
    """Resolve filename strictly inside settings.report_dir, rejecting traversal,
    drive prefixes, null bytes, and directory separators."""
    if not filename or "\x00" in filename or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(400, "Invalid filename")
    if not _STRICT_FILENAME_RE.match(filename):
        raise HTTPException(400, "Invalid filename")
    base_dir = Path(settings.report_dir).resolve()
    candidate = (base_dir / filename).resolve()
    if candidate.parent != base_dir or not candidate.is_relative_to(base_dir):
        raise HTTPException(400, "Invalid filename")
    return candidate


class ReportRequest(BaseModel):
    engagement_id: str
    format: str = "docx"  # docx | pptx | pdf
    focus_instructions: str = ""
    allow_stub: bool = False


class ChatExportTurn(BaseModel):
    role: str
    content: str


class ChatExportRequest(BaseModel):
    engagement_id: str
    format: Literal["docx", "pdf", "md"] = "docx"
    history: list[ChatExportTurn] = []
    scope: ExportScope = "all"
    last_n: int | None = None


class CleanupRequest(BaseModel):
    max_age_days: int | None = None


def _is_stub_backend() -> bool:
    return report_intent.is_stub_backend()


_STUB_GATE_MSG = report_intent.stub_gate_message()


def _enforce_stub_gate(allow_stub: bool) -> None:
    """Single chokepoint for the placeholder-report gate; every report entry
    path (HTTP router, /api/report/save, chat intent) must call this."""
    if _is_stub_backend() and not allow_stub:
        raise HTTPException(409, _STUB_GATE_MSG)


async def generate_report_result(
    engagement_id: str,
    fmt: str,
    focus_text: str = "",
    allow_stub: bool = False,
) -> dict:
    """Single builder shared by /report/generate, /report/jobs, the chat report
    intent, and the orchestrator: validates format/engagement, runs the analysis,
    renders into settings.report_dir, and returns the download metadata. Error
    results carry {"error": str, "status": int}."""
    fmt = (fmt or "").lower()
    if fmt not in _RENDERERS:
        return {"error": f"format must be one of {list(_RENDERERS)}", "status": 400}
    engagement = store.get_engagement(engagement_id)
    if not engagement:
        return {
            "error": f"Engagement '{engagement_id}' not found. Create or select one first.",
            "status": 404,
        }
    try:
        report_intent.enforce_stub_gate(allow_stub)
        report = await generate_security_report(engagement_id, focus_text)
        filename = report_intent.render_to_report_dir(report, fmt, engagement_id)
    except ValueError as e:
        message = str(e)
        is_gate = "allow_stub" in message
        return {"error": message, "status": 409 if is_gate else 400, "stub_gate": is_gate}
    return {
        "download_url": f"/report/download/{filename}",
        "filename": filename,
        "format": fmt,
        "findings_count": len(report.findings),
        "overall_risk_rating": report.overall_risk_rating,
        "engagement": {
            "client_name": engagement["client_name"],
            "engagement_name": engagement["name"],
        },
    }


def _prune_job_registry() -> None:
    if len(_REPORT_JOBS) <= _MAX_TRACKED_JOBS:
        return
    terminal = [
        jid for jid, job in _REPORT_JOBS.items() if job["status"] in ("completed", "failed")
    ]
    for jid in terminal[: len(_REPORT_JOBS) - _MAX_TRACKED_JOBS]:
        _REPORT_JOBS.pop(jid, None)


async def _run_report_job(
    job_id: str,
    engagement_id: str,
    fmt: str,
    focus_instructions: str,
    allow_stub: bool,
) -> None:
    job = _REPORT_JOBS.get(job_id)
    if not job:
        return
    job["status"] = "running"
    job["started_at"] = datetime.now(timezone.utc).isoformat()
    try:
        result = await generate_report_result(
            engagement_id,
            fmt,
            focus_instructions,
            allow_stub=allow_stub,
        )
        if "error" in result:
            job["status"] = "failed"
            job["error"] = result["error"]
            job["status_code"] = result.get("status", 400)
        else:
            job["status"] = "completed"
            job["result"] = result
            cleanup_stale_artifacts()
    except Exception as exc:
        job["status"] = "failed"
        job["error"] = str(exc)
        job["status_code"] = 500
    finally:
        job["finished_at"] = datetime.now(timezone.utc).isoformat()


@router.post("/generate")
async def generate_report(req: ReportRequest):
    _enforce_stub_gate(req.allow_stub)
    result = await generate_report_result(
        req.engagement_id,
        req.format,
        req.focus_instructions,
        allow_stub=True,
    )
    if "error" in result:
        raise HTTPException(result.get("status", 400), result["error"])

    return result


@router.post("/jobs", status_code=202)
async def create_report_job(req: ReportRequest):
    """Queue an asynchronous map-reduce security report job."""
    _enforce_stub_gate(req.allow_stub)
    fmt = (req.format or "").lower()
    if fmt not in _RENDERERS:
        raise HTTPException(400, f"format must be one of {list(_RENDERERS)}")
    engagement = store.get_engagement(req.engagement_id)
    if not engagement:
        raise HTTPException(
            404, f"Engagement '{req.engagement_id}' not found. Create or select one first."
        )

    _prune_job_registry()
    job_id = uuid.uuid4().hex[:12]
    _REPORT_JOBS[job_id] = {
        "job_id": job_id,
        "engagement_id": req.engagement_id,
        "format": fmt,
        "status": "queued",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": None,
        "finished_at": None,
        "result": None,
        "error": None,
    }
    asyncio.create_task(
        _run_report_job(
            job_id,
            req.engagement_id,
            fmt,
            req.focus_instructions,
            allow_stub=True,
        )
    )
    return {
        "job_id": job_id,
        "status": "queued",
        "poll_url": f"/report/jobs/{job_id}",
    }


@router.get("/jobs/{job_id}")
async def get_report_job(job_id: str):
    job = _REPORT_JOBS.get(job_id)
    if not job:
        raise HTTPException(404, f"Report job '{job_id}' not found.")
    return job


@router.post("/cleanup")
async def trigger_artifact_cleanup(req: CleanupRequest | None = None):
    days = req.max_age_days if req else None
    return cleanup_stale_artifacts(max_age_days=days)


@router.post("/export-chat")
async def export_chat_report(req: ChatExportRequest):
    engagement = store.get_engagement(req.engagement_id)
    if not engagement:
        raise HTTPException(
            404, f"Engagement '{req.engagement_id}' not found. Create or select one first."
        )

    raw_turns = [{"role": t.role, "content": t.content} for t in req.history if t.content.strip()]
    if not raw_turns:
        raw_turns = store.get_chat_history(req.engagement_id)
    turns = filter_turns(raw_turns, scope=req.scope, last_n=req.last_n)
    if not turns:
        raise HTTPException(400, "No chat messages to export.")

    os.makedirs(settings.report_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    base = _safe_base(req.engagement_id)
    filename = f"{base}_chat_{stamp}_{uuid.uuid4().hex[:6]}.{req.format}"
    out_path = str(_safe_report_path(filename))

    client_name = engagement.get("client_name", "Client")
    eng_name = engagement.get("name", req.engagement_id)
    exported_at = datetime.now().strftime("%d %B %Y %H:%M")

    render_chat_export(
        out_path,
        req.format,
        client_name,
        eng_name,
        exported_at,
        turns,
        scope=req.scope,
    )

    return {
        "filename": filename,
        "format": req.format,
        "scope": req.scope,
        "download_url": f"/report/download/{filename}",
        "turns_count": len(turns),
    }


@router.get("/download/{filename}")
async def download_report(filename: str):
    path = _safe_report_path(filename)
    if not path.is_file():
        raise HTTPException(404, "Report not found. Generate it first via /report/generate.")

    ext = filename.rsplit(".", 1)[-1]
    media_type = _media_type_for(ext)
    return FileResponse(str(path), media_type=media_type, filename=filename)