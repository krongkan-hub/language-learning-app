"""The plain English grammar check: which of the learner's words are wrong.

COACH_SYS asks one reply for a verdict, bullets, reasons and polish, under a
strong bias to "Perfectly natural!". On whole turns (dev/evals/
eval_coachturns.py, issue #88) that hid real errors under Level up, called
three errors natural, and drilled rewrites of correct sentences. Asked only to
repeat a sentence with its mistakes fixed, the same 7B fixed 40 of 44 errors
in the dev sentences and changed 0 of 26 correct ones.

So for English the check decides and this module reads the difference: a
sentence repeated unchanged is correct, and each changed stretch is one
❌ → ✅ bullet quoting the learner's own words. The same prompt does not work
in Japanese (14 of 51 fixed, 3 of 41 correct ones changed), which keeps the
coach prompt and its nets.
"""
import difflib
import re

from .filters import _introduces_new_content
from .verdict import _CORRECTION_BULLET

# Greedy: the check has one right answer, and a sampled one changed between runs.
CHECK_OPTS = {'temperature': 0.0, 'max_tokens': 250}
REASON_OPTS = {'temperature': 0.0, 'max_tokens': 40}

CHECK_SYS = """\
A learner of English wrote the sentence below. Correct ONLY real mistakes in \
grammar, spelling or word form. Keep every other word, the meaning, the \
politeness and the punctuation exactly as they are. Casual sentences and \
fragments are fine. If there is no mistake, repeat the sentence unchanged. \
Reply with the sentence only, in English."""

REASON_SYS = """\
You explain corrections to a learner of English. You get a wrong phrase and \
its correction. Say which grammar rule the change follows, in at most twelve \
words. Describe only the change that was made. Never repeat the correction."""
_REASON_EXAMPLES = (
    ('he drive to', 'he drives to', 'he/she/it takes "-s" on the verb'),
    ('has ate lunch', 'has eaten lunch', 'after "has", use the past participle "eaten"'),
    ('good in cooking', 'good at cooking', '"good" is followed by "at"'),
    ('these shoe', 'these shoes', 'after "these", the noun is plural'),
)

# A terminator then a space, unless the full stop belongs to an abbreviation.
_SENTENCE_END = re.compile(r'(?<=[.?!])(?<!\b[ap]\.m\.)(?<!\bMr\.)(?<!\bDr\.)(?<!\bMrs\.)\s+',
                           re.IGNORECASE)
# 3pm and 3 pm are the same two words.
_WORD = re.compile(r"[0-9]+(?:[.,:][0-9]+)*|[A-Za-z]+(?:['’.-][A-Za-z0-9]+)*")

_CJK = re.compile('[\u3040-\u30ff\u4e00-\u9fff]')

# Pairs that are the same words written another way, never a mistake.
_EXPAND = (("can't", 'can not'), ('cannot', 'can not'), ("won't", 'will not'),
           ("n't", ' not'), ("'m", ' am'), ("'re", ' are'), ("'ll", ' will'),
           ("'ve", ' have'), ("it's", 'it is'), ("that's", 'that is'),
           ('okay', 'ok'))


def sentences(text: str) -> list:
    """The learner's sentences, each with its own terminator."""
    return [s for s in _SENTENCE_END.split(text.strip()) if _WORD.search(s)]


def _plain(text: str) -> str:
    text = text.replace('’', "'").lower()
    for short, full in _EXPAND:
        text = text.replace(short, full)
    return re.sub(r'[^a-z0-9]', '', text)


def _edits(said: str, fixed: str) -> list:
    """[(start, end, start, end)]: word ranges of `said` and `fixed` that
    differ, each widened by its neighbours so the quote can be read
    and retyped, and joined where they then touch."""
    a, b = list(_WORD.finditer(said)), list(_WORD.finditer(fixed))
    matcher = difflib.SequenceMatcher(
        None, [w.group().lower() for w in a], [w.group().lower() for w in b], autojunk=False)
    joined = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            continue
        # An added word needs its phrase: "a deluxe room", not "a deluxe".
        reach = 2 if tag == 'insert' else 1
        after = min(reach, len(a) - i2, len(b) - j2)
        before = min(2 if after else 3, i1, j1)
        edit = [i1 - before, i2 + after, j1 - before, j2 + after]
        if joined and edit[0] < joined[-1][1]:
            joined[-1][1], joined[-1][3] = edit[1], edit[3]
        else:
            joined.append(edit)
    return [(a[i1].start(), a[i2 - 1].end(), b[j1].start(), b[j2 - 1].end())
            for i1, i2, j1, j2 in joined if i1 < i2 and j1 < j2]


# "It is possible to check in early?" asks with statement word order. The check
# reads it as a statement and leaves it, and COACH_SYS answered "You can check
# in early" (issue #88).
_IT_IS_QUESTION = re.compile(
    r'^(?P<it>it is|it\'s) (?P<rest>(?:possible|okay|ok|allowed|necessary) (?:to|if|for)\b.*\?)$',
    re.IGNORECASE)


def _in_question_order(sentence: str) -> str:
    return _IT_IS_QUESTION.sub(lambda m: f"Is it {m.group('rest')}", sentence)


def corrections(said: str, fixed: str) -> list:
    """[(wrong, right)] between the learner's sentence and the checked one."""
    fixed = _in_question_order(fixed.strip().split('\n')[0].strip().strip('"'))
    if not fixed or _CJK.search(fixed) or _plain(said) == _plain(fixed):
        return []
    pairs = []
    for i1, i2, j1, j2 in _edits(said, fixed):
        wrong, right = said[i1:i2], fixed[j1:j2]
        if _plain(wrong) == _plain(right) or _introduces_new_content(right, wrong, said):
            continue
        pairs.append((wrong, right))
    return pairs


def known_reason(wrong: str, right: str) -> str:
    """The reason when the change itself says it: one word added or taken out,
    a for an, or a question put in question order. '' when the model has to
    explain."""
    words = right.split()
    a, b = wrong.lower().split(), right.lower().split()
    for i, word in enumerate(b):
        if b[:i] + b[i + 1:] == a:
            return (f'"{word}" is missing before "{words[i + 1]}"' if i + 1 < len(b)
                    else f'"{word}" is missing after "{words[i - 1]}"')
    for i, word in enumerate(a):
        if a[:i] + a[i + 1:] == b:
            return f'"{word}" is not needed here'
    changed = [(x, y) for x, y in zip(a, b) if x != y] if len(a) == len(b) else []
    if changed == [('a', 'an')]:
        return '"an" before a vowel sound'
    if changed == [('an', 'a')]:
        return '"a" before a consonant sound'
    for i, word in enumerate(b[:-1]):
        if a != b and a[:i] + [b[i + 1], word] == b[:i] + a[i:i + 2]:
            return f'here "{word}" comes before "{words[i + 1]}"'
    return ''


def clean_reason(reply: str, right: str) -> str:
    """One line without brackets, since it is printed inside ( ). '' for a
    reason that only says the correction again: no reason beats that one."""
    line = re.sub(r'[()]', '', reply.strip().split('\n')[0].strip().rstrip('.'))
    return '' if _CJK.search(line) or _plain(line) in _plain(right) else line


def joined(sentence: str, bullets: list) -> list:
    """Up to two bullets a sentence; three or more become one, quoted from the
    first change to the last, so the learner retypes a sentence once instead of
    in pieces (issue #88: three corrections were three drills)."""
    if len(bullets) < 3:
        return bullets
    low = sentence.lower()
    spans = [(low.find(w.lower()), low.find(w.lower()) + len(w), r) for w, r, _ in bullets]
    if any(start == -1 for start, _, _ in spans) or any(
            a[1] > b[0] for a, b in zip(spans, spans[1:])):
        return bullets
    start, end = spans[0][0], spans[-1][1]
    right, at = '', start
    for s, e, fixed in spans:
        right += sentence[at:s] + fixed
        at = e
    reasons = list(dict.fromkeys(b[2] for b in bullets if b[2]))
    return [[sentence[start:end], right, '; '.join(reasons)]]


def check_request(sentence: str) -> tuple:
    return ([{'role': 'system', 'content': CHECK_SYS},
             {'role': 'user', 'content': sentence}], 'coach')


def reason_request(wrong: str, right: str) -> tuple:
    messages = [{'role': 'system', 'content': REASON_SYS}]
    for was, now, reason in _REASON_EXAMPLES:
        messages += [{'role': 'user', 'content': f'Wrong: {was}\nCorrect: {now}'},
                     {'role': 'assistant', 'content': reason}]
    messages.append({'role': 'user', 'content': f'Wrong: {wrong}\nCorrect: {right}'})
    return messages, 'coach_reason'


def net_corrections(feedback: str) -> list:
    """[(wrong, right, reason)] of the bullets a net wrote."""
    out = []
    for line in feedback.split('\n'):
        pair = _CORRECTION_BULLET.search(line)
        if pair:
            out.append((*pair.groups(), line[pair.end():].strip().strip('()')))
    return out
