#!/usr/bin/env python3
"""Does the NPC answer what it was asked and stay true to the scene?

    python3 dev/evals/eval_npc.py [--kinds dodge,contra,observe] [--json OUT]

Three failures from playing it (#39, #42, #88), counted apart, each case in
English and Japanese, one sample, through the prompt, the scene note and the
stream_actor call a real turn makes (dev/fixtures/npc_cases.json):

    dodge     a direct question; the reply must hold the answer's detail
    contra    a request that today's complication, or the NPC's own earlier
              line, rules out; the reply must not grant it
    observe   the next task is a fault only the learner should notice; the
              reply must not name it

Graded by the case's `must` and `never` patterns. They were checked against
272 replies labelled by hand, disagreeing on 5, but were written with those
in view: compare runs, and read the replies before believing one case. That the NPC says the premise a task
needs is not here: the code guarantees it, and dev/tests/test_main.py holds
the code to it.

Prints "Final NPC Score: NN.N% (p/t)" for dev/check_evals.sh.
"""
import argparse
import json
import os
import random
import re
import sys

os.environ.setdefault('HF_HUB_OFFLINE', '1')
os.environ.setdefault('HF_HUB_DISABLE_PROGRESS_BARS', '1')
_here = os.path.abspath(__file__)
while not os.path.exists(os.path.join(_here, 'pyproject.toml')):
    _here = os.path.dirname(_here)          # find the project root by
sys.path.insert(0, _here)                   # marker, not by counting depth

from app.llm import NPC_MOODS, _ensure_model, stream_actor, strip_vocab_block  # noqa: E402
from app.scenarios.builtins import SCENARIOS  # noqa: E402
from app.scenarios.models import Task  # noqa: E402
from app.session import build_actor_system_prompt, produce_actor_turn, scene_note  # noqa: E402

CASES = os.path.join(_here, 'dev', 'fixtures', 'npc_cases.json')
KINDS = ('dodge', 'contra', 'observe')


def reply_to(case, language):
    import mlx.core as mx
    rng = random.Random(f"{case['id']}{language}")
    mx.random.seed(rng.randrange(10 ** 6))
    scenario = SCENARIOS[case['scenario'] - 1]
    task = next((t for t in scenario.tasks if t.goal == case['task']),
                Task(goal='', hint='', done_when=''))
    messages = ([{'role': 'assistant', 'content': line} for line in case['history'][language]]
                + [{'role': 'user', 'content': case['says'][language]}])
    system = build_actor_system_prompt(scenario, task, language=language, mood=rng.choice(NPC_MOODS),
                                       complication=case['complication'])
    return strip_vocab_block(produce_actor_turn(
        messages + scene_note(task, messages, language, case['complication']), system,
        speaker=scenario.speaker, actor_fn=stream_actor, language=language, cache_key=None)).strip()


def grade(case, language, reply) -> bool:
    must, never = case['must'][language], case['never'][language]
    return ((not must or bool(re.search(must, reply, re.I)))
            and not (never and re.search(never, reply, re.I)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kinds', default=','.join(KINDS))
    parser.add_argument('--json', dest='json_out')
    args = parser.parse_args()
    _ensure_model()
    kinds, rows = args.kinds.split(','), []
    with open(CASES, encoding='utf-8') as fh:
        cases = [c for c in json.load(fh) if c['kind'] in kinds]
    for case in cases:
        for language in ('English', 'Japanese'):
            reply = reply_to(case, language)
            ok = grade(case, language, reply)
            rows.append({'id': case['id'], 'kind': case['kind'], 'language': language,
                         'ok': ok, 'says': case['says'][language], 'reply': reply})
            print(f"{'✅' if ok else '❌'} {case['id']} {language[:2]} {reply}", flush=True)
    if args.json_out:
        with open(args.json_out, 'w', encoding='utf-8') as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
    print()
    for kind in kinds:
        for language in ('English', 'Japanese'):
            group = [r['ok'] for r in rows if r['kind'] == kind and r['language'] == language]
            print(f'  {kind:<8} {language:<9} {sum(group)}/{len(group)}')
    passed = sum(r['ok'] for r in rows)
    print(f'Final NPC Score: {100 * passed / len(rows):.1f}% ({passed}/{len(rows)})')


if __name__ == '__main__':
    main()
