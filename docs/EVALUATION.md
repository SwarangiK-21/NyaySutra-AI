# Answer evaluation (RAGAS) and answer feedback

Two complementary ways to measure answer quality, added in Phase 2 of the UI/UX blueprint (November 2026).

| | Offline RAGAS evaluation | In-app answer feedback |
|---|---|---|
| What | An AI judge scores saved answers on a fixed **synthetic** question set | Lawyers rate real answers 👍 / 👎 with an optional reason |
| When | Run by a developer before or after a change (retrieval, prompts, model) | Continuously, while people use the app |
| Data | `eval/questions.json` only, never client data | Rating, reason and optional comment per answer, per person |
| Where the result is | `eval/runs/<timestamp>/ragas_report.md` | Administration → **Answer quality** |

## 1. RAGAS evaluation

[RAGAS](https://docs.ragas.io) (Retrieval-Augmented Generation Assessment) is an evaluation library. It does **not** change how the app answers: NyaySutra's own agent produces the answers and RAGAS only scores them.

### Metrics

| Metric | Question it answers | Needs a reference answer? |
|---|---|---|
| `faithfulness` | Are the answer's claims supported by the passages the model was given? | No |
| `answer_relevancy` | Does the answer address the question? | No |
| `llm_context_precision_without_reference` | Were the retrieved passages useful for this answer? | No |
| `context_recall` | Did retrieval find everything needed? | **Yes**, scored only when every question has a `reference` |

All scores are 0–1, higher is better. They come from an AI judge: treat them as **indicative trends**, not as a lawyer's review.

### Install (evaluation only)

The app, its tests and the Docker image do not need any of this. Use the app's virtual environment:

```
pip install --no-deps ragas==0.4.3
pip install -r requirements-eval.txt
```

`--no-deps` skips RAGAS's test-set generator dependency (scikit-network), which has no ready-made build for Python 3.14 on Windows and is not used for scoring. `langchain-community` is pinned below 0.4 because RAGAS 0.4.3 imports a module that 0.4 removed. On Windows, Smart App Control may briefly block a freshly installed DLL (for example pandas); running the command again usually works.

### Run

```
python eval/collect_answers.py --limit 3                        # step 1: answer the questions with the real agent
python eval/ragas_eval.py eval/runs/<timestamp>/answers.jsonl   # step 2: score them
```

- Step 1 runs `agent.run()` exactly as the app does, but stubs chat saving and the audit log, so **nothing is written to the database**. It records each answer and the passages the answer model received. Select questions by id (`R01 R05`) or with `--limit`.
- Step 2 uses the app's own LLM client as the judge (`nyaya/llm.py`: identity numbers masked, unsupported settings such as `temperature` dropped automatically) and the app's local embedding model. Default judge: `FAST_LLM_MODEL`; override with `--model`.
- Output: `answers.jsonl`, `ragas_scores.json` and `ragas_report.md` in the run folder. `eval/runs/` is git-ignored.

**Cost:** about ₹0.17 per answer on gpt-6-luna, plus roughly 10–15 judge calls per answer. Run small sets.

### Question set

`eval/questions.json` holds 12 synthetic general-law questions (statute lookup, old/new code mapping, procedure, constitutional, family, consumer, limitation, case law, and one in Hindi). Each has an optional `reference`: an expected answer **written or checked by a lawyer**. When every question has one, context recall is scored too. Never add client material.

`eval/questions_complex.json` holds 6 questions that trigger the step-by-step research (`nyaya/react.py`); the 12 above never do. To compare it on and off:

```
python eval/collect_answers.py --questions questions_complex.json
python eval/collect_answers.py --questions questions_complex.json --no-react
```

`eval/questions_everyday.json` holds 20 everyday questions (8 English, 6 Hindi, 6 Marathi) with the provisions and points a good answer needs, each provision checked against the Act in the library. In two of them (E08, E15) the law is not in the library, so a good answer says so. Not reviewed by a lawyer; the review list is [EVERYDAY_QUESTIONS.md](EVERYDAY_QUESTIONS.md). `eval/questions_everyday_2.json` holds 18 more on other topics (6 in each language), written before the search was changed on 28 December.

### Step-by-step research on and off (25 December 2026)

6 complex questions, each answered twice. Scores without the verification tables the app adds, on the 5 questions both could answer. "Key points" are provisions and rules a full answer needs, found by a text search and not reviewed by a lawyer.

| | Off | On |
|---|---|---|
| Key points covered | 28 of 48 | 43 of 48 |
| faithfulness | 0.87 | 0.86 |
| answer_relevancy | 0.61 | 0.85 |
| context_precision (no ref.) | 0.68 | 0.84 |
| Average time per answer | 22 s | 28 s |

### General questions (22 to 28 December 2026)

The 12 questions in `questions.json`; 10 scored (R11 and T03 are answered from the limitation table or by a question back, without passages). Judge gpt-6-luna. Faithfulness is scored without the verification table the app adds under an answer; the other two on the full answer.

| Metric | 22 December | 25 December | 27 December | 28 December |
|---|---|---|---|---|
| faithfulness | 0.82 | 0.81 | 0.80 | 0.88 |
| answer_relevancy | 0.73 | 0.79 | 0.82 | 0.80 |
| context_precision (no ref.) | 0.86 | 0.82 | 0.73 | 0.85 |
| Passed the app's own citation check | not compared | 8 of 10 | 10 of 10 | 8 of 10 |

**28 December.** The claims the judge had rejected in the four weakest answers (R05, R09, C01, M02) were read one by one. Most were not wrong law: advice, the user's own facts, and text the app adds. Three causes in the app were fixed:

- The search always filled its places, even with passages far below the best one. Those are now left out; a cited section always stays.
- Answers said the sources did not show whether the old or the new criminal code applies. The repeal and savings section of the new code is now among the sources when both codes are.
- Answers could say "the sources do not explain the procedure" when they covered part of it. The instructions now ask for exactly what is missing.

The table uses the same method as before. Two things in that method count against the app unfairly: the judge was not shown the "central law" label the model sees, and the judgments table the app adds was scored as part of the answer. With both corrected, faithfulness is 0.90, against 0.86 for the 27 December answers scored the same way. `collect_answers.py` now records the label, so later faithfulness scores will include that correction.

Limits: one run, 10 questions, and the fixes were guided by four of them. The passage cut was also checked on 14 other questions, where it removed only off-topic passages. The app's citation check flagged R04 and R05 in this run. Asked three more times each, R05 passed every time and R04 twice; the third R04 answer wrote "may" where the section says "shall". R07 still ranks other marriage laws beside the Hindu Marriage Act.

**27 December**, after the everyday-question search, the verification-table fixes and the 92 sections added to the library: faithfulness and relevancy are level. Context precision is lower. It rewards putting the most useful passage first, and a second scoring of the same passages gave 0.78. The largest drop is R03 ("Which BNS section replaced IPC Section 420?"): section 420 of the IPC now ranks above section 318 of the BNS, and the answer, section 318(4), is still right. The extra passages are something to watch in the next run. This run left out two parts of the `pyarrow` library that Windows Application Control blocked; the scoring does not use them.

**22 to 25 December:** the difference is within the judge's variation: the same passages scored 0.82 and 0.77 for context precision in two runs on one day, and the rise in relevancy comes from one Hindi question that had scored 0. None of these questions triggers the step-by-step research.

### Everyday questions (28 December 2026)

First run of the 20 questions in `questions_everyday.json`, before any fix guided by them. **The app is much weaker here than on the general questions.**

| Result | Questions |
|---|---|
| Full answer (for E08 and E15: says correctly that the law is not in the library) | 5 of 20: E08, E10, E11, E15, E19 |
| Partly answered | 8 of 20: E04, E05, E06, E07, E12, E13, E17, E18 |
| Answered, but without the law that decides it | 1 of 20: E03 |
| Declined, although the law is in the library | 6 of 20: E01, E02, E09, E14, E16, E20 |
| Expected provisions among the sources | 13 of 38 |

The grouping comes from reading each answer against its key points; no lawyer checked it. The refusals are two in each language, so the language is not the cause.

| Judge's score, 14 answered questions | Mean |
|---|---|
| faithfulness | 0.82 |
| answer_relevancy | 0.62 |
| context_precision (no ref.) | 0.88 |
| Passed the app's own citation check | 13 of 14 |

These scores leave out the six refusals. Most claims rejected for faithfulness are advice or the user's own facts, not wrong law. Relevancy is 0 for three answers that say the sources do not settle the question; for E08 and E15 that was the right answer. (E15 changed on 1 January 2027: the Maharashtra Rent Control Act was added to the library, so a good answer now names its Sections 15 and 16. The scores above are from before that.) Judge gpt-6-luna; faithfulness without the tables the app adds.

**Why sections are missed.** A free local trace of the search (with the planner's wording for the refusals and the English meaning for the rest) showed three causes:

- The search by meaning finds the section near the top, but it is dropped when the result lists are combined, before the final ranking (E02 section 18 was 2nd, E20 section 149 was 1st).
- The right section is ranked, but the ranking model scores everyday wording below the limit for answering, so the app declines (E09, E16).
- Everyday words do not lead to the legal term (E06 "RTI", E13 "free lawyer", E14 "will not registered").

**After the change (28 December).** Two things were added:

- **The Act's contents list** (`nyaya/contents.py`). The planner names up to three Acts likely to govern the question. For those in the library, the model picks up to six sections from the list of sections. It can only pick from the list, and the text of the sections goes through the same checks as any source. It runs beside the search, and not when the user names a section, for drafts, or in a search of case papers only. Old labour Acts lead to the Labour Code that replaced them.
- **Guaranteed places.** The six best statutory passages by meaning always reach the final ranking.

| | 20 questions, before | 20 questions, after | 18 fresh questions, after |
|---|---|---|---|
| Answered | 14 | 19 (E08, whose law is not in the library, is declined) | 18 |
| Expected provisions among the sources | 13 of 38 | 33 of 38 | 23 of 26 |
| Passed the app's own citation check | 13 of 14 | 15 of 19 | 13 of 18 |

More answers are flagged than before. Checked a second time, 4 of the 9 flagged answers passed; the other five had wording slips, such as "up to ₹5,000" where the section says "five thousand rupees". The fresh questions guided two repairs while the step was built: section numbers as labels, and Limitation Act articles in the lists. So they are not a fully independent test. All 18 earlier questions are still answered; one (R05) was flagged. The judge's scores have not been repeated after this change. Still missed: E04 section 164, E05 BNS section 75, E12 Article 65, E16 section 2, E17 section 18A, F08 Article 22, F16 sections 59 and 65. Sections 18 and 19 of the SC/ST (Prevention of Atrocities) Act were also not separate sections in the library (see below).

**Exact wording and corrections (28 December).** The same 38 questions were answered twice more:

| 38 questions | Before | With the wording rule | With the rule and corrections |
|---|---|---|---|
| Passed the app's own citation check | 28 | 27 | 34 |
| Flagged | 9 | 10 | 4 |
| Declined | 1 (E08) | 1 (E08) | 0 |
| Expected provisions among the sources | 56 of 64 | 58 of 64 | 59 of 64 |

- **The wording rule** asks the model to keep the force of the statute's words. It fixed the slips it was written for (a fixed fine called "up to", "public place" for "public view"), but new small slips took their place, so the number of flags did not fall.
- **Corrections.** When the check and its second look agree that a statement is wrong, the model rewrites only that sentence from the source. Code limits the edit: one line, no new source number, no lost citation or heading, no provision that is not in the sources. The new wording is then checked. If anything fails, the answer stays as it was, with its warning. 5 of the 38 answers were corrected this way. The user sees how many statements were corrected.
- E08 is now answered by saying that the sources give no reporting deadline or refund rule.
- Limits: one run of each kind; answers differ from run to run; the check that accepts a correction uses the same model that wrote the answer. A correction adds a few more model calls to that answer.

The text cleaner had deleted three real headings as footnotes, because they open with "Section 438 of the Code …": sections 18 and 19 of the SC/ST Act and section 19 of the Probation of Offenders Act. The cleaner is fixed, and `scripts/reindex_acts.py` adds the three sections to an existing library.

### Validation run (26 November 2026)

| Metric | Mean |
|---|---|
| faithfulness | 0.867 |
| answer_relevancy | 0.844 |
| context precision (no reference) | 0.85 |

Two questions (R01 Section 138 NI Act, R02 punishment for murder under BNS); answer model and judge gpt-6-luna. Both answers also passed the app's own citation check. This run proves the pipeline works; it is too small to be a benchmark. A run with lawyer-written references is the next step.

## 2. Answer feedback (👍 / 👎)

Under every research answer: **Was this answer helpful?** 👍 / 👎. After 👎 the person can pick a reason (wrong law or section, citation does not support it, incomplete, not what I asked, language or wording, something else) and add an optional comment (up to 500 characters, no client details).

- `PUT /api/chats/{chat_id}/messages/{message_id}/feedback` with `{rating: "up" | "down" | "none", reason, comment}`. Only the owner of the conversation can rate, only assistant messages, 60 requests per minute. `"none"` withdraws the rating; clicking the same thumb again does that.
- Stored in `answer_feedback` (one row per message and person; Supabase migration `20261126000014_answer_feedback.sql`, local SQLite migration 7, schema version 9) with row-level security: each person reads and changes only their own ratings.
- The audit log records `ai.feedback` with the rating and reason, **never the comment**.
- `GET /api/admin/feedback?days=30` (permission `audit.read`) returns counts for the administrator's own organisation: 👍, 👎, and 👎 by reason. Comments are not included. Shown in Administration → **Answer quality**.

Use the 👎 reasons to choose which questions to add to the RAGAS set: a cluster of "citation does not support it" points to the citation audit, "not what I asked" to query planning, "incomplete" to retrieval depth.

Tests: `tests/test_feedback.py`.
