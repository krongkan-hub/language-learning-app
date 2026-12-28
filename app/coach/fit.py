"""What the situation pass and Level up may add to a turn.

Its prompt allows three kinds of bullet, and the model files ordinary polish
under them. Issue #88: "It's okay, I can wait." → "I understand, but may I ask
for a blanket?" and "If you can't" → "If you are unable to" both came with a
politeness reason and were drilled. The reason cannot be trusted, so the
learner's own words decide whether there is a register to fix: a bare command,
slang to a stranger, stiff language to a friend, a plain form in Japanese.
"""
import difflib
import re

from ..llm import _looks_untranslated
from .check import net_corrections
from .filters import _EN_MORE_POLITE, _LATIN_TOKEN
from .tables.feedback import _POLITE_ALREADY
from .verdict import CLEAN_SENTINEL, LEVEL_UP_MARKER, is_clean_verdict

_BARE_COMMAND = re.compile(
    r"^(?:hey,? |now,? |just )?(?:give|bring|get|show|tell|make|hand|fetch|hurry|i want you to|"
    r"you (?:have to|must|need to))\b", re.IGNORECASE)
_SLANG = re.compile(r"\b(?:you guys|yeah|gonna|wanna|gimme|dude|bro)\b", re.IGNORECASE)
_TOO_STIFF = re.compile(r'too (?:formal|stiff)|less formal|more casual', re.IGNORECASE)
# Someone the learner speaks to plainly. Nothing is too blunt for them: a plain
# 「一緒に来る？」 to a close friend came back drilled as 来られますか.
_PEER = re.compile(r'\b(?:friend|classmate|roommate|sibling|brother|sister|cousin)\b', re.IGNORECASE)
_LATE = re.compile(r'\blate\b', re.IGNORECASE)

# A Level up that changes who is speaking or doing: "It is possible to check
# in early" → "You can check in early" (issue #88).
_PRONOUN = re.compile(r'\b(?:i|you|he|she|it|we|they)\b', re.IGNORECASE)
_PAIR = re.compile('"(.*?)"\\s*→\\s*"(.*?)"')


def _same_message(said: str, better: str) -> bool:
    """At least half of the learner's words survive: polish, not a new sentence."""
    words = [w.lower() for w in _LATIN_TOKEN.findall(said)]
    kept = {w.lower()[:4] for w in _LATIN_TOKEN.findall(better)}
    return sum(w[:4] in kept for w in words) * 2 >= len(words)


def _is_register_fix(said: str, reason: str, to_a_peer: bool) -> bool:
    polite = any(marker in said.lower() for marker in _POLITE_ALREADY)
    if _TOO_STIFF.search(reason):
        return True
    if _LATE.search(said):
        return True                      # the apology net's bullet
    if polite or to_a_peer:
        return False
    if _BARE_COMMAND.search(said.strip()):
        return True
    reason = reason.lower()
    return bool(_SLANG.search(said) and (
        _EN_MORE_POLITE.search(reason) or 'informal' in reason or 'too casual' in reason))


def english(feedback: str, user_input: str, corrected: list, situation: str = '') -> tuple:
    """([[wrong, right, reason]], level_up_lines) worth keeping from the
    situation pass, given the phrases the grammar check already corrected."""
    parts = LEVEL_UP_MARKER.split(feedback, maxsplit=1)
    low = user_input.lower()
    # "Give me" → "Could I have" stands beside "two bottle" → "two bottles"; a
    # rewrite of the whole corrected phrase would drill it twice.

    def touches_a_fix(quote):
        start = low.find(quote.lower().strip(' .?!'))
        end = start + len(quote.strip(' .?!'))
        return start == -1 or any(
            low.find(c.lower()) < end and start < low.find(c.lower()) + len(c)
            for c in corrected)

    extra = [[said, better, reason] for said, better, reason in net_corrections(parts[0])
             if _is_register_fix(said, reason, bool(_PEER.search(situation)))
             and not any(c.lower() in said.lower() for c in corrected)]
    kept = []
    for line in parts[1].split('\n') if len(parts) == 2 else ():
        pair = _PAIR.search(line)
        if not pair or touches_a_fix(pair.group(1)):
            continue
        had, has = ({w.lower() for w in _PRONOUN.findall(side)} for side in pair.groups())
        if has <= had and _same_message(*pair.groups()):
            kept.append(line.strip())
    return extra, '\n'.join(kept)


_JA_POLITE = ('ます', 'です', 'ください', 'ました', 'ません', 'でした', 'ましょう', 'でしょう')
_JA_STIFF = ('恐れ入り', 'でしょうか', 'いただけ', 'ございま', 'ご都合', 'お伺い', '申し上げ')


def _is_ja_register_fix(said: str, better: str, to_a_peer: bool) -> bool:
    if any(s in said for s in _JA_STIFF) and not any(s in better for s in _JA_STIFF):
        return True
    if '遅' in said and any(a in better and a not in said for a in ('すみません', '申し訳')):
        return True                      # late, and no apology for it
    return not to_a_peer and not any(p in said for p in _JA_POLITE) and any(
        p in better for p in _JA_POLITE)


def japanese(feedback: str, situation: str = '') -> str:
    """The situation pass's block with only its register bullets."""
    parts = LEVEL_UP_MARKER.split(feedback, maxsplit=1)
    lines = [f'- ❌ "{said}" → ✅ "{better}"' + (f' ({reason})' if reason else '')
             for said, better, reason in net_corrections(parts[0])
             if _is_ja_register_fix(said, better, bool(_PEER.search(situation)))]
    head = '💡 Feedback:\n' + '\n'.join(lines) if lines else f'💡 Feedback: {CLEAN_SENTINEL}'
    return head + (f'\n\n⬆️ Level up:\n{parts[1].strip()}' if len(parts) == 2 else '')


# One case particle for another is grammar, whatever section the model filed it
# under: 「紙の時刻表がください」 → 「を」 came back as optional polish (issue
# #88). は, も, へ and から are not here, because swapping those is often a
# choice; nor is を/が before たい, where both are right.
_CASE_SWAPS = {('が', 'を'), ('を', 'が'), ('を', 'に'), ('を', 'で'), ('に', 'で'),
               ('で', 'に'), ('に', 'と')}


def _is_case_fix(said: str, better: str) -> bool:
    said, better = (t.strip(' 。！？!?') for t in (said, better))
    ops = [op for op in difflib.SequenceMatcher(None, said, better, autojunk=False).get_opcodes()
           if op[0] != 'equal']
    if len(ops) != 1:
        return False
    _, i1, i2, j1, j2 = ops[0]
    swap = (said[i1:i2], better[j1:j2])
    return swap in _CASE_SWAPS and i1 > 0 and not (
        set(swap) == {'が', 'を'} and 'たい' in said[i2:])


def ja_level_up(feedback: str) -> str:
    """A Japanese block with its Level up read again: a case-particle fix
    becomes a correction, and a line that turns polite Japanese plain goes
    (「食べたいです」 → 「食べたい」 to station staff, issues #37 and #88)."""
    parts = LEVEL_UP_MARKER.split(feedback, maxsplit=1)
    if len(parts) < 2:
        return feedback
    fixes, kept = [], []
    for line in parts[1].split('\n'):
        pair = _PAIR.search(line)
        if not pair:
            continue
        said, better = pair.groups()
        # 持って入る → 持tonesうれる: the model lost the script mid-word.
        if _looks_untranslated(better, 'Japanese') and not _looks_untranslated(said, 'Japanese'):
            continue
        if _is_case_fix(said, better):
            fixes.append(f'- ❌ "{said}" → ✅ "{better}" {line[pair.end():].strip()}'.rstrip())
        elif not (any(p in said for p in _JA_POLITE)
                  and not any(p in better for p in _JA_POLITE)):
            kept.append(line.strip())
    head = parts[0].rstrip()
    if fixes:
        head = '\n'.join(([] if is_clean_verdict(head, 'Japanese') else [head]) + fixes)
        if not head.startswith('💡 Feedback:'):
            head = '💡 Feedback:\n' + head
    return head + ('\n\n⬆️ Level up:\n' + '\n'.join(kept) if kept else '')
