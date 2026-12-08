## Stage 5 — Fast Chat Transcript Export & UI Controls
**Status:** Completed (243 tests across 15 suites passing)

### Deliverables
* **Fast Chat Export Endpoint (`POST /report/export-chat`):** Direct export of active engagement transcripts into `.docx`, `.pdf`, and `.md` formats without triggering full map-reduce document synthesis.
* **Frontend Export Controls (`server/static/index.html`):** Top-bar export actions alongside existing `/report/generate` deliverables (`DOCX`, `PPTX`, `PDF`), slash commands, and persistent SQLite engagement history.

---

## Stage 6 — Production Hardening, Rich Export Formatting & Architecture Cleanup
**Status:** Completed (248 tests across 15 suites passing)

### Deliverables
* **Rich Markdown-to-DOCX/PDF Parsing:** Upgrade `/report/export-chat` to render fenced code blocks, nested bullet lists, inline bold/code spans, and GFM tables natively in Word and PDF exports rather than flat paragraphs.
* **Filtered & Scoped Chat Exports:** Support exporting selected message ranges, assistant-only findings, or pinned turns in addition to full transcripts.
* **Asynchronous Background Report Jobs:** Offload long-running map-reduce report generation (`/report/generate`) to background task queues with progress polling so large multi-document engagements never block HTTP workers.
* **Automated Artifact Retention & Cleanup:** Add configurable retention policies and cleanup routines for stale generated reports and orphaned upload artifacts in `%APPDATA%\Fortis`.
* **Renderer Extraction & Path Hardening:** Consolidate shared DOCX/PDF styling helpers into a dedicated rendering module and enforce strict path-traversal canonicalization across all file download and export routes.