"""Print composed scenes for eyeballing combinations of place, character and
complications.

    python3 dev/tools/sample_scenes.py --n 20 --seed 7 --lang Japanese
    python3 dev/tools/sample_scenes.py --archetype scenario_01 --n 5
    python3 dev/tools/sample_scenes.py --dropin --n 10 --seed 3 --lang Japanese

Each scene shows what the learner would see (name, place, speaker) in the
chosen language, the persona note the actor gets, the complications, and the
first tasks a session would draw. --dropin schedules a drop-in in every
scene (compose.DROPIN_PROBABILITY = 1) and shows it with the tasks around
it. Same --seed, same output.
"""
import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.i18n import scenario_name, scenario_place, speaker_label  # noqa: E402
from app.scenarios import compose as compose_mod  # noqa: E402
from app.scenarios.compose import ARCHETYPES, PARTS, compose, schedule_dropin  # noqa: E402


def _goal(task, lang: str) -> str:
    return task.translations.get(lang, {}).get('goal') or task.goal


def render(aid: str, rng: random.Random, lang: str, tasks: int) -> str:
    scenario, spec = compose(aid, rng)
    persona = PARTS.characters[spec.character].persona
    speaker = scenario.speaker_translations.get(lang) or speaker_label(scenario.speaker, lang)
    lines = [
        f'[{spec.signature()}] {aid}  seed={spec.seed}  place={spec.place}  character={spec.character}',
        f'  {scenario_name(scenario, lang)}',
        f'  place:    {scenario_place(scenario, lang)}',
        f'  speaker:  {speaker}',
    ]
    if persona:
        lines.append(f'  persona:  {persona.trait}')
    for eid in spec.events:
        e = PARTS.events[eid]
        tag = 'ambient' if not e.archetypes else 'own'
        lines.append(f'  event:    ({tag}) {e.translations.get(lang) or e.text}')
    random.seed(spec.seed)
    drawn, placed = schedule_dropin(spec, scenario.get_session_tasks())
    if placed.dropin is None:
        if spec.dropin:
            lines.append(f'  drop-in:  {spec.dropin.id} drawn, but no slot between phase-2 tasks')
        for t in drawn[:tasks]:
            lines.append(f'  task:     {_goal(t, lang)}')
        return '\n'.join(lines)
    d = PARTS.dropins[placed.dropin.id]
    k = placed.dropin.at_task
    en = lang == 'English'
    label = (f'{d.persona.name_en} ({d.speaker})' if en
             else f'{d.persona.name_ja}（{d.speaker_translations[lang]}）')
    lines += [
        f'  drop-in:  {d.id} at task {k + 1}/{len(drawn)}: {label}',
        f'            {d.text if en else d.translations[lang]}',
        f'            brief: {d.entry_brief}',
        f'            anchors: {", ".join(d.anchor_terms["en" if en else "ja"])}',
        f'            exit: {d.exit_line[lang]}',
    ]
    for i in range(k - 1, k + 2):
        mark = '→' if i == k else ' '
        lines.append(f'  task {i + 1:>2}{mark} (p{drawn[i].phase}) {_goal(drawn[i], lang)}')
    return '\n'.join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--n', type=int, default=10)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--lang', default='English', choices=('English', 'Japanese'))
    ap.add_argument('--archetype', help='e.g. scenario_01; default: any')
    ap.add_argument('--tasks', type=int, default=3, help='session tasks to show per scene')
    ap.add_argument('--dropin', action='store_true', help='schedule a drop-in in every scene')
    args = ap.parse_args()
    if args.dropin:
        compose_mod.DROPIN_PROBABILITY = 1.0
    rng = random.Random(args.seed)
    ids = sorted(ARCHETYPES)
    for _ in range(args.n):
        print(render(args.archetype or rng.choice(ids), rng, args.lang, args.tasks))
        print()


if __name__ == '__main__':
    main()
