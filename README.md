# Language Conversation Coach

A command-line language-conversation coach for practicing English and Japanese. The learner role-plays realistic scenarios (such as checking in at an airport or negotiating with a landlord) against a locally-run Large Language Model.

On each turn, three internal roles process the interaction: an **Actor** that plays the NPC in character, a **Coach** that provides grammar and phrasing feedback on the learner's English, and a **Judge** that evaluates whether the learner accomplished the task's goal. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#2-pipeline) §2 for details on the execution pipeline.

> [!IMPORTANT]
> **Hardware Requirement: Apple Silicon Mac (M-Series)**  
> This application uses [MLX](https://github.com/ml-explore/mlx) for local model inference, which is Apple-Silicon-only. It was developed and tested on an Apple Silicon Mac with 16 GB RAM. On a 16 GB machine, ensure only one inference process runs at a time.

---

## Architecture at a glance

A one-minute map from what this codebase does to the names the field already
has for it. The standard term is not a rebrand — each row only claims it where
the code actually does the thing; the project's own reasoning, which is often
the more specific and more interesting part, stays in [ARCHITECTURE.md](docs/ARCHITECTURE.md).

| This project | Standard term | What it means here |
|---|---|---|
| 10 suites in [`dev/evals/`](dev/evals), scored against [`dev/fixtures/eval_baselines.json`](dev/fixtures/eval_baselines.json) by [`dev/check_evals.sh`](dev/check_evals.sh) | Offline evaluation suite, run as a regression gate | A fixed labelled case set per suite; a suite scoring below its floor fails the gate. Nine suites are gated this way; the tenth, `eval_rawactor.py`, is a deliberately ungated diagnostic (see [ARCHITECTURE.md §6](docs/ARCHITECTURE.md#6-quality-tooling)). |
| `app/coach/nets/*`, `validate()`, and the retry → repair → salvage → fallback chain in [`app/llm/actor.py`](app/llm/actor.py) | Deterministic guardrails and output validation, with graded fallback | Rule-based checks that run on model output, not instead of it. A real model correction always outranks a net; the actor degrades through named stages rather than failing outright. |
| [`app/judge.py`](app/judge.py) | LLM-as-a-judge, with error-shape gating | Two deterministic checks run first; the model is the fallback. The eval gate tracks false negatives and false positives as separate counts, not just accuracy, because the two failures are not equally bad here. |
| 4-bit `Qwen2.5-7B-Instruct` on MLX; prompt cache in [`app/llm/client.py`](app/llm/client.py) | On-device quantised inference, with prompt-cache (KV-cache) reuse | Inference runs on the Mac's own GPU, no network call. Each of the three model roles keeps its own KV cache, so a repeated prompt prefix is not re-processed from scratch on the next turn. |
| `stream_actor` in [`app/llm/actor.py`](app/llm/actor.py), printed by [`app/cli/game.py`](app/cli/game.py) | Token/sentence streaming | The actor's reply reaches the terminal sentence by sentence as each one passes validation, rather than after the whole turn. |
| [`app/retrieval.py`](app/retrieval.py) + `vocab_log.embedding` + `db.due_words_for` | Semantic retrieval / embedding-based ranking | RAG-style retrieval, but over the learner's own vocabulary history rather than documents: the scenario being entered becomes the query, past taught words become the corpus. The vectors live in PostgreSQL's pgvector column beside each word, and the ranking is one `ORDER BY embedding <=> query` in SQL — no separate vector service; the module docstring explains why. |
| [`dev/evals/fhalf.py`](dev/evals/fhalf.py) | F0.5, the GEC field's precision-weighted metric | Weights precision twice recall, because a learner told their correct sentence is wrong loses more than one told nothing — see the module docstring for how this project's TP/FN/FP counting differs from ERRANT's. |
| [`dev/tools/probe_jfleg.py`](dev/tools/probe_jfleg.py) | Evaluation against an external public benchmark (JFLEG) | Scores the coach against 1,501 sentences it was never tuned on (Napoles et al., EACL 2017), as a check against every other suite being written, and possibly overfit, in-house. Not vendored (CC BY-NC-SA 4.0); downloaded to a scratch directory at run time. |

---

## Installation

Requirements: **Python >= 3.11** (developed on Python 3.11). Python 3.9 reached
end of life in October 2025, and the embedding model used for retrieval needs
3.10 or newer.

1. **Install PostgreSQL 18 with pgvector** (the app's database):

   ```bash
   brew install postgresql@18 pgvector
   brew services start postgresql@18
   export PATH="$(brew --prefix postgresql@18)/bin:$PATH"   # postgresql@18 is keg-only
   createdb language_coach          # the app's data
   createdb language_coach_test     # what the test suite uses
   ```

   Homebrew's pgvector 0.8.7 is built only for PostgreSQL 18 and 19. An
   existing install on postgresql@17 keeps working on pgvector 0.8.6, but
   `brew upgrade pgvector` breaks it: dump the data and move to @18 first.

   The app connects through `$LANGUAGE_COACH_DSN` (default
   `dbname=language_coach`) and creates its tables on first use. No Homebrew
   PostgreSQL? `docker compose up -d` runs one on port 5433 instead (see
   `docker-compose.yml` for the DSN).

2. **Create and activate a Python virtual environment:**

   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install the app:**

   ```bash
   ./setup.sh
   ```

   *(`setup.sh` runs `pip install -e .` — the runtime dependencies in `pyproject.toml`: `mlx-lm` 0.29.1, `psycopg` and OpenTelemetry.)*

4. **(Optional) Install development and testing dependencies:**

   ```bash
   pip install -e ".[dev]"
   ```

5. **(Optional) Install the retrieval extra for semantic vocabulary selection:**

   ```bash
   pip install -e ".[retrieval]"
   ```

   Optional on purpose. Without it, [`app/retrieval.py`](app/retrieval.py) falls
   back to least-recently-seen vocabulary selection, which is what the app did
   before retrieval existed; nothing breaks and no session is lost.

---

## Running the App

```bash
make run                                  # or: python3 main.py
make run ARGS="--lang Japanese --tasks 5" # skip the language question; 1-20 tasks
make run ARGS="--seed 2"                  # offer the composed scene seed 2 names
LANGUAGE_COACH_COMPOSE=0 make run         # the random offer is the legacy scenario (composed by default)
make stats ARGS="--lang Japanese"         # progress report, no model loaded
```

The app asks for a language, then what to do: **roleplay a scenario** (one is
offered from the ones you have played least; say `n` to list, search or type
`all`), **practise your mistakes** (a short session built from the coach's
corrections), or **explain a topic** to a listener who asks back. In a
session, type `skip` to move past a task and `quit` (or Ctrl-D) to end it;
either way the session is saved and the summary shown. A correction must be
retyped before the conversation moves on.

The terminal is the only front end. A browser front end (React + FastAPI)
existed from 2026-09-26 to 2026-10-21 and was removed to put the work back on
the model — see [ADR-006](docs/ADRs/ADR-006-back-to-the-cli.md); it is in the
git history (`2df28e9`) if it is ever wanted back.

### First-Run Expectations
On its initial run, the application automatically downloads the model ([`mlx-community/Qwen2.5-7B-Instruct-4bit`](https://huggingface.co/mlx-community/Qwen2.5-7B-Instruct-4bit), approximately 4 GB) into `~/.cache/huggingface/hub/`. Once downloaded, `main.py` sets `HF_HUB_OFFLINE=1` automatically on subsequent runs so the app operates entirely offline without network requests.

---

## Session Data & Storage

Everything — sessions, task results, vocabulary (with pgvector embeddings for
retrieval) and the coach's corrections — is stored in PostgreSQL, in the
`coach` schema of the database `$LANGUAGE_COACH_DSN` points at (default
`dbname=language_coach`). See [`app/db/`](app/db/).

### Tracing (OpenTelemetry)

The CLI traces every learner turn — one `turn` span with a child per step
(`judge`, `actor`, `coach`) and an `llm.generate` span per model call — and
stores the spans in the `spans` table. `make stats` ends with each step's
p50/p95 over the last 30 days (`analytics.performance()` in
[`app/db/analytics.py`](app/db/analytics.py)), against the roadmap target of a
turn under 8 s at p50 (#43).

Measured over every span recorded so far (619, 2026-09-27 to 2026-10-10, on
the then web front end — the turn underneath was the same judge → actor →
coach), the target is missed by a wide margin:

| step | n | p50 | p95 |
| :--- | ---: | ---: | ---: |
| turn | 69 | 20.1 s | 39.6 s |
| judge | 68 | 6.5 s | 16.6 s |
| actor | 68 | 6.9 s | 13.9 s |
| coach | 69 | 1.8 s | 24.9 s |
| greeting | 31 | 9.8 s | 29.7 s |
| llm.generate | 305 | 4.3 s | 12.5 s |

For a repeatable number, `dev/tools/probe_turn_latency.py` plays one pinned
English and one Japanese session (18 learner turns) through the real turn
code and model and prints each stage's p50/p95, time to the NPC's first
sentence, and the prompt tokens the turn itself had to process. On the M5
(16 GB), two runs each, 5 s of learner think time between messages:

| step | before (`7b4f069`) p50 / p95 | after p50 / p95 |
| :--- | ---: | ---: |
| turn | 9.6 s / 14.9 s | 6.0 s / 12.7 s |
| first NPC sentence | 3.8 s / 5.5 s | 2.1 s / 4.8 s |
| judge | 1.5 s / 4.2 s | 1.4 s / 3.8 s |
| actor | 3.5 s / 7.8 s | 2.6 s / 4.8 s |
| coach | 2.5 s / 9.2 s | 1.4 s / 7.5 s |
| prompt tokens processed in the turn | 1,944 / 5,851 | 929 / 3,313 |

What changed: the known part of the next turn's prompts is run into the
prompt caches while the learner types (`client.prefill`), including the
NPC's prompt for the task after this one, and the coach's passes are decoded
as one batch (`client._llm_chat_many`). The judge is now the largest fixed
cost: its prompt puts the conversation before the rules, so nothing of it
can be cached (OPEN-53).

To also send the traces to Jaeger, Grafana Tempo or any OTLP backend:

```bash
pip install opentelemetry-exporter-otlp
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 make run
```

Moving from the SQLite version (before 2026-09-27)? Import your history once:

```bash
python -m app.db.import_sqlite          # reads ~/.language-coach/sessions.db
```

The SQLite file is only read, and importing twice is refused.

---

## Content

The application includes 80 built-in scenarios with 69 tasks per scenario (5,520 total tasks), stored as one JSON file per scenario in [`app/scenarios/data/`](app/scenarios/data/) and loaded by [`app/scenarios/builtins.py`](app/scenarios/builtins.py).

---

## Debugging

To view per-attempt diagnostics and force error handlers to re-raise exceptions instead of displaying user-friendly error messages, set `DEBUG=1`:

```bash
DEBUG=1 python3 main.py
```

---

## Quality Tooling & Testing

The repository contains quality tools and evaluation scripts for content verification and test suites.

### Test Suite & Makefile

- **Run all local CI checks:** `make check` (`dev/check_all.sh`, exactly what CI runs)
- **Run unit tests:**
  ```bash
  make test
  # or directly:
  ./venv/bin/pytest
  ```
- **Automated AI playtester:**
  ```bash
  make playtest
  ```
  Required before merging any change under `app/scenarios/data/` — it is the
  acceptance gate from `docs/ADRs/ADR-003`, confirming a simulated learner can still
  reach each task goal. It drives the 7B model through multi-turn dialogue, so
  it costs minutes per scenario and is deliberately not part of `make check` or
  CI; it is a checklist item people run, not machinery. Note that
  `dev/playtest/playtest_sample.py` resumes from its `--out` file, so use a fresh
  path when verifying a change or you will replay old numbers without touching
  the model.
- **Run the LLM-graded gate (offline evaluation suite, run as a regression
  gate — compares every suite to its baseline):**
  ```bash
  make check-evals            # every suite
  make check-evals SUITES=coach   # one at a time
  ```
  Needs MLX and a loaded 7B, and takes minutes, which is why it is not part of
  `make check` or CI (OPEN-08). `make eval` is an alias for it. A suite scoring
  below its floor in `dev/fixtures/eval_baselines.json` fails the gate; when a
  change legitimately moves a number, re-measure and edit that file in the same
  commit.

### Structural & Content Quality Scripts

- **Check structural task depth across scenarios:**
  ```bash
  python3 dev/checks/check_task_depth.py 1-80 --expect-total=5520
  ```
  *(All 80 scenarios pass. The check also prints a non-fatal warning listing goals that are duplicated across scenarios — mostly shared greeting/farewell boilerplate.)*

- **Check scenario structural parity against flagship reference standards:**
  ```bash
  python3 dev/checks/check_scenario_parity.py 1-80
  ```

- **Check content coherence:**
  ```bash
  python3 dev/checks/check_content_coherence.py
  ```
  *(Verifies topic relevance, detects duplicate/trivial vocabulary, flags near-duplicate goals, and checks goal/`done_when` alignment.)*

- **LLM Role Evaluation Scripts (slow, requires model inference):**
  ```bash
  make check-evals          # all gated suites, scored against dev/fixtures/eval_baselines.json
  make check-evals SUITES=coach   # or gate one at a time
  ```
  Ten suites live in `dev/evals/`. Nine are gated by default —
  `eval_coach.py`, `eval_judge.py`, `eval_actor.py`, `eval_moods.py`,
  `eval_coachreason.py`, `eval_coachrecall.py`, `eval_explain.py`,
  `eval_jarecall.py`, `eval_jalength.py` — each scored against its floor in
  `dev/fixtures/eval_baselines.json`. The tenth, `eval_rawactor.py`, scores the
  actor's first generation with no retry/salvage/fallback and has no floor on
  purpose (the sample size is too small to gate on without the floor tripping
  on noise); it is a diagnostic, run by name, not part of the default set. All
  ten are deliberately kept out of `check_all.sh` and CI: each needs the 7B
  loaded and together they take minutes.

---

## Project Layout

Opening the folder shows far more than the project. **Six directories are the
project; the rest is tooling output you can ignore.**

### The project

Three directories, split by who uses them.

| | |
|---|---|
| [`app/`](app) | the code that runs — see the table below |
| [`dev/`](dev) | everything used to maintain it: [`tests/`](dev/tests), [`checks/`](dev/checks) (fast, deterministic), [`evals/`](dev/evals) (LLM-graded, slow), [`fixtures/`](dev/fixtures) (labelled rulers and score floors), [`playtest/`](dev/playtest), [`tools/`](dev/tools), [`archive/`](dev/archive) (one-offs that already ran) |
| [`docs/`](docs) | [`ARCHITECTURE.md`](docs/ARCHITECTURE.md) how it works and why, [`BACKLOG.md`](docs/BACKLOG.md) what is known to be wrong and what was already measured, plus [`ADRs/`](docs/ADRs), [`bug_reports/`](docs/bug_reports), [`diagrams/`](docs/diagrams) |

Plus four files at the root: [`main.py`](main.py) (starts the CLI),
[`Makefile`](Makefile) (`make run`, `make check`, `make playtest`),
`pyproject.toml` and `setup.sh`.

### Inside `app/`

| | |
|---|---|
| [`app/llm/`](app/llm) | everything that talks to the model: `client.py` (loading, prompt cache, one call), `guards.py` (script and question checks), `actor.py` (the NPC), `vocab.py`, `translate.py` |
| [`app/coach/`](app/coach) | grammar feedback: `prompt.py`, `filters.py`, `verdict.py`, `pipeline.py`, and `nets/` — one file per class of error the model misses |
| [`app/judge.py`](app/judge.py) | did the learner complete the task? Deterministic first, LLM as fallback |
| [`app/cli/`](app/cli/) | the front end: `game.py` the session loop and what it prints, `turns.py` every model call, `state.py` a session's state and how one starts, `menus.py` the choosers and `--stats` |
| [`app/vocab_card/`](app/vocab_card/) | reading the NPC's vocabulary card and deciding whether to show it |
| [`app/db/analytics.py`](app/db/analytics.py) | the trends half of `--stats` in SQL: weekly activity, hardest scenarios, per-step p50/p95 |
| [`app/telemetry.py`](app/telemetry.py) | OpenTelemetry tracing: spans to PostgreSQL, optionally to OTLP |
| [`app/explain.py`](app/explain.py) | explain mode: the learner explains, a listener asks back |
| [`app/session.py`](app/session.py) [`app/db/`](app/db/) [`app/i18n.py`](app/i18n.py) | session state, PostgreSQL, and every visible string in both languages |
| [`app/retrieval.py`](app/retrieval.py) | semantic retrieval over the learner's own taught vocabulary — embeds the scenario being entered, ranks due words by cosine similarity to it. Optional: falls back to least-recently-seen without `mlx-embeddings` installed |
| [`app/scenarios/`](app/scenarios) | the 80-scenario catalogue and its loader |

### Safe to ignore, and safe to delete

None of these are in git; every one is regenerated on demand.

| | |
|---|---|
| `venv/` | the Python environment. Large, necessary, never edited by hand |
| `.git/` | git's own storage |
| `.pytest_cache/` `.coverage` `.eval_logs/` `*.egg-info/` | rebuilt by `make check` |
| `docs/diagrams/*.visual-check.*` `*.delta.*` | by-products of the diagram tool |
| `scratch/` | throwaway probe scripts from past sessions |

