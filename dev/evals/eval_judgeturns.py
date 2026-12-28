"""Multi-clause goals over several learner turns (issue #88 §2).

eval_judge.py grades one learner message at a time, so it could not see a
learner refused for the half of a goal they had given a turn earlier. Here
every case is a whole task so far: some are complete by the last message, the
rest are look-alikes (only one half said, the other said only by the NPC, taken
back, or followed by an unrelated remark). `split`: seen = looked at while
_met_across_turns was being written; unseen = first run after it was final.

    ./venv/bin/python dev/evals/eval_judgeturns.py
"""
import json
import os
import sys
from collections import Counter

os.environ.setdefault('HF_HUB_OFFLINE', '1')
os.environ.setdefault('HF_HUB_DISABLE_PROGRESS_BARS', '1')
_here = os.path.abspath(__file__)
while not os.path.exists(os.path.join(_here, 'pyproject.toml')):
    _here = os.path.dirname(_here)          # find the project root by
sys.path.insert(0, _here)                   # marker, not by counting depth

from app.judge import evaluate_task

FIXTURE_PATH = os.path.join(_here, 'dev', 'fixtures', 'judge_turn_cases.json')


def main():
    with open(FIXTURE_PATH) as f:
        cases = json.load(f)
    print(f'Running multi-turn judge eval on {len(cases)} cases (temperature 0, one run each)...')
    seen, wrong = Counter(), Counter()
    for i, case in enumerate(cases, 1):
        conversation = case['context'] + [{'role': 'user', 'content': case['input']}]
        done, hint = evaluate_task(case['input'], case['done_when'], conversation, case['language'])
        key = (case['language'], case['expect_done'])
        seen[key] += 1
        wrong[key] += done != case['expect_done']
        verdict = 'ok' if done == case['expect_done'] else ('FALSE NO' if case['expect_done'] else 'FALSE YES')
        print(f"{i:3} {verdict:9} [{case['split']}, {case['language']}] {case['note']}: "
              f"'{case['input'][:60]}' hint={hint}")

    for language in ('English', 'Japanese'):
        print(f"  {language}: refused though done {wrong[language, True]}/{seen[language, True]}, "
              f"passed though not done {wrong[language, False]}/{seen[language, False]}")
    n, bad = len(cases), sum(wrong.values())
    print(f'\nFinal Judgeturns Score: {100 * (n - bad) / n:.1f}% ({n - bad}/{n})')
    for label, meaning, expect in (('false negatives', 'should pass, judged fail', True),
                                   ('false positives', 'should fail, judged pass', False)):
        print(f"  {label} ({meaning}): {sum(v for k, v in wrong.items() if k[1] is expect)}"
              f"/{sum(v for k, v in seen.items() if k[1] is expect)}")


if __name__ == '__main__':
    main()
