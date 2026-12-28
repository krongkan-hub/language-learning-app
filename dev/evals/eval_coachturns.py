"""Whole learner turns, the way a session sends them: is what the coach DRILLS right?

Issue #88 section 1. The other coach suites score one short sentence with one
planted error and no situation. A real turn is two or three sentences, some of
them correct, sent with a situation line, so it takes both passes and the
merge. The 2026-11-22 playtest found what that hides: correct sentences marked
❌ and retyped, wrong fixes retyped, and "Perfectly natural!" printed above a
Level up that quietly fixes a real error.

Fixtures: dev/fixtures/coach_turn_cases.json. Every error in a turn is listed
with its accepted fixes; everything else in the turn is correct. So each ❌ → ✅
bullet can be scored:

    good drill    it overlaps a listed error and its ✅ holds an accepted fix
    wrong drill   anything else: correct text rewritten, or a wrong fix

    PRECISION  good drills / all drills
    RECALL     listed errors fixed in Feedback / all listed errors
    HIDDEN     errors whose fix appears only under Level up

The `dev` rows (the #88 inputs among them) are what a fix may be designed
against; the `test` rows are only scored. The gate reads TEST: F0.5 is the
score, and `CLEAN flagged` counts turns with no error in them that were
corrected anyway, gated on its own.

Usage:
    python3 dev/evals/eval_coachturns.py out.json      # resumable, keeps the text
    ITERS=1 SPLIT=dev python3 dev/evals/eval_coachturns.py out.json
"""
import json
import os
import sys

os.environ.setdefault('HF_HUB_OFFLINE', '1')
os.environ.setdefault('HF_HUB_DISABLE_PROGRESS_BARS', '1')
_here = os.path.abspath(__file__)
while not os.path.exists(os.path.join(_here, 'pyproject.toml')):
    _here = os.path.dirname(_here)          # find the project root by
sys.path.insert(0, _here)                   # marker, not by counting depth
from app.coach.filters import _normalize_quotes                     # noqa: E402
from app.coach.pipeline import call_coach                           # noqa: E402
from app.coach.verdict import LEVEL_UP_MARKER, _CORRECTION_BULLET   # noqa: E402

FIXTURES = os.path.join(_here, 'dev', 'fixtures', 'coach_turn_cases.json')


def _overlaps(text: str, quote: str, bad: str) -> bool:
    text, quote, bad = text.lower(), quote.lower().strip(' .。!！?？'), bad.lower()
    q, b = text.find(quote), text.find(bad)
    if q == -1:                 # a loose quote: fall back to containment
        return bad in quote
    return q < b + len(bad) and b < q + len(quote)


def score_turn(case: dict, feedback: str) -> dict:
    """The drills and errors of one turn: good/wrong bullets, fixed/hidden errors."""
    parts = LEVEL_UP_MARKER.split(_normalize_quotes(feedback), maxsplit=1)
    good, wrong, fixed = [], [], set()
    for said, better in _CORRECTION_BULLET.findall(parts[0]):
        hits = {i for i, e in enumerate(case['errors'])
                if _overlaps(case['text'], said, e['bad'])
                and any(f.lower() in better.lower() for f in e['fix'])}
        (good if hits else wrong).append(f'{said} → {better}')
        fixed |= hits
    level_up = parts[1].lower() if len(parts) == 2 else ''
    hidden = [e['bad'] for i, e in enumerate(case['errors']) if i not in fixed
              and any(f.lower() in level_up for f in e['fix'])]
    return dict(good=good, wrong=wrong, fixed=len(fixed), hidden=hidden)


def summarize(cases: list, done: dict) -> dict:
    out = dict(good=0, wrong=0, fixed=0, errors=0, hidden=0, clean_runs=0, clean_flagged=0)
    for case in cases:
        for feedback in done[case['id']]:
            s = score_turn(case, feedback)
            out['good'] += len(s['good'])
            out['wrong'] += len(s['wrong'])
            out['fixed'] += s['fixed']
            out['errors'] += len(case['errors'])
            out['hidden'] += len(s['hidden'])
            if not case['errors']:
                out['clean_runs'] += 1
                out['clean_flagged'] += bool(s['good'] or s['wrong'])
    return out


def main():
    iters, split = int(os.environ.get('ITERS', '2')), os.environ.get('SPLIT', '')
    out = sys.argv[1] if len(sys.argv) > 1 else '/dev/null'
    turns = json.load(open(FIXTURES, encoding='utf-8'))['turns']
    turns = [t for t in turns if split in ('', t['split'])]
    done = json.load(open(out)) if os.path.isfile(out) else {}   # not /dev/null
    for case in turns:
        runs = done.setdefault(case['id'], [])
        while len(runs) < iters:
            runs.append(call_coach(case['text'], case['lang'], case['situation']))
            json.dump(done, open(out, 'w'), indent=1, ensure_ascii=False)
        scores = [score_turn(case, r) for r in runs]
        print(f"{case['id']:<8} fixed {sum(s['fixed'] for s in scores)}/"
              f"{len(case['errors']) * len(runs)}  wrong drills "
              f"{sum(len(s['wrong']) for s in scores)}  {case['text']}", flush=True)
        for line in dict.fromkeys(w for s in scores for w in s['wrong']):
            print(f'    wrong drill: {line}', flush=True)
        for bad in dict.fromkeys(h for s in scores for h in s['hidden']):
            print(f'    hidden under Level up: {bad}', flush=True)

    print(f"\n{'':<15}{'precision':>16}{'recall':>16}{'hidden':>8}{'clean turns flagged':>22}")
    for name in ('dev', 'test'):
        for lang in ('English', 'Japanese'):
            rows = [t for t in turns if t['split'] == name and t['lang'] == lang]
            if not rows:
                continue
            s = summarize(rows, done)
            drills = s['good'] + s['wrong']
            print(f"{name:<5}{lang:<10}"
                  f"{s['good']:>5}/{drills:<3}{100 * s['good'] / max(drills, 1):>6.1f}%"
                  f"{s['fixed']:>6}/{s['errors']:<3}{100 * s['fixed'] / max(s['errors'], 1):>5.1f}%"
                  f"{s['hidden']:>8}{s['clean_flagged']:>15}/{s['clean_runs']}")
    test = [t for t in turns if t['split'] == 'test']
    if not test:
        return
    s = summarize(test, done)
    # F0.5 as in fhalf.py, but a drill can fix two errors, so P and R
    # each keep their own numerator.
    p, r = s['good'] / max(s['good'] + s['wrong'], 1), s['fixed'] / s['errors']
    f = 1.25 * p * r / (0.25 * p + r) if p + r else 0.0
    print(f"\nCLEAN flagged: {s['clean_flagged']} of {s['clean_runs']} runs of correct test turns")
    print(f"TEST precision {100 * p:.1f}%  recall {100 * r:.1f}%")
    print(f"\nFinal Turn Score: {100 * f:.1f}% (F0.5)")


if __name__ == '__main__':
    main()
