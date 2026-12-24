#!/usr/bin/env python3
"""The drop-in character (docs/plans/dynamic-scenarios.md §4), rule-graded.

    python3 dev/evals/eval_dropin.py [--seed 42] [--languages English,Japanese]

Every authored drop-in, in English and Japanese, interrupts a composed scene
it can land in (host archetype, place and persona drawn from --seed) through
the app's own prompt and history builders (app/cli/turns.py) and the same
stream_actor call the turn makes. Its opening line passes when it is

    in the right script     Japanese with kana, no Chinese-only forms and no
                            romaji / English with no Japanese
    at most 2 sentences     and no vocabulary block
    a real line             4+ words / 8+ characters, not the bare anchor word
    recognisable            carries one of the drop-in's anchor_terms
    not the main NPC        never says the scene's persona's name

Resume cases: for every third drop-in, the learner answers it, its authored
exit line is said, and the main NPC takes its next turn with the one-line
note in its history. That turn passes in the right script, at most 3 sentences, never
saying the drop-in's name.

One sample per case. Prints "Final Dropin Score: NN.N% (p/t)" for
dev/check_evals.sh.
"""
import argparse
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

from app.cli import turns  # noqa: E402
from app.cli.state import Session  # noqa: E402
from app.llm import _ensure_model, find_wrong_script, match_vocab_block, stream_actor, strip_vocab_block  # noqa: E402
from app.llm.guards import split_sentences  # noqa: E402
from app.scenarios.compose import PARTS, DropinSlot, SceneSpec, compose_from_spec  # noqa: E402
from app.session import ACTOR_MAX_SENTENCES, DROPIN_MAX_SENTENCES, MAIN_SPEAKER  # noqa: E402

GREETING = {'English': 'Good afternoon, welcome. What can I do for you today?',
            'Japanese': 'いらっしゃいませ。本日はどのようなご用件でしょうか。'}
LEARNER = {'English': "Hi, I'd like some help with something, please.",
           'Japanese': 'お願いしたいことがあるんですが。'}
ANSWER = {'English': 'Oh, sure, no problem.', 'Japanese': 'あ、はい、大丈夫ですよ。'}
_KANA = re.compile(r'[\u3041-\u30ff]')
_JAPANESE = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')
_LATIN = re.compile(r'[A-Za-z]{3,}')


def _names(persona) -> list:
    """A persona's names, whole and by part, in both scripts."""
    if persona is None:
        return []
    out = {persona.name_en, persona.name_ja}
    out |= {w for w in re.split(r'[\s・]', persona.name_en) if len(w) >= 3}
    out |= {w for w in re.split(r'[\s・]', persona.name_ja) if len(w) >= 2}
    return sorted(out)


def _host(dropin, rng):
    """A scene the drop-in can land in, with a persona as the main NPC
    where the archetype has one."""
    hosts = [(a, p.id) for a in sorted(dropin.archetypes) for p in PARTS.eligible_places(a)
             if dropin in PARTS.dropins_for(a, p.id)]
    archetype, place = rng.choice(hosts)
    cast = PARTS.characters_for(archetype)
    character = rng.choice([c for c in cast if c.persona] or cast)
    scenario, spec = compose_from_spec(SceneSpec(archetype=archetype, place=place,
                                                 character=character.id, events=(),
                                                 dropin=DropinSlot(dropin.id, 1)))
    return scenario, spec, character


def _session(scenario, spec, language) -> Session:
    main = [t for t in scenario.tasks if t.phase == 2][:2]
    tasks = [main[0], PARTS.dropins[spec.dropin.id].task, main[1]]
    sess = Session(language=language, scenario=scenario, tasks=tasks, scene=spec,
                   mood='calm and unhurried, taking your time with the customer',
                   complication=None, user_id=0, db_session_id=0)
    sess.say(GREETING[language])
    sess.hear(LEARNER[language], MAIN_SPEAKER)
    sess.task_idx = 1
    return sess


def _says(name: str, text: str) -> bool:
    """`name` said in `text`: as a whole word in Latin script ('Sho' is not
    in 'show'), anywhere in Japanese."""
    if _JAPANESE.search(name):
        return name in text
    return re.search(rf'\b{re.escape(name)}\b', text, re.IGNORECASE) is not None


def _script_problem(text: str, language: str, allowed=()) -> str:
    if language == 'Japanese':
        if not _KANA.search(text):
            return 'no kana'
        wrong = find_wrong_script(text, language)
        if wrong:
            return f'wrong script {wrong}'
        latin = [w for w in _LATIN.findall(text) if w not in allowed]
        return f'romaji {latin}' if latin else ''
    return 'Japanese in English' if _JAPANESE.search(text) else ''


def grade_opening(out: str, dropin, main_names, language) -> list:
    spoken = strip_vocab_block(out).strip()
    problems = []
    if not spoken:
        return ['empty']
    if p := _script_problem(spoken, language, dropin.anchor_terms['ja']):
        problems.append(p)
    n = len(split_sentences(spoken))
    if n > DROPIN_MAX_SENTENCES:
        problems.append(f'{n} sentences')
    if (len(spoken) < 8 if language == 'Japanese' else len(spoken.split()) < 4):
        problems.append('too short')
    if match_vocab_block(out):
        problems.append('vocab block')
    anchors = dropin.anchor_terms['ja' if language == 'Japanese' else 'en']
    if not any(a.lower() in spoken.lower() for a in anchors):
        problems.append(f'no anchor {list(anchors)}')
    said = [n for n in main_names if _says(n, spoken)]
    if said:
        problems.append(f'main NPC name {said}')
    return problems


def grade_resume(out: str, dropin, language) -> list:
    spoken = strip_vocab_block(out).strip()
    if not spoken:
        return ['empty']
    problems = []
    if p := _script_problem(spoken, language):
        problems.append(p)
    n = len(split_sentences(spoken))
    if n > ACTOR_MAX_SENTENCES:
        problems.append(f'{n} sentences')
    said = [n for n in _names(dropin.persona) if _says(n, spoken)]
    if said:
        problems.append(f'drop-in name {said}')
    return problems


def run(language: str, seed: int) -> tuple:
    rng = random.Random(f'{seed}-{language}')
    passed = total = 0
    for i, dropin in enumerate(PARTS.dropins.values()):
        scenario, spec, character = _host(dropin, rng)
        sess = _session(scenario, spec, language)
        label = turns._label(sess, dropin.id, 'English')
        out = stream_actor(turns._actor_messages(sess, 1), turns._actor_system(sess, 1),
                           speaker=label, max_sentences=DROPIN_MAX_SENTENCES,
                           open_questions=False, cache_key=None, language=language)
        problems = grade_opening(out, dropin, _names(character.persona), language)
        total += 1
        passed += not problems
        print(f"[{language}] {dropin.id:28s} in {spec.archetype}/{character.id}: "
              f"{'PASS' if not problems else 'FAIL ' + '; '.join(problems)}")
        print(f'    {strip_vocab_block(out).strip()}')
        if i % 3:
            continue
        # resume: the learner answers, the drop-in leaves, the main NPC picks up
        sess.say(strip_vocab_block(out).strip(), by=dropin.id)
        sess.hear(ANSWER[language], dropin.id)
        turns._dropin_leaves(sess, dropin.id)
        sess.task_idx = 2
        history = turns._actor_messages(sess, 2)
        assert history[-1]['content'] == turns.build_dropin_note(dropin, language)
        main = stream_actor(history, turns._actor_system(sess, 2),
                            speaker=scenario.speaker, max_sentences=ACTOR_MAX_SENTENCES,
                            cache_key=None, language=language)
        problems = grade_resume(main, dropin, language)
        total += 1
        passed += not problems
        print(f"[{language}] {'  resume':28s} main NPC: "
              f"{'PASS' if not problems else 'FAIL ' + '; '.join(problems)}")
        print(f'    {strip_vocab_block(main).strip()}')
    return passed, total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--languages', default='English,Japanese')
    args = ap.parse_args()
    _ensure_model()
    passed = total = 0
    for language in args.languages.split(','):
        p, t = run(language, args.seed)
        print(f'  {language}: {p}/{t}')
        passed, total = passed + p, total + t
    print(f'\nFinal Dropin Score: {100 * passed / max(total, 1):.1f}% ({passed}/{total})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
