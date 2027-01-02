# Architecture — Language Conversation Coach

Owned by `architect_agent`. Other agents read this; only `architect_agent`
writes it. Keep it describing what's true of the *committed* codebase —
don't let this drift into aspirational documentation.

## 1. Purpose
A local app that role-plays scenario-based conversations (coffee shop,
pharmacy, job interview, ...) with a learner practicing a target language,
gives grammar feedback per turn, and grades whether the learner accomplished
each scenario's task objectives.

It has **one front end, the terminal**: `app/cli/` (§5). A browser front end
existed from 2026-09-26 to 2026-10-21 and was removed to focus on the model
(ADR-006; last commit with it `2df28e9`). Everything below the front end —
`session`, `llm`, `coach`, `judge`, `db`, `i18n` — knows nothing about it, and
the eval harnesses drive those modules directly.

## 2. Pipeline
```
learner input
     │
     ▼
┌─────────┐   scene/task setup    ┌──────────┐
│  actor   │◄──────────────────── │   task    │  (app/scenarios/*)
│ (NPC)    │   greeting/reply      │  state    │
└────┬─────┘                      └──────────┘
     │ NPC reply
     ▼
┌─────────┐                    ┌──────────┐
│  coach   │  grammar feedback  │  judge    │  task-completion verdict
│          │  on learner input  │           │  (deterministic → LLM fallback)
└─────────┘                    └──────────┘
     │                              │
     └──────────────┬───────────────┘
                     ▼
              app/cli/ orchestrates the turn loop and
              delivers actor reply + coach feedback + task status
```

Three independent LLM calls per learner turn: **actor** (NPC dialogue),
**coach** (grammar feedback on the learner's message), **judge**
(task-completion check). All three hit the same local MLX model instance
through `app/llm.py:_llm_chat`, serialized by `_llm_lock`.

**They run judge → actor → coach, and the order is load-bearing in both
directions.** The judge must come first because what the actor is told
depends on its verdict: a completed task advances the index that picks the
premise the NPC says next, or the wrap-up prompt on the final one. The coach must come last
because it has no such dependency, and running it first meant the learner
watched a spinner through the whole turn before any dialogue appeared —
measured at 7.7-9.1s of silence out of a 9-11s turn (`7e312f0`).

**In English, a plain check decides what is wrong** (`app/coach/check.py`, issue
#88). Each sentence is sent to the 7B with one instruction — repeat it with only
its mistakes fixed — and the difference between the two is read as ❌ → ✅
bullets quoting the learner's words; a sentence repeated unchanged is correct.
`COACH_SYS` asked one reply for a verdict, bullets, reasons and polish, and on
whole turns it hid real errors under Level up and drilled rewrites of correct
sentences. `COACH_SYS` still runs in English as the situation pass, and
`app/coach/fit.py` keeps only what a grammar check cannot see from it: register
(a bare command, slang to a stranger, stiffness to a friend, judged by the
learner's own words and not by the reason the model gives) and Level up lines
that keep the speaker and most of the words. Reasons are built from the change
where it speaks for itself (an added article, question order) and asked for in a
second short batch otherwise. Three or more errors in a sentence become one
retype. **Japanese keeps the coach prompt and its nets**: the same check fixed 14
of 51 dev errors there and changed 3 of 41 correct sentences. Its turns are now
judged one sentence at a time, because one verdict per turn hid a second error
and a net only overturns a clean verdict.

English turns also run `apply_verbform_net`, which catches three verb-form
shapes the coach prompt would not (OPEN-39): he/she/it + "don't", "did" plus a
past form, and a past-time phrase with a present-tense verb from a closed
list. Like every net here it only overturns a CLEAN verdict, so a real model
correction always wins.

After it, `apply_spelling_net` (OPEN-50) catches a misspelling the coach
called natural: a token that is not a word in SCOWL (size <= 80, the scenario
catalogue, or a regular -s/-ly of a common word) with exactly one common word
one edit away. The word list ships as `app/lexicon/en_words.txt.gz` (shared with the vocabulary-card filter),
rebuilt by `dev/tools/build_en_lexicon.py`; `dev/tools/probe_spelling_jfleg.py`
measures it against JFLEG's native corrections in seconds, with no model.

Two narrower English nets sit beside it. `apply_plural_net` catches a number
word before a singular noun that ends its phrase ("two latte please") — number
WORDS only and phrase-final only, because "two major reasons" has the same
shape without a POS tagger. `apply_ditransitive_net` catches "explain/suggest
me" and "say me". Each is pinned by a test that it never fires on the scenario
catalogue.

Before any net, `filter_coach_output` drops a bullet that rewrites rather than
corrects (`_introduces_new_content`, with an irregular-form table so "paid" ->
"pay" is not a rewrite), and demotes to Level up a politeness bullet on an
acceptable English request — only when stripping politeness words leaves both
sides identical, so "explain me" -> "explain to me" stays a correction whatever
its reason says.

An earlier plain call — a second opinion asking the model whether the
sentence is correct — was built and measured against that net, and **rejected
despite scoring higher**: 58/60 against 50/60 on the recall probe. Asked
plainly about a short reply, the model rewrites style and sometimes breaks it,
turning "Yes," into "Sure," and "No problem." into "No problems.", which is
worse English than the learner wrote. The recall probe's clean arm was eight
full sentences and did not contain that shape. The coach suite did, and caught
it as case 72 falling 5/5 to 0/5. The lesson lives in the net's
must-stay-quiet fixtures now. The check above was tried on that shape before it
shipped: 90 short and casual replies ("Yes, please.", "No problem.", "Wanna grab
a bite?"), 1 changed ("Me and my wife are…"). "Yes," → "Sure," cannot return,
since a word the learner did not use is dropped by `_introduces_new_content`.

The judge is a three-stage chain dispatched by `evaluate_task`, cheapest first:
`judge_deterministic` (regex/stem match) → `judge_identifier_readback` (the goal
is to read back an identifier the NPC gave, so the real one must appear) →
`judge_llm` (LLM-graded fallback — the field calls this pattern **LLM-as-a-judge**,
here reached only after two deterministic stages fail to decide). `judge_llm`
re-checks a NO against the learner's sentence alone and lets a context-free YES
overturn it, except on multi-clause goals. A NO on a multi-clause goal ("explained
X AND asked for Y") is instead re-checked with each clause creditable to any
message since the task began (`_met_across_turns`, #88), so a half given a turn
earlier still counts: the model must point to the learner's sentence that meets
the clause and the usual judge must agree, and the latest message must itself
supply one clause. A drop-in's task does not get this. The eval gate for this file
(`dev/check_evals.sh`, §6) tracks its false-negative and false-positive counts
separately from its score — an accurate term for that is **error-shape
gating**: a steady percentage can hide false negatives growing, and this
project treats a learner told they failed a task they completed as the worst
failure a verdict can produce.

The coach is the LLM call plus deterministic post-LLM nets in
`app/coach/nets/` — for Japanese `apply_particle_net`, `apply_transitivity_net`,
`apply_counter_net`, `apply_conjugation_net`, `apply_register_net`,
`apply_word_order_net`, `apply_collocation_net`, `apply_existence_net`,
`apply_apology_net`, and since issue #40 `apply_ja_verb_net`,
`apply_adjective_form_net`, `apply_marking_net`, `apply_tense_net`,
`apply_giving_net` and `apply_keigo_net`; for English `apply_verbform_net`, `apply_plural_net`,
`apply_ditransitive_net` and `apply_spelling_net` — chained in `coach_feedback`
and each standing down once one has fired. They exist because the 7B model
calls certain errors natural with total consistency — the same cases score 0/5 run after run, which is what makes them
catchable in code at all.

**Every net only ever overturns a CLEAN verdict.** A real correction from the
model always wins, so a net can never override the model's own correction. It
can still fire on correct Japanese the model passed — issue #65 found ten
such shapes (一人で住んでいます, 会議を開きました, 病院で働く友達がいます) — so
every net is pinned by `NETS_MUST_STAY_SILENT` in `dev/tests/test_main.py`,
and a pattern stays silent wherever it cannot tell. That
invariant is load-bearing and constrains what a net can fix: where the model
returns a confidently *wrong* correction, every net stands down by design, and
the fix has to be made in `COACH_SYS` instead. Two such prompt fixes are in the
tree, and both work by the same indirect route — they stop the model producing
a wrong correction, the verdict comes back clean, and the net that already
exists then fires on it. The nets plus `filter_coach_output` are what a reader
coming from elsewhere would call **deterministic guardrails on model output**:
rule-based, run after generation, and — per the invariant above — permitted
only to add a correction, never to remove or override one the model made.

**One deliberate exception (issue #40).** The six nets added for the held-out
learner eval (`dev/evals/eval_jalearner.py`) are *authoritative*
(`_AUTHORITATIVE_NETS` in `app/coach/pipeline.py`): when one fires on the
learner's sentence and the model has a bullet quoting overlapping words, the
net's bullet replaces it; otherwise the net's bullet is appended. Each covers
fixed morphology with one right answer, and the eval showed the model's
"fix" of those words was itself wrong (私はも学生です → 私はもともと学生です).
A net that does not fire changes nothing, so the clean arm is protected
exactly as before — by `NETS_MUST_STAY_SILENT`.

The actor has **two** output paths and they are not interchangeable:
`call_actor` assembles a whole turn and validates it, retrying up to 3× then
salvaging then falling back; `stream_actor` emits sentence-by-sentence and is
the path the learner actually reads. Both dispatch to the single per-sentence
rule set in `sentence_rejection_reason` — they each carried their own copy
until 2026-09-05, and the copies had silently diverged. Named as a pattern,
`validate()` plus that retry → repair → salvage → fallback sequence is
**graded output validation with fallback**: each stage is strictly cheaper and
less faithful to the model's own words than the one before it, and
`call_actor` is guaranteed to return something that passes `validate()` even
when every stage before the fallback line fails.

An English turn `call_actor` accepts with no vocabulary card, or one the card filter
would drop (`app/vocab_card.card_rejected`, scenario rule aside), gets one
more, short call asking for the card alone on a word the quoted dialogue
says; the dialogue is kept and the new card is used only if it passes the
same filter. `stream_actor` does not do this: mid-conversation turns rarely
pick the venue, and its card arrives after the speech is already shown.

**The Japanese card is written apart from the turn** (`app/vocab_card/japanese.py`,
#61). The 7B's own Japanese cards, read by hand, were bad three times in four:
everyday words, pieces of sentences, definitions in Chinese or English,
circular or wrong ones. So once the NPC's line is on screen, `pick_word`
chooses a word from it in code — in the dictionary, harder than JLPT N3, no
name or venue, not taught yet this session — and `write_card` asks the model
for that one word's meaning and an example sentence in a short Japanese prompt
of its own. `japanese_card_rejected` then drops a card that is circular, not
all in Japanese, or whose example does not use the word. No worthwhile word, no
card. The actor's prompt still asks for the block, so its dialogue is unchanged,
but `stream_actor(stop_at_card=True)` ends the generation where the block
starts, which pays for most of the extra call. Dictionary and levels are
`app/lexicon/ja_words.txt.gz` (JMdict and the JLPT lists, CC BY-SA, see
`JMDICT-COPYRIGHT`), rebuilt by `dev/tools/build_ja_lexicon.py`;
`dev/tools/probe_card_quality.py` collects shown cards for reading.

### Explain mode

A second thing to do, beside the roleplay scenarios: the learner explains
something and someone listens. `app/explain.py` plus `app/explain_topics.json`
(10 topics x 5 points, authored in both languages).

It shares everything below the front end — same session object, same drill,
same coach, same summary, same events. Three differences:

- **The listener's verdict replaces the task judge.** Deciding whether the
  point landed IS the grading, so a turn costs TWO model calls, not three.
- **The opening costs no model call at all.** There is nothing to react to yet
  and the topic is authored text, so the learner sees the screen immediately
  instead of waiting ~10s for small talk.
- **`listen()` fails open.** Given nothing usable it ACCEPTS the point, because
  this mode has no skip: too generous costs one practice opportunity, stuck
  costs the session.

The mechanic is the listener not understanding. A vague point gets a question
about exactly what is missing, and the learner says it again in other words.

**The instruction is authored per language and never translated at runtime**,
and that is measured, not stylistic. With an English instruction over Japanese
content the listener asked back at 5 of 6 already-CLEAR answers — the failure
that makes the mode a nag. With the instruction in Japanese, 2 of 6; English
content with an English instruction, 0 of 6. Splitting the decision into a
separate tiny "YES or NO" call was also tried and is worse in the other
direction: it let 5 of 6 vague answers through, the same shape as the 1.5B
judge that once returned 24/24 false positives.

### Vocabulary retrieval

`app/retrieval.py` picks which previously-taught words the NPC is nudged to
reuse. A word gets logged to `vocab_log` when it is taught and, without this,
never comes back: `times_correct` sits at 0 and the learner meets each word
once. The selection is what a reader coming from elsewhere would call
**semantic retrieval, or embedding-based ranking** — RAG-style, but the corpus
being retrieved over is the learner's own vocabulary history, not documents.
The query is the scenario the learner is entering (place + role + a few
goals); the corpus is that user's due words (`times_correct < 3`); both are
embedded with `intfloat/multilingual-e5-small` (118M params, English and
Japanese in one space) and ranked by cosine similarity, so a word fits the
conversation it gets reintroduced into rather than just being old.

**Deliberately not a vector database.** The corpus is one learner's rows —
hundreds, thousands at the extreme — and a brute-force dot product over that
is microseconds in numpy, so `app/retrieval.py`'s own docstring is explicit
that Pinecone or Weaviate would add a network service and a schema to keep in
sync to answer a query that fits in L2 cache. The vector lives in
`vocab_log.embedding`, a JSON-text column next to the row it belongs to, read
back by `db.due_words_for`.

**Optional by design.** `mlx-embeddings` is an extra package, not a runtime
dependency (see [README.md](../README.md#installation)); without it,
`due_words_for` falls back to least-recently-seen, which is what the app did
before retrieval existed.

## 3. File map
- `main.py` — entrypoint; sets `HF_HUB_OFFLINE=1` only if the model cache directory already exists before importing the app.
- `app/vocab_card/` — parsing the NPC's vocabulary card and deciding whether to show it (`card_rejected`), and writing the Japanese card (`japanese.py`, `write_card`); used by `app/cli/turns.py`, and by `call_actor` to ask for an English card on another word (word tables in `tables.py`).
  A taught word is practised by USING it: after each learner turn, every due word the learner wrote (whole word or regular -s/-ed/-ing in English; as written, 2+ characters, in Japanese) gets one `times_correct`, unless the coach marked that phrase ❌ this turn. Three uses and it leaves the review list. The other is the warm-up quiz before a roleplay (§5), restored 2026-10-23.
- `app/llm/` — lazy model loading (`_ensure_model`), `_llm_chat` (shared MLX chat wrapper), actor system prompts (`ACTOR_SYS`, `GREETING_SYS`), output `sanitize()`, `validate()`, `repair_actor_output()` (over-length truncation), `salvage_actor_output()` (drops closed yes/no questions, re-attaches vocab block), and `call_actor` (guaranteed never to return text that fails `validate()`).
- `app/coach/` — `check.py` (the plain English check, read as a diff), `fit.py` (what the situation pass and Level up may add), the `COACH_SYS` prompt, the optional `COACH_SITUATION` block, `filter_coach_output` post-processing, and the deterministic post-LLM nets that catch Japanese classes the model calls natural.
- `app/judge.py` — `judge_deterministic`, `judge_identifier_readback`, `judge_llm`, and `evaluate_task` (the entry point chaining all three).
- `app/session.py` — builds the actor/greeting system prompts (`build_actor_system_prompt`, `build_greeting_system_prompt`) and produces a turn.
- `app/i18n.py` — UI string table and lookup (`t`), plus `scenario_name`/`scenario_place` translation accessors and `normalize_language`.
- `app/scenarios/models.py` — `Scenario`/`Task` dataclasses.
- `app/scenarios/builtins.py` — a 56-line **loader**: reads `app/scenarios/data/scenario_*.json` into `Scenario`/`Task` objects and exposes `SCENARIOS` (and `scenarios_by_archetype()`, keyed by file stem). The content itself lives in those 80 JSON files (80 scenarios × 69 tasks = 5,520 tasks), not in this module.
- `app/scenarios/parts.py` — loader for the scene-part pools in `app/scenarios/parts/` (archetypes, places, characters, complications and drop-in characters) that composed scenes draw from (ADR-007, `docs/plans/dynamic-scenarios.md`). Seeded by `dev/tools/extract_parts.py`.
- `app/scenarios/compose.py` — `compose(archetype, rng)` draws a place, a character and the complications that place can host, and returns an ordinary `Scenario` (tasks limited to the goals the place fits) plus its `SceneSpec`; `compose_from_spec` rebuilds a scene, falling back to defaults for a vanished part, and `default_spec` is exactly the legacy scenario. A spec may schedule one drop-in (`SceneSpec.dropin = {id, at_task}`, drawn last with probability `DROPIN_PROBABILITY`); `schedule_dropin` inserts its authored task into the drawn session between two phase-2 tasks, and `Session.speaker_at` names the drop-in on that task (the runtime is in §5). `dev/tools/sample_scenes.py` prints draws for eyeballing. Pure. A persona character's `role` carries its name, trait and Japanese register for the actor and greeting prompts; its label goes on `Scenario.speaker`/`speaker_translations` and a plain 'Name, a role' on `Scenario.listener` for the coach's situation line. Served by the CLI's random offer (off with `LANGUAGE_COACH_COMPOSE=0`), and by `--seed N` (§5).
- `app/retrieval.py` — semantic retrieval over the learner's own taught vocabulary: `embed`, `cosine`, `rank_by_similarity`, `scenario_query`; falls back to arrival order (least-recently-seen) with the optional `mlx-embeddings` package absent.
- `app/db/` — PostgreSQL (psycopg 3 + pgvector) session logging, one module per table group (`schema`, `sessions`, `progress`, `vocab`, `mistakes` — which also owns `mistake_reviews`: a mistake class retires from the Practice-your-mistakes redo once used right in `RETIRE_AFTER` = 2 separate review sessions since it was last made, and making it again brings it back, #67); `connection.py` maps each `init_db(path)` to its own schema so tests stay isolated, and `due_words_for` ranks review words by pgvector cosine distance in SQL. Old SQLite files import once via `app.db.import_sqlite` (`~/.language-coach/sessions.db`), including `vocab_log.embedding` and `due_words_for` (the retrieval read path).
- `app/cli/` — the front end (§5): `game.py` (`main()`, the loop, the terminal renderer), `turns.py` (every model call), `state.py` (session state, starting one, skip, drill check), `menus.py` (choosers, `--stats`), `terminal.py` (spinner, quit-aware input). Holds no conversation logic of its own; it drives the `session`/`llm`/`coach`/`judge` modules. Every turn is traced (`app/telemetry.py`, OpenTelemetry): a `turn` span with `judge`/`actor`/`coach` children and an `llm.generate` span per model call, stored in the `spans` table.
- `app/review.py` — "practise your mistakes": turns the learner's own short corrections into a scenario whose tasks the judge decides deterministically.
- `app/explain.py` — explain mode's topics and listener (§2).
- `app/telemetry.py` — OpenTelemetry setup: spans to PostgreSQL (`PostgresSpanExporter`), and to any OTLP backend when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. A no-op until `main()` calls `setup()`.
- `app/db/analytics.py` — the trends half of `--stats` in SQL (generate_series for empty weeks, FILTER aggregates, percentile_cont p50/p95 over the spans); the totals come from `progress.py`.

## 4. Model runtime
Local inference via `mlx-lm` (Apple Silicon), model `mlx-community/Qwen2.5-7B-Instruct-4bit` — **on-device quantised inference**, in the field's term: the 7B model runs 4-bit-quantised entirely on the Mac's own GPU, no network call, no server. The model is loaded lazily on first use via `_ensure_model()` in `app/llm/` using thread-safe double-checked locking, cached for subsequent calls, and on failure raises a `RuntimeError` naming `BASE_MODEL` with the original exception chained. Importing `app.llm` no longer touches the model at all.

**Prompt cache (KV-cache) reuse.** `app/llm/client.py` keeps one MLX prompt
cache per `cache_key` (`actor` for the greeting, `actor_even`/`actor_odd` for
the NPC by task parity, `coach`, `coach_situation`, `judge`, `judge_confirm`), each capped
at `PROMPT_CACHE_MAX_KV_SIZE` tokens. `_prepare_prompt_cache_for_call` finds
the longest common token prefix between the new prompt and what that key
cached last time, trims the cache to that prefix with `trim_prompt_cache`, and
replays only the new suffix — so a call sharing most of its prompt with the
previous one (the same system prompt plus one more turn of history, which is
the common case here) does not re-process tokens it already generated a KV
state for. `PROMPT_CACHE_MAX_ENTRIES` bounds how many keys are held at once,
evicting the least-recently-used.

**Warming while the learner types.** After the greeting and after every turn,
`app/cli/turns.py` queues the known part of the next turn's prompts —
the NPC's system prompt and history for the current task AND the next one
(so the actor is cached whichever way the judge decides), and both coach
prompts — and `client.prefill()` runs them into their cache entries on a
background thread with its own MLX stream (mlx-lm's generation stream is
per thread). `take_turn` calls `stop_prefill()` first, which waits at most
one 512-token chunk; what was done is kept. The judge is not warmed: its
prompt starts with the conversation, so no prefix of it is known in advance.

**What the NPC is told last.** `session.scene_note` puts one system message
after the learner's, written in the session's language: a limit the NPC has
just stated, if the learner's line touches it (`touched_limits`; quoting the
whole last reply every turn made it repeat and apologise once a session got
going), today's complication (`compose.complication_text`) on the same
condition, and what the current task needs the NPC to say. It closes by asking
for the vocab card, which a turn with a note tended to drop; in Japanese that
reminder goes out every turn. The complication is also in the system prompt, as background, but
the 7B contradicted a complication wherever the system prompt held it ("Sure,
you can pay by card" with the card reader down). A task the learner can only REACT in (an offer to
decline, a fee to dispute, an interviewer's question) carries that line as
`Task.premise`, authored in English and Japanese. On the turn the task becomes
current, `stream_actor(premise=...)` says it word for word after at most one
sentence of the model's own, whether or not the model did, and no canned
question follows; `with_premise` does the same for the turn after a skip. The
transcript shows whether it has been said (`pending_premise`); from then on
the note holds the NPC to it. Faults the learner is the one to notice carry no
premise, so the NPC does not do the task for them. The judge sees none of this
beyond the NPC's line in the conversation.

**Batched coach passes.** The coach's grammar passes and its situation pass
are independent, so `client._llm_chat_many()` decodes them as one batch
(mlx-lm `BatchGenerator`) instead of one after another.

MLX is the only runtime. The history of how it got there is ADR-001.

**Options keys:** `_llm_chat` reads `temperature` and `max_tokens` only. An
option key from another runtime is silently ignored and the call falls back to
200 tokens — the regression behind `docs/bug_reports/judge.md#BUG-011`.

## 5. The command-line front end

`python3 main.py` or `make run` (`--lang`, `--tasks`, `--seed`, `--stats`). It is the
only front end: a browser front end existed from 2026-09-26 to 2026-10-21 and
was removed to put the work back on the model (ADR-006).

`app/cli/` is split the way the turn is:

- `turns.py` — every model call: the greeting, a learner turn
  (judge → actor → coach), explain mode's listen → coach, and the summary.
  It reports through `Session.emit()`; it never prints.
- `state.py` — the `Session` dataclass, how a roleplay / review / explain
  session starts, `skip_task`, and the drill check (`drill_form` compares the
  words, not capitals or punctuation).

**The drop-in character** (docs/plans/dynamic-scenarios.md §4). A composed
scene may schedule one character who interrupts for one authored task of its
own. It becomes current only when the judge says YES to the task before it
(skipped or run out, `state.postpone_dropin` moves it after the next task, or
drops it when no slot is left). While its task is current it answers instead
of the main NPC: `_actor_system` returns `DROPIN_SYS` (persona, how it
arrives, its anchor words; 1-2 sentences, no vocabulary card, yes/no
questions allowed — `stream_actor(open_questions=False)`), in the same parity
cache slot and warmed by the same next-task job. It has two attempts. When its
task ends (done, run out or skipped) its authored `exit_line` is said with no
model call, and the main NPC — which never sees that exchange (`actor_view`) —
answers the message it was interrupted on, with one system line
(`DROPIN_NOTE`) in its history where the exchange was. Its lines carry its label
(`i18n.dropin_speaker`, 'Gary Holt (Man in line)'), the objective line shows
`→ label`, and the coach's situation names whom the message was addressed to.
The judge grades its task more strictly (`evaluate_task(dropin=True)`): on
a task to state something (`done_when` "Learner stated …") a reply of
questions only is a NO with no model call, and the first pass reads the reply
without its questions; and only a "stated" task gets the context-free second
opinion, on the whole reply with `DROPIN_RULE` (a question after a real answer
does not undo it); and when the reply holds a bare yes or no, it also checks
a first-pass YES, on the reply's statements (a bare "yes" may answer the
drop-in's last question, not the one the goal is about). On a "stated" task the
first pass also carries `STATED_RULE` (an offer, promise or plan to act is not
a statement of fact), the rescue of its NO sees the conversation, and an
English reply that only offers to act gets no rescue. An objection task gets none, since that second opinion
passed the concession "Sure, go ahead".
- `game.py` — `main()`, the input loop, and `Renderer`, which turns each event
  into terminal output. A spinner runs while a stage works and stops on the
  next event; the actor's reply is printed sentence by sentence as
  `stream_actor` validates it (**sentence streaming**), so the NPC is on
  screen before the coach starts.
- `menus.py` — language, mode (roleplay / practise your mistakes / explain),
  the scenario and topic choosers (the random scenario offer is a composed
  scene — `state.composed_scene`, the drawn archetype at a drawn place with a
  drawn character — unless `LANGUAGE_COACH_COMPOSE=0`, and `--seed N` offers the
  scene that seed names; a scenario picked from the list is always the legacy
  one, and a composed session stores its `SceneSpec` in `sessions.scene` so a
  resume rebuilds it), and the `--stats` report: totals, scenarios
  and topics played, vocabulary, repeated mistakes (`db/progress.py`,
  `db/mistakes.py`), then the last 12 weeks, the five hardest scenarios and
  per-stage latency p50/p95 over 30 days (`db/analytics.py`, #43).

**Turn order: judge → actor → coach** (§2). The judge must precede the actor
because a completed task advances the index that selects the next task, or the
wrap-up prompt on the final one; the coach follows the actor so the reply
reaches the learner first (`7e312f0`).

**The correction drill cannot be skipped.** A session is
`AWAITING_INPUT → BUSY → (DRILL) → AWAITING_INPUT`; in DRILL the loop asks for
each corrected form until it is typed, and nothing else is read.

**Every way out finishes the session.** `quit`, Ctrl-D at any prompt, and the
last task all call `turns._finish`, which writes the row and prints the same
summary (score, the next mastery rung, words waiting, repeated mistakes).
`skip` logs the task and has the NPC set up the next one (BL-22).

**Resume is for a killed process only.** Since every way out finishes, a
session is left open only when the process dies outright (an out-of-memory
kill, a power cut) — and an open session is invisible to `--stats` until
`abandon_stale_sessions` closes it a week later. At start-up
`state.find_resumable_session` offers the newest open roleplay session that
has logged tasks and has tasks left (`db.get_resumable_session`); the others
are closed. Resuming keeps the row, mood, complication and the logged tasks in
their places (counter, `task_index`, summary carry on) and draws the rest
from the tasks not yet logged. No table stores message text, so the
conversation starts afresh, and the prompt says so. Tasks failed or skipped in
a *finished* session come back through the `retry_goals` path instead, and the
banner says so (`retried_tasks_included`).

**The vocab warm-up.** Before a roleplay, `menus.run_vocab_quiz` asks for up
to three due words from their explanation (`skip` starts the conversation);
a right answer is one `times_correct`, compared with `drill_form`.

The scenario is offered from the least-played band rather than chosen;
listing and searching all 80 is one `n` away.

## 6. Quality tooling
Two gates, deliberately separated by cost.

**`make check` → `dev/check_all.sh`** — the fast deterministic gate, and the
one CI runs (the workflow calls this script rather than relisting its steps, so
the two cannot drift). Runs in seconds:

| Check | What it holds |
| :--- | :--- |
| `pytest` | the unit suite |
| `pyflakes` | `app/ dev/ dev/tests/ main.py` |
| `check_task_depth.py` | structural task depth, required-field distribution, exact catalog total; warns (does not fail) on goals duplicated across scenarios |
| `check_scenario_parity.py` | scene-hint / reactive / advanced / vocabulary ratios against the flagship scenarios |
| `check_content_coherence.py` | topic-setting mismatch, trivial or venue-naming vocabulary, cross-scenario vocabulary reuse, near-duplicate goals, goal/`done_when` alignment |
| `check_catalog_roundtrip.py` | the catalog hashes to a known sha256 after a load/dump cycle |
| `check_fixture_contamination.py` | no eval fixture is quoted verbatim in the prompt it grades |
| `check_rule_vacuity.py` | no validation rule is silently inert on Japanese — parity, non-vacuity, punctuation normalization, and the ~160 scenario translation strings |
| `check_actor_path_parity.py` | `call_actor`'s assembly and `stream_actor` treat the SAME bytes identically — a vocab card survives on both paths or neither. Deterministic and model-free: `stream_actor` takes `generator_fn`, so both are fed captured text. The two paths diverged twice (`0df1d3f`, OPEN-31) and nothing could see it |
| `check_parts.py` | scene-part pools: ids and references, closed tag vocabulary, ≥3 eligible places and ≥2 personas per archetype, default composition equal to its legacy scenario (place, role, EN/JA speaker label, every goal drawable), EN/JA text on every part, every drop-in complete in EN/JA (label, persona, exit line, phase-2 task, anchor terms), placeable on each archetype it names and sharing no name with that archetype's personas, every goal the venue/feature lexicons flag covered by a place requirement or waiver (and no requirement or waiver that changes nothing), ≥40 goals drawable at every place |
| coverage floor | `app/` at ≥90% |

**`make check-evals` → `dev/check_evals.sh`** — the LLM-graded gate: an
**offline evaluation suite run as a regression gate**, in the field's term —
a fixed labelled case set per suite, scored against a floor, a drop fails the
build. The suites gated by default (`dev/evals/eval_coach.py`,
`eval_judge.py`, `eval_judgeturns.py`, `eval_actor.py`, `eval_moods.py`, `eval_rawactor.py`,
`eval_coachreason.py`, `eval_coachrecall.py`, `eval_explain.py`,
`eval_jarecall.py`, `eval_jalength.py`, `eval_jalearner.py`,
`eval_coachturns.py`, `eval_dropin.py`, `eval_npc.py`)
are scored against `dev/fixtures/eval_baselines.json`. `eval_dropin.py`
rule-grades every drop-in's opening line in English and Japanese (script, at
most 2 sentences, an anchor word, never the main NPC's name) and the main
NPC's turn after one leaves. `eval_npc.py` counts dodged questions,
contradictions of the scene and faults named for the learner apart. Kept
out of `check_all.sh` and out of CI on purpose: each needs MLX with the 7B
loaded and together they take minutes. Run it before shipping anything
touching a prompt, the judge, the coach, or the actor. Each suite runs under a
watchdog: MLX/Metal has been seen to hang with the GPU idle, so a suite silent
for `EVAL_STALL_SECS` (900) is killed and retried `EVAL_RETRIES` (1) times,
then failed as stalled. The two judge suites (`eval_judgeturns.py`: goals
completed over several turns, and look-alikes that are not) additionally
gate on their false-negative and false-positive counts separately, because a
steady score can hide false negatives growing — a learner who completed the
task being told they did not is the failure this project treats as worst.

`dev/evals/eval_jarecall.py` measures Japanese error classes that no fixture
and no net covered — いる/ある animacy, な-adjective + の, い-adjective +
じゃない, い-adjective used adverbially, relative time word + に, で with an
existence verb, and (issue #36) い-adjective + の + noun — reaching 90/90
with a net per class, against 20/60 before the first six. Two correct casual
sentences the model itself rewrites (おいしいの食べたい, 痛いの痛いの飛んでいけ)
are kept out of its clean arm: that is the model's own over-correction, left
open when issue #65 fixed the nets' (whose eleven rows are now in the clean
arm). The nets' silence on both is pinned in pytest. `dev/evals/eval_jalength.py` gates only the long arm of a
short/long/clean split, since long-arm recall is trivially raised by
correcting everything; the short and clean arms fail the suite outright
instead of being traded against the gated number. Both suites, like
`eval_coachrecall.py`, report **F0.5** (`dev/evals/fhalf.py`) — the GEC
field's precision-weighted metric, `1.25·P·R / (0.25·P + R)`, which counts a
wrong correction only as a recall miss here rather than as both a false
positive and a false negative the way ERRANT's edit-alignment scoring does;
the module docstring says why that makes this project's precision read
slightly high, and the clean arm each suite runs is what keeps that honest.
Using the field's own metric rather than a private score means these numbers
are comparable to published GEC results, not just to this project's own past
runs.

`dev/evals/eval_coachrecall.py` measures the opposite failure to every other
coach check: not a wrong correction, but no correction at all. Twelve clear
English errors in classes `coach_cases.json` never covered — subject-verb
agreement, simple past, auxiliary plus bare verb, determiner, ditransitive.
Read it WITH its clean arm, never alone: recall is trivially raised by
correcting everything, and the design that scored BEST on it is the one that
had to be reverted (see the turn-order section). That clean arm is eight full
sentences and has already proven too narrow once.

`dev/evals/eval_coachturns.py` is the only coach suite that sends a turn as a
session does: two or three sentences, some correct, with a situation line. It
scores the drills themselves — a bullet that fixes no listed error is a wrong
drill — so it reads precision directly, along with recall and the errors left
under Level up. The issue #88 playtest inputs are its `dev` rows; the gate reads
the `test` rows, written before the fix, and gates the correct turns that were
flagged on their own count.

`dev/evals/eval_coachreason.py` reads the part of the coach's output that
`eval_coach.py` never looks at: the bracketed **reason** beside a correction.
That blind spot is how the coach could correct `"how much it cost"` →
`"how much it costs"` and explain it as *"use the base form of the verb"* —
right fix, backwards rule — while the suite stayed green. Its checks are
per-case predicates rather than one word list, because `"base form"` is a false
claim about `costs` and a true one about `open` in `"want to open"`. Only runs
that reached the correction are graded, since a reason cannot be wrong about a
correction never made, so it fails loudly below `GRADED_FLOOR` rather than let a
shrinking denominator flatter the score. Two of its eight cases are controls
where the template IS the true rule: losing one of those corrections fails the
suite outright, because suppressing the template everywhere would score 100%
while making the coach worse.

`dev/evals/eval_rawactor.py` scores the actor's **first generation only** — no
retry, salvage or fallback — because the other gated suites all measure the
repair pipeline (see the graded-output-validation note in §2) and cannot see
the actor itself regress while repair covers for it. It is deliberately
**ungated**: at 48 samples the binomial standard error is about 7 points, so a
floor loose enough to survive the noise would catch nothing. Read it as a
level and, more usefully, as a distribution of rejection reasons — that says
*which* rule the actor trips, which no repaired score can. It has already
shown that `Closed yes/no question` is the largest raw failure class, invisible
downstream because `salvage_actor_output` strips exactly those sentences.

`dev/tools/probe_jfleg.py` is evaluation against an external public
benchmark, in the field's term — JFLEG, 1,501 English sentences written by
real learners and corrected by four native annotators (Napoles et al., EACL
2017). Every fixture in `dev/fixtures` was authored by this project, so this
is the one check of the coach against errors nobody here thought of; it is
not vendored (CC BY-NC-SA 4.0, downloaded to a scratch directory at run time)
and, like `eval_rawactor.py`, is run by hand rather than gated.

`dev/playtest/ai_playtester.py` (`make playtest`) drives a simulated learner through
a scenario to check tasks are winnable. It is the ADR-003 acceptance gate before
any change under `app/scenarios/data/` merges, and it is enforced by people
rather than machinery: it needs the 7B model and costs minutes per scenario, so
it is in neither gate.

## 7. Test coverage
About 680 Python tests in `dev/tests/` (`test_main.py`, `test_cli_session.py`,
`test_db_*.py`, `test_telemetry.py`, ...). Coverage of `app/` is floored at 90%
by the gate.

`test_cli_session.py` works at two levels: the turn logic driven directly, with
a list for the event sink and the model patched on `app.cli.turns`; and `main()`
end to end, with stdin as the learner and stdout as what they saw.

Behavioural regression cases for the LLM roles live in `dev/fixtures/`
(`coach_cases.json` 72 cases, `judge_cases.json` 60, `judge_turn_cases.json` 204, `actor_cases.json` 20;
`eval_moods.py` generates its own 96 samples, `eval_coachreason.py` its own 8). These run against the live model
via `check_evals.sh`, not in `check_all.sh`. `dev/evals/eval_rawactor.py` sits
beside them and is deliberately **ungated**: it scores the actor's first
generation with no retry or salvage, and at 48 samples the binomial standard
error is about 7 points, so a floor loose enough to survive the noise would
catch nothing. Read it as a level and a distribution of rejection reasons —
that is how `Closed yes/no question` was found to be the largest raw failure
class, invisible downstream because `salvage_actor_output` strips exactly those
sentences. See `docs/bug_reports/README.md` for how
`qa_agent` should extend them, and note `check_fixture_contamination.py`: six
coach fixtures are quoted verbatim in `COACH_SYS` and are tagged
`prompt_example` and excluded from the headline score, because a fixture the
prompt hands the model the answer to cannot fail.
