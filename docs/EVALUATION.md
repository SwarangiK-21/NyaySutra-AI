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

`eval/questions_everyday.json` holds 20 everyday questions (8 English, 6 Hindi, 6 Marathi) with the provisions and points a good answer needs, each provision checked against the Act in the library. In two of them (E08, E15) the law is not in the library, so a good answer says so. Not run yet and not reviewed by a lawyer; the review list is [EVERYDAY_QUESTIONS.md](EVERYDAY_QUESTIONS.md).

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
