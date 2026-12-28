"""Assembling one coach turn: filter, then every net, then the guards."""
import re
from typing import Optional

from . import check, fit
from ..llm import _llm_chat, _llm_chat_many, strip_think_tags, find_wrong_script
from .filters import _normalize_phrase, filter_coach_output
from .nets import (apply_adjective_form_net, apply_apology_net, apply_article_net,
                   apply_collocation_net, apply_conjugation_net, apply_counter_net,
                   apply_existence_net, apply_giving_net, apply_ja_verb_net,
                   apply_keigo_net, apply_marking_net, apply_particle_net,
                   apply_plural_net, apply_register_net, apply_spelling_net,
                   apply_tense_net, apply_transitivity_net,
                   apply_verbform_net, apply_word_order_net, apply_ditransitive_net,
                   apply_place_adverb_net)
from .prompt import coach_system, COACH_OPTS
from .reasons import explain_particle_changes
from .reorder import drop_stylistic_reorder
from .verdict import (LEVEL_UP_MARKER, is_clean_verdict, localize_clean_verdict,
                      _CORRECTION_BULLET, _drop_foreign_reasons)


def coach_feedback(raw: str, user_input: str, language: str,
                   promote_fit: bool = False) -> str:
    """The exact text the learner sees: filter the model, net what it missed,
    then localize the clean verdict — in that order, since the net keys on the
    English sentinel.

    `promote_fit` moves a politeness/register suggestion out of Level up and
    into Feedback, so it counts as a correction and the repeat drill picks it
    up. It is on only when the coach was given a situation to judge against,
    since without one there is no situation for a register to mismatch.
    """
    netted = apply_particle_net(
        filter_coach_output(raw, promote_fit, user_input), user_input, language)
    netted = apply_transitivity_net(netted, user_input, language)
    netted = apply_counter_net(netted, user_input, language)
    netted = apply_conjugation_net(netted, user_input, language)
    netted = apply_register_net(netted, user_input, language)
    netted = apply_word_order_net(netted, user_input, language)
    netted = apply_collocation_net(netted, user_input, language)
    netted = apply_existence_net(netted, user_input, language)
    # Issue #40: classes the held-out eval (eval_jalearner.py) found the
    # model calling natural.
    netted = apply_ja_verb_net(netted, user_input, language)
    netted = apply_adjective_form_net(netted, user_input, language)
    netted = apply_marking_net(netted, user_input, language)
    netted = apply_tense_net(netted, user_input, language)
    netted = apply_giving_net(netted, user_input, language)
    netted = apply_keigo_net(netted, user_input, language)
    netted = apply_verbform_net(netted, user_input, language)
    netted = apply_plural_net(netted, user_input, language)
    netted = apply_article_net(netted, user_input, language)
    netted = apply_ditransitive_net(netted, user_input, language)
    netted = apply_place_adverb_net(netted, user_input, language)
    netted = apply_spelling_net(netted, user_input, language)
    netted = apply_apology_net(netted, user_input, language, situational=promote_fit)
    netted = _add_what_the_model_missed(netted, user_input, language)
    # After the nets, because a net's own reorder (a stranded degree adverb
    # sits AFTER the predicate) is not predicate-final and survives this.
    netted = drop_stylistic_reorder(netted, language)
    netted = explain_particle_changes(netted, language)
    netted = localize_clean_verdict(netted, language)
    # Every other Japanese-output surface in this project has leaked simplified
    # Chinese at some point — the actor at 23-30%, translated hints at 12 of 12
    # — and each was found late because find_wrong_script existed and simply was
    # not called on that path. Coach feedback measured clean over 14 Japanese
    # cases, so this is a guard against a recurrence rather than a live fix
    # (OPEN-22). Falling back to the clean verdict is the safe direction: a
    # learner shown nothing is better off than one shown a correction in a
    # language they are not studying, and the nets have already had their say.
    if find_wrong_script(netted, language):
        # All-or-nothing used to mean a CORRECT correction was thrown away for
        # the language of its footnote. Seen live:
        #
        #   ❌ "行きます東京へ" → ✅ "東京へ行きます" (方位词放在句末更自然)
        #
        # The fix is right and in Japanese; only the bracketed reason is
        # Chinese. Dropping the reason keeps what the learner needs — and the
        # drill, which retypes the ✅ side, never used the reason anyway.
        trimmed = _drop_foreign_reasons(netted, language)
        if trimmed and not find_wrong_script(trimmed, language):
            return trimmed
        return localize_clean_verdict('💡 Feedback: Perfectly natural!', language)
    return netted


# English nets precise enough to speak up even beside the model's own
# corrections. Every net only overturns a CLEAN verdict, so a sentence with
# three errors was corrected once: playtest 2026-09-29, "Yesterday I go to the
# shop and buyed two bottle of milk" came back with "I go" only — each of these
# three finds one of the other errors on its own.
_ADDITIVE_NETS = {
    'English': ('apply_verbform_net', 'apply_plural_net', 'apply_spelling_net'),
    # 窓が閉めました。りんごを三本買いました。 — transitivity and counter each
    # find one of the two; the particle net covers the を/に/で/が shapes.
    'Japanese': ('apply_particle_net', 'apply_transitivity_net', 'apply_counter_net'),
}

# Issue #40: nets whose correction also REPLACES a model bullet on the same
# words. Each is fixed morphology with one right answer, proven silent on its
# correct look-alikes (NETS_MUST_STAY_SILENT), so when one fires its fix is
# known-good — and the model's own "fix" of those words was, on the held-out
# eval, a different error: 私はも学生です → 私はもともと学生です (a new
# meaning), 去年…旅行します → 旅行に行きます (tense still wrong). A model
# bullet on OTHER words is kept, and a net that does not fire changes nothing,
# so a correct sentence the model leaves alone is never touched here.
_AUTHORITATIVE_NETS = {
    'Japanese': ('apply_ja_verb_net', 'apply_adjective_form_net', 'apply_marking_net',
                 'apply_tense_net', 'apply_giving_net', 'apply_keigo_net',
                 'apply_conjugation_net'),
}


def _span(text: str, quote: str):
    """Where `quote` sits in the learner's text, terminator aside, or None."""
    quote = quote.strip().rstrip('。.！!？?')
    start = text.find(quote) if quote else -1
    return (start, start + len(quote)) if start != -1 else None


def _add_what_the_model_missed(feedback: str, user_input: str, language: str) -> str:
    """Append a net's correction the model's bullets do not already cover.

    Only on a feedback that already corrects something (a clean verdict went
    through the nets above, unchanged). A net bullet is skipped when its
    quoted span overlaps a quoted span already there, so a model rewrite of
    the whole clause is never doubled by a net's piece of it — unless the net
    is authoritative, in which case it takes the place of the model bullets on
    the words it quotes.
    """
    if language not in _ADDITIVE_NETS or is_clean_verdict(feedback, language):
        return feedback
    head, _, level_up = _split_level_up(feedback)
    lines = head.rstrip().split('\n')
    quoted = [q.lower() for q, _ in _CORRECTION_BULLET.findall(head)]
    added = []
    for name in _AUTHORITATIVE_NETS.get(language, ()):
        out = globals()[name](_CLEAN, user_input, language)
        pair = _CORRECTION_BULLET.search(out)
        net_span = pair and _span(user_input, pair.group(1))
        if not net_span:
            continue
        line = next(ln for ln in out.split('\n') if _CORRECTION_BULLET.search(ln))
        hits = []
        for i, model_line in enumerate(lines):
            model = _CORRECTION_BULLET.search(model_line)
            span = model and _span(user_input, model.group(1))
            if span and span[0] < net_span[1] and net_span[0] < span[1]:
                hits.append(i)
        if hits:
            lines[hits[0]] = line.rstrip()
            for i in reversed(hits[1:]):
                del lines[i]
        else:
            added.append(line.rstrip())
        quoted.append(pair.group(1).lower())
    for name in _ADDITIVE_NETS[language]:
        out = globals()[name](_CLEAN, user_input, language)
        for line in out.split('\n'):
            pair = _CORRECTION_BULLET.search(line)
            if not pair:
                continue
            q = pair.group(1).lower()
            if any(q in e or e in q for e in quoted):
                continue
            quoted.append(q)
            added.append(line.rstrip())
    merged = '\n'.join(lines + added)
    if merged == head.rstrip():
        return feedback
    return merged + (f'\n\n⬆️ Level up:\n{level_up}' if level_up else '')


_CLEAN = '💡 Feedback: Perfectly natural!'


def _coach_request(user_input: str, language: str, situation: Optional[str]) -> tuple:
    """One pass's (messages, cache_key)."""
    messages = [{'role': 'system', 'content': coach_system(language, situation)},
                {'role': 'user', 'content': user_input}]
    # Its own cache per pass: the situation pass's prompt is the grammar
    # pass's plus ~440 tokens, and sharing one entry re-read those tokens on
    # every turn (measured: 442 tokens to process vs 17 with its own entry).
    return messages, 'coach_situation' if situation else 'coach'


def _coach_passes(passes: list, language: str) -> list:
    """Run every (user_input, situation) pass, then the whole filter/net/guard
    chain over each output.

    More than one pass goes to the model as ONE batch (client._llm_chat_many):
    the passes are independent, and run one after another they were most of
    the coach's time on a long or situated turn."""
    raws = _ask([_coach_request(text, language, situation) for text, situation in passes],
                COACH_OPTS)
    return [coach_feedback(strip_think_tags(raw).strip(), text, language,
                           promote_fit=bool(situation))
            for raw, (text, situation) in zip(raws, passes)]


# Japanese has no spaces to count, so length is characters. The short arm of
# eval_jalength.py is at most 16 characters and scores 36/36 whole.
_JA_SPLIT_ABOVE_CHARS = 20


_JA_SENTENCE = re.compile('[^。！？!?]+[。！？!?]*')


def _grammar_units(user_input: str) -> list:
    """The pieces of a Japanese turn the grammar pass should judge separately.

    One sentence at a time: a turn judged whole came back "nothing to fix"
    with two errors in it, because a verdict is given once per reply and a net
    only overturns a clean one (issue #88, eval_coachturns.py). A long sentence
    is cut again at 、 — な-adjective + の goes 6/6 short to 0/6 long
    (eval_jalength.py, BACKLOG OPEN-48).
    """
    units = []
    for sentence in _JA_SENTENCE.findall(user_input):
        if len(sentence) <= _JA_SPLIT_ABOVE_CHARS:
            units.append(sentence.strip())
            continue
        # A short piece (「昨日」) is joined to the next rather than dropped:
        # every character of the turn must reach some pass.
        parts, carry = [], ''
        for piece in sentence.split('、'):
            piece = carry + piece.strip()
            if len(piece) < 5:
                carry = piece + '、'
                continue
            parts.append(piece)
            carry = ''
        if carry and parts:
            parts[-1] += '、' + carry.rstrip('、')
        units.extend(parts or [sentence.strip()])
    return [u for u in units if u] or [user_input]


def _key(phrase: str) -> str:
    return _normalize_phrase(phrase).lower()


def _inside_a_fix(said: str, fixed: set) -> bool:
    # Three words or more: a quoted "a" or "the" sits inside most rewrites
    # and is still a real, separate correction.
    return any(said == f or (len(said.split()) >= 3 and said in f) for f in fixed)


def _merge_many(blocks: list, language: str) -> str:
    """One feedback block from several passes, bullets in pass order.

    Every pass runs the nets, so the same deterministic correction can come
    back more than once. Bullets are kept one per QUOTED span: the grammar
    pass and the situation pass both rewrite a short sentence whole, each in
    its own words, and a playtest turn came back with two near-identical
    rewrites of one sentence — then a third bullet "correcting" the coach's
    own rewrite, text the learner never typed. The drill made the learner
    retype all three. A bullet is dropped when its ❌ side was already quoted,
    or is (part of) an earlier bullet's ✅ side.

    The first pass's Level up section, if any, is kept at the end. Until
    2026-09-30 every Level up was cut here — a clean block was skipped whole
    and the rest were split at the marker — so no learner had seen one since
    the passes were split (OPEN-47, OPEN-54).
    """
    bullets, quoted, fixed = [], set(), set()
    level_up = ''
    for block in blocks:
        head, _, tail = _split_level_up(block)
        if tail and not level_up:
            level_up = tail
        if is_clean_verdict(block, language):
            continue
        for line in head.split('\n'):
            line = line.rstrip()
            if not line.startswith('-'):
                continue
            pair = _CORRECTION_BULLET.search(line)
            said, better = ((_key(pair.group(1)), _key(pair.group(2)))
                            if pair else (line.strip(), None))
            drop = said in quoted or _inside_a_fix(said, fixed)
            # a dropped rewrite still counts: a later bullet may quote it
            if better:
                fixed.add(better)
            if drop:
                continue
            quoted.add(said)
            bullets.append(line)
    if bullets:
        # Polish on words just corrected is the correction again, or a second
        # answer to it.
        level_up = '\n'.join(
            line for line in level_up.split('\n')
            if not any(q and (q in _key(line) or _key(line.split('→')[0].strip(' -"')) in q)
                       for q in quoted))
    suffix = f'\n\n⬆️ Level up:\n{level_up}' if level_up else ''
    if not bullets:
        return localize_clean_verdict('💡 Feedback: Perfectly natural!', language) + suffix
    return '💡 Feedback:\n' + '\n'.join(bullets) + suffix


def _split_level_up(block: str) -> tuple:
    """(the feedback part, '', the Level up body) — the marker with or
    without the emoji variation selector U+FE0F, which the model drops."""
    parts = LEVEL_UP_MARKER.split(block, maxsplit=1)
    return (parts[0], '', parts[1].strip()) if len(parts) == 2 else (block, '', '')


# At most six grammar passes: a turn is a few sentences.
_MAX_UNITS = 6


def _capped(units: list, joiner: str) -> list:
    """No more than _MAX_UNITS pieces; the last one carries the rest."""
    return units[:_MAX_UNITS - 1] + [joiner.join(units[_MAX_UNITS - 1:])] \
        if len(units) > _MAX_UNITS else units


def _ask(requests: list, options: dict) -> list:
    if len(requests) == 1:
        messages, cache_key = requests[0]
        return [_llm_chat(messages=messages, options=options,
                          cache_key=cache_key)['message']['content']]
    return _llm_chat_many(requests, options)


def _english_bullets(sentence: str, reply: str) -> list:
    """[[wrong, right, reason]] for one checked sentence, in sentence order.

    The nets run too: they catch what the check left, and where both fix the
    same words the net's reason is lent to the check's bullet."""
    found = [[wrong, right, ''] for wrong, right in check.corrections(sentence, reply)]
    for wrong, right, reason in check.net_corrections(
            coach_feedback(_CLEAN, sentence, 'English')):
        span = _span(sentence.lower(), wrong.lower())
        same = [f for f in found if span and (theirs := _span(sentence.lower(), f[0].lower()))
                and theirs[0] < span[1] and span[0] < theirs[1]]
        if not same:
            found.append([wrong, right, reason])
        elif right.lower() in same[0][1].lower() and not same[0][2]:
            same[0][2] = reason
    return sorted(found, key=lambda f: sentence.lower().find(f[0].lower()))


def _coach_english(user_input: str, situation: Optional[str]) -> str:
    """The plain check (check.py) decides what is wrong; the situation pass
    adds only what a check of grammar cannot see: register, and Level up."""
    units = _capped(check.sentences(user_input), ' ') or [user_input]
    requests = [check.check_request(unit) for unit in units]
    if situation:
        requests.append(_coach_request(user_input, 'English', situation))
    replies = [strip_think_tags(r).strip() for r in _ask(requests, check.CHECK_OPTS)]

    per_unit = [_english_bullets(unit, reply) for unit, reply in zip(units, replies)]
    unexplained = [b for bullets in per_unit for b in bullets if not b[2]]
    for bullet in unexplained:
        bullet[2] = check.known_reason(bullet[0], bullet[1])
    unexplained = [b for b in unexplained if not b[2]]
    if unexplained:
        reasons = _ask([check.reason_request(b[0], b[1]) for b in unexplained], check.REASON_OPTS)
        for bullet, reason in zip(unexplained, reasons):
            bullet[2] = check.clean_reason(reason, bullet[1])

    fixes = [f for unit, bullets in zip(units, per_unit) for f in check.joined(unit, bullets)]
    level_up = ''
    if situation:
        raw = coach_feedback(replies[-1], user_input, 'English', promote_fit=True)
        extra, level_up = fit.english(raw, user_input, [f[0] for f in fixes], situation)
        fixes += extra
    lines = [f'- ❌ "{wrong}" → ✅ "{right}"' + (f' ({reason})' if reason else '')
             for wrong, right, reason in fixes]
    head = '💡 Feedback:\n' + '\n'.join(lines) if lines else _CLEAN
    return head + (f'\n\n⬆️ Level up:\n{level_up}' if level_up else '')


def call_coach(user_input: str, language: str, situation: Optional[str] = None) -> str:
    """Get language feedback on the learner's message.

    `situation` is optional: without it the coach judges language only, which is
    what every caller that has no scenario to hand should get.

    Grammar and situation are separate calls whatever the language. Measured on
    twelve sentences at three iterations, the situation block costs a
    single-call coach a quarter of its grammar recall — 30/36 without it, 21/36
    with it, replicated. See BACKLOG OPEN-47.
    """
    if language == 'English':
        return _coach_english(user_input, situation)
    passes = [(unit, None) for unit in _capped(_grammar_units(user_input), '')]
    if situation:
        # Appropriateness reads the whole turn: a greeting, a thank-you or a
        # register that clashes is a property of the turn, not of a clause.
        passes.append((user_input, situation))
    blocks = [fit.ja_level_up(block) for block in _coach_passes(passes, language)]
    if situation:
        blocks[-1] = fit.japanese(blocks[-1], situation)
    return _merge_many(blocks, language)


def coach_requests(language: str, situation: Optional[str]) -> list:
    """The prompts the next turn's coach will share, for the background
    prefill: (messages, cache_key), the learner's words left empty."""
    grammar = check.check_request('') if language == 'English' else \
        _coach_request('', language, None)
    return [grammar] + ([_coach_request('', language, situation)] if situation else [])
