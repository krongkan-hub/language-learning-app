"""Composed scenes: an archetype's tasks at a drawn place, with a drawn
character and the complications that place can host.

`compose` draws a scene and returns it as an ordinary `Scenario`, so the
session, actor, coach and judge take it unchanged, together with the
`SceneSpec` that names its parts. `compose_from_spec` rebuilds the same scene
from a spec (resume, `--seed`), and `default_spec` names the composition that
is exactly the legacy scenario. A spec may also schedule one drop-in
character (DROPIN_PROBABILITY), whose task `schedule_dropin` places in the
session's drawn tasks. Plan: docs/plans/dynamic-scenarios.md.

The CLI's random offer serves one unless LANGUAGE_COACH_COMPOSE=0, and so does
`--seed N` (app/cli/state.py composed_scene).
"""
import hashlib
import json
import random
import re
from dataclasses import asdict, dataclass, replace
from typing import Dict, List, Optional, Tuple

from .builtins import scenarios_by_archetype
from .models import Scenario, Task
from .parts import Character, Parts, load_parts

SPEC_VERSION = 1

# Chance that a composed scene schedules a drop-in character (plan §4). Raised
# from 0 once the drop-in runtime met its acceptance (PR 7: judge 0 FN/0 FP,
# dropin suite 93.1%, drop-in turn p50 4.8 s); the tests force it to 1.
DROPIN_PROBABILITY = 0.5
# The session length the drop-in's target slot is drawn for: the default of
# Scenario.get_session_tasks. schedule_dropin snaps it to the drawn session.
_SESSION_TASKS = 10

PARTS: Parts = load_parts()
ARCHETYPES: Dict[str, Scenario] = scenarios_by_archetype()


@dataclass(frozen=True)
class DropinSlot:
    """A drop-in and the session task index its task takes."""
    id: str
    at_task: int


@dataclass(frozen=True)
class SceneSpec:
    archetype: str
    place: str
    character: str
    events: Tuple[str, ...]
    seed: Optional[int] = None
    dropin: Optional[DropinSlot] = None
    v: int = SPEC_VERSION

    def as_dict(self) -> dict:
        d = asdict(self)
        d['events'] = list(self.events)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> 'SceneSpec':
        return cls(archetype=d['archetype'], place=d['place'], character=d['character'],
                   events=tuple(d['events']), seed=d.get('seed'),
                   dropin=DropinSlot(**d['dropin']) if d.get('dropin') else None,
                   v=d.get('v', SPEC_VERSION))

    def signature(self) -> str:
        """Names the scene, not the draw: two seeds that land on the same
        parts share it."""
        d = self.as_dict()
        del d['seed']
        canon = json.dumps(d, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        return hashlib.sha1(canon.encode('utf-8')).hexdigest()[:10]


def complication_text(text: str, language: str) -> str:
    """A complication as the language being practised puts it: told in English
    that the express was sold out, a Japanese ticket clerk still sold 特急."""
    return next((e.translations.get(language, text) for e in PARTS.events.values()
                 if e.text == text), text)


def default_spec(archetype: str) -> SceneSpec:
    """The composition that equals the legacy scenario: its own place,
    role and complications."""
    a = PARTS.archetypes[archetype]
    return SceneSpec(archetype=archetype, place=a.default_place, character=a.default_character,
                     events=tuple(e.id for e in PARTS.events_for(archetype, a.default_place)
                                  if e.archetypes))


def compose(archetype: str, rng: random.Random) -> Tuple[Scenario, SceneSpec]:
    """Draw a scene for `archetype`. The draw comes from a seed taken from
    `rng`, and the spec records it."""
    seed = rng.randrange(2 ** 31)
    r = random.Random(seed)
    place = r.choice(PARTS.eligible_places(archetype))
    character = r.choice(PARTS.characters_for(archetype))
    fitting = PARTS.events_for(archetype, place.id)
    events = [e.id for e in fitting if e.archetypes]
    ambient = [e.id for e in fitting if not e.archetypes]
    if ambient:
        events.append(r.choice(ambient))
    # Drawn last, and only when it can happen, so a seed names the same
    # place, character and events whatever the probability.
    dropin = None
    if DROPIN_PROBABILITY > 0 and r.random() < DROPIN_PROBABILITY:
        fitting_dropins = PARTS.dropins_for(archetype, place.id)
        if fitting_dropins:
            dropin = DropinSlot(r.choice(fitting_dropins).id, r.randrange(1, _SESSION_TASKS))
    spec = SceneSpec(archetype=archetype, place=place.id, character=character.id,
                     events=tuple(events), seed=seed, dropin=dropin)
    return compose_from_spec(spec)


def dropin_task(spec: Optional[SceneSpec]) -> Optional[Task]:
    """The task of the drop-in `spec` schedules, if any."""
    if spec is None or spec.dropin is None:
        return None
    return PARTS.dropins[spec.dropin.id].task


def schedule_dropin(spec: SceneSpec, tasks: List[Task],
                    start: int = 0) -> Tuple[List[Task], SceneSpec]:
    """Insert the spec's drop-in task into a drawn session, after task
    `start` at the earliest (a resumed session's first new task stays the
    main NPC's), and return the tasks with the spec of what was placed.

    The drop-in goes between two phase-2 tasks, so it is never first or
    last and never next to an opening or closing task; of those slots, the
    one nearest the drawn `at_task`. With no such slot there is no drop-in.
    """
    if spec.dropin is None:
        return tasks, spec
    slots = [k for k in range(start + 1, len(tasks))
             if tasks[k - 1].phase == 2 and tasks[k].phase == 2]
    if not slots:
        return tasks, replace(spec, dropin=None)
    k = min(slots, key=lambda k: (abs(k - spec.dropin.at_task), k))
    return (tasks[:k] + [dropin_task(spec)] + tasks[k:],
            replace(spec, dropin=replace(spec.dropin, at_task=k)))


def compose_from_spec(spec: SceneSpec) -> Tuple[Scenario, SceneSpec]:
    """Rebuild a scene. A part id that no longer exists, or no longer fits,
    falls back to the archetype's default (or is dropped, for an event or a
    drop-in); the returned spec says what was actually used."""
    a = PARTS.archetypes[spec.archetype]
    legacy = ARCHETYPES[spec.archetype]
    eligible = {p.id for p in PARTS.eligible_places(spec.archetype)}
    place = PARTS.places[spec.place if spec.place in eligible else a.default_place]
    character = PARTS.characters.get(spec.character)
    if character is None or spec.archetype not in character.archetypes:
        character = PARTS.characters[a.default_character]
    fitting = {e.id for e in PARTS.events_for(spec.archetype, place.id)}
    events = tuple(eid for eid in spec.events if eid in fitting)
    dropin = spec.dropin
    if dropin is not None and dropin.id not in {d.id for d in PARTS.dropins_for(spec.archetype,
                                                                              place.id)}:
        dropin = None
    spec = replace(spec, place=place.id, character=character.id, events=events, dropin=dropin)

    # `name` stays the archetype's: sessions, task logs, mistakes and mastery
    # are keyed by it. A drawn place shows only through the translations,
    # English included, which is what i18n.scenario_name displays.
    if place.id == a.default_place:
        name_translations = dict(legacy.name_translations)
    else:
        shown = {'English': legacy.name, **legacy.name_translations}
        name_translations = {lang: f'{n} · {place.translations.get(lang, place.text)}'
                             for lang, n in shown.items()}
    role, role_translations, speaker, speaker_translations, listener = _cast(character)
    scenario = Scenario(
        name=legacy.name,
        place=place.text,
        role=role,
        speaker=speaker,
        tasks=[t for t in legacy.tasks if PARTS.goal_fits(spec.archetype, t.goal, place.id)],
        complications=[PARTS.events[eid].text for eid in events],
        name_translations=name_translations,
        place_translations=dict(place.translations),
        threads=dict(legacy.threads),
        speaker_translations=speaker_translations,
        listener=listener,
        role_translations=role_translations,
    )
    return scenario, spec


def _cast(c: Character) -> Tuple[str, Dict[str, str], str, Dict[str, str], str]:
    """Role, role translations, speaker, speaker translations and listener for
    a character. A persona's label is always `Name (Role)` / `名前（役割）`; its
    character carries the role alone ('Officer', '巡査'), never a name
    ('Officer Kato').

    Each language's role names the persona in that language only. One role
    for both carried "(林 恵子 in Japanese)" and a Japanese register into
    English prompts, which then taught Japanese words in English turns, and
    the romanised name into Japanese turns ('sarah Mitchellといいます')."""
    if c.persona is None:
        return c.role, {}, c.speaker, {}, ''
    p = c.persona
    role = f'{c.role} Your name is {p.name_en}, {p.trait}.'
    roles = {'English': role,
             'Japanese': (f'{c.role} Your name is {p.name_ja}; say it only in Japanese '
                          f'script, never romanised. You are {p.trait}. '
                          f'Speak {p.ja_register}.')}
    labels = {lang: f'{p.name_ja}（{label}）' for lang, label in c.speaker_translations.items()}
    who = re.split(r'(?<=[.!?])\s', c.role.strip(), maxsplit=1)[0]
    who = re.sub(r'^You are\s+', '', who).rstrip('.')
    return role, roles, f'{p.name_en} ({c.speaker})', labels, f'{p.name_en}, {who}'
