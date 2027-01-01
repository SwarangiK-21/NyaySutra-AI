<h1 align="center">⚖️ NyaySutra AI</h1>

<p align="center"><b>A secure, explainable legal-research assistant for Indian advocates — agentic RAG over official bare acts and your own case files, where every answer is cited and every citation is checked.</b></p>

<p align="center">
  <a href="https://github.com/SwarangiK-21/NyaySutra-AI/actions/workflows/ci.yml"><img src="https://github.com/SwarangiK-21/NyaySutra-AI/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Supabase-Postgres%20%2B%20RLS-3ECF8E?style=flat-square&logo=supabase&logoColor=white" alt="Supabase">
  <img src="https://img.shields.io/badge/RAG-BM25%20%2B%20dense%20%2B%20rerank-6A5ACD?style=flat-square" alt="Hybrid RAG">
  <img src="https://img.shields.io/badge/LLM-OpenAI%20gpt--6--luna-000000?style=flat-square&logo=openai&logoColor=white" alt="OpenAI gpt-6-luna">
  <img src="https://img.shields.io/badge/OCR-RapidOCR%20(ONNX)-FF6F00?style=flat-square" alt="OCR">
  <img src="https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white" alt="pytest">
  <img src="https://img.shields.io/badge/eval-RAGAS-8A2BE2?style=flat-square" alt="RAGAS evaluation">
  <img src="https://img.shields.io/badge/UI-English%20%7C%20हिंदी%20%7C%20मराठी-FF9933?style=flat-square" alt="English, Hindi, Marathi">
  <img src="https://img.shields.io/badge/status-working%20prototype-orange?style=flat-square" alt="Status">
</p>

<p align="center">
  <img src="docs/project_documentation/screenshots/04_research_answer.png" alt="NyaySutra research answer with numbered citations" width="900">
</p>

> **Group project.** Built by **Swarangi Kothawade** ([@SwarangiK-21](https://github.com/SwarangiK-21)), **Suraj Madane** ([@SurajM80](https://github.com/SurajM80)), **Abhishek Kanade** and **Ayush Bankar**. See [Team](#-team).
>
> *AI-generated research aid, not legal advice. Verify every citation against the primary source.*

---

## 📌 Problem statement

Indian legal research is slow and error-prone. Laws are long and frequently amended (criminal law moved from IPC/CrPC/Evidence Act to BNS/BNSS/BSA on 1 July 2024), every State has its own Acts, judgments run to many pages, and one matter can include scanned papers in English, Hindi and Marathi. General-purpose chatbots answer from memory and can **invent section numbers or case names** — for legal work, an invented citation is worse than no answer.

## 🎯 Objectives

1. Keep each matter and its documents in one secure workspace with per-case access control.
2. Answer **only from retrieved, numbered sources** (the lawyer's files + official bare acts) and abstain when the sources don't cover the question.
3. **Audit every citation automatically** against the source text and the Supreme Court judgment register.
4. Help with the daily workflow: drafting, limitation periods, hearings calendar, and legal updates.

---

## ✨ Key features

| Area | What it does |
|---|---|
| 🔎 **Legal research** | Streaming answers with `[n]` citations and an automatic citation audit, in English, Hindi or Marathi; live progress steps while the answer is prepared; hover or focus a citation to preview its source; voice input (hi-IN / mr-IN / en-IN); focus on a single case document |
| 🧠 **Step-by-step research (ReAct)** | A complex question (a comparison, facts to apply the law to, several questions at once) gets extra look-ups chosen from what has been found so far: Acts, exact sections, judgments, the bail table, the code converter and the limitation table. Simple questions skip it and stay fast |
| ⚡ **Short or detailed answers** | A 5–8 line answer with its citations first, or the full analysis; a saved default plus a choice for each question. The same checks run on both |
| 🔁 **Old ↔ new criminal codes** | Converter for IPC ↔ BNS, CrPC ↔ BNSS and Evidence Act ↔ BSA, built from the official NCRB and BPR&D correspondence tables, each side linked to the Act's text |
| ⚖️ **Bail and trial court** | Bailable? Cognizable? Which court? Answered from the First Schedule of the CrPC and BNSS (read from the official PDFs), with the special Acts' own bail rules (for example PMLA) taking priority |
| ✅ **Citation checks** | Every section, article and case named in an answer is checked by code against its sources; a second model reviews the claims, and a serious finding is checked again before a warning is shown. A verification table links each provision to the official text and each judgment to the Supreme Court register |
| 📁 **Case files** | Civil / Criminal / Family / Revenue / Consumer / Writ matters with CNR, FIR, court and jurisdiction fields; drafts for incomplete cases |
| 📄 **Documents** | 21 file types — PDF (incl. scanned, via built-in OCR), Word, Excel, CSV, PowerPoint, OpenDocument, RTF, text, images; language + script detection; translation and structured summaries linked to page numbers |
| 📚 **Law library** | 135 indexed bare acts on the team's installation (132 central, 2 Maharashtra, 1 Karnataka), with instant section lookup that also reads short forms such as "420 IPC"; a Supreme Court catalogue of about 38,000 entries (1950–2025) with full text fetched on demand; India Code catalogue for all States/UTs with one-click import. The repository ships 32 of the acts; scripts add the rest |
| ✍️ **Drafting studio** | 22 original templates × courts/forums; facts carry provenance, unknown facts stay as placeholders instead of guesses; review, versions, Word/PDF export (Hindi/Marathi shaped correctly) |
| 🧮 **Tools** | 26 limitation periods worked out by code, not by the model; applicable-provision suggestions (with IPC→BNS temporal checks), hearings calendar with server-side reminders (including 3 days before) and snooze |
| 🗑️ **Trash** | Deleted cases, documents, drafts and calendar entries go to a Trash for 30 days: hidden at once from lists, search and AI answers, restorable exactly as they were, then purged automatically (administrators can delete for good sooner) |
| 🔐 **Security** | Supabase Auth with e-mail verification + TOTP two-step, server-side sessions, roles and per-case membership, Postgres row-level security, invite-only sign-up, CSRF / Host / Origin checks and security headers, request-size limits, upload sandboxing, AI guardrails (English, Hindi, Marathi, base64 injection), per-person daily AI quota, append-only audit log |
| 🔒 **Database lock** | Data can only be changed through the app: edits made directly in the Supabase dashboard or SQL editor are refused, and anything that gets through is recorded in a tamper-proof change log |
| 🫀 **Keep-alive** | A scheduled GitHub Actions job pings the database every 3 days so the free Supabase project is never paused for inactivity, even when the app is off |
| 🌐 **Languages** | Full English / हिंदी / मराठी interface and Help Centre (every string and help article in all three); answers, drafts and summaries in the chosen language |
| 🧭 **Help & onboarding** | Searchable Help Centre (guides, FAQs, troubleshooting), first-time guided tour with saved progress, accessible tooltips, a "?" on each page linking to its help article, error messages with a "What can I do?" link, in-app **Report a problem** to the organisation's administrators, and a quick-create **+** menu |
| 📈 **Answer quality** | 👍 / 👎 feedback with a reason under every answer and an **Answer quality** summary for administrators; offline **RAGAS** evaluation (faithfulness, answer relevancy, context precision / recall) on a synthetic question set — see [docs/EVALUATION.md](docs/EVALUATION.md) |
| ♿ **Accessibility** | WCAG 2.2 AA review: keyboard-reachable tooltips and dialogs, contrast, heading order, minimum target sizes, text-size and high-contrast controls |

---

## 🛠️ Technology stack

| Layer | Tools |
|---|---|
| Backend | Python 3.12 or newer (3.14 in the Docker image and CI), FastAPI, Uvicorn, Server-Sent Events |
| Frontend | Vanilla JavaScript, HTML/CSS (dark and light themes), JSON i18n |
| Retrieval | Exact section lookup + BM25 + dense embeddings (fastembed, ONNX) → reciprocal rank fusion → cross-encoder rerank |
| LLM | OpenAI `gpt-6-luna` (answers, planning and verification; `LLM_PROVIDER=openai`). Alternative: `gpt-oss:120b` / `gpt-oss:20b` via Ollama Cloud or a local Ollama server (`LLM_PROVIDER=ollama`) |
| Data | Supabase Postgres + private Storage (Mumbai region) with row-level security; SQLite + FTS5 for fully offline use |
| Documents | PDFium (`pypdfium2`), RapidOCR, python-docx, openpyxl, python-pptx, fpdf2 + HarfBuzz |
| Quality | pytest (offline suite with fake LLM, fake OpenAI API, fake Supabase Auth and mocked feeds); RAGAS 0.4 for offline answer evaluation (optional, `requirements-eval.txt`); GitHub Actions CI: tests, Docker image build and health check on x86 and ARM, Snyk dependency, code and container scans |
| Deployment | Docker image (built and health-checked in CI), docker-compose and Caddy (HTTPS, size limits); step-by-step guide for an Oracle Cloud Always Free server — see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and [docs/DEPLOY_ORACLE.md](docs/DEPLOY_ORACLE.md). Not hosted yet |

---

## 🏗️ Architecture

The diagrams show the app as it runs today (30 December 2026). Select one to open it full size.

### System overview

<p align="center">
  <a href="docs/architecture/diagrams/01_system_overview.png"><img src="docs/architecture/diagrams/01_system_overview.png" alt="System overview: browser, server, research agent, background jobs, search, Supabase, OpenAI and public legal sources" width="900"></a>
</p>

### Complete architecture

Every part, with its status: working, partly in place or planned.

<p align="center">
  <a href="docs/architecture/diagrams/02_complete_architecture.png"><img src="docs/architecture/diagrams/02_complete_architecture.png" alt="Complete end-to-end technical architecture with the status of each part" width="900"></a>
</p>

### How an answer is researched, written and checked

<p align="center">
  <a href="docs/architecture/diagrams/03_research_pipeline.png"><img src="docs/architecture/diagrams/03_research_pipeline.png" alt="Research pipeline: preparing documents in five steps and answering a question in eight steps" width="900"></a>
</p>

### Research agent

<p align="center">
  <a href="docs/architecture/diagrams/04_research_agent.png"><img src="docs/architecture/diagrams/04_research_agent.png" alt="Research agent: access check, screening, planner, tools, step-by-step look-ups and checks" width="900"></a>
</p>

### One case, start to finish

<p align="center">
  <a href="docs/architecture/diagrams/05_how_it_works.png"><img src="docs/architecture/diagrams/05_how_it_works.png" alt="Twelve steps of a cheque-bounce case, from sign-in to the final draft" width="900"></a>
</p>

### Data and security

<p align="center">
  <a href="docs/architecture/diagrams/06_data_and_security.png"><img src="docs/architecture/diagrams/06_data_and_security.png" alt="Main database tables, private storage and the two access checks on every request" width="900"></a>
</p>

### Code map

```
web/ (vanilla JS) ──SSE──► nyaya/server.py (FastAPI, security middleware)
                                 │
                                 ▼
                           nyaya/agent.py   plan → route   (progress.py: live status steps)
     ┌──────────────┬───────────────┬─────────┴───────┬──────────────────┐
  research       drafting      analyze_document   calculation        chitchat
     │              │               │                 │
 retrieval.py   template +      whole doc /       tools.py (Python
 exact + BM25 + retrieval       map-reduce        date arithmetic)
 dense + act-focus → RRF → cross-encoder rerank → weak? rewrite → abstain
 contents.py: sections picked from the contents list of the likely Acts (beside the search)
     │
 complex question? react.py: think → look up → look again (at most 4 rounds, 30 s)
     │              look-ups: Acts · exact section · judgments · case files · bail table · code converter · limitation
     │
 llm.py (OpenAI gpt-6-luna: plan, answer, verify; Ollama optional) → stream → citation audit → second look at warnings → wrong sentence corrected
     │
 db.py  Supabase Postgres + RLS (or SQLite offline) · authz.py · accounts.py + sessions.py · guardrails.py · trash.py
 ingest.py  parsing.py (PDFium) → chunking.py (section / paragraph / clause aware) → embeddings.py (fastembed ONNX)
```

**Chunking strategy.** Bare acts are split one chunk per Section / Article / Order-Rule with act, chapter and title in a context header (lookup keys such as `S138`, `A21`, `O39R1` enable exact retrieval). Judgments are grouped into ~1.1k-character chunks labelled by paragraph range; contracts and pleadings by numbered clause; everything else by sentence-aware windows with overlap.

**Design choices.** SQLite + FTS5 + NumPy for offline use (one file, ACID, BM25 built in, exact vector search over tens of thousands of chunks); fastembed (ONNX) instead of torch for a much smaller install and private embeddings; a cross-encoder reranker to gate weak evidence before the model answers.

More: [help & onboarding](docs/HELP_AND_ONBOARDING.md) · [answer evaluation](docs/EVALUATION.md) · [full project documentation](docs/project_documentation/NyaySutra_Project_Documentation.md) ([PDF](docs/NyaySutra_Project_Documentation.pdf)) · [diagram sources](docs/architecture/source/)

---

## 🖼️ Screenshots

Taken from the running application on 30 December 2026. The people, cases and documents are made up.

| Ask: the home page | Light theme |
|:---:|:---:|
| ![Ask: the home page](docs/project_documentation/screenshots/02_ask_home.png) | ![Light theme](docs/project_documentation/screenshots/03_ask_home_light.png) |
| **Citation check and verification table** | **Answer in Hindi** |
| ![Citation check and verification table](docs/project_documentation/screenshots/05_citation_check.png) | ![Answer in Hindi](docs/project_documentation/screenshots/06_answer_hindi.png) |
| **Cases** | **Case workspace** |
| ![Cases](docs/project_documentation/screenshots/08_cases.png) | ![Case workspace](docs/project_documentation/screenshots/09_case_workspace.png) |
| **Case documents** | **Document analysis** |
| ![Case documents](docs/project_documentation/screenshots/10_case_documents.png) | ![Document analysis](docs/project_documentation/screenshots/11_document_analysis.png) |
| **Law library** | **Old ↔ new code converter** |
| ![Law library](docs/project_documentation/screenshots/12_law_library.png) | ![Old ↔ new code converter](docs/project_documentation/screenshots/13_code_converter.png) |
| **India Code catalogue** | **Drafting studio** |
| ![India Code catalogue](docs/project_documentation/screenshots/14_india_code_catalogue.png) | ![Drafting studio](docs/project_documentation/screenshots/15_drafting_studio.png) |
| **Calendar** | **Limitation calculator** |
| ![Calendar](docs/project_documentation/screenshots/16_calendar.png) | ![Limitation calculator](docs/project_documentation/screenshots/17_limitation_calculator.png) |
| **Recent History** | **Source updates** |
| ![Recent History](docs/project_documentation/screenshots/07_recent_history.png) | ![Source updates](docs/project_documentation/screenshots/18_source_sync.png) |

---

## 🚀 Installation and running

**Prerequisites:** Python 3.12 or newer, an [OpenAI API key](https://platform.openai.com/api-keys) with credit and a monthly budget (or, alternatively, an Ollama Cloud key or a local Ollama server). Supabase is optional — without it the app runs in local single-user mode on SQLite.

```powershell
git clone https://github.com/SwarangiK-21/NyaySutra-AI.git
cd NyaySutra-AI

# one-time: create the environment and install dependencies
py -3.12 -m venv "$env:USERPROFILE\.nyaysutra\venv"
& "$env:USERPROFILE\.nyaysutra\venv\Scripts\python.exe" -m pip install -r requirements-dev.txt   # app + test tools

# configure
Copy-Item .env.example .env      # then set LLM_PROVIDER=openai and OPENAI_API_KEY (and Supabase values if you use it)

# one-time: download official bare acts and build the law-library index (~25 min on a laptop CPU)
& "$env:USERPROFILE\.nyaysutra\venv\Scripts\python.exe" scripts\fetch_bare_acts.py
& "$env:USERPROFILE\.nyaysutra\venv\Scripts\python.exe" -m nyaya.ingest library

# run (opens http://127.0.0.1:8000)
& "$env:USERPROFILE\.nyaysutra\venv\Scripts\python.exe" run.py
```

**Larger library (optional).** With the app running, `python scripts/import_central_acts.py` adds about 100 widely used central acts from India Code, and `python scripts/import_sc_catalogue.py` builds the Supreme Court catalogue from an open dataset (CC-BY-4.0). Restart the app afterwards.

**With Docker.** After filling in `.env` (Supabase mode, so that the data is kept outside the container):

```powershell
docker build -t nyaysutra .
```

```powershell
docker run -d --name nyaysutra --env-file .env -e APP_HOST=0.0.0.0 -p 127.0.0.1:8000:8000 nyaysutra
```

The app is then at http://localhost:8000, on this computer only. The first question can take about 3 minutes while the law library loads. For a server with HTTPS use [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

On Windows you can also double-click **`start.bat`** after the one-time setup. On macOS/Linux use `python3.12 -m venv ~/.nyaysutra/venv` and `~/.nyaysutra/venv/bin/python`.

**Accounts (Supabase mode).** Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`, create the first administrator, then sign in and enable two-step verification:

```powershell
& "$env:USERPROFILE\.nyaysutra\venv\Scripts\python.exe" scripts\bootstrap_admin.py --email you@example.org
```

Supabase setup and migrations: [docs/SUPABASE_MIGRATION.md](docs/SUPABASE_MIGRATION.md) (the app checks the schema version at start-up; the current one is 9) · roles and dashboard settings: [docs/SECURITY.md](docs/SECURITY.md).

**Language model.** `LLM_PROVIDER=openai` with `LLM_MODEL=gpt-6-luna` (about ₹0.17 per research question at standard pricing; set a monthly budget in the OpenAI dashboard). `LLM_PROVIDER=ollama` switches back to Ollama Cloud or a local Ollama server. Personal identifiers (Aadhaar, PAN, phone, account numbers…) are masked before any text leaves the server. Web search uses Ollama's search API and is off by default with OpenAI. `REACT_ENABLED=false` switches the step-by-step research off; it uses roughly 1.3–1.6 times the tokens on the questions that need it.

**Keep-alive.** For the scheduled Supabase ping, add the repository secrets `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` (never the secret key); the workflow is `.github/workflows/supabase-keepalive.yml`.

**Answer evaluation (optional).** `pip install --no-deps ragas==0.4.3` then `pip install -r requirements-eval.txt`; run `python eval/collect_answers.py --limit 3` (or `--questions questions_complex.json`, with `--no-react` to compare, or `--questions questions_everyday.json` or `questions_everyday_2.json` for everyday questions in English, Hindi and Marathi) and `python eval/ragas_eval.py eval/runs/<timestamp>/answers.jsonl`. Synthetic questions only; each answer costs a few judge calls. Details: [docs/EVALUATION.md](docs/EVALUATION.md).

**OCR.** Built in via RapidOCR (ONNX Runtime, no admin rights). Its English and Hindi/Marathi models (~40 MB) download on first use, or ahead of time with `python -m nyaya.ocr download`. Low-confidence words are shown as `[?word]` — text is never guessed. Tesseract is used instead if installed (`OCR_ENGINE=auto|rapidocr|tesseract|off`).

### Tests

```powershell
& "$env:USERPROFILE\.nyaysutra\venv\Scripts\python.exe" -m pytest
```

The suite has 718 tests: 713 run offline and 5 opt-in live tests are skipped by default. It uses synthetic records, a fake LLM, a fake OpenAI API, a fake Supabase Auth server (`tests/fake_auth.py`) and `httpx.MockTransport` for feeds, so it tests plumbing and safety logic — **not answer quality**. It costs nothing to run and never calls a real model. Opt-in live tests against a real Supabase project: set `NYAYA_LIVE_SUPABASE=1`.

---

## 📂 Project structure

```
NyaySutra-AI/
├── nyaya/                   # Backend package
│   ├── server.py            # FastAPI app, routes, security middleware
│   ├── agent.py             # Planner + router over allow-listed tools
│   ├── retrieval.py         # Exact + BM25 + dense retrieval, RRF, rerank, abstain
│   ├── contents.py          # Picks sections from the likely Act's list of sections (everyday questions)
│   ├── react.py             # Step-by-step look-ups for complex questions (ReAct)
│   ├── citations.py         # Reads act names, sections and short forms ("420 IPC")
│   ├── guardrails.py        # Request screening, injection flags, citation check, output secret filter
│   ├── offences.py          # Bailable / cognizable / trial court (First Schedule, special Acts)
│   ├── codeconv.py          # IPC ↔ BNS, CrPC ↔ BNSS, Evidence Act ↔ BSA
│   ├── lawcheck.py, judgmentcheck.py   # Verification tables for Acts and judgments
│   ├── shortanswer.py, progress.py, tools.py   # Short answers, live steps, limitation table
│   ├── ingest.py, parsing.py, chunking.py, ocr.py, embeddings.py
│   ├── drafting.py, provisions.py, judgments.py, indiacode.py
│   ├── llm.py               # OpenAI / Ollama client: streaming, retries, circuit breaker, PII masking
│   ├── trash.py             # Trash: move, restore, purge after 30 days
│   ├── accounts.py, sessions.py, authz.py, supabase_auth.py, privacy.py, retention.py
│   └── db.py, jobs.py, integrations.py, ...
├── web/                     # Vanilla JS frontend; i18n/ (en / hi / mr strings), help/ (Help Centre articles)
├── eval/                    # RAGAS evaluation: 12 general, 6 complex and 38 everyday synthetic questions, answer collector, scorer
├── data/
│   ├── library/             # Official bare acts (with manifest + checksums), sample judgments, draft templates
│   ├── code_converter/      # Official old ↔ new correspondence tables
│   ├── offence_schedule/    # First Schedule of the CrPC and BNSS, by column
│   └── cases.json, samples/ # Synthetic demo matters and documents
├── supabase/migrations/     # Postgres schema, RLS, storage, retention, edit lock, keep-alive, Trash
├── scripts/                 # Bare-act fetcher, India Code / SC catalogue import, admin bootstrap
├── tests/                   # Offline pytest suite (security, reliability, formats, grounding, ...)
├── docs/                    # Security, reliability, deployment, retention, evaluation, help & onboarding
│   ├── architecture/        # Diagrams, their HTML sources and build_diagrams.py
│   └── project_documentation/   # Full documentation and screenshots
├── deploy/                  # docker-compose + Caddy; oracle/setup-server.sh
├── .github/workflows/       # CI (tests, Docker x86 + ARM, Snyk) and the Supabase keep-alive
├── Dockerfile
└── run.py / start.bat
```

---

## 📊 Results

Measured on the project's own benchmark (files in [`docs/competitive_analysis/eval/`](docs/competitive_analysis/eval/)):

| Measure | Before | After | Source |
|---|---|---|---|
| Answers whose citations passed the audit (42 benchmark answers) | 17 / 42 (40%) | **31 / 42 (74%)** | `grounding_baseline.json` → `grounding_round4.json` |
| Feature-level evaluation checks | — | 31 / 31 passed | `results.json` (2026-10-28) |

**Step-by-step research (ReAct), 25 December 2026** — 6 complex synthetic questions, each answered twice with it off and twice with it on:

| Measure | Off | On |
|---|---|---|
| Key legal points covered | 28 / 48 | **43 / 48** |
| Answer relevancy | 0.61 | **0.85** |
| Context precision | 0.68 | **0.84** |
| Faithfulness | 0.87 | 0.86 |
| Average time per answer | 22 s | 28 s |

**General questions (RAGAS, judge gpt-6-luna)** — the 12-question set; 10 are scored, because the time-limit questions are answered from a table without passages:

| Measure | 22 December | 25 December | 27 December | 28 December |
|---|---|---|---|---|
| Faithfulness | 0.82 | 0.81 | 0.80 | 0.88 |
| Answer relevancy | 0.73 | 0.79 | 0.82 | 0.80 |
| Context precision | 0.86 | 0.82 | 0.73 | 0.85 |

**Everyday questions (28 December, in English, Hindi and Marathi):** the first run found a weak search: 6 of 20 questions were declined although the law was in the library. The app now also opens the Act that governs the subject and picks sections from its contents list.

| Measure | 20 questions, before | 20 questions, after | 18 fresh questions, after |
|---|---|---|---|
| Answered | 14 | 19 | 18 |
| Expected sections among the sources | 13 of 38 | 33 of 38 | 23 of 26 |

The one question still declined is about bank-fraud rules the library does not have. The fresh questions were written before the change. These are counts, not a judge's score, and no lawyer has reviewed them.

**Corrections (28 December):** when the citation check confirms that a sentence differs from its source, the app now corrects that sentence, checks the new wording and tells the user. In a run on the same 38 questions, answers with an open warning fell from 9 to 4.

On 28 December the search stopped adding passages far below the best one, and answers on the old and new criminal codes began to use the section that says which one applies. One run on 10 questions with an AI judge: a trend, not a guarantee. The key points were chosen by the team and counted by a text search. Details and limits: [docs/EVALUATION.md](docs/EVALUATION.md).

Automated tests (December 2026): **713 offline tests pass**. CI runs them together with the Docker image build and health check on x86 and ARM, and Snyk scans. A STRIDE threat model and Snyk audit (November 2026) found 18 issues; all are fixed, accepted, or left to an owner decision (the full report stays outside the repository because it contains test evidence; the earlier risk register is [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md)). An end-to-end check on 26 November 2026 opened every page (25 screens) in English, Hindi and Marathi and asked the same research question in each language: answers came back in the chosen language in about 12–14 seconds with 6–8 citations, and every citation audit passed. These numbers describe this prototype's benchmark, not a lawyer-reviewed accuracy study.

## 💼 Use cases

- A junior advocate researching which BNSS section governs regular bail, with the exact text one click away.
- Summarising a bundle of scanned Marathi revenue papers into parties, dates, claims and deadlines.
- Drafting a Section 138 NI Act demand notice where every unknown fact is left as a visible placeholder.

## ⚠️ Limitations

- **Working prototype, not a production service.** It currently runs on one machine; the Docker image is built and tested in CI and runs on a laptop, but is not hosted yet. The security audit was done in-house (STRIDE + Snyk); no independent review or load test yet.
- **Coverage is curated:** 135 acts (132 central, 2 Maharashtra, 1 Karnataka), a Supreme Court catalogue based on headnotes, and the full text of only 15 judgment files — not a licensed case-law database. High Court judgments are not included. Awareness content covers central law and Maharashtra only.
- eCourts, Supreme Court, High Court and police portals are CAPTCHA-protected with no API, so case status is **manual import only**; CAPTCHAs, logins and rate limits are never bypassed.
- The citation audit reduces, but cannot eliminate, model errors (it does catch slips such as naming the wrong Sanhita). `gpt-6-luna` is a small, low-cost model; no lawyer-reviewed accuracy measurement exists yet.
- Questions, passages and (after consent) document text are sent to the AI provider (OpenAI) with identity numbers masked; names and facts are sent. OpenAI's API terms say this data is not used for training and is kept up to 30 days. For the most sensitive matters use a local Ollama server.
- Web search is off with the OpenAI provider, so questions outside the law library and case files get "not found" rather than a web answer.
- The Marathi interface and help were translated with AI assistance and checked automatically (placeholders, formatting); a review by a native Marathi speaker with legal vocabulary is still pending. Statute text, act names and limitation categories are shown as published (English).
- The evaluation sets are small (12 general, 6 complex and 38 everyday questions). They are scored by an AI judge or by counting, not by lawyers; a run with lawyer-written reference answers is still to be done.
- The old ↔ new code mappings, the list of well-known section numbers and 12 bail-table rows that the official print leaves unclear still need a lawyer's check.
- Limitation answers come from a table of 26 common periods and are shown in English; other periods depend on the search finding the right entry.
- OCR runs on the CPU (roughly 5–20 s per scanned page). E-mail reminders are built but SMTP is not configured; virus scanning (ClamAV) is supported but not installed.
- Remaining security risks are tracked in [docs/SECURITY.md](docs/SECURITY.md) and [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md).

## 🔭 Future enhancements

- Hosted deployment with HTTPS, backups and monitoring (Oracle Cloud guide ready: [docs/DEPLOY_ORACLE.md](docs/DEPLOY_ORACLE.md)).
- A lawyer-reviewed answer-quality evaluation (full RAGAS run with reference answers) and a load test.
- Wider State-law coverage and a licensed judgments source.
- Native-speaker review of the Marathi interface.
- Optional next steps from the UI/UX review: a Help Centre assistant that answers how-to questions from the help articles, "What's new" tours, an installable app (PWA), and a LangGraph pilot for the multi-step drafting review.

---

## 👥 Team

NyaySutra AI is a group project by four team members:

| Team member | GitHub |
|---|---|
| **Swarangi Kothawade** | [@SwarangiK-21](https://github.com/SwarangiK-21) |
| **Suraj Madane** | [@SurajM80](https://github.com/SurajM80) |
| **Abhishek Kanade** | [@Abhishekkanade2005](https://github.com/Abhishekkanade2005) |
| **Ayush Bankar** | [@yush2005](https://github.com/yush2005) |

### Code contributions (from the commit history)

| Contributor | Contributions |
|---|---|
| **Suraj Madane** ([@SurajM80](https://github.com/SurajM80)) | Original Streamlit + LangGraph prototype; rebuild as a lean agentic RAG app with the government-theme UI and official law library; project rename |
| **Swarangi Kothawade** ([@SwarangiK-21](https://github.com/SwarangiK-21)) | Case search, sync, multilingual documents, drafting studio and i18n; migration to Supabase (Postgres + private Storage) with row-level security; accounts, roles, case access and AI guardrails; durable job queue and LLM resilience; OCR and new upload formats; Supreme Court judgment catalogue and citation checking; grounding improvements (40% → 74%); search speed-up, data retention, privacy page and deployment setup; UI redesign; STRIDE + Snyk security audit and fixes; database edit lock and change log; CI with Docker (x86 + ARM) and Snyk scans; Oracle Cloud deployment guide; Supabase keep-alive; Trash (recycle bin); switch to OpenAI `gpt-6-luna`; Help Centre, guided tour, tooltips and contextual help; answer feedback and RAGAS evaluation; step-by-step research (ReAct); short answers, live progress, code converter, bail table and reminder options; larger law library and section recognition; full Marathi interface; WCAG 2.2 AA fixes; project documentation |

Contributions are welcome — please open an issue describing the change first. Never commit `.env` files or real client documents.

## 📜 Data sources

- **Bare acts:** India Code (indiacode.gov.in), Legislative Department, Ministry of Law & Justice. IPC (repealed 1 July 2024, kept for pending matters): eCourts copy of the India Code text. Maharashtra Rent Control Act: Law and Judiciary Department, Government of Maharashtra (text as on 7 March 2025). Provenance and checksums: `data/library/bare_acts/manifest.json`.
- **Sample judgments:** Indian Kanoon.
- **Draft templates:** original model drafts written for this project — verify against current law and local practice.
- **Demo matters** in `data/cases.json` are fictional.
