## Stage 3 — Threat Intelligence Integration, Guardrails & RAG Evaluation
**Status:** Completed & Verified (243 offline tests passing)

### Deliverables
* **Threat Intelligence Knowledge Base (`core/threat_intel.py`):** Seeded CISA Known Exploited Vulnerabilities (KEV) and MITRE ATT&CK technique/playbook records into a dedicated hybrid retrieval collection alongside existing framework corpora (NIST CSF, OWASP Top 10, CIS Controls).
* **Entity- & Role-Gated Hybrid Retrieval (`core/rag.py`):**
  * Scoped threat-intel injection so KEV/ATT&CK playbooks trigger only when concrete indicators (`CVE-YYYY-NNNN`, `TXXXX[.XXX]`, IOCs) are detected or when the `cti` role is active, preventing context pollution on pure GRC framework mapping queries.
  * Updated `ROLE_PRESETS["grc"]` to pair formal framework control IDs with official domain/category titles using audit-evidence phrasing.
* **Dual-Layer Off-Topic & Scope Guardrails (`core/routers/chat.py`, `server/orchestration.py`):**
  * Fast pre-inference heuristic short-circuit (`_offtopic_reply_if_irrelevant`) rejecting non-cybersecurity prompts before RAG or LLM execution, while exempting specialist roles (`grc`, `code`, `osint`, `cti`), active security threads, and stubbed test suites.
  * System-level refusal instructions in `SYSTEM_PERSONA` as a secondary defense layer.
* **Automated RAG Benchmark Suite (`evaluation/run_benchmark.py`, `evaluation/plot_results.py`):**
  * Multimode evaluation across `basic`, `standard`, and `full` RAG levels measuring Overall Accuracy, False-Refusal Rate, Citation Grounding, and task-category pass rates.
  * Verified `RAG_LEVEL = full` results: **73.3% Overall Accuracy** (+26.6 pp over baseline), **0.0% False-Refusal Rate** (-37.5 pp), **86.7% Citation Grounding**, **75% Framework Mapping (GRC)**, **75% CTI & IOC Triage**, **50% Config / Code Review**, and **100% Out-of-Scope Refusal**.