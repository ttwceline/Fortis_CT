<img width="410" height="153" alt="ChatGPT Image Sep 21, 2026, 07_58_18 AM" src="https://github.com/user-attachments/assets/8c417fd3-1622-4879-a2e4-f0bfe9040d3e" />



# AI Cybersecurity Advisor — Desktop (Fortis)

A fully local cybersecurity advisory **desktop app**. Upload any document
(policy, config, code, log, architecture doc) and get a structured security
analysis grounded in NIST CSF / OWASP Top 10 / CIS Controls, downloadable as
DOCX, PPTX, or PDF.

No Docker. No cloud APIs. One script, one window. All data stays on the
machine (`%APPDATA%\Fortis` on Windows, `~/.local/share/Fortis` elsewhere) —
models, vector store, uploads, reports, engagement store, and chat history.

## Quick start

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File setup.ps1
```
```bash
# macOS / Linux
bash setup.sh
```

Then in the app: **⚙ Model** → pick a tier (a suggestion is pre-marked for
your hardware; the ~3.4 GB download happens once) → **+ New engagement** →
attach a document (📎) → chat.

## Model tiers (Qwen3.5, llama.cpp GGUF, auto-suggested by hardware)

| Tier | Size | Runs on |
|---|---|---|
| 0.8B | ~1.0 GB | anything |
| 2B | ~2.7 GB | 8 GB RAM |
| 4B *(default)* | ~3.4 GB | 4 GB+ VRAM or 16 GB RAM |
| 9B | ~6.6 GB | 8 GB+ VRAM |

## RAG modes

Retrieval quality is tiered via `RAG_LEVEL` (see `.env.example`):

- **basic** — dense embeddings only (the original behavior).
- **standard** *(default)* — adds hybrid BM25+RRF keyword retrieval, chunk
  enrichment headers, and heuristic query condensation. Pure Python, no
  model — runs on any hardware.
- **full** — adds LLM query condensation and cross-encoder reranking;
  reranking auto-disables below 8 GB RAM.

## Architecture

```
┌──────────────────────────────────────────────┐
│ desktop/app.py    pywebview native window    │
│   └── server/app.py   FastAPI (127.0.0.1)    │
│         ├── /api/*      UI: model mgmt, etc. │
│         ├── core routers: engagements,       │
│         │   upload, chat, report             │
│         └── server/static  chat UI           │
├──────────────────────────────────────────────┤
│ engine/  llama.cpp GGUF runtime              │
│          model tiers + download manager      │
│          hardware detection                  │
├──────────────────────────────────────────────┤
│ core/    ingestion · ChromaDB · embeddings   │
│          RAG + persona · map-reduce analysis │
│          DOCX/MD/PDF renderers · SQLite      │
│          (engagements + chat history)        │
└──────────────────────────────────────────────┘
```

- `core/` is the battle-tested RAG backend, reused as a library (same API,
  same report schema, same offline test suite - run with 'python -m pytest desktop/tests/'.
- `engine/` replaces Ollama with in-process llama.cpp; models are Qwen3.5
  Q4_K_M GGUFs pulled from Hugging Face with resume support.
- `server/` adds the UI-facing API (model picker, slash commands) and the
  chat interface (streaming, markdown tables, engagement sidebar, report
  generation from chat).

## Engagements

Documents, chat grounding, chat history, and reports are scoped to a
persistent **engagement** (a client + a piece of work). Create/switch/close
them with sidebar buttons or slash commands (`/new-engagement Client ::
Name`, `/engagements`, `/use <id>`, `/whoami`, `/close-engagement`,
`/report [docx|pptx|pdf]`).

Everything survives restarts — including the conversation: chat turns are
stored per engagement (newest 500) and restored automatically when you
reopen the app or switch back. **Clear chat** (top bar) deletes the saved
transcript for the active engagement; uploaded documents and reports are
kept. Asking for a report in chat ("generate a pdf report") generates the
real file into the reports folder and replies with a download link.

Users can export the active chat transcript directly to DOCX, PDF, or Markdown (.md) from the top bar (POST /report/export-chat). 
Alongside full map-reduce engagement reports (DOCX, MD, PDF).

## Headless / server mode

```bash
python -m server.app --port 8757     # same UI at http://127.0.0.1:8757
```

## What this is / isn't

- IS: a document- and config-review advisor that maps findings to
  recognized frameworks and produces consultant-style deliverables.
- ISN'T: a malware sandbox, network scanner, or PCAP deep-inspection tool.
  The persona says so if asked.

Privacy: everything — models, documents, chat history, reports — stays in
`%APPDATA%\Fortis` (or `~/.local/share/Fortis`). Nothing is sent anywhere;
there are no telemetry or cloud calls.

## Consultant roles

Switch specialist personas in the chat bar (or via `"role"` on `/chat`) to tailor analysis structure and citations:

- **General** *(default)* — balanced consultant findings prioritized by risk.
- **GRC** — maps findings to named framework controls and domain titles (NIST CSF, OWASP Top 10, CIS Controls) using audit-evidence phrasing.
- **Code** — identifies CWE classes, traces tainted data flow from source to sink, and provides minimal fix sketches.
- **OSINT** — structures entities with confidence levels and manual analyst pivots.
- **CTI** — maps TTPs and indicators to MITRE ATT&CK (`TXXXX[.XXX]`) and CISA KEV advisories.


## Testing & evaluation

```powershell
# Run the full offline regression suite (248 tests, no GPU/network required)
pytest

# Run the automated RAG evaluation benchmark and regenerate comparison charts
python evaluation/run_benchmark.py --modes full
python evaluation/plot_results.py

# If there is occasions of error when testing, run
  
  $realModel = "$env:APPDATA\Fortis\models\Llama-3.1-8B-Instruct-Q3_K_M.gguf"
@{ path = $realModel } | ConvertTo-Json -Compress | Set-Content -Path "$env:APPDATA\Fortis\models\active_model.json" -Encoding UTF8
Get-Content "$env:APPDATA\Fortis\models\active_model.json"

# in terminal before running the test above.

```


## Repo layout

```
fortis/
├── setup.ps1 / setup.sh       # one-command setup + launch
├── core/                      # RAG backend (lib): ingestion, Chroma, RAG,
│   │                          # map-reduce analysis, report renderers,
│   │                          # report intent, engagement/chat store
│   ├── frameworks/            # NIST CSF, OWASP, CIS, ATT&CK, KEV seed corpus
│   └── reports/               # docx/pptx/pdf renderers + chat export
├── engine/                    # llama.cpp runtime, GGUF tiers, hw detection
├── server/                    # FastAPI app, UI API, static chat UI
├── desktop/app.py             # pywebview launcher
├── desktop/tests/             # desktop integration tests
├── evaluation/                # RAG benchmark runner, dataset & chart scripts
├── training/                  # workshop guides + lab docs
└── openwebui/                 # Open WebUI container (optional chat UI)
```
