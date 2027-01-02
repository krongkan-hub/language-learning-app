"""Collect the vocabulary cards a learner is shown, for grading by hand (#61).

    ./venv/bin/python dev/tools/probe_card_quality.py out.json --seeds 100-124

Plays composed Japanese sessions through the real turn code (app/cli/turns.py):
the greeting by call_actor, each later turn by stream_actor, with the history
and scene notes a session has. The learner is the 7B (playtest_scenes'), the
judge passes every message and the coach is off, so a turn costs two model
calls and the scene keeps moving.

One row per NPC turn: what was said, the card written, whether the app showed
it, and how long the turn took. The rate of bad cards needs a reader; no model grades them here.

One 7B at a time. Resumes: seeds already in the file are skipped.
"""
import argparse
import json
import os
import random
import sys
import time

_here = os.path.abspath(__file__)
while not os.path.exists(os.path.join(_here, 'pyproject.toml')):
    _here = os.path.dirname(_here)
sys.path.insert(0, _here)
from dev.playtest.playtest_scenes import _DB_PATH, _learner_line  # noqa: E402  (sets LANGUAGE_COACH_DB)
from app import db  # noqa: E402
from app.cli import state, turns  # noqa: E402
from app.llm import reset_prompt_caches  # noqa: E402
from app.vocab_card import parse_vocab  # noqa: E402


def play(seed: int, language: str, num_tasks: int) -> list:
    scenario, spec = state.composed_scene(seed=seed)
    random.seed(seed)
    reset_prompt_caches()
    rows, shown = [], []

    def sink(ev):
        if ev['type'] == 'vocab':
            shown.append(ev)
        elif ev['type'] == 'error':
            print('  !', ev.get('detail', ''), flush=True)

    deliver = turns._deliver_actor_turn

    def spy(sess, raw, speaker=turns.MAIN_SPEAKER):
        shown.clear()
        out = deliver(sess, raw, speaker)
        if speaker == turns.MAIN_SPEAKER:
            word, exp, enc = parse_vocab(sess.messages[-1].get('card') or raw) or ('', '', '')
            rows.append({'seed': seed, 'scenario': scenario.name, 'turn': len(rows),
                         'spoken': sess.messages[-1]['content'], 'word': word,
                         'explanation': exp, 'encourage': enc, 'shown': bool(shown),
                         'box': shown[0]['box'] if shown else '',
                         'repeat': bool(shown and shown[0]['repeat'])})
        return out

    turns._deliver_actor_turn = spy
    try:
        with state._database() as conn:
            uid = db.get_or_create_user(conn, target_lang=language)
            sess = state.start_scenario_session(conn, uid, language, scenario,
                                                num_tasks=num_tasks, sink=sink, scene=spec)
        turns.open_session(sess)
        while sess.current_task is not None and sess.state != state.FINISHED:
            to = turns._label(sess, sess.speaker_at(sess.task_idx))
            line = _learner_line(sess, to) or '...'
            start, before = time.time(), len(rows)
            turns.take_turn(sess, line)
            if len(rows) > before:
                rows[-1]['seconds'] = round(time.time() - start, 2)
    finally:
        turns._deliver_actor_turn = deliver
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--seeds', default='100-119', help='first-last')
    ap.add_argument('--language', default='Japanese')
    ap.add_argument('--tasks', type=int, default=6)
    args = ap.parse_args()
    first, last = (int(s) for s in args.seeds.split('-'))
    turns.evaluate_task = lambda *a, **k: (True, None)
    turns.call_coach = lambda *a, **k: ''
    turns.coach_requests = lambda *a, **k: []
    rows = json.load(open(args.out, encoding='utf-8')) if os.path.isfile(args.out) else []
    done = {r['seed'] for r in rows}
    try:
        for seed in range(first, last + 1):
            if seed in done:
                continue
            new = play(seed, args.language, args.tasks)
            rows += new
            with open(args.out, 'w', encoding='utf-8') as f:
                json.dump(rows, f, ensure_ascii=False, indent=1)
            print(f"{seed} {new[0]['scenario'][:40] if new else '-'}: "
                  f"{sum(r['shown'] for r in new)}/{len(new)} shown", flush=True)
    finally:
        from app.db.connection import connect, schema_for
        with connect('public') as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_for(_DB_PATH)}" CASCADE')
            conn.commit()
    print(f"{sum(r['shown'] for r in rows)} cards shown in {len(rows)} turns")
    return 0


if __name__ == '__main__':
    sys.exit(main())
