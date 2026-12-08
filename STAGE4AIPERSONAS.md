## Stage 4 — Specialist Consultant Personas & Structured Output Repair
**Status:** Completed

### Deliverables
* **Five Specialist Role Presets (`core/rag.py`):**
  * `general` — risk-prioritized security advisory findings.
  * `grc` — audit-ready control gap mapping across NIST CSF, OWASP Top 10, and CIS Controls.
  * `code` — CWE identification, source-to-sink taint tracing, and minimal remediation diffs.
  * `osint` — structured entity pivoting with explicit confidence tiers.
  * `cti` — MITRE ATT&CK technique mapping and CISA KEV triage.
* **Structured Output Validation & Single-Turn Repair (`core/structured.py`, `core/routers/chat.py`):**
  * Automatic detection of Markdown table and Mermaid diagram intents with syntax validation (`is_valid_gfm_table`, `reply_has_valid_diagram`) and targeted repair prompts on malformed generation.
