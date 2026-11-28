"""Scene parts: the pools a composed scene is drawn from.

An archetype is one of the 80 authored scenarios — the gradeable unit, since
its tasks are bound to its role. Around it the parts let a session vary what
the tasks do not depend on: the place (any place whose tags cover the
archetype's `requires_place_tags`), the character on the archetype's role (a
named persona), and ambient complications whose `requires_place_tags` the
place fits. A task that needs something of the place (a pool, a basement, an
airport) is drawn only where the place's tags satisfy
`goal_requires_place_tags`. A drop-in (an events.json row of kind 'dropin')
is a second character who interrupts once with one authored task of their
own, placed by its `archetypes` and `requires_place_tags`. Plan:
docs/plans/dynamic-scenarios.md.

Seeded from the scenario files by dev/tools/extract_parts.py and curated by
hand; dev/checks/check_parts.py holds the invariants. app/scenarios/compose.py
builds scenes from them.
"""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .models import Task

PARTS_DIR = Path(__file__).resolve().parent / "parts"

# The closed tag vocabulary. A place's tags are what an archetype or an event
# can require, so a misspelt tag would silently make a place ineligible
# everywhere; check_parts rejects anything not listed here.
#
# Three kinds: a venue tag names what the place IS (an archetype requires
# one), an attribute tag describes it (ambient complications require those),
# and a feature tag names something it has that a task may need (a goal
# requires those). A requirement may negate a tag with '!': "the express bus
# to the airport" is asked anywhere but at the airport.
VENUE_TAGS = frozenset({
    'restaurant', 'airline_counter', 'cafe', 'pharmacy', 'hotel_desk',
    'customs', 'car_rental', 'clothing_store', 'rail_ticketing', 'clinic_reception',
    'bank', 'rental_home', 'device_repair', 'bookstore', 'hair_salon',
    'gym', 'meeting_room', 'vehicle', 'museum', 'produce_market',
    'vet', 'bakery', 'post_office', 'bike_rental', 'cinema',
    'dry_cleaner', 'police_desk', 'tourist_info', 'souvenir_shop', 'phone_store',
    'furniture_store', 'hardware_store', 'spa', 'student_office', 'library',
    'music_store', 'florist', 'ice_cream', 'drive_thru', 'winery',
    'ski_rental', 'ticket_booth', 'campground', 'gallery', 'tailor',
    'electronics_store', 'insurance_office', 'house_for_sale', 'garage', 'dental',
    'optician', 'bus_info', 'ferry', 'bowling', 'escape_room',
    'karaoke', 'tattoo', 'antique_stall', 'food_stall', 'cooking_class',
    'yoga', 'concert_box_office', 'duty_free', 'shoe_repair', 'pool',
    'garden_center', 'airport_lounge', 'coworking', 'shared_hallway', 'emergency_room',
    'roadside', 'apartment_inspection', 'port_customs', 'review_office', 'loan_office',
    'event_planner', 'interview_room', 'airline_service', 'claims_office',
    'marketing_office',
})
ATTRIBUTE_TAGS = frozenset({
    'indoor', 'outdoor', 'busy', 'quiet', 'formal', 'casual',
    'counter', 'table_service', 'queue', 'transit', 'airport', 'waterfront',
})
FEATURE_TAGS = frozenset({
    'bedroom', 'basement', 'elevator', 'lobby', 'upstairs', 'parking',
    'terrace', 'lake', 'seaside', 'highway', 'swimming_pool', 'hospital',
    'big_screen', 'arcade', 'culinary_school', 'cafe_seating', 'large',
    'lumber_yard',
})
PLACE_TAGS = VENUE_TAGS | ATTRIBUTE_TAGS | FEATURE_TAGS


def fits(required, tags) -> bool:
    """Whether a place with `tags` meets `required`: every plain tag
    present, every '!tag' absent."""
    tags = set(tags)
    return all((r[1:] not in tags) if r.startswith('!') else (r in tags)
               for r in required)

EVENT_KINDS = ('complication', 'dropin')


@dataclass(frozen=True)
class Place:
    id: str
    text: str
    translations: Dict[str, str]
    tags: Tuple[str, ...]


@dataclass(frozen=True)
class Persona:
    name_en: str
    name_ja: str
    # Model-facing notes, in English like the rest of the actor prompt.
    trait: str
    ja_register: str


@dataclass(frozen=True)
class Character:
    id: str
    archetypes: Tuple[str, ...]
    role: str
    speaker: str
    speaker_translations: Dict[str, str]
    # None for an archetype's default character, which is the scenario's own
    # role verbatim — a default composition must equal the legacy scenario.
    persona: Optional[Persona]


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    text: str
    translations: Dict[str, str]
    requires_place_tags: Tuple[str, ...]
    # Empty means any archetype whose place carries the required tags.
    archetypes: Tuple[str, ...]


@dataclass(frozen=True)
class Dropin:
    """A character who interrupts the scene for one task of their own."""
    id: str
    text: str
    translations: Dict[str, str]
    requires_place_tags: Tuple[str, ...]
    # Never empty: a drop-in lands only where it was written to fit.
    archetypes: Tuple[str, ...]
    speaker: str
    speaker_translations: Dict[str, str]
    persona: Persona
    # Model-facing: what the drop-in does as it arrives.
    entry_brief: str
    # {'en': [...], 'ja': [...]}: words its opening line should carry so the
    # situation is recognisable (any one of them).
    anchor_terms: Dict[str, Tuple[str, ...]]
    # Authored, never generated: {'English': ..., 'Japanese': ...}.
    exit_line: Dict[str, str]
    task: Task


@dataclass(frozen=True)
class AltRole:
    character_id: str
    threads: Tuple[str, ...]


@dataclass(frozen=True)
class Archetype:
    id: str
    requires_place_tags: Tuple[str, ...]
    default_place: str
    default_character: str
    # goal -> tags its place must satisfy (see fits); a goal not listed is
    # drawn at every eligible place.
    goal_requires_place_tags: Dict[str, Tuple[str, ...]]
    # goal -> lexicon terms it uses without needing them of the place ("a
    # beach read", the learner's own basement); check_parts only.
    lexicon_waivers: Dict[str, Tuple[str, ...]]
    alt_roles: Tuple[AltRole, ...]


@dataclass(frozen=True)
class Parts:
    archetypes: Dict[str, Archetype]
    places: Dict[str, Place]
    characters: Dict[str, Character]
    events: Dict[str, Event]
    dropins: Dict[str, Dropin]

    def eligible_places(self, archetype_id: str) -> List[Place]:
        need = self.archetypes[archetype_id].requires_place_tags
        return [p for p in self.places.values() if fits(need, p.tags)]

    def goal_fits(self, archetype_id: str, goal: str, place_id: str) -> bool:
        need = self.archetypes[archetype_id].goal_requires_place_tags.get(goal, ())
        return fits(need, self.places[place_id].tags)

    def characters_for(self, archetype_id: str) -> List[Character]:
        return [c for c in self.characters.values() if archetype_id in c.archetypes]

    def events_for(self, archetype_id: str, place_id: str) -> List[Event]:
        tags = self.places[place_id].tags
        return [e for e in self.events.values()
                if (not e.archetypes or archetype_id in e.archetypes)
                and fits(e.requires_place_tags, tags)]

    def dropins_for(self, archetype_id: str, place_id: str) -> List[Dropin]:
        tags = self.places[place_id].tags
        return [d for d in self.dropins.values()
                if archetype_id in d.archetypes and fits(d.requires_place_tags, tags)]


def _read(directory: Path, name: str) -> list:
    with open(directory / f"{name}.json", encoding="utf-8") as f:
        return json.load(f)


def _persona(raw: Optional[dict]) -> Optional[Persona]:
    if raw is None:
        return None
    return Persona(name_en=raw["name_en"], name_ja=raw["name_ja"],
                   trait=raw["trait"], ja_register=raw["ja_register"])


def _dropin(e: dict) -> Dropin:
    t = e["task"]
    return Dropin(
        id=e["id"], text=e["text"], translations=e["translations"],
        requires_place_tags=tuple(e["requires_place_tags"]), archetypes=tuple(e["archetypes"]),
        speaker=e["speaker"], speaker_translations=e["speaker_translations"],
        persona=_persona(e["persona"]), entry_brief=e["entry_brief"],
        anchor_terms={k: tuple(v) for k, v in e["anchor_terms"].items()},
        exit_line=e["exit_line"],
        task=Task(goal=t["goal"], hint=t["hint"], done_when=t["done_when"],
                  phase=t["phase"], translations=t["translations"]),
    )


def load_parts(directory: Path = PARTS_DIR) -> Parts:
    """Read the four part files into typed, id-keyed pools. Shape only:
    references and vocabulary are check_parts' job."""
    archetypes = {
        a["id"]: Archetype(
            id=a["id"],
            requires_place_tags=tuple(a["requires_place_tags"]),
            default_place=a["default_place"],
            default_character=a["default_character"],
            goal_requires_place_tags={g: tuple(t) for g, t
                                      in a["goal_requires_place_tags"].items()},
            lexicon_waivers={g: tuple(t) for g, t in a["lexicon_waivers"].items()},
            alt_roles=tuple(AltRole(r["character_id"], tuple(r["threads"]))
                            for r in a["alt_roles"]),
        )
        for a in _read(directory, "archetypes")
    }
    places = {
        p["id"]: Place(id=p["id"], text=p["text"], translations=p["translations"],
                       tags=tuple(p["tags"]))
        for p in _read(directory, "places")
    }
    characters = {
        c["id"]: Character(
            id=c["id"], archetypes=tuple(c["archetypes"]), role=c["role"],
            speaker=c["speaker"], speaker_translations=c["speaker_translations"],
            persona=_persona(c["persona"]),
        )
        for c in _read(directory, "characters")
    }
    rows = _read(directory, "events")
    events = {
        e["id"]: Event(
            id=e["id"], kind=e["kind"], text=e["text"], translations=e["translations"],
            requires_place_tags=tuple(e["requires_place_tags"]),
            archetypes=tuple(e["archetypes"]),
        )
        for e in rows if e["kind"] != "dropin"
    }
    dropins = {e["id"]: _dropin(e) for e in rows if e["kind"] == "dropin"}
    return Parts(archetypes=archetypes, places=places, characters=characters, events=events,
                 dropins=dropins)
