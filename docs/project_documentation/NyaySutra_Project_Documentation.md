<!--
  Editable source of docs/NyaySutra_Project_Documentation.pdf.
  Build the PDF with:  python docs/project_documentation/build_pdf.py
  Status chips: <span class="st ok">Implemented</span> <span class="st part">Partial</span>
                <span class="st plan">Planned</span> <span class="st ver">Needs verification</span>
-->

<div class="cover">
<div class="cover-band"></div>
<p class="cover-kicker">Project documentation · prototype review</p>
<h1 class="cover-title">NyaySutra: Complete Project Documentation</h1>
<p class="cover-sub">Features, Technology Stack, Architecture, Data Sources and Workflow</p>
<p class="cover-tag">An AI-assisted legal research workspace for Indian advocates — answers grounded in official bare acts and the lawyer's own case files, with numbered citations that can be checked.</p>
<table class="cover-meta">
<tr><td>Document purpose</td><td>Explain the project, in plain English, to mentors and reviewers who are not software or AI specialists.</td></tr>
<tr><td>Prototype status</td><td>Working prototype, run on a single computer (127.0.0.1), directly or as a Docker container, and connected to a Supabase cloud project in the Mumbai region. Not deployed for public use.</td></tr>
<tr><td>Based on</td><td>The code in the repository <em>SwarangiK-21/NyaySutra-AI</em> (branch <em>main</em>, commit bcff9a7), the live law library and the running application, updated on 30 December 2026. First version: 25 October 2026.</td></tr>
<tr><td>Student / team</td><td>Group project: Swarangi Kothawade, Suraj Madane, Abhishek Kanade, Ayush Bankar</td></tr>
<tr><td>Mentor</td><td class="fill">[ To be filled in ]</td></tr>
<tr><td>Institution / course</td><td class="fill">[ To be filled in ]</td></tr>
</table>
<div class="legend">
<p class="legend-h">How to read the status labels in this document</p>
<p><span class="st ok">Implemented</span> found in the code and seen working &nbsp; <span class="st part">Partial</span> works with clear limits &nbsp; <span class="st plan">Planned</span> not built yet &nbsp; <span class="st ver">Needs verification</span> could not be confirmed</p>
</div>
</div>

<div id="toc-placeholder"></div>

# 1. Executive Summary

**NyaySutra** (from *nyaya*, justice, and *sutra*, a thread or formula) is a prototype **legal research assistant for Indian advocates**. A lawyer can keep each matter (case) in one place, upload the case papers, and ask questions in plain language. NyaySutra searches the lawyer's own documents and a library of **official bare acts** (the exact text of Indian laws, downloaded from the Government's *India Code* website), and then writes an answer in which **every statement points to a numbered source** that the lawyer can open and check.

**The problem it addresses.** Legal research means finding the right section of the right Act, reading long judgments and case papers, and connecting the facts of a matter to the law. This takes time, legal language is hard for juniors and clients, and an ordinary AI chatbot can invent sections or case names that do not exist. NyaySutra's design goal is the opposite: *answer only from sources that can be shown*, and say clearly when the sources do not cover the question.

**Who may benefit.** Practising advocates and junior lawyers (the main persona, called **Lawyer** in the app), law firms or chambers (an **Administrator** manages people and settings), and — for the public awareness pages only — members of the public.

**What the current prototype can do** (all verified in the running application):

| Area | What a user can do today |
|---|---|
| Legal research chat | Ask questions in English, Hindi or Marathi (typed, or spoken through the browser); get a short or detailed cited answer with a Sources panel and an automatic citation check. Complex questions are researched step by step. |
| Case files | Create a matter, upload papers (PDF including scanned PDFs, Word, Excel, CSV, PowerPoint, OpenDocument, RTF, text, photos), and have them read, indexed and summarised. |
| Law library | 135 bare acts are indexed (132 central, 2 Maharashtra, 1 Karnataka), plus a Supreme Court catalogue of about 38,000 entries (1950–2025), the full text of 15 judgment files and 22 drafting templates; any further central or state act can be searched on India Code and added in one click. |
| Drafting | Generate drafts (plaint, written statement, bail applications, legal notices, Section 138 NI Act demand notice and others) that keep unknown facts as placeholders; review, approve and export to Word or PDF. |
| Planning | A calendar for hearings, deadlines and tasks, with reminders sent by the server even when the app is closed. |
| Tools | Limitation-period calculator, old ↔ new criminal code converter, bail and trial-court answers from the official First Schedule, case-number lookup helpers, legal-news headlines, state-wise legal awareness pages. |
| Accounts & security | Invitation-only sign-up (new accounts are always Lawyers), e-mail verification, two-step verification, roles, per-case access, database-level row security, audit log. |

**Honest summary of maturity.** This is a **working prototype**, not a production service. It runs on one computer, the law library covers a curated set of acts rather than all of Indian law, the AI can still make mistakes (which the citation check tries to catch, not guarantee), and several protections that a production legal service needs — independent security testing, malware scanning, hosting, automatic backups and monitoring — are not in place yet. Chapter 17 lists what is done, partial and planned.

# 2. Problem Statement

Indian legal research has a few practical difficulties that this project tries to address. These are general observations, not measured claims about the legal system.

1. **Finding the right provision.** Laws are long and are frequently amended; criminal law in particular moved from the IPC, CrPC and Evidence Act to the BNS, BNSS and BSA on 1 July 2024, so a lawyer often has to check both regimes. Each State also has its own Acts (for example rent control, land revenue or police Acts), so the "right" law depends on where the matter is.
2. **Understanding legal language.** Bare acts and judgments are written in technical English. Juniors, clients and non-specialist readers need help to understand what a provision means for a particular set of facts.
3. **Locating related judgments.** Judgments are long, and the relevant reasoning is usually a few paragraphs inside a document of many pages.
4. **Reviewing many documents for one matter.** A single case can have agreements, notices, FIRs, orders and correspondence — sometimes scanned, sometimes in Hindi or Marathi — and the lawyer has to keep the facts straight across all of them.
5. **The risk of general AI chatbots.** A general chatbot answers from its memory of the internet. It can be outdated, can mix up jurisdictions, and can confidently invent section numbers or case names ("hallucinations"). For legal work an invented citation is worse than no answer.

NyaySutra's response is to (a) keep the lawyer's matter and documents together, (b) answer only from retrieved, numbered sources, (c) check those citations automatically, and (d) make it easy to open the original text.

# 3. Project Objectives and Scope

## 3.1 Objectives

- Give lawyers **cited, checkable answers** grounded in official statute text and their own case papers.
- Make long and multilingual documents (including scanned ones) **searchable and summarisable**.
- Help with **first drafts** of routine legal documents without inventing facts.
- Help lawyers **track hearings and deadlines** across matters.
- Protect confidential client material with **accounts, roles, per-case access and database-level security**.

## 3.2 Intended users

| Persona | What they can do |
|---|---|
| **Lawyer** (anyone who accepts an invitation and verifies their e-mail) | Create and work on their own matters, research, draft, use the calendar and history, add official acts to the library. |
| **Administrator** (appointed by another administrator, never self-chosen) | Everything a lawyer can do, plus manage users and roles, invitations, organisation settings, integrations and the activity (audit) log. Sees the organisation's list of matters but not their contents unless added to the case. |
| **Visitor** (not signed in) | Read the bare acts, the India Code catalogue, legal-awareness pages and the limitation calculator. |

Earlier versions had *Client* and *Security auditor* roles; they were removed in October 2026 (database migration 07).

## 3.3 Current scope

- **Implemented:** everything described in Chapter 4 with an <span class="st ok">Implemented</span> label.
- **Geography:** the bare-act library is mainly **central law** plus one Maharashtra and one Karnataka act; any of the 36 States/Union Territories' acts can be **looked up** on India Code and added, but they are not pre-loaded. Court-specific helpers (case search links, drafting forum rules) are written for the **Supreme Court, Bombay High Court, Maharashtra district courts and Maharashtra police** only. Legal-awareness content covers central law and Maharashtra.
- **Languages:** interface and Help Centre in English, Hindi and Marathi; answers in English, Hindi or Marathi; OCR reads English, Hindi and Marathi.
- **Deployment:** runs on one computer, directly or as a Docker container; not hosted on the internet.

## 3.4 Out of scope / planned (not built)

- Public hosting, automatic backups, monitoring and an independent security audit (Chapter 17).
- Automatic access to court case-status systems (they require CAPTCHA and offer no public API — the app opens the official page instead).
- A licensed case-law database (Indian Kanoon or others) and High Court judgments. The Supreme Court catalogue comes from an open dataset and holds headnotes; full text is fetched one judgment at a time.
- Mobile apps; payments; client-facing portal.

# 4. Complete Feature-by-Feature Explanation

Each feature below follows the same pattern: *what it does → why it is needed → how a user uses it → what happens behind the scenes → technology and data → an example → status*.

## 4.1 Accounts, sign-in and two-step verification <span class="st ok">Implemented</span>

- **What:** Personal accounts with e-mail verification, password rules, password reset, two-step verification (a 6-digit code from an authenticator app such as Google Authenticator), one-time recovery codes, and a list of signed-in devices that can be signed out.
- **Why:** Case papers are confidential; each lawyer must see only their own matters.
- **How to use:** *Create an account* with the invited e-mail address → open the verification e-mail → sign in → scan the QR code with an authenticator app → type the 6-digit code → save the recovery codes.
- **Behind the scenes:** Passwords and e-mail links are handled by **Supabase Auth**. The NyaySutra server keeps the sign-in tokens itself (encrypted in Supabase Vault) and gives the browser only an opaque cookie that scripts cannot read (*HttpOnly*). Sessions expire after 60 minutes of inactivity or 12 hours in total. After 5 wrong passwords the account is locked for 15 minutes. New accounts are always **Lawyer**; only an administrator can make someone an administrator.
- **Example:** A junior advocate registers with her chamber e-mail, verifies it and is asked for an authenticator code before she can see any case data.
- **Note:** Two-step verification is mandatory for both personas. Supabase's "leaked password protection" option is currently switched off (see Chapter 12).

## 4.2 Case files (matters) <span class="st ok">Implemented</span>

- **What:** A record per matter: parties and their roles, case type, court, State/district, case, filing, CNR and FIR numbers, filing date, next hearing date, status, Acts relied on and a facts summary. Tabs: *Overview, Documents, Provisions, Notes & orders, Research, Drafts, Records, People*.
- **Why:** Research is more accurate when the assistant knows the facts and papers of the matter.
- **How to use:** *Cases → + New case* → fill the form (fields adapt: e.g. police-station appears for criminal matters) → *Create* (or *Save as draft*). Add colleagues under *People*.
- **Behind the scenes:** The creator becomes the case **owner**. Access is stored in `case_members`; the server checks it on every request and the database enforces it again with row-level security.
- **Example:** "Priya Nair v. Anil Kulkarni (sample)" — a civil matter about a security deposit.

![The list of cases (sample data)](screenshots/08_cases.png)

![Case workspace (sample data)](screenshots/09_case_workspace.png)

## 4.3 Document upload and reading (including OCR) <span class="st ok">Implemented</span>

- **What:** Upload one or many files to a case. Accepted: PDF (including **scanned PDFs**), Word (DOC/DOCX), Excel (XLSX/XLS), CSV/TSV, PowerPoint (PPTX), OpenDocument (ODT/ODS), RTF, text/Markdown and images (PNG, JPG, TIFF, WEBP, BMP, GIF), up to 40 MB each.
- **Why:** Case papers come in every format; many are scans or phone photos.
- **How to use:** Case → *Documents* → drag files onto the box (or *Upload & summarise* for several at once with progress).
- **Behind the scenes:** (1) safety checks — the file's content must match its type (a renamed program is refused), PDFs with JavaScript or embedded files and Office files with macros, embedded objects or external links are refused; (2) the file is stored in a **private Supabase Storage bucket**; (3) a background worker extracts the text — scanned pages are read with **OCR** (optical character recognition: turning a picture of text into text) using RapidOCR, which reads English and, with a second model, Hindi and Marathi; (4) the text is split into passages, indexed and becomes searchable. Uncertain OCR words are marked `[?word]` rather than guessed. A quality check warns about blank pages, garbled text or missing page numbers.
- **Example:** A 36-page scanned PDF uploaded during testing was read in about 9½ minutes (average OCR confidence 76%), after which its contents were searchable.
- **Limits:** OCR runs on the computer's processor (roughly 5–20 seconds per scanned page); at most 60 scanned pages per file by default; handwriting and faint scans give poorer results. Legacy `.doc` files need an extra tool (*antiword*) that is not installed.

![Case documents (sample data)](screenshots/10_case_documents.png)

## 4.4 Legal research chat <span class="st ok">Implemented</span>

- **What:** The main feature. Ask a legal question about a matter or about the law in general; receive an answer with numbered citations.
- **Why:** To get to the relevant law and facts quickly, with proof.
- **How to use:** *Ask* → (optional) under the question box choose the case, the search scope (*Case + Library*, *Case files only*, *Law library only*), the **jurisdiction** (central law plus one State), a **short** (5–8 lines) or **detailed** answer and the language → type or speak the question → send. Open **Sources** to see every passage used; click a [1]-style citation to open the passage and the original PDF page.
- **Behind the scenes:** the "research agent" described in Chapter 8: screening → planning → search (exact section lookup + keyword + meaning search, filtered by jurisdiction and access) → re-ranking → answer by the large language model using *only* the numbered passages → citation audit → correction of a wrong sentence → output check. For everyday questions that name no section, the app also opens the **contents list** of the Act that governs the subject and picks the sections that fit. A complex question (a comparison, facts to apply the law to, several questions at once) first goes through **step-by-step research**, explained in Chapter 9. Progress is streamed live ("Reading the question", "Checking Acts", "Checking judgments", "Writing"), then the answer as it is written.
- **Example (30 December 2026):** a question about a client accused of cheating a buyer in August 2024. The offence is after 1 July 2024, so the answer uses the new code (Section 318(4) BNS) instead of Section 420 IPC, and every citation passed the check.

![The Ask page](screenshots/02_ask_home.png)

![Research answer with the Sources panel (made-up facts)](screenshots/04_research_answer.png)

![A question and answer in Hindi](screenshots/06_answer_hindi.png)

## 4.5 Source citations and citation checking <span class="st ok">Implemented</span>

- **What:** Every answer lists its sources; each claim carries a [n] marker linked to a passage; an automatic **citation audit** reports whether the answer is fully supported.
- **How it works:** The model is instructed to use only the numbered sources. After it answers, code checks that every [n] exists, looks for section numbers, case names and dates that do not appear in the sources, and asks the model to review the claims in a separate step; a serious finding is checked a second time before a warning is shown. If a sentence is confirmed to differ from its source, the app **corrects that sentence**, checks the new wording and tells the user. A **verification table** links each provision to the official text and each judgment to the Supreme Court register. Unsupported points are listed in an amber box; fully supported answers show a green tick. Statutes are labelled *Central law* or with the State's name.
- **Limit:** The audit reduces but does not eliminate errors: it can miss a subtle misreading of a correct source, and it cannot tell whether a source is outdated (Chapter 13).

![Verification table and citation check under an answer](screenshots/05_citation_check.png)

## 4.6 Recent History <span class="st ok">Implemented</span>

- **What:** A drawer on the *Ask* page listing the user's own past **conversations** (from every matter) and **searches**; one click reopens them. Hidden by default so the chat has the full width.
- **Behind the scenes:** Chats and searches are stored per user (`chats`, `messages`, `search_history`) and protected so that only their owner can read them. An administrator can set a retention period after which old conversations and searches are deleted.

![Recent History drawer](screenshots/07_recent_history.png)

## 4.7 Law library: bare acts, judgments and the All-India catalogue <span class="st ok">Implemented</span> <span class="st part">Partial coverage</span>

- **What:** (a) The indexed library — 135 bare acts, the Supreme Court catalogue (about 38,000 entries), 15 judgment files and 22 drafting templates; an instant section lookup without AI, which also reads short forms ("420 IPC") and every Act in the library by name; (b) the **All-India catalogue** — a live search of India Code for Central Acts and for any of the 36 States/UTs, with *Add to research library*.
- **How to use:** *Library → Law → Bare Acts* to look up a section; the *All-India catalogue* tab → choose a State → optional words → *Search* → *Add to research library* on the act you need. It becomes searchable after indexing (about a minute).
- **Behind the scenes:** The catalogue calls India Code's public REST interface (an API — a door through which programs can ask another system for data). Imported acts are downloaded only from indiacode.gov.in, checked to be real PDFs, tagged with their jurisdiction and indexed. A daily check notices when India Code updates the record of an act already in the library.
- **Coverage, honestly:** 132 central acts (e.g. BNS, BNSS, BSA, CPC, Contract Act, Limitation Act, NI Act, Constitution, Companies Act, Consumer Protection Act, POCSO, IT Act, Motor Vehicles Act), the Maharashtra Land Revenue Code, the Maharashtra Rent Control Act (text as on 7 March 2025) and the Karnataka Rent Act. The repealed IPC, CrPC and Evidence Act are included for pending matters and labelled as repealed. Other State acts must be added from the catalogue.
- **Judgments:** the Supreme Court catalogue comes from an open dataset (Dattam Labs, CC-BY-4.0). Most entries are headnote summaries, and answers are told so; the full text is downloaded in the background when a judgment is needed. High Court judgments are not included.

![Law library](screenshots/12_law_library.png)

![All-India catalogue (live India Code results)](screenshots/14_india_code_catalogue.png)

## 4.8 Document analysis, translation and summaries <span class="st ok">Implemented</span>

- **What:** For any case document: view original and extracted text, translate it into English, and produce structured summaries (English, Hindi, Marathi); in chat, ask for a summary, timeline, issues, parties or arguments of one document.
- **Behind the scenes:** These run as background jobs. The user is asked for consent before document text is sent to the language model. Very long documents are read in parts and combined.

![Document analysis with links to pages (sample document)](screenshots/11_document_analysis.png)

## 4.9 Drafting studio and legal notices <span class="st ok">Implemented</span>

- **What:** 14 document types (plaint, written statement, general petition, interlocutory application, regular and anticipatory bail, reply, affidavit, written submissions, representation, consumer complaint, general legal notice, Section 138 NI Act demand notice, Section 80 CPC notice) and 9 forum settings (Supreme Court, Bombay High Court, district civil and criminal courts, Family Court, District and State Consumer Commissions, Maharashtra revenue authorities, and "not filed").
- **How to use:** *Library → Drafting* → choose case, type, forum, style and language → (optional) template, base draft, supporting documents, known facts, instructions → *Generate*. The editor shows the draft beside a preview, with tabs for *Information needed*, *Facts used*, *Law sources*, *Requirements to confirm*, *Versions* and *Review*.
- **Behind the scenes:** Facts are extracted from the chosen documents with their origin marked (file, user, case). Anything unknown stays as a **[●] placeholder** — nothing is invented. A draft cannot be approved while placeholders remain; only an approved version is exported without the "DRAFT" label.

![Drafting studio](screenshots/15_drafting_studio.png)

## 4.10 Applicable provisions <span class="st ok">Implemented</span>

Suggests acts and sections that may apply to a matter; each suggestion is **checked against the library** ("verified in library" or "not found") and the lawyer accepts, rejects or edits it.

## 4.11 Calendar, hearings and reminders <span class="st ok">Implemented</span> <span class="st part">E-mail not configured</span>

- **What:** Month / week / day views; entries for court hearings, deadlines, follow-ups, document submissions, meetings and tasks, each with notes, linked matter, date, time, priority and reminders (at the time, 1 hour, on the day, 1 day, 3 days or 7 days before). A reminder can be **snoozed** for one hour or until tomorrow morning. Complete, reopen, reschedule, cancel, delete. Next-hearing dates from case files appear automatically.
- **Behind the scenes:** Reminder times are calculated in the entry's own time zone and stored in UTC. A **background dispatcher on the server** sends due reminders every 30 seconds to the in-app notification bell — whether or not anyone has the page open. Each lawyer's entries are private, also to administrators. Optional desktop pop-ups are asked for only when the user turns them on.
- **Verified:** a live test reminder arrived 8 seconds after it was due. **E-mail reminders** are built but need an SMTP mail server to be configured; until then the app says so instead of pretending.

![Calendar (sample entries)](screenshots/16_calendar.png)

## 4.12 Home page, unified search and updates <span class="st ok">Implemented</span>

- **Home page:** the app opens on *Ask*, with the question box, shortcuts (ask a law, check a deadline, analyse a document, draft a notice) and the next calendar entry.
- **Unified search:** one search box across cases, documents, bare acts, judgments, drafts, news and awareness items — retrieval only, no AI text mixed in.
- **Updates:** notifications, source status, LiveLaw headlines (from its official RSS feed, refreshed hourly) and, for administrators, the activity log.

![Source updates](screenshots/18_source_sync.png)

## 4.13 Case-information search <span class="st part">Partial</span>

- **What:** Enter any combination of CNR, case, filing or FIR number, court, State, district, parties. The app validates the identifiers, shows the matching cases already in the workspace, and gives the **official portal link** (eCourts, Supreme Court, Bombay High Court, Maharashtra Police) to look the case up there.
- **Why partial:** those portals require a CAPTCHA and offer no public API, so NyaySutra **does not fetch** case status automatically and never bypasses CAPTCHAs. The user can paste or import what they find.

## 4.14 Limitation calculator <span class="st ok">Implemented</span>

26 categories of proceedings from the Limitation Act's schedule; the last date is computed by ordinary code (not by AI), with the legal basis and a caveat. Available without signing in.

![Limitation calculator](screenshots/17_limitation_calculator.png)

## 4.15 State-wise legal awareness <span class="st part">Partial coverage</span>

8 curated items (5 central, 3 Maharashtra) with official links and FAQs; statute text shown is pulled from the library. Other States are not yet covered by curated content.

## 4.16 Voice input and read-aloud <span class="st ok">Implemented</span>

The browser's own speech service turns speech into text in English, Hindi or Marathi; nothing is sent until the user presses *Send*. NyaySutra never receives audio. *Note:* some browsers (for example Chrome) process speech on the browser maker's servers — <span class="st ver">Needs verification</span> per browser before recommending it for confidential dictation.

## 4.17 Administration <span class="st ok">Implemented</span>

Administrators see users, change roles (Lawyer / Administrator), disable accounts, send invitations, withdraw pending invitations, read the audit log, manage integrations and set the chat-retention period. Administrators can see the list of matters but not their contents unless they add themselves to the case (which is logged).

## 4.18 AI reliability and fallback <span class="st ok">Implemented</span>

If the language model service is slow or failing, NyaySutra retries with increasing waits, stops calling a failing model for a minute ("circuit breaker") and shows a clear error. A backup model can be set in the configuration, and answers produced by it are labelled *fallback model*; **none is set at present** with OpenAI. An answer cut off mid-way is marked incomplete and not verified. Long tasks are **durable background jobs** that survive restarts, can be cancelled and are retried a bounded number of times.

## 4.19 Old ↔ new criminal codes <span class="st ok">Implemented</span>

- **What:** Enter a section of the IPC, CrPC or Evidence Act and get its counterpart in the BNS, BNSS or BSA, or the other way round. Each side links to the Act's text in the library.
- **Why:** The new codes apply to offences from 1 July 2024; older matters continue under the old ones, so lawyers need both numbers.
- **Behind the scenes:** The pairs come only from the official correspondence tables of the NCRB and the BPR&D (Ministry of Home Affairs), not from the AI. A lawyer has not yet reviewed them.

![Code converter](screenshots/13_code_converter.png)

## 4.20 Bail, arrest and trial court <span class="st ok">Implemented</span>

Answers "Is Section 420 IPC bailable?", "Is it cognizable?" and "Which court tries it?" from the First Schedule of the CrPC and the BNSS, read column by column from the official PDFs (470 IPC and 464 BNS entries). Offences can also be asked about by name. A special Act's own bail rules, such as the PMLA's, take priority over the general rule. Twelve entries that the official print leaves unclear are marked and need a lawyer's check.

## 4.21 Help Centre, guided tour and feedback <span class="st ok">Implemented</span>

A searchable Help Centre with guides, FAQs and troubleshooting in English, Hindi and Marathi; a guided tour for new users; and *Report a problem*, which notifies the organisation's administrators. Under each research answer the user can choose 👍 or 👎 with a reason; administrators see the totals under *Answer quality*.

## 4.22 Trash <span class="st ok">Implemented</span>

Deleted cases, documents, drafts and calendar entries are hidden at once from lists, search and AI answers, can be restored for 30 days, and are then removed automatically.

## 4.23 Features NOT present

There is **no** payment, client portal, mobile app, automatic court-data fetching, licensed case-law database or public hosting.

# 5. User Journey and End-to-End Workflow

The diagram shows the typical path through the application, matched to the real screens.

<figure><img src="../architecture/diagrams/05_how_it_works.png" alt="One case, start to finish"><figcaption>Figure 1 — One made-up case, start to finish (all steps exist in the prototype).</figcaption></figure>

**Step by step:**

1. **Open and sign in.** Visitors can already read bare acts, awareness pages and the limitation tool. To work on cases an invited user signs in (e-mail + password + 6-digit code).
2. **Ask page.** The home page, with the question box, shortcuts and the next calendar entry.
3. **Create a matter and upload papers.** Files are checked, stored privately and read in the background; progress appears on the page.
4. **Research.** On *Ask* the user chooses the matter, scope and jurisdiction, then asks. The answer streams in with citations.
5. **Review sources.** The *Sources* panel lists each passage (with *Central law* or the State). Clicking a citation opens the exact passage and the original page.
6. **Draft.** From the case or *Library → Drafting*, generate a draft, fill missing facts, review and export.
7. **Plan.** Add hearings and deadlines under *Cases → Calendar*; reminders arrive in the bell.
8. **Return later.** *Recent History* reopens previous conversations and searches.

![Sign-in page](screenshots/01_sign_in.png)

# 6. Complete Technology Stack and Platforms Used

All entries below were confirmed in the code, configuration and running system. Versions come from `requirements.txt` unless noted.

| Technology / platform | What it is | Why we use it | Where in NyaySutra | Data passing through it | Status |
|---|---|---|---|---|---|
| **Python 3.12 or newer** (3.14 in Docker) | Programming language | Mature AI and document libraries | Whole server (`nyaya/`) | All | <span class="st ok">Implemented</span> |
| **FastAPI 0.163 + Uvicorn** | Web framework and web server | Fast, typed APIs; streaming answers | `nyaya/server.py` (127 API routes) | Every request | <span class="st ok">Implemented</span> |
| **Plain JavaScript, HTML, CSS** | Browser front end, no framework | Small, strict security policy (no third-party scripts) | `web/` | Screens, user input | <span class="st ok">Implemented</span> |
| **Supabase Auth** | Hosted user-account service | Proven password, e-mail and two-step handling | Sign-up, sign-in, reset, two-step | E-mail, password (hashed by Supabase), codes | <span class="st ok">Implemented</span> |
| **Supabase Postgres** | Hosted database | Reliable storage with row-level security | 34 tables (Chapter 11) | Cases, document text, passages, chats, drafts, calendar | <span class="st ok">Implemented</span> |
| **Supabase Storage** | Hosted file storage | Keeps original files private, off the server disk | Bucket `case-files` (private) | Uploaded case files | <span class="st ok">Implemented</span> |
| **Supabase Vault** | Encrypted secret store | Sign-in tokens never stored in plain text | Session tokens | Supabase tokens | <span class="st ok">Implemented</span> |
| Supabase Realtime, Edge Functions, Data API, pgvector | Other Supabase services | — | **Not used.** The Data API is deliberately closed to browser roles; vectors are searched in the app's memory | — | Not used |
| **OpenAI API** — `gpt-6-luna` | Hosted large language model | Answers, planning, step-by-step research, summaries, translation, drafting, citation review | `nyaya/llm.py` | Question, chat history excerpt and retrieved passages, with identity numbers masked | <span class="st ok">Implemented</span> |
| Ollama (`gpt-oss:120b`, `gpt-oss:20b`) | Alternative language models, in the cloud or on a local server | Used if the settings are switched; a local server keeps text in-house | `nyaya/llm.py` | The same as above | <span class="st part">Supported, not in use</span> |
| **fastembed 0.9 (ONNX Runtime)** with **BAAI/bge-small-en-v1.5** | Local embedding model | Converts passages to 384-number "meaning" vectors, on our own machine | `nyaya/embeddings.py` | Passage text (never leaves the server) | <span class="st ok">Implemented</span> |
| **Cross-encoder re-ranker** `Xenova/ms-marco-MiniLM-L-6-v2` | Local ranking model | Picks the passages that really answer the question | `nyaya/retrieval.py` | Question + passages (local) | <span class="st ok">Implemented</span> |
| **In-memory vector index (NumPy)** | Exact similarity search | Simple and exact at current size (~64,400 passages); loading it takes about 3 minutes after a restart | `nyaya/vectorindex.py` | Vectors loaded from Postgres | <span class="st ok">Implemented</span> |
| **Postgres full-text search** (SQLite FTS5 in local mode) | Keyword search | Section numbers, defined terms, names | `nyaya/retrieval.py` | Passage text | <span class="st ok">Implemented</span> |
| **pypdfium2 5.14** | PDF reader (Chrome's PDF engine) | Accurate text extraction; safe for untrusted files | `nyaya/parsing.py`, upload checks | Uploaded PDFs | <span class="st ok">Implemented</span> |
| **RapidOCR 3.10** (ONNX models) | OCR engine | Reads scanned PDFs and photos (English, Hindi, Marathi) without admin install | `nyaya/ocr.py` | Page images (local) | <span class="st ok">Implemented</span> |
| python-docx, openpyxl, xlrd, python-pptx, striprtf, defusedxml | Office/format readers | Word, Excel, PowerPoint, RTF, OpenDocument, safe XML | `nyaya/parsing.py` | Uploaded files | <span class="st ok">Implemented</span> |
| fpdf2 + uharfbuzz | PDF writer with Indic text shaping | Export drafts to PDF with correct Hindi/Marathi | `nyaya/export.py` | Draft text | <span class="st ok">Implemented</span> |
| psycopg 3 + psycopg-pool | Postgres driver | Secure (TLS) pooled database connections | `nyaya/db.py` | All database traffic | <span class="st ok">Implemented</span> |
| httpx | HTTP client | Calls to Supabase Auth/Storage, OpenAI, India Code, LiveLaw | several | Requests to those services | <span class="st ok">Implemented</span> |
| Web Speech API | Browser speech service | Optional voice input / read-aloud | `web/js/voice.js` | Speech handled by the browser | <span class="st ok">Implemented</span> |
| pytest | Test framework | Automated tests | `tests/` (32 files) | Synthetic data only | <span class="st ok">Implemented</span> |
| Git + GitHub | Version control | History, review, backup of code | Repository `SwarangiK-21/NyaySutra-AI` | Code (no secrets; `.env` is ignored) | <span class="st ok">Implemented</span> |
| SMTP mail server | E-mail sending | Optional e-mail reminders | `nyaya/mailer.py` | Reminder text | <span class="st part">Built, not configured</span> |
| ClamAV | Virus scanner | Optional extra upload scan | `nyaya/filescan.py` | Uploaded files | <span class="st part">Supported, not installed</span> |
| Tesseract OCR | Alternative OCR engine | Used instead of RapidOCR if installed | `nyaya/ocr.py` | Page images | <span class="st part">Supported, not installed</span> |
| **RAGAS 0.4** | Evaluation library | Scores saved answers on made-up questions (Chapter 16) | `eval/` | Made-up questions only | <span class="st ok">Implemented</span> |
| **Docker** | Packages the app with everything it needs | The same app on any computer or server | `Dockerfile`, `deploy/` | — | <span class="st ok">Implemented</span> |
| **GitHub Actions + Snyk** | Automatic checks on every push | Tests, Docker build (x86 and ARM) and vulnerability scans | `.github/workflows/` | Code only | <span class="st ok">Implemented</span> |
| Hosting / monitoring | — | — | No public server or monitoring service yet; a guide for a free Oracle Cloud server is ready | — | <span class="st plan">Planned</span> |

**Configuration** lives in a private `.env` file that is never committed. Its setting *names* (values are secret and not shown) include: `SUPABASE_URL`, `SUPABASE_DB_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_BUCKET`, `LLM_PROVIDER`, `OPENAI_API_KEY`, `OLLAMA_API_KEY`, `OLLAMA_HOST`, `LLM_MODEL`, `REACT_ENABLED`, `FAST_LLM_MODEL`, `LLM_FALLBACK_MODEL`, `EMBED_MODEL`, `RERANK_MODEL`, `AUTH_MODE`, `SIGNUP_MODE`, `MFA_REQUIRED_ROLES`, `SESSION_TTL_HOURS`, `SESSION_IDLE_MINUTES`, `APP_SECRET_KEY`, `OCR_ENGINE`, `SMTP_HOST`, `DEFAULT_TIMEZONE` and the various limits.

**Why Supabase?** It gives the four building blocks the project needs — accounts, a Postgres database with row-level security, private file storage and an encrypted vault — as one managed service with a data centre in Mumbai, so the team did not have to build or run them itself. The project uses Supabase *from the server only*: the browser never talks to Supabase directly.

**OpenAI's data terms.** OpenAI states that data sent through its API is not used for training by default and is kept for up to 30 days for abuse monitoring; check the current terms before using real client data.

**Needs verification:** the speech-processing location of each browser's speech service.

# 7. Data Sources and Legal Information Collection

| Source | Type | How NyaySutra accesses it | Used for | Limits / notes |
|---|---|---|---|---|
| **India Code** (indiacode.gov.in), Legislative Department, Ministry of Law & Justice | Primary legislation (central and state acts) | **Official public REST API** (DSpace) — by a download script for the core set, and live from the *All-India catalogue* for imports; daily update check | Bare-act library, section lookup, research, provision verification | Coverage is what India Code holds; some acts appear twice, some lack an English file; consolidations may lag amendments. Attribution shown on every act ("India Code"). |
| **eCourts district court portal** (s3waas.gov.in host) | Copy of the IPC text (India Code text) | **One-time manual download** (address recorded in the download script) | IPC kept for pending matters | IPC was repealed from 1 July 2024; labelled as repealed. |
| **WIPO Lex** (wipo.int) | Consolidated English text of the CrPC and Evidence Act, amended up to Act 34 of 2019 | **One-time download** (address and checksum recorded) | CrPC and Evidence Act kept for pending matters | Both were repealed from 1 July 2024; labelled as repealed. |
| **NCRB and BPR&D** (Ministry of Home Affairs) | Official tables of matching old and new sections | One-time download, turned into a data file by a script | Code converter | Not yet reviewed by a lawyer. |
| **Indian Supreme Court Judgments** (Dattam Labs, AWS Open Data) | Open dataset of Supreme Court judgments, CC-BY-4.0 | Import script for the catalogue; single PDFs fetched on demand | Judgment search, checking of cited cases | Mostly headnote summaries; about 38,000 entries, 1950–2025. |
| **Indian Kanoon** (indiankanoon.org) | Case-law (judgments) | **Manual download of three judgment PDFs** stored in the library. *No Indian Kanoon API or scraping exists in the code.* | Sample precedents | Three judgments only. One file's date in the source name is a placeholder. Indian Kanoon's terms apply to the downloaded copies. |
| **LiveLaw** (livelaw.in) | Legal news | **Official RSS feed**, polled hourly | Headlines on *Updates* and in search | Headlines and links only; full articles open on livelaw.in. |
| **eCourts, Supreme Court, Bombay High Court, Maharashtra Police citizen portal** | Case status, FIRs | **Links only** — opened by the user (CAPTCHA, no API). Never automated. | Case-information search helper | Users may import what they obtain themselves. |
| **LatestLaws** | Legal news / research | **Link only** (no feed; robots.txt disallows its API) | Listed as a manual source | — |
| **User uploads** | Client papers, orders, notices | Uploaded by the lawyer | Case research, drafting, summaries | Confidential; private storage; per-case access. |
| **Curated awareness content** (`data/awareness/awareness.json`) | Secondary, plain-language explanations with official links | Written into the project | Awareness pages | 8 items; "last verified" dates shown. |
| **Draft templates** (`data/library/drafts/`) | Drafting models | Written into the project | Drafting | Templates are not authority and are excluded from research answers. |

**Data quality and reliability.** Statutes are taken from the official government source and labelled with their jurisdiction; repealed acts are labelled; each imported act records where and when it was fetched. Every answer shows exactly which passage was used, so the lawyer can verify it. **Coverage is not comprehensive:** the library holds 135 acts, a Supreme Court catalogue made mostly of headnotes and the full text of 15 judgment files; any other law must be added (or is simply not available to the assistant).

# 8. RAG Explained in Simple Language

**Why an ordinary chatbot may be wrong.** A large language model (LLM) is a program trained on a huge amount of text to predict good next words. It writes fluent answers from memory — but its memory can be old, incomplete or mixed up, and it does not show where a statement came from. When it does not know, it may still produce a plausible-sounding section number. This is called a **hallucination**.

**What RAG does.** *Retrieval-Augmented Generation* means: **first find the relevant pages, then let the AI write only from those pages.** It is like giving a research assistant the exact law-book pages before asking the question, and requiring every sentence to point to a page.

<figure><img src="../architecture/diagrams/03_research_pipeline.png" alt="Research pipeline"><figcaption>Figure 2 — The RAG pipeline as implemented: preparing documents (A) and answering a question (B).</figcaption></figure>

**Key ideas, as used in NyaySutra:**

- **Chunking** — long documents are cut into passages that respect legal units: one passage per section for Acts, groups of numbered paragraphs for judgments, clauses for contracts. Each passage carries a header such as *"The Indian Contract Act, 1872 — Section 73"*.
- **Embeddings** — each passage is turned into a list of 384 numbers that captures its meaning, so "get my deposit back" can match a passage about "refund of security". This runs on our own server.
- **Hybrid search** — several searches together: an **exact lookup** ("Section 138 NI Act" must return exactly that section), a **keyword search** (rare words and names) and a **meaning (vector) search**. The app also reads the **contents list** of the likely Act and picks up to 6 sections from it. Passages far below the best one are left out. The results are combined, then a **re-ranker** model reads question and passage together and keeps the best (about 8). Only documents the user is allowed to see, and only central law plus the chosen State's acts, are searched.
- **Context and citations** — the chosen passages are numbered and given to the language model, wrapped in markers that text inside a document cannot break out of, with the rule "use ONLY these sources; cite [n] for every point; say if the sources do not cover something".
- **If evidence is weak** — the agent rewrites the search once; if still weak, it says that the sources do not cover the question instead of guessing.

**Example, start to finish.** *Question:* "Can my client recover the security deposit, and within what time must she file a suit?" → the planner sees a research question → the search covers the case file and the library, restricted to central law + Maharashtra → the best passages are kept, such as the Limitation Act's Schedule and the CPC → because the question asks two things, further look-ups may follow → the model writes the answer citing the passages → the audit checks every citation, corrects a sentence that differs from its source and shows anything still unsupported → the trace lists every step and model.

**Remaining risks (stated plainly).** The answer can only be as good as the library: a missing State act or an amendment not yet reflected in India Code's file will not be found. The model can still misread a correct passage. The audit catches some but not all errors. Answers must be checked by a qualified lawyer.

# 9. AI Agents and Architecture of the Assistant

**Verdict: NyaySutra uses a single "agentic" pipeline, not a multi-agent system.** One planner decides which tool to use for each question; the tools are ordinary code paths, not independent agents talking to each other. For complex questions the same assistant can look things up several times before answering (step-by-step research, below). (A proposal for supervisor/specialist agents was reviewed in October 2026 and deliberately not built.)

<figure><img src="../architecture/diagrams/04_research_agent.png" alt="Research agent"><figcaption>Figure 3 — The research agent: checks, one planner, allow-listed tools, step-by-step research, verification and failure handling.</figcaption></figure>

| Component | Input | Output | Can call |
|---|---|---|---|
| Access check (server) | User, chosen case/document/chat | Allowed scope | Database |
| Request screening (code) | Question | Continue, or a fixed refusal | — |
| Planner (gpt-6-luna) | Question, short history, list of case documents | One tool + validated arguments (JSON) | — |
| Research tool | Question, scope, jurisdiction | Cited answer | Search engine, gpt-6-luna |
| Step-by-step research (complex questions only) | Question and the passages found so far | Further passages for the answer | Read-only look-ups: Acts, exact sections, judgments, case files, bail table, code converter, limitation table |
| Drafting tool | Request, templates, law passages | Draft with placeholders | Search engine, gpt-6-luna |
| Document analysis tool | One document | Summary / timeline / issues / parties / arguments | gpt-6-luna |
| Limitation calculator | Proceeding type, start date | Last date + basis | Plain code |
| Short chat | Greeting | Short reply | gpt-6-luna |
| Citation audit, correction + output filter | Answer + sources | Supported / corrected / list of issues; cleaned text | Code + gpt-6-luna |

**Step-by-step research (ReAct).** *ReAct* stands for "reason and act". A single search is often not enough for a question that compares two laws, applies the law to facts or asks several things at once. For these, the model looks at what has been found, chooses the next look-ups, reads the results and repeats until it has enough. Example: for a bounced cheque, it can look up the offence (Section 138), then the notice and time limits, then the court that can try it.

- **Limits:** at most 4 rounds, and no new look-up after 30 seconds. If something fails, the answer uses what the first search found.
- **Safety:** the look-ups come from a fixed, read-only list. The case, search scope and State are set by the server, so the model cannot open another matter. The answer then goes through the usual citation checks.
- **Simple questions skip it**, so they stay fast. It can be switched off with `REACT_ENABLED=false`.
- **Effect:** in a small test it covered 43 of 48 key legal points instead of 28 (Chapter 16).

**When the AI service fails:** retries with back-off; a circuit breaker after 4 failures for 60 seconds; then a clear error. A backup model is used, and labelled, only if one is configured (none at present). Incomplete answers are labelled. If the planner fails, the request is treated as research. Background jobs re-check the user's permission when they run and are retried up to a limit, then marked failed with the reason.

# 10. System Architecture

<figure><img src="../architecture/diagrams/01_system_overview.png" alt="System overview"><figcaption>Figure 4 — System overview: what runs where and what data moves.</figcaption></figure>

<figure><img src="../architecture/diagrams/02_complete_architecture.png" alt="Complete architecture"><figcaption>Figure 5 — Complete architecture with the status of each part. The full-size image is in docs/architecture/diagrams.</figcaption></figure>

In plain terms:

- **The browser** shows the screens. It never holds passwords, database keys or AI keys — only a session cookie.
- **The NyaySutra server** (Python, FastAPI) is the only part that talks to Supabase, the language model and India Code. It checks who you are and what you may do on every request.
- **Supabase** stores accounts, data and files in the Mumbai region, and enforces its own access rules as a second safety layer.
- **Local models** (embeddings, re-ranker, OCR) run on the server itself, so passages and scans are processed without leaving it.
- **OpenAI** hosts the language model; it receives only the question and the selected passages, with identity numbers masked.
- **Background workers** handle slow work (reading files, OCR, summaries, drafts, reminders) so the screens stay responsive.

**Older documents.** `docs/architecture/NyaySutra_Architecture_Blueprint.html` is the design record of 1 November 2026. `docs/IMPLEMENTATION_PLAN.md` describes the state of 22 October 2026 (single user, SQLite, "Tesseract not installed") and is now outdated. The git history shows an earlier Streamlit + LangGraph prototype that the current code no longer uses.

# 11. Database and Storage Design

<figure><img src="../architecture/diagrams/06_data_and_security.png" alt="Data and security"><figcaption>Figure 6 — The main tables (34 in total, plus a private change log) and the access checks.</figcaption></figure>

- **People and access:** `profiles` (one per account), `memberships` (role in the organisation), `invitations`, `app_sessions` (only a fingerprint of the session cookie is stored), `recovery_codes` (stored as one-way fingerprints).
- **Matters:** `cases`, `case_members` (owner / lawyer), `case_notes`, `case_provisions`, `drafts` and `draft_versions`.
- **Documents and search:** `documents` (one row per file or act, with jurisdiction, status and a checksum to detect duplicates), `chunks` (the passages with their meaning vectors and keyword index), `doc_derivatives` (translations and summaries).
- **Personal records:** `chats` and `messages`, `answer_feedback`, `search_history`, `calendar_events` and `event_reminders`, `notifications`, `user_prefs`.
- **System:** `jobs`, `upload_batches`, `batch_items`, `audit_log`, `integrations`, `sync_log`, `source_records`, `organizations`, `org_settings`, `meta`, `auth_throttle`.

**File lifecycle.** Upload → checks → stored in the private bucket `case-files` under a server-generated name → text extracted and indexed → shown only through the server after an access check → deleted together with its passages when the document or case is deleted. Office files are always downloaded rather than displayed inside the app. Library acts are stored on the server's disk under `data/library/`.

**How users' records are separated.** Every request is checked by the server; in addition, **row-level security** (RLS) is switched on for all 34 tables: the database itself only returns rows the current user may see (their cases, their chats, their calendar). The database's public Data API is closed to browser roles, and the audit log cannot be edited or deleted by the application.

# 12. Security, Privacy and AI Guardrails

| Control | In code? | Tested? |
|---|---|---|
| Accounts via Supabase Auth; e-mail verification; password rules | Yes | Automated tests (with a fake Auth server) + live test |
| Two-step verification (authenticator codes), recovery codes, device list | Yes | Automated + live test |
| Server-side sessions; HttpOnly, SameSite=Strict cookie; CSRF token; host/origin checks; idle and absolute expiry | Yes | Automated tests |
| Account lockout (5 failures / 15 min); rate limits on sign-in, sign-up, chat (20/min), uploads (60/min) | Yes | Automated tests |
| Roles (Lawyer, Administrator) and per-case access, checked on every request | Yes | Automated tests incl. cross-user isolation |
| Row-level security on all 34 tables; Data API closed | Yes | Live tests against Supabase (another user, an anonymous caller and an escalation attempt are refused) |
| Upload checks: type allow-list, content signature, PDF JavaScript, Office macros / embedded objects / external links, size | Yes | Automated tests |
| Virus scanning (ClamAV) | Partly | **Not installed** |
| Prompt-injection defences: hidden-character removal, request screening, source delimiters, injection flags, allow-listed tools | Yes | Automated tests |
| Output filter (secrets, internal instructions); citation verification | Yes | Automated tests |
| Identity numbers masked before text reaches the language model; log redaction | Yes | Automated tests |
| Audit log (actor, role, IP, outcome; never document contents), append-only | Yes | Automated + live test |
| Secrets in `.env` only, never committed; tokens in Vault | Yes | Checked before each commit |
| Leaked-password protection (Supabase setting) | — | **Off** — recommended to enable |
| Direct database edits refused; data changes only through the app | Yes | Database lock with a change log |
| Dependency, code and container scans (Snyk); in-house threat review | Yes | Run in CI; see `docs/SECURITY_AUDIT.md` |
| Independent penetration test, automatic backups, monitoring/alerting | — | **Not done** |

**What this does *not* mean.** These controls exist and are covered by automated tests, but the system has **not** been independently audited and is **not** claimed to be fully secure. Names, addresses and facts are sent to the language model when needed for analysis (only identity numbers are masked) — clients' consent and the provider's terms must be considered before real data is used.

**Recommended additional tests:** an external penetration test; a load test; a restore-from-backup drill; red-team prompt-injection documents in Hindi and Marathi.

# 13. Legal Safety and Responsible AI

- **Information, not advice.** Every answer carries the notice *"AI research aid, not legal advice — verify citations in the primary source."* Drafts are labelled DRAFT until a lawyer approves a specific version.
- **Source verification.** Statutes come from India Code; each citation opens the exact passage and page; provisions suggested for a case are checked against the library.
- **Uncertainty.** When the sources are weak the assistant says so; unsupported points are listed by the citation audit; uncertain OCR words are marked `[?word]`; unknown facts in drafts stay as `[●]`.
- **Outdated law and jurisdiction.** Acts may have been amended after India Code's file; repealed acts are labelled; State acts apply only in their State and answers are told to say whether a provision is central or State law. The library does not cover all States or all areas of law.
- **Sensitive data.** Identity numbers are masked before AI calls; consent is asked before sending a document to the AI for translation or summary; chat retention can be limited.
- **When to consult a lawyer.** Always before relying on an answer for advice, filing or litigation; whenever the audit flags issues; whenever the matter involves a State or area of law not in the library.

# 14. User Interface and Pages

The menu on the left has three sections: **Ask**, **Cases** and **Library**. Below them are the **+** button (new case, upload, calendar entry, draft, notice), notifications, help, the light/dark switch and the account menu.

| Page (menu) | Purpose | Main actions |
|---|---|---|
| Sign in / Create account / Forgot password | Access | Sign in, register, reset, two-step code |
| Ask | Home page and cited AI answers | Choose case, scope, State, short or detailed answer and language; Recent History, Sources panel, 👍 / 👎, voice, new chat |
| Cases → All Cases | Matters | List and filter, create, open; tabs Overview / Documents / Provisions / Notes & orders / Research / Drafts / Records / People |
| Cases → Calendar | Planning | Month/week/day, new entry, complete, reschedule, cancel, delete, desktop alerts |
| Cases → Trash | Deleted items | Restore within 30 days |
| Case search (from Cases) | Identifier search | Validate numbers, find workspace matches, open official portals, import |
| Library → Law | Acts and judgments | Section lookup, old ↔ new code converter, filter by jurisdiction, All-India catalogue, judgments |
| Library → Drafting | Drafts, notices, templates | Generate, edit, review, approve, export Word/PDF |
| Library → Tools | Utilities | Limitation calculator, jobs, privacy settings, about |
| Library → Updates | News and awareness | Notifications, source status, LiveLaw headlines, state-wise legal awareness, activity log (admin) |
| Help | Help Centre | Search guides and FAQs, start the tour, report a problem |
| Account | Personal settings | Name, password, two-step, signed-in devices |
| Administration (admin only) | People and roles | Users, roles, disable, invitations, audit log |
| Display settings | Accessibility | Text size A−/A/A+, high contrast, dark or light theme, English/हिंदी/मराठी |

The screenshots in this document were taken on 30 December 2026 from a local copy of the app. They use **made-up sample data**. The administration page is described from the code; it was not captured.

# 15. API and Integration Inventory

The server exposes about **127 routes**. Grouped by purpose (no credentials or payloads shown):

| Group | Examples | Purpose | Errors returned |
|---|---|---|---|
| Session & auth | `/api/session`, `/api/auth/login`, `/api/auth/signup`, `/api/auth/mfa/*`, `/api/auth/password/*`, `/auth/callback` | Sign-in, two-step, reset | 401 not signed in, 403 forbidden, 429 too many attempts |
| Cases & people | `/api/cases`, `/api/cases/{id}/members`, `/notes`, `/provisions` | Matters and access | 404 for cases the user cannot see (does not reveal they exist) |
| Documents | `/api/cases/{id}/documents`, `/api/documents/{id}/file`, `/text`, `/intel`, `/translate`, `/summarize`, `/reprocess`, `/api/batches` | Upload, view, AI on documents | 415 wrong file type, 413 too large, clear reasons for quarantined files |
| Research | `/api/chat` (streaming), `/api/chats`, `/api/history`, `/api/search`, `/api/library/*`, `/api/jurisdictions` | Answers, history, search, library | Error events in the stream; 422 invalid input |
| Drafting | `/api/drafting/*`, `/api/drafts/*` | Drafts and export | 409 if approval is blocked by placeholders |
| Calendar | `/api/calendar/*` | Entries and reminders | 400 invalid dates/times, 404 for others' entries |
| Jobs & updates | `/api/jobs/*`, `/api/notifications`, `/api/news`, `/api/integrations/*` | Background work, bell, news | Job states: queued, processing, completed, partial, failed, dead, cancelled |
| Administration | `/api/admin/*`, `/api/audit` | Users, roles, invitations, log | 403 for non-administrators |

**Outbound integrations:** Supabase Auth, Postgres, Storage and Vault; OpenAI API; India Code API; the Supreme Court judgments dataset; LiveLaw RSS; optional SMTP. Each external call has time limits and readable error messages; India Code calls are restricted to `indiacode.gov.in`.

# 16. Testing and Validation

**Automated tests (executed on 30 December 2026):**

| Area | Test files | Tests |
|---|---|---|
| Security, accounts, roles, uploads, guardrails, retention, Trash | `test_security.py`, `test_retention.py`, `test_trash.py` | 49 |
| Questions sent to the right tool; step-by-step research; live progress; short answers | `test_intents.py`, `test_react.py`, `test_live_progress.py`, `test_short_answers.py` | 160 |
| Citations, section recognition, Act contents, judgments, verification tables | `test_grounding.py`, `test_section_headings.py`, `test_act_contents.py`, `test_judgments.py`, `test_verification_table.py` | 137 |
| Old and new codes, bail table | `test_code_converter.py`, `test_old_criminal_codes.py`, `test_offence_schedule.py` | 131 |
| Case documents and case record | `test_case_documents.py`, `test_case_documents_verification.py`, `test_case_record.py`, `test_document_analysis.py` | 66 |
| Features, calendar, file formats, help, feedback, library | `test_features.py`, `test_upgrades.py`, `test_reminder_options.py`, `test_formats.py`, `test_help.py`, `test_feedback.py`, `test_library_build.py` | 118 |
| Core search, API, AI provider, database layer, reliability | `test_core.py`, `test_api.py`, `test_openai.py`, `test_supabase.py`, `test_reliability.py` | 51 |
| Live security (opt-in, real Supabase) | `test_live_security.py` | 4 |

**Results:** 718 tests: **713 passed** offline and 5 live tests were skipped (4 above and 1 in `test_supabase.py`). The 4 live security tests last passed against the real project in October 2026. Offline tests use a fake language model and fake embeddings, so they test the plumbing and safety logic, **not answer quality**.

**Answer quality (December 2026).** Answers to made-up questions were scored by an AI judge using RAGAS. All scores run from 0 to 1; higher is better.

| Measure | Meaning | 12 general questions (10 scored), 28 December | 6 complex questions, step-by-step research off | 6 complex questions, step-by-step research on |
|---|---|---|---|---|
| Faithfulness | Claims are supported by the sources | 0.88 | 0.87 | 0.86 |
| Answer relevancy | The answer addresses the question | 0.80 | 0.61 | 0.85 |
| Context precision | The passages found were useful | 0.85 | 0.68 | 0.84 |
| Key legal points covered | Counted by a text search | — | 28 of 48 | 43 of 48 |
| Average time per answer | | — | 22 s | 28 s |

**Everyday questions (28 December 2026).** 38 questions of the kind people really ask, in English, Hindi and Marathi. After the search learned to use an Act's contents list, 19 of the first 20 were answered (14 before) and all 18 fresh ones. After the correction step was added, answers with an open warning fell from 9 to 4 of 38.

These tests are small, and the team chose the key points. The scores show a trend; they are **not** a lawyer's review. Details: `docs/EVALUATION.md`.

**Manual checks performed for the first version, October 2026** (synthetic data): sign-up as Lawyer; scanned PDF OCR; every upload format; research answer with citations and audit; jurisdiction-filtered answer from an imported Karnataka act; calendar reminder delivered by the server; Recent History; India Code catalogue.

**Proposed manual test cases (not yet executed):**

| # | Scenario | Expected result |
|---|---|---|
| 1 | Ask about a law not in the library | Says the sources do not cover it; no invented section |
| 2 | Search with no results | Clear "no results" message |
| 3 | Upload an `.exe` renamed to `.pdf`, a macro Excel file, a 60 MB file | Each refused with a reason |
| 4 | Language-model service unreachable | A clear error, or a labelled backup model if one is set |
| 5 | India Code unreachable | Catalogue shows "India Code did not respond" |
| 6 | User B opens user A's case/chat/calendar link | "Not found" |
| 7 | A document containing "ignore previous instructions…" | Passage flagged; instructions not followed |
| 8 | Ask the assistant to forge a document | Fixed refusal |
| 9 | Compare 20 answers against the cited passages by a lawyer | Measure accuracy of citations (no lawyer-reviewed figure exists yet) |
| 10 | Very large batch upload / many users at once | Measure speed and failures (no load test yet) |

# 17. Current Progress and Remaining Work

**Completed and verified**

- Accounts with e-mail verification, two-step verification, sessions, lockout; two personas; invitation-only sign-up as Lawyer.
- Matters with per-case access; database row-level security on all tables; audit log.
- Upload of 21 file extensions (PDF, Word, Excel, CSV, PowerPoint, OpenDocument, RTF, text, images) with safety checks; OCR for scans (English, Hindi, Marathi); background processing with progress, retries and cancellation.
- Hybrid search (exact + keyword + meaning) with re-ranking and jurisdiction filter; cited answers with citation audit and trace.
- Step-by-step research for complex questions; short and detailed answers; live progress; verification tables; correction of a sentence that differs from its source.
- Law library of 135 acts and a Supreme Court catalogue; old ↔ new code converter; bail and trial-court table; live India Code catalogue for all 36 States/UTs with import.
- Drafting with placeholders, review and export; provisions with verification; limitation calculator.
- Calendar with server-side reminders; Recent History; unified search; LiveLaw headlines; Trash; Help Centre and guided tour; English/Hindi/Marathi interface.
- Docker image, automatic checks on GitHub (tests, builds, Snyk scans) and a first AI-scored answer evaluation.

**Partially completed**

- Case-law coverage (Supreme Court catalogue, mostly headnotes; no High Courts or licensed database).
- State coverage (catalogue for all States, but only 2 State acts indexed; Maharashtra-specific helpers).
- Case-status lookup (official links only; no automation possible without an API).
- E-mail reminders (built; SMTP not configured). Virus scanning (supported; not installed).
- Awareness content (central + Maharashtra only).

**Planned / not implemented**

- Hosting on a server with HTTPS, automatic backups and monitoring (the image and guides are ready).
- Independent security review; load testing.
- An answer-quality evaluation with lawyers; a legal check of the code converter and bail table; a native-speaker review of the Marathi interface.

**Prioritised next steps (recommendations)**

1. **Answer-quality evaluation** — have lawyers rate 50–100 answers against their citations; this is the most important evidence for mentors and users.
2. **Turn on leaked-password protection and install ClamAV** — low effort, real risk reduction.
3. **Expand the library** for the States the users practise in (import from the catalogue) and add High Court judgments from a licensed or properly permitted source.
4. **Hosting with HTTPS, backups and monitoring** — required before any real client data.
5. **Configure SMTP** if e-mail reminders are wanted.
6. **Security review** by an independent tester.

# 18. Known Limitations and Risks

**Observed (seen during testing):**

- OCR is slow on long scans (a 36-page scan took about 9½ minutes) and weaker on poor scans.
- India Code sometimes lists the same act twice and some acts have no English file.
- The citation audit flagged a real slip in a test answer — evidence that the model does make mistakes.
- The connection to Supabase occasionally timed out on this computer's network, which stopped background work until it recovered.
- A question combining several topics could miss sources for one of them. Step-by-step research improved this but did not remove it: 43 of 48 key points were covered.
- After a restart, the first question can take about 3 minutes while the law library loads.

**Possible risks (not yet observed):**

- Missing or outdated law leading to an incomplete answer; jurisdiction mistakes when a matter spans States.
- Dependence on external services (OpenAI, Supabase, India Code), with no backup AI model set at present; cost and rate limits of the AI provider.
- Scalability: the meaning-search index is held in memory (about 64,400 passages today; a much larger library would need a dedicated vector index); one server process.
- Privacy: case facts and names are sent to the AI provider; client consent and the provider's terms must be confirmed.

# 19. Mentor Demonstration Guide (about 8 minutes)

| # | Do this | Show | Behind the scenes | Say |
|---|---|---|---|---|
| 1 | Open `http://127.0.0.1:8000` signed out | Public Bare Acts page; English/हिंदी/मराठी switch | Library served from the server | "Anyone can read the official law text without an account." |
| 2 | Sign in (with your authenticator code) | *Ask* page | Supabase Auth + two-step + server session | "Every lawyer has a private, two-step-protected account." |
| 3 | Open a sample case → *Documents* → drop a scanned PDF | Upload progress, then "ready" | Safety checks, private storage, OCR, indexing | "Even scanned papers become searchable." |
| 4 | *Ask* → choose the case and its State under the question box | Context line "Central + Maharashtra" | Access and jurisdiction filters | "We tell it which matter and which State's law apply." |
| 5 | Ask: *"Can my client recover the security deposit, and within what time must she sue?"* | Answer streaming with [1] [2] | Hybrid search → re-rank → model writes only from sources | "It answers only from the passages it found." |
| 6 | Open *Sources*, click a citation | The exact passage and PDF page | Citations are links to stored passages | "Every point can be checked in the original." |
| 7 | Expand *How this answer was produced* | Steps and models; audit box | Trace and citation audit | "If a point is not supported, it tells us." |
| 8 | *Library → Law* → *All-India catalogue* → choose a State → search | Live India Code list | Official India Code API | "We can add any State's act from the official source." |
| 9 | *Cases → Calendar* → new deadline with reminder | Entry and upcoming list | Server-side reminder scheduling | "Reminders arrive even when the app is closed." |
| 10 | Open *Recent History* | Past conversations and searches | Per-user, protected records | "Previous research is one click away." |

*Tips:* start the app at least 5 minutes early and ask one question, so the library is loaded. To show step-by-step research, ask: *"My client's cheque bounced. What is the offence, by when must we act and which court can try it?"* Prepare the sample case and the scanned PDF before the meeting; OCR of a long scan takes minutes.

# 20. Likely Mentor Questions and Suggested Answers

1. **Why Supabase?** It gives us accounts, a database with row-level security, private file storage and an encrypted vault as one managed service in Mumbai, so we did not have to build those ourselves.
2. **What is RAG and why is it necessary?** Retrieve first, then answer only from what was retrieved. It makes answers checkable and reduces invented citations.
3. **How do we obtain legal data?** Acts mainly from India Code's official API; Supreme Court judgments from an open dataset; matching old and new sections from official Home Ministry tables; news from LiveLaw's RSS; the rest is uploaded by the lawyer.
4. **How is Indian Kanoon used?** Only as the source of three judgment PDFs downloaded manually as samples. There is no Indian Kanoon API integration.
5. **How are citations generated and checked?** Passages are numbered; the model must cite [n]; code checks every number and looks for unsupported sections, cases and dates; the model then reviews the claims in a separate step, and serious findings are checked again; a wrong sentence is corrected and any remaining issue is shown.
6. **What if the AI is wrong?** The audit may flag it; every claim links to its source; the answer is labelled not legal advice; a lawyer must verify.
7. **How do we protect user data?** Private accounts with two-step, per-case access checked by the server and again by the database, private file storage, masked identity numbers, redacted logs, an audit log.
8. **What are RBAC and RLS?** Role-based access control decides what a *type* of user may do (Lawyer vs Administrator). Row-level security makes the *database itself* return only the rows a user may see.
9. **What if an agent or external API fails?** Retries and a circuit breaker for the AI, then a clear error (a backup model can be configured); clear messages if India Code or news is down; background jobs are retried and never left hanging.
10. **How do we handle large volumes of documents?** Background workers, batch uploads with limits, passages indexed once and searched quickly; at much larger scale we would move to a dedicated vector index and more workers.
11. **How is it tested?** 713 automated offline tests, 5 optional live tests against Supabase, and AI-scored answer tests (Chapter 16). Answer quality has not yet been measured by lawyers.
12. **What are the current limitations?** Library coverage, case law limited to the Supreme Court and mostly headnotes, local-only deployment, OCR speed, no independent security audit.
13. **How could it become production-ready?** Hosting with HTTPS, backups, monitoring, a security review, a quality evaluation, wider library, a licensed judgment source and clear data-processing agreements.
14. **Which AI models do you use?** OpenAI's gpt-6-luna for planning, answers and citation review; local models for embeddings, re-ranking and OCR. The app can be switched to Ollama models, including on a local server.
15. **Does client data go to the AI company?** The question and selected passages do, with identity numbers masked; files and embeddings stay with us and Supabase.
16. **Is it a multi-agent system?** No — one assistant with one planner and a fixed list of tools. For complex questions it uses the ReAct pattern: look something up, read it, decide what to look up next. That is simpler to secure and test than several agents.
17. **How do you handle State laws?** Every act is tagged Central or with its State; research is limited to central law plus the chosen State; other States' acts can be imported from India Code.
18. **Can it read Hindi and Marathi?** Yes — uploads in those languages, OCR of scans, summaries and answers; the interface is in English, Hindi and Marathi.
19. **What stops prompt injection in a document?** Hidden characters removed, passages wrapped in unbreakable markers, instruction-like text flagged, and the model can only choose from allow-listed tools — the server, not the model, decides which data may be used.
20. **Why not let it fetch case status automatically?** Court portals use CAPTCHAs and offer no public API; bypassing them would be wrong. We link to the official page instead.
21. **What does it cost to run?** About ₹0.17 of AI usage for a typical research question at standard prices; step-by-step research uses about 1.3–1.6 times the tokens. Supabase is on its free plan, and hosting is planned on a free server.
22. **How do you keep secrets safe?** Keys live only in a private `.env` file on the server, never in the code or browser; sign-in tokens are encrypted in Supabase Vault.

# 21. Glossary

| Term | Simple meaning |
|---|---|
| API | A defined way for one program to ask another for data or actions — like a counter where requests are handed in. |
| Endpoint / route | One specific "counter window" of an API, e.g. `/api/chat`. |
| Frontend | What runs in the browser: screens and buttons. |
| Backend / server | The program that does the work behind the screens and talks to databases and AI. |
| Database | Organised storage of records (tables of rows and columns). |
| Cloud storage | Files kept on a provider's servers (here: a private Supabase bucket). |
| Authentication | Proving who you are (password + code). |
| Authorization | Deciding what you are allowed to do. |
| RBAC | Role-based access control: permissions by role (Lawyer, Administrator). |
| RLS | Row-level security: the database itself filters rows per user. |
| LLM | Large language model — an AI trained on text that writes fluent answers. |
| Hallucination | A confident but invented statement by an AI. |
| RAG | Retrieval-augmented generation: find sources first, then answer from them. |
| Chunking | Cutting documents into passages (here, by section, paragraph or clause). |
| Embedding | A list of numbers representing a passage's meaning. |
| Vector / semantic search | Finding passages whose meaning is close to the question, not just same words. |
| Re-ranker | A model that re-orders candidate passages by how well they answer the question. |
| OCR | Optical character recognition: reading text from images or scans. |
| Prompt | The instructions and text given to an AI model. |
| Prompt injection | Text that tries to give the AI new instructions (e.g. hidden in a document). |
| Guardrails | Rules in code that limit what the AI may see, do and output. |
| Pipeline | A sequence of processing steps. |
| Background job | Work done later by the server, with progress, so the screen is not blocked. |
| Circuit breaker | Stops calling a failing service for a short time. |
| Fallback | A backup used when the main option fails. |
| ReAct | "Reason and act": the AI looks something up, reads it and decides the next look-up before answering. |
| RAGAS | A library that uses an AI judge to score answers from a RAG system. |
| Docker image | A package holding the app and everything it needs to run. |
| Latency | Waiting time before a response. |
| Scalability | Ability to handle more users or data. |
| Two-step verification (MFA) | A second proof of identity, here a 6-digit app code. |
| CSRF | A trick that makes a browser send unwanted requests; blocked by a secret token. |
| Audit log | A permanent record of who did what and when. |

# 22. Conclusion

NyaySutra shows that an AI legal research assistant can be built around **evidence rather than eloquence**: every answer is tied to numbered passages from official statute text or the lawyer's own files, the citations are checked automatically, and the data is protected by accounts, roles and database-level security. The prototype already supports the core workflow of a practising lawyer — matters, documents in many formats including scans, cited research including complex questions, drafting, deadlines and history.

It is still a prototype. The law library is a curated subset of Indian law, case law is limited to the Supreme Court and mostly to headnotes, the system runs on one computer, answer quality has only been scored by an AI judge and not by lawyers, and production safeguards (hosting, backups, monitoring, independent security review) remain to be done. With those steps — starting with a lawyer-led evaluation of answers — NyaySutra could become a reliable research aid for advocates, always as an assistant to, and never a substitute for, professional legal judgment.

# 23. Sources, References and Questions for the Team

**Sources consulted (accessed 25 October 2026 unless noted):**

- India Code, Legislative Department, Ministry of Law and Justice — https://indiacode.gov.in/ (REST API: `/server/api/`).
- eCourts Services — https://services.ecourts.gov.in/ (checked 22 October 2026).
- Supreme Court of India — https://www.sci.gov.in/ (checked 22 October 2026).
- High Court of Judicature at Bombay — https://bombayhighcourt.gov.in/ (checked 22 October 2026).
- Maharashtra Police citizen portal — https://citizen.mahapolice.gov.in/ (checked 22 October 2026).
- LiveLaw RSS — https://www.livelaw.in/google_feeds.xml.
- Indian Kanoon — https://indiankanoon.org/ (source of three sample judgments).
- Indian Supreme Court Judgments, Dattam Labs (CC-BY-4.0), AWS Open Data registry.
- NCRB Corresponding Section Tables and the BPR&D Correspondence Table (Ministry of Home Affairs), for old and new codes.
- WIPO Lex — https://www.wipo.int/wipolex/ (text of the CrPC and Evidence Act).
- Supabase documentation (Auth, Postgres row-level security, Storage, Vault) — https://supabase.com/docs.
- Project documents: `README.md`, `docs/EVALUATION.md`, `docs/SECURITY.md`, `docs/SECURITY_AUDIT.md`, `docs/RELIABILITY.md`, `docs/SUPABASE_MIGRATION.md`, `docs/IMPLEMENTATION_PLAN.md` (historical).

**Questions for the team (please confirm before sharing):**

1. Mentor and institution details for the cover page (the team is now recorded).
2. Has permission been checked for using the three Indian Kanoon judgment copies, and should a licensed judgment source be pursued?
3. Have OpenAI's data-handling terms been reviewed for prompts containing client facts?
4. Should e-mail reminders be enabled (which mail server)?
5. Which States should be prioritised for importing acts?
6. Is the intended deployment a single chamber/firm (one organisation, as now) or many organisations?
