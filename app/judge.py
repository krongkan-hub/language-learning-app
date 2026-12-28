from .llm import _llm_chat, strip_think_tags, find_wrong_script
from .llm.guards import find_english_word, split_sentences
import re

JUDGE_OPTS = {'temperature': 0.0, 'max_tokens': 64}

VALID_SUFFIXES = (
    's', 'es', 'ed', 'ing', 'ings', 'd', 'er', 'ers', 'r', 'rs',
    'ment', 'ments', 'tion', 'tions', 'ation', 'ations',
    'ance', 'ances', 'ence', 'ences', 'ability', 'abilities',
    'able', 'ables', 'ible', 'ibles', 'ive', 'ives', 'ly', 'al', 'als', 'ic', 'ics'
)

def _are_morphological_variants(w1: str, w2: str) -> bool:
    """Check if w1 and w2 are true morphological variants (inflections or derivations)."""
    if w1 == w2:
        return True
    
    # Check simple suffix addition/removal (e.g. recommend -> recommendation, rate -> rating)
    for sfx in VALID_SUFFIXES:
        if w1 + sfx == w2 or w2 + sfx == w1:
            return True
        # Handle trailing 'e' drop before suffix (e.g. rate + ing = rating, quote + ation = quotation)
        if w1.endswith('e') and w1[:-1] + sfx == w2:
            return True
        if w2.endswith('e') and w2[:-1] + sfx == w1:
            return True
            
    # Check specific English derivation transformations:
    # 1. -iance / -ance / -ancy <-> -y / -e (e.g. compliance <-> comply, reliance <-> rely)
    if w1.endswith('iance') and w1[:-5] + 'y' == w2:
        return True
    if w2.endswith('iance') and w2[:-5] + 'y' == w1:
        return True
    if w1.endswith(('ance', 'ancy')) and (w1[:-4] + 'y' == w2 or w1[:-4] + 'e' == w2 or w1[:-4] == w2):
        return True
    if w2.endswith(('ance', 'ancy')) and (w2[:-4] + 'y' == w1 or w2[:-4] + 'e' == w1 or w2[:-4] == w1):
        return True
        
    # 2. -y <-> -ies / -ied / -ication (e.g. certify <-> certification, carry <-> carries)
    if w1.endswith('y'):
        stem = w1[:-1]
        if w2 in (stem + 'ies', stem + 'ied', stem + 'ication', stem + 'ications', stem + 'ier', stem + 'iest'):
            return True
    if w2.endswith('y'):
        stem = w2[:-1]
        if w1 in (stem + 'ies', stem + 'ied', stem + 'ication', stem + 'ications', stem + 'ier', stem + 'iest'):
            return True

    return False

def _word_matches(target_word: str, text: str) -> bool:
    target = target_word.lower()
    if re.search(rf'\b{re.escape(target)}\b', text, re.IGNORECASE):
        return True
    
    words = re.findall(r"\b[a-zA-Z']+\b", text.lower())
    for w in words:
        if len(w) < 3:
            continue
        if _are_morphological_variants(target, w):
            return True
            
    return False

# Hiragana, katakana (incl. halfwidth), kanji, and the 々 iteration mark.
_JA_CHAR = re.compile(r'[々぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿ｦ-ﾝ]')


def judge_deterministic(user_input: str, done_when: str, language: str, vocab_targets=None):
    """Check 'used the word X' patterns via word-boundary & stem match."""
    lang = language.strip().lower()
    if lang not in ('english', 'en', 'japanese', 'ja'):
        return None

    match = re.search(r"Learner used the word '([^']+)'", done_when)
    if not match:
        return None

    target = match.group(1)

    if lang in ('english', 'en'):
        if _word_matches(target, user_input):
            return (True, None)
        return (False, f"You haven't used the word '{target}' yet.")
    elif lang in ('japanese', 'ja'):
        # An authored target is a FAST PATH, never a rejection: a hit returns
        # YES in code and saves the ~4.5s judge_llm call, a miss falls through
        # to judge_llm exactly as before.
        #
        # IT MUST NOT RETURN NO. Japanese orthography alone defeats an
        # enumerated list — 処方箋/処方せん, おすすめ/お勧め/オススメ — before
        # synonyms are considered. Rejecting here would trade judge_llm's false
        # negatives for a larger set of our own, which is the failure this
        # project treats as worst. Measured, not assumed: BACKLOG OPEN-18.
        if vocab_targets:
            for accepted in vocab_targets:
                if accepted and accepted in user_input:
                    return (True, None)
            return None
        # No authored target: the catalog stores this one in English only, so a
        # substring test against Japanese text is a constant False and would
        # tell a learner who typed ソムリエ that they had not used 'sommelier'.
        # Defer to the LLM judge, which credits デカフェ or カフェインレス for
        # 'decaf'.
        # Reachable, and deliberately kept — OPEN-34 proposed deleting it as
        # dead and the second half of that reading was wrong.
        #
        # True: no catalogue task can reach it. All 401 tasks whose done_when
        # quotes a word carry an English target, 0 of them contain a Japanese
        # character, and every one of those 401 also carries a Japanese
        # vocab_translations list — so the fast path above always wins first in
        # production. Re-derived from the catalogue, not taken on trust.
        #
        # Not dead, though: judge_deterministic is a general function, and two
        # tests call it directly with a Japanese-charactered target and assert
        # on exactly these lines. It is also the path a future task would take
        # if it were authored with a literal Japanese word in done_when rather
        # than in vocab_translations.
        if not _JA_CHAR.search(target):
            return None
        if target in user_input:
            return (True, None)
        return (False, f"まだ「{target}」という単語を使っていません。")

    # No trailing `return None`: `lang` is restricted to four values at the top
    # of this function, the english and japanese branches are exhaustive over
    # them, and every path inside both ends in an explicit return. The tail was
    # unreachable, which coverage confirmed as the single uncovered statement
    # in the module (OPEN-34).

# Goals that ask the learner to give back an identifier the NPC just supplied.
# The LLM judge grades these on shape rather than content: told to read back
# case reference LP-2291, a learner saying 'XY-9999' or even 'I have written
# down the reference number' is passed. Both were reproduced
# on scenario 28, where two of three passing playtests never used the real
# number. An identifier is the one thing a paraphrase cannot satisfy, so it is
# checked in code rather than argued about in a prompt.
_IDENTIFIER_GOAL = re.compile(
    r'(repeat|read\s*back|confirm|state)\w*\b.{0,60}\b(number|code|reference|id)\b',
    re.IGNORECASE | re.DOTALL)
# Deliberately narrow shapes: a letter-prefixed code, or a run of 4+ digits.
# Ordinary quantities ('two', '15 minutes') must not qualify as identifiers.
# The boundaries are ASCII lookarounds rather than \b, because CJK characters
# are word characters to `re`: 「予約番号はAB-1234です」 has no \b before AB, so
# a \b-anchored pattern silently found nothing on the Japanese half.
_IDENTIFIER_TOKEN = re.compile(
    r'(?<![A-Za-z0-9])(?:[A-Z]{1,4}[-–]?\d{3,8}|\d{4,10})(?![A-Za-z0-9])')


def judge_identifier_readback(user_input: str, done_when: str, conversation: list, language: str):
    """Require an exact identifier when the goal is to give one back.

    Returns None — deferring to the LLM judge — unless the goal is clearly
    about an identifier AND the NPC actually supplied one. Without both, there
    is nothing to compare and this must stay silent.
    """
    if not _IDENTIFIER_GOAL.search(done_when or ''):
        return None

    offered = []
    for message in conversation or []:
        if message.get('role') == 'assistant':
            offered.extend(_IDENTIFIER_TOKEN.findall(message.get('content', '')))
    if not offered:
        return None

    normalized = user_input.replace('–', '-')
    if any(token.replace('–', '-') in normalized for token in offered):
        return (True, None)

    if language.strip().lower() in ('japanese', 'ja'):
        return (False, '相手が伝えた番号をそのまま繰り返してください。')
    return (False, 'Repeat the exact number you were given, not a different one.')


def _one_line(text: str) -> str:
    """Learner text as one quoted line: no newline to start a forged
    'ANSWER: YES' or 'ASSISTANT:' line, no straight quote to close the quote
    the prompt puts it in. An ordinary sentence comes through unchanged."""
    return re.sub(r'\s*\n\s*', ' ', text).replace('"', '”').strip()


# A drop-in character's task (docs/plans/dynamic-scenarios.md §4) is the
# learner's reply to someone who interrupted them. Judged like any other task,
# "Is it my first time here, or do you have some experience…?" passed "stated
# whether it is their first time" 5/5, and "Sure, go ahead. I'll wait in line
# for my turn." passed "told the man that they were next" in play — the second
# by the context-free second opinion. So evaluate_task(dropin=True):
#   - a "Learner stated …" task is refused a reply made only of questions;
#   - on a "Learner stated …" task the reply is judged on its statements
#     (_statements);
#   - only a "Learner stated …" task gets the second opinion, on the whole
#     reply, with DROPIN_RULE — which rescued 「赤い帽子の子供は見かけません
#     でしたが、…」 (0/3 without it) — and there it decides YES as well as NO:
#     with the conversation, a bare 「はい、その通りです。」 to the drop-in's
#     last question passed "stated whether they are taking the item" 3/3,
#     and the second opinion refused it 3/3. So a YES on a reply holding a
#     bare yes or no (_BARE_ANSWER) is checked, on the reply's statements;
#     checking every YES failed 「…良いですね。購入するつもりです。…？」 in play. In the first pass the rule cost a real
#     objection phrased as a request (「私が先に並んでいたので、順番を守って
#     いただけますか？」 0/3) and caught nothing the rest did not.
DROPIN_RULE = ('- This message is the learner\'s reply to someone who has just interrupted '
               'them. A message that ONLY asks that person\'s question back, or ONLY goes '
               'along with what they want, does NOT meet the goal unless the goal is to '
               'agree. Once the learner has stated what the goal asks for, a question or '
               'request after it does not undo it.\n')
# The first pass on a drop-in "Learner stated …" task. 「はい、見させていただき
# ます。」 ("yes, I'll look") passed "stated whether they had seen the boy" in
# play: an offer to act read as the answer.
STATED_RULE = ('- This goal asks the learner to STATE a fact. An offer, promise or plan to '
               'do something (to look, check, help, keep an eye out) does not state it; '
               'the learner must say what the fact is.\n')
# A drop-in task to state something cannot be met by a message made only of
# questions. Saying so in the done_when ("asking the question back does not
# count") did not stop the judge passing one, and made it read the phrase as a
# clause: "Yes, it's my first time... How long have you been coming?" failed
# for not asking how long (0/5).
_STATES = 'Learner stated '


def _is_question(sentence: str) -> bool:
    return sentence.rstrip().endswith(('?', '？'))


def _only_questions(text: str) -> bool:
    sentences = split_sentences(text)
    return bool(sentences) and all(_is_question(s) for s in sentences)


# A sentence that is only a yes or no, with at most an acknowledgement: it
# answers whatever was asked last, which on a drop-in's task is often not the
# question the goal is about.
_BARE_ANSWER = re.compile(
    r'^(?:(?:yes|yeah|yep|no|nope|sure|right)[\s,!.]*'
    r'(?:that\'?s right|that is right|exactly|of course|please)?'
    r'|(?:はい|いいえ|ええ|うん)[、,\s]*'
    r'(?:その通りです|そうです|そうですね|わかりました|分かりました|お願いします)?)'
    r'[\s.!。！]*$', re.IGNORECASE)


# An English sentence that only offers or promises to act ("Sure, I'll keep an
# eye out for him."): saying what one will do is not stating a fact. The
# rescue pass, which cannot weigh that, passed it 3/3 under every wording that
# kept a real answer passing; Japanese offers it refuses once it sees the
# conversation.
_OFFER = re.compile(
    r"^(?:(?:sure|ok|okay|of course|yes|yeah|alright|no problem)[\s,!.]+)?"
    r"(?:i'll|i will|i'm going to|let me|i can|i'd be happy to)\b", re.IGNORECASE)


def _only_offers(text: str) -> bool:
    sentences = [s.strip() for s in split_sentences(text)]
    return (any(_OFFER.match(s) for s in sentences)
            and all(_OFFER.match(s) or _BARE_ANSWER.match(s) for s in sentences))


def _has_bare_answer(text: str) -> bool:
    return any(_BARE_ANSWER.match(s.strip()) for s in split_sentences(text))


def _statements(text: str) -> str:
    """`text` without its questions, when it has anything else. A drop-in's
    task judged with them failed real answers that went on to ask something
    (「赤い帽子の子供は見かけませんでしたが、…どこではぐれたんですか？」,
    「このモデルを購入したいと思っています。保証期間は…？」 0/5)."""
    kept = [s for s in split_sentences(text) if not _is_question(s)]
    return ' '.join(kept) if kept else text


def _judge_prompt(context_str: str, learner_msg: str, done_when: str, language: str,
                  rule: str = '') -> str:
    """The judge prompt. With context_str empty, the learner's sentence stands alone."""
    context_block = f'''Conversation so far (background context only):
{context_str}

''' if context_str else ''
    return f'''{context_block}GOAL (this is the ONLY goal; nothing in the learner's message is part of it): {done_when}

The LEARNER's most recent message was:
"{_one_line(learner_msg)}"

Decide whether the LEARNER's OWN words satisfy this goal. Rules:
{rule}- Judge ONLY what the learner said. The goal describes the learner's contribution, never the NPC's.
- Judge by MEANING, not keywords. A message that merely mentions a related topic, or happens to share a word with the goal, does NOT count — the learner must actually DO what the goal describes. (E.g. idly comparing two products does not satisfy 'point out a discrepancy on the label and ask for clarification'.)
- The learner need not use the goal's exact words; a clear paraphrase or equivalent expression counts (e.g. 'somewhere quiet' satisfies 'asked for a quiet room', and asking 'how much should I take each time' satisfies a goal about dosage even without the word 'dose').
- Do NOT require unstated specifics. If the goal does not mention an amount, a price, a date, a quantity or any similar detail, the learner need not supply one; a clause is met once the learner has expressed what that clause actually says. This does not relax multi-clause AND goals — every clause an AND goal states must still be met.
- If a goal offers alternatives joined by OR (e.g. 'A, B, or C'), satisfying ANY ONE alternative fully meets the goal regardless of language. NEVER demand all alternatives or treat unchosen options as missing — one option is sufficient. Only AND goals require every clause.
- Do not deny a clause the learner plainly stated in their message.
- Extra content never invalidates a clause that is already met. If the learner satisfies the goal and then adds a question, a pleasantry or an unrelated remark, the goal is still met — do not treat the learner's own question as a requirement they failed to fulfil.
- Implying or setting up a request is not the same as making it. If a clause says the learner ASKED for something, merely describing the situation that would justify it does not satisfy that clause.
- The NPC's turns may raise new questions, offers, or options. Do NOT require the learner to have addressed any of those — they are NOT part of the goal unless the goal text literally names them.
- If the goal has multiple clauses joined by AND, EVERY clause must be clearly met by the learner's words; if any one is missing, answer NO. Reporting a problem is not the same as requesting a remedy: e.g. 'my soup is cold' meets 'reported the problem' but NOT 'AND asked for a replacement', because the learner never actually asked. A complaint that merely makes a remedy seem reasonable does not satisfy a clause requiring the learner to request it. Ignore anything the goal does not mention.
- Be strict about the SUBSTANCE (is it on-topic? for AND goals, are all clauses met? for OR goals, is at least one alternative met?) but generous about WORDING: a clear paraphrase, synonym, or equivalent phrasing fully counts (e.g. 'how often each day' satisfies 'how many times a day'). Reject off-topic or partial answers, not answers that merely use different words than the goal.
If the learner's own words already meet the goal (for OR goals, meeting any one alternative satisfies the goal), answer YES.
Otherwise answer 'NO: <one short sentence, written in {language}, naming the specific part of the goal the learner has not yet expressed>'.'''


# A goal joins clauses only when the "and" is followed by a verb. A bare
# \band\b also matched every noun phrase in the catalog — "salt and pepper",
# "cheese and jam pairing", "lost-and-found procedures" — and 601 of the 766
# goals containing "and" are that shape. Each one silently disabled judge_llm's
# context-free second opinion, the mechanism its own docstring credits with
# removing every false negative found so far, against a judge measured at ~24%
# false negatives on Japanese vocab tasks (OPEN-27).
#
# Every clause-joining goal in the catalog reads "… and <past-tense verb> …":
# stated, said, asked, requested, found, gave, proposed. The irregulars are
# listed because they cannot be matched by a suffix.
_MULTI_CLAUSE = re.compile(
    r'\s+and\s+(?=(?:\w+ed|said|gave|found|took|made|told|went|got|chose|paid|read|'
    r'left|met|put|set|sent|spoke|brought|kept|held|showed|began|came|saw|knew|'
    r'thought|wrote|understood|handed|shook|drew|built|sought)\b)',
    re.IGNORECASE)


def _is_multi_clause(done_when: str) -> bool:
    """Does this goal join clauses, so that every one of them must be met?"""
    return _MULTI_CLAUSE.search(done_when) is not None


# The model sometimes answers 'NO:' and then gives a reason that says the goal
# WAS met. These two lists walk that back. Both were English-only, while the
# prompt explicitly requires the reason to be "written in {language}" — so in a
# Japanese session the rescue could never fire, and 'NO: 目標は達成されています。'
# was returned to the learner as a failure whose own explanation said they had
# succeeded.
#
# Order matters and is load-bearing: negation is tested FIRST, so
# 「達成されていません」 is caught as a negation before 「達成されています」 can be
# matched as a rescue. The two differ only in ます/ません, which is exactly the
# kind of pair a looser substring match would get backwards.
_NEGATED_REASON = (
    'not satisfied', 'has not', 'does not', 'is not', 'fails to',
    'ていません', 'ていない', 'ありません', 'ません', 'いない', '不十分',
)
_SATISFIED_REASON = (
    'is satisfied', 'has been satisfied', 'already met', 'fully satisfies',
    '達成されています', '達成されました', '達成しています', '達成済み',
    '満たしています', '満たされています', '条件を満たして',
    # Affirmative report of the act itself, not of "the goal". Found by the
    # judge fixtures added for the OPEN-18 experiment: told the target word was
    # 'decaf', the model answered NO to 「カフェインレスのコーヒーを一つください。」
    # with the reason 「ゴールに指定された言葉「decaf」を用いて注文をしました。」 —
    # its own explanation says the learner did it. Safe because the negation
    # list is tested FIRST, so 「用いていません」 is caught before it reaches here.
    'を用いて', 'を使って', 'を使用して',
)


def _judge_verdict(prompt: str, cache_key: str) -> tuple:
    """Run one judge call and parse its verdict into (done, reason)."""
    response = _llm_chat(messages=[{'role': 'user', 'content': prompt}], options=JUDGE_OPTS, cache_key=cache_key)
    text = response['message']['content'].strip()
    text = strip_think_tags(text).strip()
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    verdict = next((l for l in lines if l.upper().startswith(('YES', 'NO'))), lines[-1] if lines else '')
    
    # Harden parsing: check if verdict says YES or if reasoning indicates goal is satisfied
    verdict_upper = verdict.upper()

    # If explicit NO at start, double check if reason walked back to yes without negated words
    if verdict_upper.startswith('NO'):
        reason = re.sub('^\\s*NO\\b[\\s:.,\\-]*', '', verdict, flags=re.IGNORECASE)
        reason_lower = reason.lower()
        if any(neg in reason_lower for neg in _NEGATED_REASON):
            return (False, reason.strip() or None)
        if any(phrase in reason_lower for phrase in _SATISFIED_REASON):
            return (True, None)
        return (False, reason.strip() or None)

    if verdict_upper.startswith('YES') or 'GOAL IS SATISFIED' in verdict_upper or 'HAS SATISFIED THE GOAL' in verdict_upper:
        return (True, None)
        
    reason = re.sub('^\\s*NO\\b[\\s:.,\\-]*', '', verdict, flags=re.IGNORECASE)
    reason_lower = reason.lower()
    if any(neg in reason_lower for neg in _NEGATED_REASON):
        return (False, reason.strip() or None)
    if any(phrase in reason_lower for phrase in _SATISFIED_REASON):
        return (True, None)

    return (False, reason.strip() or None)


def _shown_reason(reason, language: str):
    """The judge's reason if the learner may read it, else None.

    Wrong script (Chinese in a Japanese note) and a stray English word inside
    Japanese ("learnerのメッセージ") both drop it. Dropping the reason rather
    than the verdict is the safe direction: pass/fail is unaffected, and the
    learner loses an explanation instead of reading the prompt's vocabulary.
    """
    if reason and (find_wrong_script(reason, language)
                   or find_english_word(reason, language)):
        return None
    return reason


# "A, B, or C" — an explicit list of alternatives — and nothing else: most of
# the catalogue's 255 "or" goals are synonyms ("lightheaded or dizzy") or the
# subject of a question ("oak or walnut"), where the note would mean nothing.
_LIST_OR = re.compile(r',(?:\s+|\s[^.,]*\s)or\b')


def _with_list_note(done_when: str) -> str:
    """Say outright that one listed item is enough. The judge failed 在留カード
    for "showed their passport, residence card, or driver's license" 5/5 with
    the OR rule already in its prompt, and passes it 3/3 with this note on the
    goal (OPEN-01). Not on an AND goal, where it could loosen the AND."""
    if _LIST_OR.search(done_when) and ' AND ' not in done_when:
        return done_when.rstrip() + ' (Any ONE of the listed items is enough.)'
    return done_when


def _every_clause(context_str: str, learner_msg: str, done_when: str, language: str) -> tuple:
    """An AND goal judged met is re-checked one clause at a time, all must
    hold. Judged whole, "pointed out a label discrepancy AND asked for a
    refund" passed a learner who only pointed it out — the complaint made
    the remedy seem asked for (OPEN-01's one false positive)."""
    for clause in done_when.split(' AND '):
        clause = clause.strip().rstrip('.')
        if not clause.lower().startswith('learner'):
            clause = 'Learner ' + clause
        ok, why = _judge_verdict(
            _judge_prompt(context_str, learner_msg, clause + '.', language), 'judge')
        if not ok:
            return False, why
    return True, None


def _sentence_for(clause: str, sentences: list, context_str: str) -> int:
    """Which of the learner's sentences meets `clause`: its number from 1, or 0."""
    numbered = '\n'.join(f'{i}. "{_one_line(s)}"' for i, s in enumerate(sentences, 1))
    prompt = f'''Conversation (background only):
{context_str}

The LEARNER said these sentences:
{numbered}

Which ONE sentence does this: {clause}
The learner must actually do it in that sentence. A sentence that only makes it seem likely, or that is about something else, does not count, and neither does anything the ASSISTANT said.
Answer with the sentence number only, or NONE if no sentence does it.'''
    response = _llm_chat(messages=[{'role': 'user', 'content': prompt}], options=JUDGE_OPTS, cache_key='judge')
    text = strip_think_tags(response['message']['content']).strip()
    number = re.search(r'\d+', text)
    if text.upper().startswith('NONE') or not number or int(number.group()) > len(sentences):
        return 0
    return int(number.group())


def _met_across_turns(conversation: list, done_when: str, language: str) -> tuple:
    """A multi-clause goal refused on the latest message, re-checked with each
    clause creditable to any message since the task began. In play a learner
    gave the fallback, then the reason, and was refused a third time for the
    half given a turn earlier (#88).

    Judging the clauses on all the learner's messages joined together cleared
    those refusals but passed 6 of 28 look-alikes that were failing before:
    "Can I pay by card?" after a thank-you passed as "said goodbye". So a
    clause needs a sentence the model can point to AND a yes from the usual
    judge, on the latest message or on all of them (which sees a request taken
    back), and the latest message must itself supply one clause: a task cannot
    be completed by an unrelated remark.
    """
    context_str = '\n'.join(f"{m['role'].upper()}: {_one_line(m['content'])}" for m in conversation)
    turns = [i for i, m in enumerate(conversation) if m['role'] == 'user']
    sentences, turn_of = [], [None]
    for i in turns:
        for sentence in split_sentences(conversation[i]['content']):
            sentences.append(sentence)
            turn_of.append(i)
    clauses = []
    for part in _MULTI_CLAUSE.split(done_when):
        part = part.strip().rstrip('.')
        clauses.append((part if part.lower().startswith('learner') else 'Learner ' + part) + '.')

    latest = conversation[turns[-1]]['content']
    everything = ' '.join(conversation[i]['content'] for i in turns)

    def judged(clause, said):
        return _judge_verdict(_judge_prompt(context_str, said, clause, language), 'judge')

    found = {}
    for clause in clauses:
        found[clause] = turn_of[_sentence_for(clause, sentences, context_str)]
        if found[clause] is None:
            # names the half still missing, not one already given
            return False, judged(clause, latest)[1]
    supplied = False
    for clause in clauses:
        met_now, why = judged(clause, latest)
        supplied = supplied or (met_now and found[clause] == turns[-1])
        if not met_now and not judged(clause, everything)[0]:
            return False, why
    return supplied, None


def judge_llm(conversation: list, done_when: str, language: str='English',
              dropin: bool = False, said: str = '') -> tuple:
    """Use LLM to evaluate task completion, anchored on the learner's own message.

    A NO is re-checked against the learner's sentence alone. Every judge false
    negative found so far is the conversation context pulling the judge off the
    goal — it grades the learner against the NPC's last question, or treats an
    unchosen OR branch as missing — and each one disappears when the sentence is
    judged by itself (see 076c296). Two attempts at demoting the context inside
    a single prompt were reverted: both cut false negatives at the cost of far
    more false positives. A second opinion keeps the strict, context-aware pass
    exactly as it was and only lets a context-free YES overturn its NO, so a
    verdict the context genuinely earned is unaffected. Costs one extra 64-token
    call, and only on the NO path.

    Multi-clause goals are excluded. Judged without context the model goes soft
    on AND exactly as the two reverted restructures did: unguarded, this turned
    eval case 15 ('asked for the bill AND asked to split it between two cards',
    learner said only 'Could I have the bill please?') into a false positive.
    All clause-counting therefore stays with context-aware passes; what a NO on
    such a goal gets instead is _met_across_turns.
    """
    done_when = _with_list_note(done_when)
    last_user_idx = next((i for i in range(len(conversation) - 1, -1, -1) if conversation[i]['role'] == 'user'), len(conversation) - 1)
    context = conversation[:last_user_idx + 1][-4:]
    context_str = '\n'.join((f"{m['role'].upper()}: {_one_line(m['content'])}" for m in context))
    learner_msg = next((m['content'] for m in reversed(context) if m['role'] == 'user'), '')

    stated = dropin and done_when.startswith(_STATES)
    done, reason = _judge_verdict(
        _judge_prompt(context_str, learner_msg, done_when, language,
                      STATED_RULE if stated else ''), 'judge')
    if done and ' AND ' in done_when:
        done, reason = _every_clause(context_str, learner_msg, done_when, language)
    in_task = conversation[:last_user_idx + 1]
    if (not done and not dropin and _is_multi_clause(done_when)
            and sum(m['role'] == 'user' for m in in_task) > 1):
        done, missing = _met_across_turns(in_task, done_when, language)
        reason = None if done else missing or reason
    check_yes = stated and _has_bare_answer(learner_msg)
    if ((done and not check_yes) or len(context) <= 1 or _is_multi_clause(done_when)
            or (dropin and not stated)):
        # The reason is shown to the learner, so it takes the same script
        # guard the actor's sentences take. Measured clean over 8 Japanese
        # reasons, so this guards a recurrence rather than a live leak — but
        # every other Japanese-output surface here leaked before anyone looked,
        # and each time find_wrong_script existed and was not called on that
        # path (OPEN-22). Dropping the reason rather than the verdict is the
        # safe direction: the pass/fail decision is unaffected, and the learner
        # loses an explanation instead of reading Chinese.
        return (done, _shown_reason(reason, language))

    # A rescue reads the whole reply; a check on a YES reads what it states
    # ("…購入したいと思っています。保証期間は…？" whole failed it 5/5).
    confirm_on = learner_msg if done else (said or learner_msg)
    confirm_context = ''
    if stated and not done:
        if _only_offers(confirm_on):
            return (False, _shown_reason(reason, language))
        # With the conversation: alone, 「はい、見させていただきます。」 ("yes,
        # I'll look") read as the answer to "have you seen him?" 3/3.
        confirm_context = '\n'.join(
            f"{m['role'].upper()}: {_one_line(said if m is context[-1] else m['content'])}"
            for m in context)
    confirm_done, _ = _judge_verdict(
        _judge_prompt(confirm_context, confirm_on, done_when, language,
                      DROPIN_RULE if dropin else ''),
        'judge_confirm')
    if confirm_done:
        return (True, None)
    if done:                     # a bare yes or no, checked: the second opinion decides
        return (False, None)
    # This path returned the reason unguarded, and it is the one a failed
    # attempt usually takes — seen in the web front end as
    # 「…learnerのメッセージは…」 under a Japanese task.
    return (done, _shown_reason(reason, language))


def evaluate_task(user_input: str, done_when: str, conversation: list, language: str,
                  vocab_targets=None, dropin: bool = False) -> tuple:
    """Evaluate task: deterministic first, LLM fallback. `dropin`: the task
    is a drop-in character's, judged more strictly (see DROPIN_RULE).

    Returns (done, hint) — hint explains what's missing on a miss, else None.
    """
    if dropin:
        if done_when.startswith(_STATES) and _only_questions(user_input):
            return (False, None)
        # Only a task to state something: elsewhere the question may be the
        # point ("How about we set a time to talk more later?" was stripped
        # away from "suggest catching up another time" in play).
        said = user_input
        stated = _statements(user_input) if done_when.startswith(_STATES) else user_input
        if stated != user_input:
            last = max(i for i, m in enumerate(conversation) if m['role'] == 'user')
            conversation = (conversation[:last] + [{**conversation[last], 'content': stated}]
                            + conversation[last + 1:])
            user_input = stated
    result = judge_deterministic(user_input, done_when, language, vocab_targets)
    if result is not None:
        return result
    result = judge_identifier_readback(user_input, done_when, conversation, language)
    if result is not None:
        return result
    if dropin:
        return judge_llm(conversation, done_when, language, dropin, said)
    return judge_llm(conversation, done_when, language)