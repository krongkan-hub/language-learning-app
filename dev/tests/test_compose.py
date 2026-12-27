"""Composed scenes (app/scenarios/compose.py): the default composition is the
legacy scenario, a seed reproduces its scene and tasks, every draw keeps the
part constraints, a spec survives a round trip and a vanished part, and a
drop-in is scheduled only where the plan allows (and, by default, never)."""
import dataclasses
import hashlib
import json
import random

import pytest

from app.scenarios.builtins import scenarios_by_archetype
from app.scenarios.compose import (PARTS, DropinSlot, SceneSpec, compose, compose_from_spec,
                                   default_spec, dropin_task, schedule_dropin)
from app.scenarios.parts import fits

LEGACY = scenarios_by_archetype()


@pytest.mark.parametrize('aid', sorted(LEGACY))
def test_default_composition_is_the_legacy_scenario(aid):
    scenario, spec = compose_from_spec(default_spec(aid))
    assert scenario == LEGACY[aid]
    assert [t.goal for t in scenario.tasks] == [t.goal for t in LEGACY[aid].tasks]
    assert scenario.speaker_translations == {}
    assert spec == default_spec(aid)


def _draw(aid, seed):
    scenario, spec = compose(aid, random.Random(seed))
    random.seed(seed)
    return scenario, spec, [t.goal for t in scenario.get_session_tasks()]


def test_same_seed_same_scene_and_tasks():
    for i, aid in enumerate(sorted(LEGACY)):
        assert _draw(aid, i) == _draw(aid, i)


def test_seeds_vary_the_scene():
    specs = {compose('scenario_01', random.Random(s))[1].signature() for s in range(50)}
    assert len(specs) > 5


def test_constraints_hold_over_10k_seeds():
    rng = random.Random(20261101)
    ids = sorted(LEGACY)
    for _ in range(10_000):
        aid = rng.choice(ids)
        scenario, spec = compose(aid, rng)
        a = PARTS.archetypes[aid]
        place = PARTS.places[spec.place]
        assert fits(a.requires_place_tags, place.tags)
        assert aid in PARTS.characters[spec.character].archetypes
        for eid in spec.events:
            e = PARTS.events[eid]
            assert fits(e.requires_place_tags, place.tags)
            assert not e.archetypes or aid in e.archetypes
        assert sum(not PARTS.events[e].archetypes for e in spec.events) <= 1
        assert all(PARTS.goal_fits(aid, t.goal, place.id) for t in scenario.tasks)
        assert scenario.place == place.text


def test_session_tasks_never_draw_an_unfit_goal():
    # scenario_02's "express bus to the airport" goal is kept away from the airport.
    unfit = {(aid, pid) for aid, a in PARTS.archetypes.items() if a.goal_requires_place_tags
             for pid in (p.id for p in PARTS.eligible_places(aid))
             if any(not PARTS.goal_fits(aid, g, pid) for g in a.goal_requires_place_tags)}
    assert unfit
    for aid, pid in sorted(unfit):
        spec = SceneSpec(archetype=aid, place=pid, character=PARTS.archetypes[aid].default_character,
                         events=())
        scenario, _ = compose_from_spec(spec)
        for seed in range(20):
            random.seed(seed)
            assert all(PARTS.goal_fits(aid, t.goal, pid) for t in scenario.get_session_tasks())


def test_spec_round_trip():
    for seed in range(200):
        scenario, spec = compose(f'scenario_{seed % 80 + 1:02d}', random.Random(seed))
        again = SceneSpec.from_dict(spec.as_dict())
        assert again == spec
        assert compose_from_spec(again) == (scenario, spec)


def test_missing_parts_fall_back_to_defaults():
    aid = 'scenario_01'
    a = PARTS.archetypes[aid]
    scenario, spec = compose_from_spec(SceneSpec(
        archetype=aid, place='gone_place', character='gone_character',
        events=('gone_event', 's01_long_kitchen_wait'), seed=7))
    assert (spec.place, spec.character) == (a.default_place, a.default_character)
    assert spec.events == ('s01_long_kitchen_wait',)
    assert spec.seed == 7
    assert scenario.place == LEGACY[aid].place and scenario.role == LEGACY[aid].role


def test_a_place_or_character_off_the_archetype_falls_back():
    aid = 'scenario_01'
    a = PARTS.archetypes[aid]
    other = PARTS.archetypes['scenario_02']
    _, spec = compose_from_spec(SceneSpec(archetype=aid, place=other.default_place,
                                          character=other.default_character,
                                          events=('amb_sudden_rain',)))
    assert (spec.place, spec.character) == (a.default_place, a.default_character)
    assert spec.events == ()                        # the indoor default place has no rain


def test_signature_ignores_the_seed_and_is_stable():
    spec = SceneSpec(archetype='scenario_01', place='fine_dining_restaurant',
                     character='waiter_01', events=('s01_long_kitchen_wait',), seed=1)
    assert spec.signature() == SceneSpec.from_dict({**spec.as_dict(), 'seed': 99}).signature()
    canon = ('{"archetype":"scenario_01","character":"waiter_01","dropin":null,'
             '"events":["s01_long_kitchen_wait"],"place":"fine_dining_restaurant","v":1}')
    assert spec.signature() == hashlib.sha1(canon.encode()).hexdigest()[:10] == '852ee06a99'
    assert spec.signature() != SceneSpec(archetype='scenario_01', place='fine_dining_restaurant',
                                         character='waiter_01', events=()).signature()


def test_a_persona_names_the_npc_in_role_and_labels():
    c = PARTS.characters['henri_dubois_01']
    a = PARTS.archetypes['scenario_01']
    scenario, _ = compose_from_spec(SceneSpec(archetype='scenario_01', place=a.default_place,
                                              character=c.id, events=()))
    assert scenario.speaker == 'Henri Dubois (Waiter)'
    assert scenario.speaker_translations == {'Japanese': 'アンリ・デュボワ（ウェイター）'}
    assert scenario.role.startswith(LEGACY['scenario_01'].role)
    assert 'Henri Dubois' in scenario.role and c.persona.trait in scenario.role
    assert scenario.role_translations['English'] == scenario.role
    ja = scenario.role_translations['Japanese']
    assert c.persona.name_ja in ja and c.persona.ja_register in ja and 'Henri' not in ja
    assert c.persona.name_ja not in scenario.role and c.persona.ja_register not in scenario.role
    assert scenario.name == LEGACY['scenario_01'].name   # the default place keeps the name


def test_a_label_that_once_carried_the_name_takes_the_one_format():
    """Twenty personas had labels with the name built in ('Officer Kato',
    'プランナーのアシュフォード') beside 'エドワード・ヘイル（仕立て屋）'
    everywhere else. Their characters now carry the role alone."""
    scenario, _ = compose_from_spec(SceneSpec(
        archetype='scenario_75', place=PARTS.archetypes['scenario_75'].default_place,
        character='ryuji_kato_75', events=()))
    assert scenario.speaker == 'Ryuji Kato (Officer)'
    assert scenario.speaker_translations == {'Japanese': '加藤 竜二（巡査）'}


PERSONAS = sorted((aid, c.id) for c in PARTS.characters.values() if c.persona
                  for aid in c.archetypes)


def test_personas_cover_every_archetype():
    assert {aid for aid, _ in PERSONAS} == set(LEGACY)


@pytest.mark.parametrize('aid,cid', PERSONAS)
def test_every_persona_label_is_name_then_role(aid, cid):
    c = PARTS.characters[cid]
    p = c.persona
    scenario, spec = compose_from_spec(SceneSpec(
        archetype=aid, place=PARTS.archetypes[aid].default_place, character=cid, events=()))
    assert spec.character == cid
    en_role, ja_role = c.speaker, c.speaker_translations['Japanese']
    assert scenario.speaker == f'{p.name_en} ({en_role})'
    assert scenario.speaker_translations == {'Japanese': f'{p.name_ja}（{ja_role}）'}
    # The role part is a role, not a second copy of the name.
    assert not set(p.name_en.split()) & set(en_role.split()), en_role
    assert not any(n in ja_role for n in p.name_ja.replace('・', ' ').split()), ja_role


def test_a_drawn_place_names_the_scene():
    """Shown through the translations only: `name` is the archetype's, the
    key sessions, task logs, mistakes and mastery are filed under."""
    from app.i18n import scenario_name
    aid = 'scenario_01'
    scenario, _ = compose_from_spec(SceneSpec(
        archetype=aid, place='rooftop_restaurant_with_view_over_city',
        character='waiter_01', events=()))
    place = PARTS.places['rooftop_restaurant_with_view_over_city']
    assert scenario.name == LEGACY[aid].name
    assert scenario_name(scenario, 'English') == f"{LEGACY[aid].name} · {place.text}"
    assert scenario.name_translations['Japanese'] == (
        f"{LEGACY[aid].name_translations['Japanese']} · {place.translations['Japanese']}")
    assert scenario.place_translations == place.translations


# sha256 of every legacy scenario's actor and greeting prompt, in both
# languages. Composed-scene fixes must not move a legacy prompt by a byte (the legacy actor gate was measured on exactly these); a
# deliberate legacy prompt change re-pins this in the same commit.
LEGACY_PROMPTS_SHA256 = '5bdd48f08ad1e7db94e4eab7b87041749673b0cbd90bea40a637ffbfe82d1320'


def test_legacy_prompts_are_byte_identical():
    from app.scenarios.builtins import SCENARIOS
    from app.session import build_actor_system_prompt, build_greeting_system_prompt
    h = hashlib.sha256()
    for sc in SCENARIOS:
        for lang in ('English', 'Japanese'):
            for build in (build_actor_system_prompt, build_greeting_system_prompt):
                extra = {'complication': 'x'} if build is build_greeting_system_prompt else {}
                h.update(build(sc, sc.tasks[0], language=lang, mood='calm', **extra).encode())
    assert h.hexdigest() == LEGACY_PROMPTS_SHA256


# ── drop-in schedule (plan PR 6) ─────────────────────────────────────────────

@pytest.fixture
def dropins_on(monkeypatch):
    import app.scenarios.compose as compose_mod
    monkeypatch.setattr(compose_mod, 'DROPIN_PROBABILITY', 1.0)


def test_about_half_of_composed_scenes_schedule_a_dropin():
    import app.scenarios.compose as compose_mod
    assert compose_mod.DROPIN_PROBABILITY == 0.5
    rng = random.Random(6)
    drawn = sum(compose(rng.choice(sorted(LEGACY)), rng)[1].dropin is not None
                for _ in range(2000))
    assert 900 < drawn < 1100


def test_no_dropin_is_scheduled_at_probability_zero(monkeypatch):
    import app.scenarios.compose as compose_mod
    monkeypatch.setattr(compose_mod, 'DROPIN_PROBABILITY', 0.0)
    rng = random.Random(6)
    for _ in range(500):
        _, spec = compose(rng.choice(sorted(LEGACY)), rng)
        assert spec.dropin is None
        assert schedule_dropin(spec, LEGACY['scenario_01'].tasks[:10]) == (
            LEGACY['scenario_01'].tasks[:10], spec)


def test_a_dropin_draw_leaves_the_rest_of_the_scene_alone(monkeypatch):
    """The drop-in is drawn after everything else, so raising the
    probability changes no seed's place, character, events or tasks."""
    import app.scenarios.compose as compose_mod
    monkeypatch.setattr(compose_mod, 'DROPIN_PROBABILITY', 0.0)
    before = [compose(f'scenario_{s % 80 + 1:02d}', random.Random(s)) for s in range(300)]
    monkeypatch.setattr(compose_mod, 'DROPIN_PROBABILITY', 1.0)
    after = [compose(f'scenario_{s % 80 + 1:02d}', random.Random(s)) for s in range(300)]
    for (sc0, sp0), (sc1, sp1) in zip(before, after):
        assert sc0 == sc1 and sp1.dropin is not None
        assert dataclasses.replace(sp1, dropin=None) == sp0


def _placed(seed, aid):
    scenario, spec = compose(aid, random.Random(seed))
    random.seed(seed)
    drawn = scenario.get_session_tasks()
    tasks, placed = schedule_dropin(spec, drawn)
    return spec, drawn, tasks, placed


def test_dropin_schedule_invariants_over_10k_seeds(dropins_on):
    ids = sorted(LEGACY)
    scheduled = 0
    for seed in range(10_000):
        aid = ids[seed % len(ids)]
        spec, drawn, tasks, placed = _placed(seed, aid)
        d = PARTS.dropins[spec.dropin.id]           # every archetype has one to draw
        assert d in PARTS.dropins_for(aid, spec.place)
        assert 1 <= spec.dropin.at_task < 10
        if placed.dropin is None:                    # no slot between two phase-2 tasks
            assert tasks == drawn
            assert not any(a.phase == b.phase == 2 for a, b in zip(drawn, drawn[1:]))
            continue
        scheduled += 1
        k = placed.dropin.at_task
        assert placed.dropin.id == d.id and tasks[k] is d.task
        assert tasks[:k] + tasks[k + 1:] == drawn and len(tasks) == len(drawn) + 1
        assert 0 < k < len(tasks) - 1                 # never first or last
        assert tasks[k - 1].phase == tasks[k + 1].phase == 2
        assert sum(t is d.task for t in tasks) == 1
    assert scheduled > 9_000


def test_the_slot_nearest_the_drawn_one_is_taken():
    from app.scenarios.models import Task
    one, two, three = (Task(goal=f'g{p}{i}', hint='', done_when='', phase=p)
                       for i, p in enumerate((1, 2, 3)))
    mid = [Task(goal=f'm{i}', hint='', done_when='') for i in range(4)]
    drawn = [one] + mid + [three]                    # slots between m0..m3: 2, 3, 4
    spec = SceneSpec(archetype='scenario_03', place=PARTS.archetypes['scenario_03'].default_place,
                     character=PARTS.archetypes['scenario_03'].default_character, events=(),
                     dropin=DropinSlot('dropin_queue_jumper', 1))
    assert [schedule_dropin(dataclasses.replace(spec, dropin=DropinSlot(spec.dropin.id, at)),
                            drawn)[1].dropin.at_task for at in (1, 3, 9)] == [2, 3, 4]
    assert schedule_dropin(spec, drawn, start=3)[1].dropin.at_task == 4
    assert schedule_dropin(spec, [one, two, three])[1].dropin is None


def test_a_spec_with_a_dropin_round_trips(dropins_on):
    for seed in range(200):
        scenario, spec = compose(f'scenario_{seed % 80 + 1:02d}', random.Random(seed))
        assert spec.dropin is not None
        assert spec.as_dict()['dropin'] == {'id': spec.dropin.id, 'at_task': spec.dropin.at_task}
        again = SceneSpec.from_dict(json.loads(json.dumps(spec.as_dict())))
        assert again == spec and compose_from_spec(again) == (scenario, spec)
        assert spec.signature() != dataclasses.replace(spec, dropin=None).signature()
        # The pool stays the archetype's: the drop-in's task joins only the session.
        assert dropin_task(spec) not in scenario.tasks


def test_a_vanished_or_unfit_dropin_is_dropped_on_rebuild():
    a = PARTS.archetypes['scenario_03']
    base = SceneSpec(archetype='scenario_03', place=a.default_place,
                     character=a.default_character, events=())
    for gone in ('dropin_that_was_removed', 'dropin_tow_truck'):     # unknown; not a cafe's
        _, spec = compose_from_spec(dataclasses.replace(base, dropin=DropinSlot(gone, 3)))
        assert spec.dropin is None and dropin_task(spec) is None
    _, spec = compose_from_spec(dataclasses.replace(
        base, dropin=DropinSlot('dropin_friend_calls_busy', 3)))
    assert spec.dropin == DropinSlot('dropin_friend_calls_busy', 3)
    assert dropin_task(spec) is PARTS.dropins['dropin_friend_calls_busy'].task


def test_speaker_at_names_the_dropin_on_its_task_only(dropins_on):
    from app.cli.state import Session
    from app.session import MAIN_SPEAKER
    spec, _, tasks, placed = _placed(3, 'scenario_03')
    sess = Session(language='English', scenario=None, tasks=tasks, mood='calm',
                   complication=None, user_id=1, db_session_id=1, scene=placed)
    k = placed.dropin.at_task
    assert [sess.speaker_at(i) for i in range(len(tasks))] == (
        [MAIN_SPEAKER] * k + [spec.dropin.id] + [MAIN_SPEAKER] * (len(tasks) - k - 1))
    assert Session(language='English', scenario=None, tasks=tasks, mood='calm',
                   complication=None, user_id=1, db_session_id=1).speaker_at(k) == MAIN_SPEAKER
