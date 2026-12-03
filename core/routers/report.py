import html
import os
import re
import uuid
from datetime import datetime
from typing import Literal

from docx import Document
from docx.shared import Pt, RGBColor
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .. import report_intent, store
from ..analysis import generate_security_report
from ..config import settings
from ..reports.docx_report import render_docx
from ..reports.pdf_report import render_pdf
from ..reports.pptx_report import render_pptx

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


def _media_type_for(fmt: str) -> str:
    if fmt in _RENDERERS:
        return _RENDERERS[fmt][1]
    return _CHAT_MEDIA_TYPES.get(fmt, "application/octet-stream")


def _safe_base(text: str) -> str:
    return _FILE_BASE_RE.sub("-", (text or "report").lower())[:40].strip("-") or "report"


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
    """Single builder shared by /report/generate, the chat report intent, and
    the orchestrator: validates format/engagement, runs the analysis, renders
    into settings.report_dir, and returns the download metadata. Error results
    carry {"error": str, "status": int}."""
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


@router.post("/generate")
async def generate_report(req: ReportRequest):
    # Router-level gate keeps this endpoint's own seam (and its 409 contract);
    # the builder call then runs with the gate satisfied.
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


def _render_chat_pdf(
    out_path: str,
    client_name: str,
    eng_name: str,
    exported_at: str,
    turns: list[dict],
) -> None:
    doc = SimpleDocTemplate(
        out_path,
        pagesize=LETTER,
        leftMargin=0.8 * inch,
        rightMargin=0.8 * inch,
        topMargin=0.8 * inch,
        bottomMargin=0.8 * inch,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "FortisChatTitle",
        parent=styles["Title"],
        fontSize=18,
        spaceAfter=6,
    )
    meta_style = ParagraphStyle(
        "FortisChatMeta",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#5D6D7E"),
        spaceAfter=14,
    )
    user_hdr = ParagraphStyle(
        "FortisUserHdr",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#4A7AB8"),
        spaceBefore=10,
        spaceAfter=4,
    )
    ai_hdr = ParagraphStyle(
        "FortisAiHdr",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#0B1F3A"),
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "FortisChatBody",
        parent=styles["BodyText"],
        fontSize=10.5,
        leading=14.5,
        spaceAfter=6,
    )

    story = [
        Paragraph(f"Fortis Consultation Report — {html.escape(client_name)}", title_style),
        Paragraph(
            f"<b>Engagement:</b> {html.escape(eng_name)} &nbsp;|&nbsp; "
            f"<b>Generated:</b> {html.escape(exported_at)} &nbsp;|&nbsp; "
            f"<b>Messages:</b> {len(turns)}",
            meta_style,
        ),
    ]

    for turn in turns:
        is_user = turn["role"] == "user"
        speaker = "Analyst" if is_user else "Fortis Advisor"
        story.append(Paragraph(speaker, user_hdr if is_user else ai_hdr))
        for block in turn["content"].strip().split("\n\n"):
            safe_block = html.escape(block.strip()).replace("\n", "<br/>")
            story.append(Paragraph(safe_block, body_style))
        story.append(Spacer(1, 4))

    doc.build(story)


def _render_chat_docx(
    out_path: str,
    client_name: str,
    eng_name: str,
    exported_at: str,
    turns: list[dict],
) -> None:
    doc = Document()
    doc.add_heading(f"Fortis Consultation Report — {client_name}", level=0)

    meta = doc.add_paragraph()
    meta.add_run(f"Engagement: {eng_name}\n").bold = True
    meta.add_run(f"Generated: {exported_at} · Messages: {len(turns)}")
    doc.add_paragraph()

    for turn in turns:
        is_user = turn["role"] == "user"
        speaker = "Analyst" if is_user else "Fortis Advisor"
        h = doc.add_heading(speaker, level=2)
        for run in h.runs:
            run.font.color.rgb = (
                RGBColor(0x4A, 0x7A, 0xB8) if is_user else RGBColor(0x0B, 0x1F, 0x3A)
            )

        for block in turn["content"].strip().split("\n\n"):
            p = doc.add_paragraph(block.strip())
            p.paragraph_format.space_after = Pt(6)

    doc.save(out_path)


def _render_chat_md(
    out_path: str,
    client_name: str,
    eng_name: str,
    exported_at: str,
    turns: list[dict],
) -> None:
    lines = [
        f"# Fortis Consultation Report — {client_name}",
        f"**Engagement:** {eng_name}  ",
        f"**Generated:** {exported_at} · **Messages:** {len(turns)}",
        "",
        "---",
        "",
    ]
    for turn in turns:
        speaker = "Analyst" if turn["role"] == "user" else "Fortis Advisor"
        lines.append(f"### {speaker}")
        lines.append(turn["content"].strip())
        lines.append("")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


@router.post("/export-chat")
async def export_chat_report(req: ChatExportRequest):
    engagement = store.get_engagement(req.engagement_id)
    if not engagement:
        raise HTTPException(
            404, f"Engagement '{req.engagement_id}' not found. Create or select one first."
        )

    turns = [{"role": t.role, "content": t.content} for t in req.history if t.content.strip()]
    if not turns:
        turns = store.get_chat_history(req.engagement_id)
    if not turns:
        raise HTTPException(400, "No chat messages to export.")

    os.makedirs(settings.report_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    base = _safe_base(req.engagement_id)
    filename = f"{base}_chat_{stamp}_{uuid.uuid4().hex[:6]}.{req.format}"
    out_path = os.path.join(settings.report_dir, filename)

    client_name = engagement.get("client_name", "Client")
    eng_name = engagement.get("name", req.engagement_id)
    exported_at = datetime.now().strftime("%d %B %Y %H:%M")

    if req.format == "md":
        _render_chat_md(out_path, client_name, eng_name, exported_at, turns)
    elif req.format == "pdf":
        _render_chat_pdf(out_path, client_name, eng_name, exported_at, turns)
    else:
        _render_chat_docx(out_path, client_name, eng_name, exported_at, turns)

    return {
        "filename": filename,
        "format": req.format,
        "download_url": f"/report/download/{filename}",
        "turns_count": len(turns),
    }


@router.get("/download/{filename}")
async def download_report(filename: str):
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(400, "Invalid filename")
    path = os.path.join(settings.report_dir, filename)
    if not os.path.isfile(path):
        raise HTTPException(404, "Report not found. Generate it first via /report/generate.")

    ext = filename.rsplit(".", 1)[-1]
    media_type = _media_type_for(ext)
    return FileResponse(path, media_type=media_type, filename=filename)