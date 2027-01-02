"""The command-line front end: the turn logic (app/cli/turns.py, driven
directly with a list for a sink) and main() end to end (stdin in, stdout out).

Every model call is patched on app.cli.turns, where it is looked up.
"""
import io
import random
from unittest.mock import MagicMock, patch

import pytest

from app import db
from app.cli import game, menus, state, turns
from app.cli.state import (AWAITING_INPUT, DRILL, FINISHED, MAX_TASK_ATTEMPTS)
from app.scenarios.builtins import SCENARIOS
from app.scenarios.compose import ARCHETYPES


GREETING = ("Good afternoon, welcome in. Our sommelier is free. What can I do for you today?\n\n"
            "word: sommelier\nexplanation: the staff member who advises on wine\n"
            "encourage: Ask the sommelier for a pairing.")
NPC_REPLY = "Certainly, right this way."
CLEAN = '💡 Feedback: Perfectly natural!'
CORRECTION = '💡 Feedback:\n- ❌ "two bottle" → ✅ "two bottles" (after a number, use the plural)'


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv('LANGUAGE_COACH_DB', str(tmp_path / 'cli.db'))


def _patched(coach=CLEAN, judge=(True, None), actor=NPC_REPLY, calls=None):
    calls = calls if calls is not None else []

    def fake_stream(messages, system_prompt, **kw):
        calls.append('actor')
        if kw.get('callback'):
            kw['callback'](actor.split('.')[0] + '.')
        return actor

    def fake_judge(*a, **k):
        calls.append('judge')
        return judge

    def fake_coach(*a, **k):
        calls.append('coach')
        return coach

    return (
        patch.object(turns, 'translate_hints',
                     side_effect=lambda tasks, lang: {(i, t.goal): t.goal for i, t in enumerate(tasks)}),
        patch.object(turns, 'call_actor', side_effect=lambda *a, **k: GREETING),
        patch.object(turns, 'stream_actor', side_effect=fake_stream),
        patch.object(turns, 'call_coach', side_effect=fake_coach),
        patch.object(turns, 'evaluate_task', side_effect=fake_judge),
    )


@pytest.fixture
def model(request):
    """Patch the model with the defaults, or with `@pytest.mark.parametrize`d
    keyword overrides via indirect=True."""
    patches = _patched(**getattr(request, 'param', {}))
    for p in patches:
        p.start()
    yield
    for p in patches:
        p.stop()


def _scenario_session(language='English', tasks=3, scenario=None):
    events = []
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang=language)
        sess = state.start_scenario_session(conn, uid, language, scenario or SCENARIOS[0],
                                            num_tasks=tasks, sink=events.append)
    turns.open_session(sess)
    return sess, events


def _explain_session(topic_id='commute'):
    events = []
    topic = next(x for x in state.topic_catalogue() if x.id == topic_id)
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        sess = state.start_explain_session(conn, uid, 'English', topic, sink=events.append)
    turns.open_session(sess)
    return sess, events


def _kinds(events):
    return [e['type'] for e in events]


# ── a scenario session ──────────────────────────────────────────────────────

def test_a_session_starts_with_a_greeting_and_then_waits(model):
    sess, events = _scenario_session()
    assert 'npc' in _kinds(events)
    assert sess.state == AWAITING_INPUT


def test_the_drill_holds_until_every_correction_is_retyped(model):
    with patch.object(turns, 'call_coach', return_value=CORRECTION):
        sess, _ = _scenario_session()
        turns.take_turn(sess, 'Can I get two bottle of water?')
    assert sess.state == DRILL
    assert not state.check_drill(sess, 'two bottle')
    assert sess.drill_targets == ['two bottles']
    assert state.check_drill(sess, 'Two bottles!')
    assert sess.drill_targets == []


def test_the_drill_checks_the_words_not_the_capitals_or_punctuation():
    """Playtest 2026-09-27: a correct retype typed on a phone, lower case and
    without the "!", was refused."""
    form = state.drill_form
    assert form('hi do you use it at your vineyard') == form('Hi! Do you use it at your vineyard?')
    assert form('I dont know') != form("I don't know")          # still a spelling check
    assert form('two bottle') != form('two bottles')
    assert form('コーヒー を ください。') == form('「コーヒーをください」')
    assert form('３時にＯＫです') == form('3時にOKです')            # a Japanese IME's full-width forms
    assert form("don＇t") == form("don't")
    assert form('e‐mail') == form('e-mail')
    # written as \u escapes: a literal U+3040 or U+2010 in a regex is invisible
    assert state.JAPANESE_SCRIPT.pattern.isascii() and state._DASHES.pattern.isascii()


def test_completing_the_last_task_brings_up_the_summary(model):
    sess, events = _scenario_session()
    sess.task_idx = len(sess.tasks) - 1
    turns.take_turn(sess, 'Two bottles, please.')
    assert sess.state == FINISHED
    finished = [e for e in events if e['type'] == 'finished']
    assert len(finished) == 1
    assert finished[0]['tasks_total'] == len(sess.tasks)
    assert finished[0]['progress']['next_rank'] == 'experienced'


def test_the_judge_runs_before_the_actor_and_the_npc_speaks_before_the_coach(model):
    """The actor's prompt depends on the judge's verdict; the coach waits so
    the NPC's reply is on screen first (7e312f0)."""
    calls = []
    patches = _patched(coach=CORRECTION, calls=calls)
    for p in patches:
        p.start()
    try:
        sess, events = _scenario_session()
        del events[:]
        turns.take_turn(sess, 'Can I get two bottle of water?')
    finally:
        for p in patches:
            p.stop()
    assert calls == ['judge', 'actor', 'coach']
    kinds = _kinds(events)
    assert kinds.index('task_result') < kinds.index('npc') < kinds.index('coach')


@pytest.mark.parametrize('model', [{'judge': (False, 'not yet')}], indirect=True)
def test_a_task_that_runs_out_of_attempts_is_counted_and_announced(model):
    """OPEN-25: a failed task was never counted, so a session where every
    task ran out of attempts reported zero of everything."""
    sess, events = _scenario_session()
    goal, strategy = sess.current_task.goal, sess.current_task.hint or None
    for i in range(MAX_TASK_ATTEMPTS):
        turns.take_turn(sess, f'attempt {i}')
    results = [e for e in events if e['type'] == 'task_result']
    assert [r['moved_on'] for r in results] == [False] * (MAX_TASK_ATTEMPTS - 1) + [True]
    assert results[-1]['goal'] == goal
    assert results[0].get('strategy') == strategy
    assert (sess.tasks_skipped, sess.tasks_done, sess.task_idx) == (1, 0, 1)


def test_the_random_draw_prefers_the_least_played():
    class S:
        def __init__(self, name):
            self.name = name

    catalogue = [S('played'), S('fresh_a'), S('fresh_b')]
    stats = {'played': {'plays': 9}, 'fresh_a': {'plays': 0}, 'fresh_b': {'plays': 0}}
    with patch.object(db, 'get_all_scenario_stats', return_value=stats):
        picks = {state._random_scenario(None, 1, catalogue).name for _ in range(40)}
    assert picks == {'fresh_a', 'fresh_b'}      # still random inside the band


def test_skip_logs_the_task_and_the_npc_sets_up_the_next_one(model):
    """BL-22 / BUG-030: after a skip the NPC carries on toward the NEW task."""
    sess, events = _scenario_session()
    prompts = []
    real = turns.build_actor_system_prompt
    with patch.object(turns, 'build_actor_system_prompt',
                      side_effect=lambda *a, **k: (prompts.append(a[1]), real(*a, **k))[1]):
        state.skip_task(sess)
        turns.after_skip(sess)
    assert (sess.task_idx, sess.tasks_skipped) == (1, 1)
    assert prompts[0] == sess.tasks[1]      # the rest are the next turn's warm-up
    with state._database() as conn:
        outcome = conn.execute('SELECT outcome FROM task_logs WHERE session_id = %s',
                               (sess.db_session_id,)).fetchone()[0]
    assert outcome == 'skipped'


def test_a_failed_turn_leaves_the_session_usable(model):
    sess, events = _scenario_session()
    with patch.object(turns, 'evaluate_task', side_effect=RuntimeError('MLX engine error')):
        turns.take_turn(sess, 'hello there')
    err = [e for e in events if e['type'] == 'error'][0]
    assert err['message'] and 'MLX' not in err['message']
    assert err['detail'] == 'MLX Engine Error'      # the raw message (a path, for an OSError) stays in the log
    assert sess.state == AWAITING_INPUT


def test_a_failed_turns_traceback_goes_to_the_log_file_not_the_terminal(model, tmp_path,
                                                                       monkeypatch, capfd):
    """With no handler configured, logging's last resort printed the
    traceback (local paths included) to the learner's terminal."""
    import logging
    log = logging.getLogger('app')
    monkeypatch.setenv('LANGUAGE_COACH_LOG', str(tmp_path / 'cli.log'))
    monkeypatch.setattr(log, 'handlers', [])
    monkeypatch.setattr(log, 'propagate', True)
    path = game._log_to_file()
    sess, _ = _scenario_session()
    capfd.readouterr()
    with patch.object(turns, 'evaluate_task', side_effect=OSError('/Users/someone/secret.db')):
        turns.take_turn(sess, 'hello there')
    log.handlers[0].close()
    assert 'Traceback' in open(path).read()
    assert 'secret' not in capfd.readouterr().err


def test_debug_lets_the_traceback_through(model):
    sess, _ = _scenario_session()
    with patch.object(turns, 'DEBUG', True), \
         patch.object(turns, 'evaluate_task', side_effect=RuntimeError('boom')):
        with pytest.raises(RuntimeError):
            turns.take_turn(sess, 'hello')


def test_a_word_taught_twice_is_marked_a_repeat(model):
    sess, events = _scenario_session()
    turn = 'Here you are.\n<vocab>word: お取り寄せ explanation: a special order encourage: Try it!</vocab>'
    turns._deliver_actor_turn(sess, turn)
    turns._deliver_actor_turn(sess, turn)
    vocab = [e for e in events if e['type'] == 'vocab' and e['word'] == 'お取り寄せ']
    assert [v['repeat'] for v in vocab] == [False, True]


def test_the_actor_sees_its_own_cards_in_its_history(model):
    """#38: the card rides beside the spoken line and goes back to the actor."""
    sess, _ = _scenario_session()
    first = sess.messages[0]
    assert 'word: sommelier' in first['card'] and 'word:' not in first['content']
    seen = []
    with patch.object(turns, 'stream_actor',
                      side_effect=lambda messages, *a, **k: (seen.append(messages), NPC_REPLY)[1]):
        turns.take_turn(sess, 'A table for two, please.')
    npc = [m for m in seen[0] if m['role'] == 'assistant'][0]
    assert 'word: sommelier' in npc['content'] and 'card' not in npc


def test_a_japanese_card_is_written_apart_from_the_turn(model):
    """#61: the NPC's own Japanese card is thrown away; the one written for
    the line is shown after it, kept for the history, and not taught twice."""
    sess, events = _scenario_session()
    sess.language = 'Japanese'
    own = '用件をどうぞ。\nword: どうぞ\nexplanation: please means どうぞ\nencourage: 覚えてください。'
    card = ('<vocab>\nword: 用件\nexplanation: 会って伝えたいこと。\n'
            'encourage: 今日の用件は、契約の相談です。\n</vocab>')
    asked = []
    with patch.object(turns, 'write_card',
                      side_effect=lambda said, taught, scenario: (asked.append((said, list(taught))), card)[1]):
        del events[:]
        turns._deliver_actor_turn(sess, own)
        turns._deliver_actor_turn(sess, own)
    assert [e['type'] for e in events[:2]] == ['npc', 'vocab']
    assert events[1]['word'] == '用件' and '例文: 今日の用件は' in events[1]['box']
    assert sess.messages[-1]['card'] == card and sess.messages[-1]['content'] == '用件をどうぞ。'
    assert asked[0][0] == '用件をどうぞ。' and '用件' in asked[1][1]
    with patch.object(turns, 'write_card', return_value=''):
        turns._deliver_actor_turn(sess, own)
    assert 'card' not in sess.messages[-1]


def test_the_hand_back_filter_needs_each_field_in_the_language():
    assert turns._card_for_history(('brew', 'コーヒーの淹れ方', 'Try it.'), 'Any brew today?', 'English') is None
    assert turns._card_for_history(('brew', 'a way of making coffee', 'Try it.'), 'Any brew today?', 'English')


def test_stream_traces_are_written_only_when_enabled(model, tmp_path, monkeypatch):
    out = tmp_path / 'trace.jsonl'
    sess, _ = _scenario_session()
    monkeypatch.setattr(turns, '_TRACE_FILE', str(out))

    def traced(messages, system_prompt, **kw):
        kw['trace'].append({'sentence': 'x', 'shown': True})
        return NPC_REPLY
    with patch.object(turns, 'stream_actor', side_effect=traced):
        turns.take_turn(sess, 'hello')
    assert '"shown": true' in out.read_text()


# ── mistakes, vocabulary, review words ──────────────────────────────────────

def test_a_repeated_mistake_is_recognised(model):
    with patch.object(turns, 'call_coach', return_value=CORRECTION):
        sess, events = _scenario_session()
        turns.take_turn(sess, 'Two bottle, please.')
        state.check_drill(sess, 'two bottles')
        sess.set_state(AWAITING_INPUT)
        turns.take_turn(sess, 'Two bottle again.')
    coach = [e for e in events if e['type'] == 'coach']
    assert coach[0]['repeats'] == []
    assert coach[1]['repeats'][0]['occurrences'] == 2


def test_mistakes_are_recorded_in_explain_mode_too():
    """`scenario` is None there; reading `.name` would raise into the
    swallowed except and leave explain mode silently unlogged."""
    sess, _ = _explain_session()
    feedback = '💡 Feedback:\n- ❌ "I go yesterday" → ✅ "I went yesterday" (past tense)'
    assert turns._record_mistakes(sess, feedback) == []
    assert turns._record_mistakes(sess, feedback)[0]['occurrences'] == 2


def test_record_mistakes_returns_no_repeats_when_storage_fails(monkeypatch):
    sess, _ = _explain_session()
    monkeypatch.setattr(turns.db, 'log_mistakes', MagicMock(side_effect=RuntimeError('disk full')))
    assert turns._record_mistakes(sess, '- ❌ "a" → ✅ "b"') == []


def _due(word='napkin'):
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        db.log_vocab(conn, uid, 'English', word, 'a cloth for your mouth', 'Fine Dining Restaurant')


def _times_correct(word='napkin'):
    with state._database() as conn:
        return conn.execute('SELECT times_correct FROM vocab_log WHERE word = %s', (word,)).fetchone()[0]


@pytest.mark.parametrize('model', [{'judge': (False, 'not yet')}], indirect=True)
def test_using_a_taught_word_counts_as_practice(model):
    _due()
    sess, events = _scenario_session()
    turns.take_turn(sess, 'Could I have two napkins, please?')
    assert [e for e in events if e['type'] == 'vocab_used'][0]['words'] == [{'word': 'napkin', 'count': 1}]
    turns.take_turn(sess, 'Another napkin, please.')
    turns.take_turn(sess, 'One more napkin, sorry.')
    assert _times_correct() == 3


@pytest.mark.parametrize('model', [{'judge': (False, 'not yet'),
                                    'coach': '💡 Feedback:\n- ❌ "two napkin" → ✅ "two napkins" (plural)'}],
                         indirect=True)
def test_a_word_the_coach_just_corrected_is_not_credited(model):
    _due()
    sess, events = _scenario_session()
    turns.take_turn(sess, 'Could I have two napkin?')
    assert _times_correct() == 0


@pytest.mark.parametrize('model', [{'judge': (False, 'not yet'),
                                    'actor': 'Certainly, let me bring the decanter.\n\nword: decanter\n'
                                             'explanation: a glass vessel for pouring wine\n'
                                             'encourage: Ask for the decanter.'}], indirect=True)
def test_a_word_is_not_credited_by_the_turn_that_teaches_it(model):
    sess, events = _scenario_session()
    turns.take_turn(sess, 'Could you bring a decanter?')
    assert _times_correct('decanter') == 0
    turns.take_turn(sess, 'The decanter is lovely.')
    assert _times_correct('decanter') == 1


def _prompt_spies(calls):
    real_greeting, real_actor = turns.build_greeting_system_prompt, turns.build_actor_system_prompt

    def spy_greeting(*a, **k):
        prompt = real_greeting(*a, **k)
        calls.append(('greeting', k.get('review_words'), prompt))
        return prompt

    def spy_actor(*a, **k):
        prompt = real_actor(*a, **k)
        calls.append(('actor', k.get('review_words'), prompt))
        return prompt
    return (patch.object(turns, 'build_greeting_system_prompt', side_effect=spy_greeting),
            patch.object(turns, 'build_actor_system_prompt', side_effect=spy_actor))


@pytest.mark.parametrize('embed', [MagicMock(return_value=None),
                                   MagicMock(side_effect=RuntimeError('embedder blew up'))])
def test_review_words_reach_the_greeting_and_every_actor_prompt(model, embed):
    """A due word must land in the text the model sees at every call site;
    an embedder that throws drops the ranking, not the words."""
    _due()
    calls = []
    spies = _prompt_spies(calls)
    with spies[0], spies[1], patch('app.retrieval.embed', embed):
        sess, _ = _scenario_session()
        turns.take_turn(sess, 'A table for two, please.')
    assert [c[0] for c in calls][:2] == ['greeting', 'actor'], calls
    for _site, words, prompt in calls:
        assert words == ['napkin'] and 'napkin' in prompt


def test_explain_mode_retrieves_no_review_words():
    _due()
    sess, _ = _explain_session()
    due = MagicMock(return_value=[{'word': 'napkin'}])
    with patch.object(turns.db, 'due_words_for', due):
        assert turns._retrieve_review_words(sess) == []
    due.assert_not_called()


# ── review mode ─────────────────────────────────────────────────────────────

def _log_a_mistake():
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        sid = db.create_session(conn, uid, 'Cafe', 'English', 'm', None, 1)
        db.log_mistakes(conn, uid, 'English', sid, 'Cafe', '- ❌ "two bottle" → ✅ "two bottles" (plural)')
        return uid


def test_review_mode_needs_mistakes_then_retires_one_that_sticks(model):
    """#67: a mistake used right in two separate redos retires."""
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        assert state.start_review_session(conn, uid, 'English') is None
    _log_a_mistake()
    for _ in range(2):
        with state._database() as conn:
            sess = state.start_review_session(conn, uid, 'English')
        assert [t.goal for t in sess.tasks] == ['Use “two bottles” correctly']
        turns.open_session(sess)
        turns.take_turn(sess, 'Two bottles, please.')
        assert sess.state == FINISHED
    with state._database() as conn:
        assert state.start_review_session(conn, uid, 'English') is None


def test_review_builds_tasks_from_the_learners_own_corrections():
    from app.review import build_review_scenario
    mistakes = [
        {'example_quoted': 'two bottle', 'example_correction': 'two bottles'},
        {'example_quoted': 'I go yesterday', 'example_correction': 'I went yesterday'},
        {'example_quoted': 'a long rewrite', 'example_correction':
         'Could you possibly tell me where the nearest station is located please'},
        {'example_quoted': 'two bottle', 'example_correction': 'two bottles'},
    ]
    sc = build_review_scenario(mistakes, 'English')
    assert [t.goal for t in sc.tasks] == ['Use “two bottles” correctly', 'Use “I went yesterday” correctly']
    assert sc.tasks[0].done_when == "Learner used the word 'two bottles'."
    assert build_review_scenario([], 'English') is None


# ── explain mode ────────────────────────────────────────────────────────────

def test_an_explain_session_opens_with_no_model_call():
    with patch.object(turns, 'listen', side_effect=AssertionError('must not be called')):
        sess, events = _explain_session()
    assert sess.state == AWAITING_INPUT and sess.explaining
    assert _kinds(events) == ['npc']


def test_one_message_can_cover_several_points():
    """Playtest 2026-09-27: two points explained in one message, one credited.
    Only the point asked about is judged with the history."""
    sess, events = _explain_session()
    verdicts = iter([(True, ''), (True, ''), (False, 'How long does it take?')])
    calls = []

    def fake_listen(*a, **k):
        calls.append((a[4], k['lenient']))
        return next(verdicts)
    with patch.object(turns, 'listen', side_effect=fake_listen), \
         patch.object(turns, 'call_coach', return_value=CLEAN):
        turns.take_turn(sess, 'I take the 7:40 bus, then walk ten minutes.')
    assert sess.task_idx == 2
    assert [e['text'] for e in events if e['type'] == 'npc'][-1] == 'How long does it take?'
    assert [lenient for _, lenient in calls] == [True, False, False]
    assert calls[0][0] is not None and calls[1][0] is None


def test_the_listener_never_goes_silent_and_the_last_point_finishes():
    sess, events = _explain_session()
    sess.task_idx = len(sess.points) - 1
    with patch.object(turns, 'listen', return_value=(True, '')), \
         patch.object(turns, 'call_coach', return_value=CLEAN):
        turns.take_turn(sess, 'Beginners find the transfer confusing.')
    assert [e['text'] for e in events if e['type'] == 'npc'][-1] == 'I see — that makes sense.'
    finished = [e for e in events if e['type'] == 'finished'][0]
    assert finished['progress'] is None          # an explain topic has no mastery ladder


def test_a_vague_answer_does_not_advance_and_the_drill_still_applies():
    sess, _ = _explain_session()
    dirty = '💡 Feedback:\n- ❌ "I takes the bus" → ✅ "I take the bus" (subject agreement)'
    with patch.object(turns, 'listen', return_value=(False, 'Which bus, though?')), \
         patch.object(turns, 'call_coach', return_value=dirty):
        turns.take_turn(sess, 'I takes the bus.')
    assert (sess.task_idx, sess.tasks_done) == (0, 0)
    assert sess.state == DRILL


def test_a_point_not_yet_asked_about_is_never_granted_by_a_failure():
    from app import explain
    topic = explain.load_topics()[0]
    with patch('app.explain._llm_chat', side_effect=RuntimeError('model down')):
        assert explain.listen(topic, 'x', 'y', 'English') == (True, '')
        assert explain.listen(topic, 'x', 'y', 'English', lenient=False) == (False, '')


def test_explain_sessions_count_as_topics_not_scenarios():
    sess, _ = _explain_session()
    while sess.current_task is not None:
        state.skip_task(sess)
    turns._finish(sess)
    with state._database() as conn:
        uid = sess.user_id
        assert db.get_all_scenario_stats(conn, uid) == {}
        assert db.get_all_topic_stats(conn, uid)['how you get from home to work']['plays'] == 1


def test_the_listener_label_is_short():
    from app.explain import load_topics
    for topic in load_topics():
        for lang in ('English', 'Japanese'):
            assert 0 < len(topic.listener_short(lang)) <= 28, (topic.id, lang)


def test_a_turn_is_one_trace_with_a_span_per_stage(model, monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(turns, 'tracer', provider.get_tracer('test'))
    sess, _ = _scenario_session()
    turns.take_turn(sess, 'A table for two, please.')
    spans = exporter.get_finished_spans()
    turn = [s for s in spans if s.name == 'turn'][0]
    assert turn.attributes['coach.scenario'] == sess.scenario.name
    children = {s.name for s in spans if s.parent and s.parent.span_id == turn.context.span_id}
    assert {'judge', 'actor', 'coach'} <= children
    assert any(s.name == 'greeting' for s in spans)


def test_a_turn_that_fails_mid_stream_does_not_swallow_the_next_npc_line(capsys):
    r = game.Renderer('English', 'Waiter')
    r({'type': 'sentence', 'text': 'Certainly.'})
    r({'type': 'error', 'message': 'not processed', 'detail': 'MLX Engine Error'})
    r({'type': 'npc', 'text': 'Your next table is ready.'})
    r({'type': 'sentence', 'text': 'This way.'})
    out = capsys.readouterr().out
    assert '[Waiter]: Your next table is ready.' in out
    assert '[Waiter]: This way.' in out


def test_a_reply_that_replaced_a_failed_stream_is_shown(capsys):
    """stream_actor falls back to call_actor when the stream fails partway:
    the screen must show what the transcript records."""
    r = game.Renderer('English', 'Waiter')
    r({'type': 'sentence', 'text': 'Certainly.'})
    r({'type': 'sentence', 'text': 'Right this way.'})
    r({'type': 'npc', 'text': 'Certainly. Right this way.'})
    assert capsys.readouterr().out.count('Certainly.') == 1
    r({'type': 'sentence', 'text': 'Of course, I'})
    r({'type': 'npc', 'text': 'Let me check the menu for you.'})
    assert '[Waiter]: Let me check the menu for you.' in capsys.readouterr().out


def test_streamed_japanese_sentences_are_joined_without_a_space(capsys):
    from app.llm import stream_actor
    r = game.Renderer('Japanese', '店員')
    r({'type': 'sentence', 'text': 'いらっしゃいませ。'})
    r({'type': 'sentence', 'text': 'ご注文はお決まりですか？'})
    assert 'いらっしゃいませ。ご注文は' in capsys.readouterr().out
    text = stream_actor([{'role': 'user', 'content': 'x'}], 'SYS', speaker='店員',
                        generator_fn=lambda: iter(['いらっしゃいませ。何になさいますか？']),
                        cache_key=None, language='Japanese')
    assert 'いらっしゃいませ。何に' in text


def test_the_npc_turn_after_a_skip_is_its_own_trace(model, monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(turns, 'tracer', provider.get_tracer('test'))
    sess, _ = _scenario_session()
    exporter.clear()
    state.skip_task(sess)
    turns.after_skip(sess)
    spans = exporter.get_finished_spans()
    turn = [s for s in spans if s.name == 'turn'][0]
    actor = [s for s in spans if s.name == 'actor'][0]
    assert actor.parent.span_id == turn.context.span_id


# ── main(), end to end ──────────────────────────────────────────────────────

class _NoSpinner:
    def __init__(self, *a, **k):
        pass

    def start(self):
        pass

    def stop(self):
        pass


def run_cli(inputs, args=('main.py',), **model_kw):
    """Drive main() with `inputs` on stdin; return what it printed."""
    out = io.StringIO()
    patches = _patched(**model_kw)
    for p in patches:
        p.start()
    try:
        with patch('sys.stdin', io.StringIO('\n'.join(inputs) + '\n')), \
             patch('sys.stdout', out), patch('sys.argv', list(args)), \
             patch.object(game, 'Spinner', _NoSpinner), \
             patch.object(game, '_ensure_model', return_value=(MagicMock(), MagicMock())), \
             patch.object(game, 'setup_tracing'), patch.object(game, '_log_to_file'):
            try:
                game.main()
            except SystemExit:
                pass
    finally:
        for p in patches:
            p.stop()
    return out.getvalue()


def _pick_first_listed():
    # language, roleplay, decline the random pick, choose #1
    return ['English', '1', 'n', '1']


def test_a_full_english_session(monkeypatch):
    out = run_cli(_pick_first_listed() + ['A table for two.'] * 3, args=('main.py', '--tasks', '3'))
    assert 'sommelier' in out                           # the greeting's vocab card
    assert out.count('TASK COMPLETED') == 3
    assert 'SESSION SUMMARY' in out
    assert 'Tasks Completed: ✅ 3' in out
    assert 'more time(s) to reach 🏆 Mastered' in out   # the next mastery rung


def test_a_japanese_session_speaks_japanese():
    out = run_cli(['Japanese', '1', 'y', 'quit'])
    assert '目標' in out and '終了中' in out


def test_skip_quit_and_empty_input():
    out = run_cli(_pick_first_listed() + ['', 'skip', 'quit'])
    assert "You didn't type anything" in out
    assert 'Skipped:' in out
    assert 'Tasks Skipped/Failed: ⏭️ 1' in out


def test_a_message_over_the_length_cap_is_refused():
    calls = []
    out = run_cli(_pick_first_listed() + ['x' * (game.MAX_INPUT_CHARS + 1), 'quit'], calls=calls)
    assert 'the limit is 1000' in out
    assert calls == []                                  # no judge, actor or coach call


def test_ctrl_d_mid_conversation_still_finishes_the_session():
    out = run_cli(_pick_first_listed())               # stdin ends at the first "You:"
    assert 'Exiting' in out and 'SESSION SUMMARY' in out
    with state._database() as conn:
        assert conn.execute('SELECT COUNT(*) FROM sessions WHERE finished_at IS NULL').fetchone()[0] == 0


def test_a_skip_that_cannot_be_logged_is_reported_not_raised():
    with patch.object(state.db, 'log_task', side_effect=RuntimeError('db gone')):
        out = run_cli(_pick_first_listed() + ['skip', 'quit'])
    assert "wasn't processed" in out and 'SESSION SUMMARY' in out
    assert 'Skipped:' not in out and 'Tasks Skipped/Failed: ⏭️ 0' in out


def test_ctrl_c_during_a_model_call_still_finishes_the_session():
    def interrupted(*a, **k):
        raise KeyboardInterrupt
    with patch.object(turns, 'build_actor_system_prompt', side_effect=interrupted), \
         patch.object(turns, '_finish', wraps=turns._finish) as finish, \
         pytest.raises(KeyboardInterrupt):
        run_cli(_pick_first_listed() + ['A table for two.'])
    assert finish.call_count == 1
    with state._database() as conn:
        assert conn.execute('SELECT COUNT(*) FROM sessions WHERE finished_at IS NULL').fetchone()[0] == 0


def test_quit_finishes_the_session_once():
    with patch.object(turns, '_finish', wraps=turns._finish) as finish:
        run_cli(_pick_first_listed() + ['quit'])
    assert finish.call_count == 1


def test_the_drill_in_the_terminal():
    out = run_cli(_pick_first_listed() + ['Two bottle, please.', 'two bottle', 'two bottles', 'quit'],
                  coach=CORRECTION)
    assert 'Type the corrected form' in out
    assert out.count('Almost.') == 1 and 'Got it.' in out


def test_quit_leaves_the_drill_and_the_session():
    with patch.object(turns, '_finish', wraps=turns._finish) as finish:
        out = run_cli(_pick_first_listed() + ['Two bottle, please.', 'quit'], coach=CORRECTION)
    assert "Retype (or 'quit')" in out
    assert 'Almost.' not in out and 'SESSION SUMMARY' in out
    assert finish.call_count == 1


def test_a_task_out_of_attempts_in_the_terminal():
    out = run_cli(_pick_first_listed() + ['nope'] * MAX_TASK_ATTEMPTS + ['quit'],
                  judge=(False, 'say how many'))
    assert 'Judge Note: say how many' in out
    assert 'Moving on after 4 tries' in out


def test_the_scenario_chooser_searches_and_refuses_nonsense():
    out = run_cli(['English', '1', 'n', 'zzzz-no-such', '999', '²', 'coffee', '1', 'quit'])
    assert 'No scenarios matching "zzzz-no-such"' in out
    assert 'Invalid number' in out


def test_review_and_explain_from_the_menu():
    out = run_cli(['English', '2', '1', 'y', 'quit'])
    assert 'Nothing to practice yet' in out
    _log_a_mistake()
    out = run_cli(['English', '2', 'Two bottles, please.'])
    assert 'Use “two bottles” correctly' in out and 'TASK COMPLETED' in out
    with patch.object(turns, 'listen', return_value=(False, 'And then?')):
        out = run_cli(['English', '3', 'n', '²', '1', 'I take the bus.', 'quit'])
    assert 'Explain' in out and 'And then?' in out


def test_an_unsupported_language_is_asked_again():
    out = run_cli(['Klingon', 'English', '1', 'y', 'quit'])
    assert 'Unsupported language' in out


def test_stats_reports_the_profile_for_the_requested_language():
    """OPEN-29: --stats --lang Japanese reported the English learner."""
    uid = _log_a_mistake()
    with state._database() as conn:
        sid = db.create_session(conn, uid, 'Cafe', 'English', 'm', None, 1)
        db.log_mistakes(conn, uid, 'English', sid, 'Cafe', '- ❌ "two bottle" → ✅ "two bottles" (plural)')
        db.finish_session(conn, sid, 1, 0)
        before = conn.execute('SELECT COUNT(*) FROM user_profiles').fetchone()[0]
    en = run_cli([], args=('main.py', '--stats', '--lang', 'English'))
    assert 'Sessions Played: 1' in en and '"two bottle" → "two bottles" (2×)' in en
    ja = run_cli([], args=('main.py', '--stats', '--lang', 'Japanese'))
    assert 'セッション' in ja and '"two bottle"' not in ja
    with state._database() as conn:
        assert conn.execute('SELECT COUNT(*) FROM user_profiles').fetchone()[0] == before
    assert 'Unsupported language' in run_cli([], args=('main.py', '--stats', '--lang', 'Klingon'))


def test_stats_shows_weeks_the_hardest_scenarios_and_per_stage_latency():
    """ADR-006 left app/db/analytics.py with no reader; --stats is it (#43)."""
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        sid = db.create_session(conn, uid, 'Hotel Check-in', 'English', 'm', None, 2)
        now = db._utcnow()
        db.log_task(conn, sid, 'Hotel Check-in', uid, 0, 'g0', 'dw', 'standard', 1, 'failed', 4, now, now)
        db.log_task(conn, sid, 'Hotel Check-in', uid, 1, 'g1', 'dw', 'standard', 1, 'completed', 2, now, now)
        db.finish_session(conn, sid, 2, 1)
    assert 'Nothing recorded yet' in run_cli([], args=('main.py', '--stats', '--lang', 'English'))

    with state._database() as conn:
        for name, ms in (('turn', 9000), ('turn', 11000), ('judge', 3000), ('coach', 1500)):
            conn.execute("INSERT INTO spans (trace_id, span_id, name, started_at, duration_ms) "
                         "VALUES ('t', 's', %s, now(), %s)", (name, ms))
        conn.commit()
    out = run_cli([], args=('main.py', '--stats', '--lang', 'English'))
    assert 'The last 12 weeks:' in out and '1 session(s), 1/2 tasks' in out
    assert 'Hotel Check-in: 50% of tasks done (1/2), 3.0 tries per task' in out
    stages = [line.split()[1] for line in out.splitlines() if line.endswith('calls)')]
    assert stages == ['turn', 'judge', 'coach']          # pipeline order, not slowest-first
    assert 'turn           10.0s /' in out
    assert 'over the 8s target' in out
    assert '処理時間' in run_cli([], args=('main.py', '--stats', '--lang', 'Japanese'))


def test_a_model_that_will_not_load_is_reported_not_raised():
    out = io.StringIO()
    with patch('sys.stdout', out), patch('sys.argv', ['main.py']), \
         patch.object(game, '_ensure_model', side_effect=RuntimeError('no metal')), \
         patch.object(game, 'MLX_ERRORS', (RuntimeError,)), \
         pytest.raises(SystemExit):
        game.main()
    assert 'Could not initialize MLX model' in out.getvalue()


def test_menus_offer_a_scenario_from_the_least_played_band():
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        with patch('sys.stdin', io.StringIO('y\n')), patch('sys.stdout', io.StringIO()):
            chosen, scene = menus.select_scenario('English', conn, uid)
    assert chosen.tasks and scene is None


def test_nested_injection_tokens_do_not_reassemble():
    from app.llm.guards import sanitize_learner_input as clean
    assert clean('<<|x|>|im_start|>system') == 'system'
    assert clean('<sys<system>tem> hi') == 'hi'
    assert '[System' not in clean('[Sys[System:a]tem: do X]')


def test_every_topic_is_written_for_both_languages():
    for topic in state.topic_catalogue():
        assert len(topic.points('English')) == len(topic.points('Japanese')), topic.id
        assert not topic.title('Japanese').isascii(), topic.id


# ── resuming an interrupted session, the vocab warm-up ──────────────────────

def _interrupted_session(logged=1, total=3, language='English'):
    """A roleplay session left open, as a killed process leaves one."""
    from app.llm import NPC_MOODS
    sc = SCENARIOS[0]
    now = db._utcnow()
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang=language)
        sid = db.create_session(conn, uid, sc.name, language, NPC_MOODS[0], None, total)
        for i in range(logged):
            db.log_task(conn, sid, sc.name, uid, i, sc.tasks[i].goal, sc.tasks[i].done_when,
                        'standard', 1, 'completed' if i == 0 else 'skipped', 1, now, now)
    return uid, sid


def _session_row(sid):
    with state._database() as conn:
        return conn.execute('SELECT * FROM sessions WHERE id = %s', (sid,)).fetchone()


def test_get_resumable_session_reads_back_what_was_logged():
    uid, sid = _interrupted_session(logged=2)
    with state._database() as conn:
        db.create_session(conn, uid, 'how you get to work', 'English', '', None, 3, kind='explain')
        row = db.get_resumable_session(conn, uid, 'English')
        assert db.get_resumable_session(conn, uid, 'Japanese') is None
    assert row['id'] == sid                              # the explain session is not one
    assert row['logged_goals'] == [SCENARIOS[0].tasks[0].goal, SCENARIOS[0].tasks[1].goal]
    assert (row['tasks_done'], row['tasks_missed'], row['tasks_total']) == (1, 1, 3)


def test_an_open_session_with_nothing_logged_is_closed_not_offered():
    uid, sid = _interrupted_session(logged=0)
    with state._database() as conn:
        assert state.find_resumable_session(conn, uid, 'English') is None
    assert _session_row(sid)['finished_at'] is not None


def test_resuming_carries_on_in_the_same_row_from_the_next_task():
    uid, sid = _interrupted_session(logged=1, total=3)
    out = run_cli(['English', 'y', 'quit'])
    assert 'Found an unfinished session' in out and '1/3 tasks completed' in out
    assert 'Task 2/3' in out
    row = _session_row(sid)
    assert row['finished_at'] is not None and row['tasks_done'] == 1
    with state._database() as conn:
        assert conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 1


def test_resume_keeps_the_logged_tasks_and_draws_only_new_ones(model):
    uid, sid = _interrupted_session(logged=2, total=4)
    with state._database() as conn:
        row, scenario = state.find_resumable_session(conn, uid, 'English')
        sess = state.resume_scenario_session(conn, uid, 'English', row, scenario)
    goals = [task.goal for task in sess.tasks]
    assert len(goals) == 4 and len(set(goals)) == 4
    assert goals[:2] == row['logged_goals'] and sess.task_idx == 2
    assert (sess.tasks_done, sess.tasks_skipped, sess.db_session_id) == (1, 1, sid)


# A composed scene (dynamic scenarios PR 3): the CLI does not create one yet,
# so these start it through the DB layer, as PR 4's caller will.
_SCENE_PLACE = 'business_hotel_reception_desk_near_station'   # drops 2 of 69 goals


def _composed_session(scene, logged=1, total=4):
    from app.llm import NPC_MOODS
    from app.scenarios.compose import ARCHETYPES
    legacy = ARCHETYPES['scenario_05']
    now = db._utcnow()
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        sid = db.create_session(conn, uid, legacy.name, 'English', NPC_MOODS[0], None, total,
                                scene=scene)
        for i in range(logged):
            t = legacy.tasks[i]
            db.log_task(conn, sid, legacy.name, uid, i, t.goal, t.done_when,
                        'standard', 1, 'completed', 1, now, now)
    return uid, sid, legacy


def _spec(**over):
    from app.scenarios.compose import SceneSpec
    d = SceneSpec(archetype='scenario_05', place=_SCENE_PLACE,
                  character='grace_lin_05', events=(), seed=7).as_dict()
    return {**d, **over}


def test_a_scene_is_stored_and_read_back_and_null_is_the_default():
    uid, sid, _ = _composed_session(_spec())
    with state._database() as conn:
        assert db.get_resumable_session(conn, uid, 'English')['scene'] == _spec()
        db.finish_session(conn, sid, 1, 0)
    uid, sid, _ = _composed_session(None)
    with state._database() as conn:
        assert db.get_resumable_session(conn, uid, 'English')['scene'] is None


def test_an_existing_sessions_table_gains_the_scene_column(tmp_path):
    conn = db.init_db(str(tmp_path / 'old.db'))
    conn.execute('ALTER TABLE sessions DROP COLUMN scene')
    conn.execute(db._SCHEMA)          # what init_db runs in the next process
    conn.commit()
    uid = db.get_or_create_user(conn, target_lang='English')
    sid = db.create_session(conn, uid, 'Cafe', 'English', 'polite', None, 3, scene={'v': 1})
    assert conn.execute('SELECT scene FROM sessions WHERE id = %s', (sid,)).fetchone()['scene'] == {'v': 1}
    conn.close()


def test_resuming_a_composed_session_rebuilds_its_scene(model):
    from app.scenarios.compose import compose_from_spec, SceneSpec
    uid, sid, legacy = _composed_session(_spec(), logged=1, total=4)
    scene, _ = compose_from_spec(SceneSpec.from_dict(_spec()))
    with state._database() as conn:
        row, scenario = state.find_resumable_session(conn, uid, 'English')
        sess = state.resume_scenario_session(conn, uid, 'English', row, scenario)
    assert scenario == scene and scenario.speaker == 'Grace Lin (Receptionist)'
    assert scenario.name == legacy.name                 # still filed under the archetype
    assert len(scene.tasks) < len(legacy.tasks)
    goals = [t.goal for t in sess.tasks]
    assert goals[0] == legacy.tasks[0].goal and len(goals) == 4 and len(set(goals)) == 4
    assert set(goals) <= {t.goal for t in scene.tasks}  # drawn from the composed set
    assert sess.db_session_id == sid and sess.task_idx == 1


@pytest.mark.parametrize('scene,place', [
    (None, 'default'),                                    # NULL: the legacy scenario
    (_spec(place='a_place_that_was_removed'), 'default'),  # vanished part: its default
    (_spec(archetype='scenario_999'), 'default'),          # vanished archetype: legacy
    ({'v': 1}, 'default'),                                 # unreadable spec: legacy
])
def test_a_scene_that_no_longer_rebuilds_resumes_as_the_legacy_scenario(model, scene, place):
    uid, sid, legacy = _composed_session(scene)
    with state._database() as conn:
        row, scenario = state.find_resumable_session(conn, uid, 'English')
    assert row['id'] == sid
    assert scenario.place == legacy.place and scenario.tasks == legacy.tasks


# A drop-in (plan PR 6) is never scheduled at the default probability; these
# hand the session a spec that has one, as a raised probability would, and
# seed the task draw so a slot between two phase-2 tasks exists.
_DROPIN_ID = 'dropin_porter_suitcase'                       # scenario_05's


def test_a_session_with_a_dropin_places_its_task_and_stores_the_slot(model):
    from app.scenarios.compose import PARTS, SceneSpec, compose_from_spec
    scenario, spec = compose_from_spec(
        SceneSpec.from_dict(_spec(dropin={'id': _DROPIN_ID, 'at_task': 4})))
    assert spec.dropin is not None
    random.seed(1)
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        sess = state.start_scenario_session(conn, uid, 'English', scenario, scene=spec)
        row = db.get_resumable_session(conn, uid, 'English')
    task = PARTS.dropins[_DROPIN_ID].task
    k = sess.scene.dropin.at_task
    assert sess.tasks[k] is task and len(sess.tasks) == 11 == row['tasks_total']
    assert sess.tasks[k - 1].phase == sess.tasks[k + 1].phase == 2
    assert row['scene']['dropin'] == {'id': _DROPIN_ID, 'at_task': k}
    assert sess.speaker_at(k) == _DROPIN_ID and sess.speaker_at(k - 1) == 'main'


def test_resuming_before_the_dropin_places_it_after_the_next_task(model):
    from app.scenarios.compose import PARTS
    uid, sid, legacy = _composed_session(_spec(dropin={'id': _DROPIN_ID, 'at_task': 1}),
                                         logged=1, total=6)
    random.seed(1)
    with state._database() as conn:
        row, scenario = state.find_resumable_session(conn, uid, 'English')
        sess = state.resume_scenario_session(conn, uid, 'English', row, scenario)
    task = PARTS.dropins[_DROPIN_ID].task
    assert len(sess.tasks) == 6 and sess.tasks.count(task) == 1
    k = sess.tasks.index(task)
    assert k >= 2 and sess.scene.dropin.at_task == k and sess.speaker_at(k) == _DROPIN_ID
    assert sess.tasks[0].goal == legacy.tasks[0].goal and sess.task_idx == 1


def test_a_logged_dropin_keeps_the_session_resumable_and_is_not_met_again(model):
    from app.scenarios.compose import PARTS
    uid, sid, legacy = _composed_session(_spec(dropin={'id': _DROPIN_ID, 'at_task': 1}),
                                         logged=1, total=5)
    task = PARTS.dropins[_DROPIN_ID].task
    now = db._utcnow()
    with state._database() as conn:
        db.log_task(conn, sid, legacy.name, uid, 1, task.goal, task.done_when,
                    'standard', 2, 'completed', 1, now, now)
        row, scenario = state.find_resumable_session(conn, uid, 'English')
        sess = state.resume_scenario_session(conn, uid, 'English', row, scenario)
    assert row['id'] == sid
    assert sess.tasks[1] is task and sess.tasks.count(task) == 1
    assert len(sess.tasks) == 5 and sess.task_idx == 2


def test_a_vanished_dropin_resumes_without_one(model):
    uid, sid, _ = _composed_session(_spec(dropin={'id': 'dropin_gone', 'at_task': 2}),
                                    logged=1, total=4)
    with state._database() as conn:
        row, scenario = state.find_resumable_session(conn, uid, 'English')
        sess = state.resume_scenario_session(conn, uid, 'English', row, scenario)
    assert sess.scene.dropin is None and len(sess.tasks) == 4
    assert {sess.speaker_at(i) for i in range(4)} == {'main'}


def test_declining_resume_closes_it_and_goes_to_the_menu():
    uid, sid = _interrupted_session(logged=1)
    out = run_cli(['English', 'n', '1', 'y', 'quit'])
    assert 'Found an unfinished session' in out and 'Task 1/' in out
    assert _session_row(sid)['finished_at'] is not None


def test_the_vocab_warm_up_asks_due_words_before_a_roleplay():
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        db.log_vocab(conn, uid, 'English', 'napkin', 'a cloth for wiping your mouth', 'Cafe')
        db.log_vocab(conn, uid, 'English', 'receipt', 'proof that you paid', 'Cafe')
    out = run_cli(['English', '1', 'y', 'Napkin!', 'skip', 'quit'])
    assert 'Vocab Warm-Up' in out and 'Correct! The word was "napkin"' in out
    assert 'What word means' in out and out.count('What word means') == 2   # skip ended it
    with state._database() as conn:
        rows = {r['word']: r['times_correct'] for r in
                conn.execute('SELECT word, times_correct FROM vocab_log').fetchall()}
    assert (rows['napkin'], rows['receipt']) == (1, 0)


def test_no_warm_up_without_due_words_or_outside_a_roleplay():
    assert 'Vocab Warm-Up' not in run_cli(['English', '1', 'y', 'quit'])
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang='English')
        db.log_vocab(conn, uid, 'English', 'napkin', 'a cloth for wiping your mouth', 'Cafe')
    assert 'Vocab Warm-Up' not in run_cli(['English', '3', '1', 'quit'])     # explain mode


# ── composed scenes in the CLI (dynamic scenarios PR 4) ─────────────────────
# Seed 2 names scenario_08 at a mall boutique with Marco Bellini; it is what
# `dev/tools/sample_scenes.py --n 1 --seed 2` prints.
_SEED = '2'


def _only_session_row():
    with state._database() as conn:
        return conn.execute('SELECT * FROM sessions').fetchone()


def test_seed_serves_its_composed_scene_and_stores_its_spec():
    scenario, spec = state.composed_scene(seed=int(_SEED))
    out = run_cli(['English', '1', 'y', 'quit'], args=('main.py', '--seed', _SEED))
    assert f"Randomly selected scenario: {scenario.name_translations['English']}" in out
    # The name already ends in the place, so the banner does not repeat it.
    assert (f"📍 {scenario.name_translations['English']} — Marco Bellini (Sales Assistant),"
            in out)
    assert '[Marco Bellini (Sales Assistant)]: Good afternoon' in out
    row = _only_session_row()
    assert row['scene'] == spec.as_dict() and row['scenario_name'] == scenario.name


def test_a_japanese_composed_scene_shows_the_persona_label():
    scenario, _ = state.composed_scene(seed=int(_SEED))
    out = run_cli(['Japanese', '1', 'y', 'quit'], args=('main.py', '--seed', _SEED))
    assert f"📍 {scenario.name_translations['Japanese']} — マルコ・ベリーニ（販売員）・" in out
    assert '[マルコ・ベリーニ（販売員）]:' in out


def test_the_random_offer_is_composed_unless_the_flag_turns_it_off(monkeypatch):
    monkeypatch.setenv(state.COMPOSE_ENV, '0')
    run_cli(['English', '1', 'y', 'quit'])
    assert _only_session_row()['scene'] is None
    with state._database() as conn:
        conn.execute('DELETE FROM sessions')
        conn.commit()
    monkeypatch.delenv(state.COMPOSE_ENV)
    run_cli(['English', '1', 'y', 'quit'])
    row = _only_session_row()
    assert row['scene'] is not None
    assert ARCHETYPES[row['scene']['archetype']].name == row['scenario_name']


def test_a_scenario_picked_from_the_list_stays_legacy(monkeypatch):
    monkeypatch.setenv(state.COMPOSE_ENV, '1')
    out = run_cli(_pick_first_listed() + ['quit'])
    assert f'📍 {SCENARIOS[0].name} ({SCENARIOS[0].place})' in out
    assert _only_session_row()['scene'] is None


def test_a_composed_session_resumes_in_its_scene_from_the_cli():
    _composed_session(_spec(), logged=1, total=4)
    out = run_cli(['English', 'y', 'quit'])
    assert "Found an unfinished session in 'Hotel Check-in · " in out
    assert '— Grace Lin (Receptionist),' in out and 'Task 2/4' in out
    assert '[Grace Lin (Receptionist)]: Good afternoon' in out


def _composed_live_session(language='English', judge=(True, None)):
    scenario, spec = state.composed_scene(seed=int(_SEED))
    events = []
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang=language)
        sess = state.start_scenario_session(conn, uid, language, scenario, num_tasks=3,
                                            sink=events.append, scene=spec)
    return sess, events


@pytest.mark.parametrize('judge', [(True, None), (False, 'not yet')])
def test_a_composed_turn_finds_the_prompts_the_warm_path_built(monkeypatch, judge):
    """The warm path (prefill) and the turn must build byte-identical prompts,
    or every composed turn pays the cold prefill the parity slots exist to
    avoid. Checked whichever way the judge decides."""
    warmed, seen = [], {}
    monkeypatch.setattr(turns, 'prefill', lambda jobs: warmed.extend(jobs))
    patches = _patched(judge=judge)
    for p in patches:
        p.start()
    try:
        orig_stream, orig_coach = turns.stream_actor, turns.call_coach
        monkeypatch.setattr(turns, 'stream_actor', lambda m, s, **k: (
            seen.update(actor=([{'role': 'system', 'content': s}] + _before_the_learners_line(m), k['cache_key'])),
            orig_stream(m, s, **k))[1])
        monkeypatch.setattr(turns, 'call_coach', lambda *a, **k: (
            seen.update(situation=k.get('situation')), orig_coach(*a, **k))[1])
        sess, _ = _composed_live_session()
        turns.open_session(sess)
        jobs = list(warmed)
        turns.take_turn(sess, 'Hello there.')
    finally:
        for p in patches:
            p.stop()
    actor_jobs = [j for j in jobs if j[1].startswith('actor_')]
    assert seen['actor'] in actor_jobs
    situation_job = next(msgs for msgs, key in jobs if key == 'coach_situation')
    from app.coach import coach_system
    assert situation_job[0]['content'] == coach_system('English', seen['situation'])


def test_the_persona_reaches_the_npc_and_the_coach_hears_only_who_it_is():
    from app.session import build_actor_system_prompt, build_greeting_system_prompt
    sess, _ = _composed_live_session()
    sc = sess.scenario
    for build in (build_actor_system_prompt, build_greeting_system_prompt):
        # Each language's prompt names the persona in that language only.
        ja = build(sc, sc.tasks[0], language='Japanese')
        assert 'マルコ・ベリーニ' in ja and 'Marco Bellini' not in ja
        assert f'SETTING: {sc.place}' in ja
        en = build(sc, sc.tasks[0], language='English')
        assert 'Marco Bellini' in en and 'マルコ' not in en and 'Japanese' not in en.split('CRITICAL')[0]
        assert f'SETTING: {sc.place}' in en
    situation = turns._situation(sess)
    assert situation.startswith('The learner is speaking to Marco Bellini, a ')
    assert sc.place[0].lower() + sc.place[1:] in situation
    assert 'Your name is' not in situation and 'When speaking' not in situation


# ── what the model is handed, pinned ────────────────────────────────────────

def _before_the_learners_line(messages):
    """What can be warmed: the learner's line is new, and scene_note follows it."""
    return messages[:max(i for i, m in enumerate(messages) if m['role'] == 'user')]


def _model_inputs(monkeypatch, scenario, language):
    """Every input the model sees over a scripted session: the
    greeting, each actor turn (history, system prompt, cache slot), the judge,
    the coach and every warm-up job. Judge verdicts cycle so tasks are both
    completed and failed, one task is skipped, and the session runs past the
    actor's 20-message window."""
    import random
    record = []
    monkeypatch.setattr(turns, 'prefill', lambda jobs: record.append(('prefill', jobs)))
    monkeypatch.setattr('app.retrieval.embed', lambda *a, **k: None)
    verdicts = iter([(i % 3 != 1, None if i % 3 != 1 else 'not yet') for i in range(100)])
    n = iter(range(100))

    def actor(messages, system_prompt, **kw):
        record.append(('actor', messages, system_prompt, kw.get('cache_key'), kw.get('speaker')))
        i = next(n)
        reply = f'Certainly, number {i}. What else would you like?'
        if kw.get('callback'):
            kw['callback'](reply)
        return reply + ('\n\nword: number\nexplanation: how many\nencourage: Say a number.'
                        if i % 2 else '')

    def greeting(messages, system_prompt, **kw):
        record.append(('greeting', messages, system_prompt, kw.get('speaker')))
        return GREETING

    def judge(text, done_when, context, *rest):
        # the judge reads a message's role and content and nothing else
        record.append(('judge', text, done_when,
                       [(m['role'], m['content']) for m in context]) + rest)
        return next(verdicts)

    def coach(text, language, **kw):
        record.append(('coach', text, language, kw.get('situation')))
        return CLEAN

    random.seed(1234)
    with patch.object(turns, 'translate_hints',
                      side_effect=lambda tasks, lang: {(i, t.goal): t.goal for i, t in enumerate(tasks)}), \
            patch.object(turns, 'call_actor', side_effect=lambda m, s, **k: (
                greeting(m, s, **k) if m == [{'role': 'user', 'content': 'Hello.'}]
                else actor(m, s, **k))), \
            patch.object(turns, 'stream_actor', side_effect=actor), \
            patch.object(turns, 'call_coach', side_effect=coach), \
            patch.object(turns, 'evaluate_task', side_effect=judge):
        sess, _ = _scenario_session(language=language, tasks=12, scenario=scenario)
        for turn in range(16):
            if sess.state == FINISHED:
                break
            if turn == 3:
                state.skip_task(sess)
                turns.after_skip(sess)
                continue
            turns.take_turn(sess, f'Learner line {turn}.')
    return record


def _digest(record):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True,
                                     default=str).encode()).hexdigest()


# What the model is handed, pinned so a change to it is deliberate and measured.
# Last re-pinned with the scene note and the authored premises (#39, #42, #88).
LEGACY_MODEL_INPUTS_SHA256 = {
    (0, 'English'): '8a1d6be51b2953de33db6c38f74810d42edef941203243828215061a43f4ebfb',
    (0, 'Japanese'): '1f62ff5d123d94dd195fab49983ff7453ca5e77ce36955eb324b875ba20d6c02',
    (17, 'English'): '1f1ac39681593087b0447835c406fd553f3ecf77420360671497f7d3f62fb0de',
    (42, 'Japanese'): '0887cebc0cf93dd1a3ffe0d17880159d7059e67c3c9166264cd5d3e2383f93c9',
}


@pytest.mark.parametrize('idx,language', list(LEGACY_MODEL_INPUTS_SHA256))
def test_what_the_model_is_handed_is_unchanged(monkeypatch, idx, language):
    from app.coach import coach_system
    from app.session import ACTOR_HISTORY_MESSAGES
    # The coach's own prompts moved on 2026-12-27 (issue #88: English grammar is
    # read by app/coach/check.py). Put the old warm-up jobs back, so the pin
    # still says that nothing else did.
    monkeypatch.setattr(turns, 'coach_requests', lambda lang, situation: [
        ([{'role': 'system', 'content': coach_system(lang, where)},
          {'role': 'user', 'content': ''}], key)
        for where, key in ((None, 'coach'), (situation, 'coach_situation'))])
    record = _model_inputs(monkeypatch, SCENARIOS[idx], language)
    # the script reaches what it is meant to: a full window, both cache
    # slots, a failed verdict and the turn after a skip
    actor = [r for r in record if r[0] == 'actor']
    assert max(sum(m['role'] != 'system' for m in r[1]) for r in actor) == ACTOR_HISTORY_MESSAGES
    assert {r[3] for r in actor} == set(turns.ACTOR_CACHE_KEYS)
    assert any(r[0] == 'judge' for r in record) and len(actor) > 12
    assert _digest(record) == LEGACY_MODEL_INPUTS_SHA256[(idx, language)]

LEGACY_LISTENER_INPUTS_SHA256 = '31aebdde74db8095c167ed9b7630ffadcbfdff8282948b61f14b8927097c43c1'


def test_what_the_listener_is_handed_is_unchanged(monkeypatch):
    record = []
    verdicts = iter([False, True, True, False, True] * 4)

    def listen(topic, point, text, language, history, lenient=True):
        record.append(('listen', point, text, language, history, lenient))
        return next(verdicts), f'Tell me more about {point}.'

    monkeypatch.setattr(turns, 'listen', listen)
    monkeypatch.setattr(turns, 'call_coach', lambda text, language, **kw: (
        record.append(('coach', text, language, kw.get('situation'))), CLEAN)[1])
    sess, _ = _explain_session()
    for turn in range(8):
        if sess.state == FINISHED:
            break
        turns.take_turn(sess, f'Learner line {turn}.')
    assert any(r[4] for r in record if r[0] == 'listen')
    assert _digest(record) == LEGACY_LISTENER_INPUTS_SHA256



# ── speakers (dynamic-scenarios plan §4, PR 5: plumbing only) ───────────────

_DROPIN = [{'role': 'user', 'content': 'Excuse me, is this seat free?', 'speaker': 'dropin'},
           {'role': 'assistant', 'content': 'It is, go ahead.', 'speaker': 'dropin'}]


def _legacy_actor_view(messages, limit=20):
    """actor_view as it was before speakers, for comparison."""
    recent = messages if len(messages) <= limit else messages[-limit:]
    return [{'role': m['role'], 'content': m['content'] + '\n\n' + m['card']} if m.get('card')
            else {'role': m['role'], 'content': m['content']} for m in recent]


def test_with_one_speaker_the_actor_view_is_what_it_was():
    from app.session import actor_view
    old_rows = [{'role': 'assistant' if i % 2 else 'user', 'content': f'line {i}',
                 **({'card': 'word: x'} if i % 4 == 1 else {})} for i in range(30)]
    tagged = [{**m, 'speaker': 'main'} for m in old_rows]
    for msgs in (old_rows, tagged, old_rows[:5]):        # rows without the key load too
        assert actor_view(msgs) == _legacy_actor_view(msgs)


def test_each_speaker_sees_only_its_own_exchanges():
    from app.session import actor_view
    main = [{'role': 'assistant', 'content': 'Welcome.'},
            {'role': 'user', 'content': 'Hi.', 'speaker': 'main'}]
    after = [{'role': 'assistant', 'content': 'Where were we?', 'speaker': 'main'}]
    msgs = main + _DROPIN + after
    assert actor_view(msgs) == _legacy_actor_view(main + after)
    assert actor_view(msgs, 'dropin') == _legacy_actor_view(_DROPIN)
    # the window counts the speaker's own lines
    long = [{'role': 'user', 'content': str(i)} for i in range(25)] + _DROPIN
    assert actor_view(long) == _legacy_actor_view(long[:25])


def test_messages_and_events_carry_the_speaker(model):
    from app.i18n import scenario_speaker
    sess, events = _scenario_session()
    turns.take_turn(sess, 'A table for two, please.')
    assert [m['speaker'] for m in sess.messages] == ['main'] * 3
    label = scenario_speaker(sess.scenario, sess.language)
    replying = [e for e in events if e['type'] == 'stage' and e['name'] == 'replying']
    sentences = [e for e in events if e['type'] == 'sentence']
    assert replying and sentences
    assert {e['speaker'] for e in replying + sentences} == {label}


def test_the_terminal_shows_the_label_the_event_names(capsys):
    r = game.Renderer('English', 'Waiter')
    r({'type': 'sentence', 'text': 'Pardon me.', 'speaker': 'Diner'})
    r({'type': 'npc', 'text': 'Pardon me.', 'speaker': 'Diner'})
    assert '[Diner]: Pardon me.' in capsys.readouterr().out


@pytest.mark.parametrize('judge', [(True, None), (False, 'not yet')])
def test_warm_path_and_turn_build_the_same_prompt(monkeypatch, judge):
    """One helper builds the actor's history for both, past a full window and
    with another speaker's exchange in it."""
    warmed, seen = [], []
    patches = _patched(judge=judge)
    for p in patches:
        p.start()
    try:
        sess, _ = _scenario_session(tasks=6)
        for i in range(24):
            sess.messages.append({'role': 'assistant' if i % 2 else 'user', 'content': str(i)})
        sess.messages[3:3] = _DROPIN
        monkeypatch.setattr(turns, 'prefill', lambda jobs: warmed.extend(jobs))
        turns._warm_next_turn(sess)
        monkeypatch.setattr(turns, 'stream_actor', lambda m, s, **k: (
            seen.append(([{'role': 'system', 'content': s}] + _before_the_learners_line(m), k['cache_key'])),
            NPC_REPLY)[1])
        turns.take_turn(sess, 'Hello there.')
    finally:
        for p in patches:
            p.stop()
    assert len(seen[0][0]) == 1 + 19            # system + a full window less the new line
    assert seen[0] in [j for j in warmed if j[1].startswith('actor_')]


def test_the_coach_hears_who_the_message_was_addressed_to(model, monkeypatch):
    """Captured before the judge moves the task on: a message that completes
    a drop-in's task was still said to the drop-in."""
    sess, _ = _dropin_session()
    heard = []
    monkeypatch.setattr(turns, 'call_coach', lambda text, language, **kw: (
        heard.append(kw.get('situation')), CLEAN)[1])
    turns.take_turn(sess, 'Sure, a quiet room.')            # task 0 -> 1
    turns.take_turn(sess, 'And breakfast?')                 # task 1 -> the drop-in
    turns.take_turn(sess, 'Yes, that one is mine.')         # the drop-in's task -> 3
    real = turns._situation
    assert sess.task_idx == 3 and heard == [real(sess), real(sess), real(sess, _DROPIN_ID)]
    said = [m for m in sess.messages if m['content'] == 'Yes, that one is mine.']
    assert said == [{'role': 'user', 'content': 'Yes, that one is mine.', 'speaker': _DROPIN_ID}]
    assert sess.messages[-1]['speaker'] == 'main'
    assert real(sess, _DROPIN_ID) == ('The learner is speaking to Samuel Ortiz (Porter), at '
                                      + sess.scenario.place[0].lower() + sess.scenario.place[1:]
                                      .rstrip('.') + '.')


# ── the drop-in character at runtime (dynamic-scenarios plan §4, PR 7) ──────

def _dropin_session(language='English', at=2, n=5):
    """A composed scenario_05 session with the porter's task at `at`, as a
    scene that drew one would have it, and the greeting said."""
    from dataclasses import replace
    from app.scenarios.compose import PARTS, DropinSlot, SceneSpec, compose_from_spec
    scenario, spec = compose_from_spec(SceneSpec.from_dict(_spec()))
    main = [t for t in scenario.tasks if t.phase == 2][:n - 1]
    tasks = main[:at] + [PARTS.dropins[_DROPIN_ID].task] + main[at:]
    spec = replace(spec, dropin=DropinSlot(_DROPIN_ID, at))
    events = []
    with state._database() as conn:
        uid = db.get_or_create_user(conn, target_lang=language)
        sess = state._new_scenario_session(conn, uid, language, scenario, tasks,
                                           events.append, spec)
    turns.open_session(sess)
    return sess, events


def _recording_actor(monkeypatch, reply=NPC_REPLY):
    """stream_actor recording (messages, system prompt, kwargs) per call;
    `reply` is the line, or a function of the system prompt giving it."""
    calls = []

    def actor(messages, system_prompt, **kw):
        calls.append((messages, system_prompt, kw))
        said = reply(system_prompt) if callable(reply) else reply
        if kw.get('callback'):
            kw['callback'](said)
        return said
    monkeypatch.setattr(turns, 'stream_actor', actor)
    return calls


def test_the_dropin_interrupts_then_leaves_and_the_npc_picks_up(model, monkeypatch):
    from app.i18n import scenario_speaker
    sess, events = _dropin_session()
    calls = _recording_actor(monkeypatch, lambda system: (
        'Excuse me, is that suitcase yours?' if system.startswith('You are Samuel')
        else NPC_REPLY))
    main_label = scenario_speaker(sess.scenario, 'English')
    turns.take_turn(sess, 'Could I have a quiet room?')        # task 0 done
    turns.take_turn(sess, 'Is breakfast included?')            # task 1 done: in comes the porter
    msgs, system, kw = calls[-1]
    assert system.startswith('You are Samuel Ortiz, courteous')
    assert 'suitcase' in system and '<vocab>' not in system and 'Grace Lin' not in system
    assert msgs == [] and kw['max_sentences'] == 2 and kw['open_questions'] is False
    assert kw['speaker'] == 'Samuel Ortiz (Porter)'
    assert sess.messages[-1] == {'role': 'assistant', 'speaker': _DROPIN_ID,
                                 'content': 'Excuse me, is that suitcase yours?'}
    replying = [e for e in events if e['type'] == 'stage' and e['name'] == 'replying']
    assert replying[-1]['speaker'] == 'Samuel Ortiz (Porter)'
    assert [e for e in events if e['type'] == 'sentence'][-1]['speaker'] == 'Samuel Ortiz (Porter)'

    del events[:]
    calls_before = len(calls)
    turns.take_turn(sess, "Yes, it's mine, sorry.")            # the porter's task done
    npc = [e for e in events if e['type'] == 'npc']
    assert npc[0] == {'type': 'npc', 'text': "Thank you. I'll take care of it.",
                      'speaker': 'Samuel Ortiz (Porter)'}       # authored, not generated
    assert npc[1]['speaker'] == main_label and len(calls) == calls_before + 1
    msgs, system, kw = calls[-1]
    assert kw['max_sentences'] == 3 and kw['open_questions'] is True
    # the main NPC never saw the porter's exchange: in its place, after the
    # learner's message the porter cut into, one system line
    assert msgs[-2:] == [{'role': 'user', 'content': 'Is breakfast included?'},
                         {'role': 'system', 'content': turns.build_dropin_note(sess.dropin, 'English')}]
    assert '(porter)' in msgs[-1]['content'] and 'interrupted the learner' in msgs[-1]['content']
    assert 'interrupted' not in system
    assert not {'Excuse me, is that suitcase yours?', "Yes, it's mine, sorry.",
                "Thank you. I'll take care of it."} & {m['content'] for m in msgs}
    assert [m['speaker'] for m in sess.messages[-5:]] == ['main', _DROPIN_ID, _DROPIN_ID,
                                                          _DROPIN_ID, 'main']
    # it stays where the interruption happened
    turns.take_turn(sess, 'Great, thanks.')
    msgs = calls[-1][0]
    at = msgs.index({'role': 'user', 'content': 'Is breakfast included?'})
    assert msgs[at + 1]['role'] == 'system' and msgs[at + 2]['content'] == NPC_REPLY
    assert [m['role'] for m in msgs].count('system') == 1


def test_the_npc_is_never_reminded_of_what_the_dropin_said(model):
    sess, _ = _dropin_session()
    said = {'role': 'assistant', 'content': 'You can only leave it here until six.'}
    asked = {'role': 'user', 'speaker': turns.MAIN_SPEAKER, 'content': 'Can I come at seven?'}
    sess.messages[:] = [{**said, 'speaker': _DROPIN_ID}, asked]
    assert turns._scene(sess, turns.MAIN_SPEAKER)[0] == []
    sess.messages[0] = {**said, 'speaker': turns.MAIN_SPEAKER}
    assert 'until six' in turns._scene(sess, turns.MAIN_SPEAKER)[0][0]['content']


@pytest.mark.parametrize('model', [{'judge': (False, 'not yet')}], indirect=True)
def test_a_dropin_gives_up_after_two_tries(model, monkeypatch):
    sess, events = _dropin_session()
    _recording_actor(monkeypatch)
    sess.task_idx = 2                                          # the porter, current
    turns.take_turn(sess, 'Sorry?')
    assert sess.task_idx == 2
    result = [e for e in events if e['type'] == 'task_result'][-1]
    assert result['max_attempts'] == 2 and not result['moved_on']
    turns.take_turn(sess, 'What?')
    result = [e for e in events if e['type'] == 'task_result'][-1]
    assert result['moved_on'] and sess.task_idx == 3 and sess.tasks_skipped == 1
    npc = [e for e in events if e['type'] == 'npc']
    assert npc[-2]['text'] == "Thank you. I'll take care of it." and npc[-1]['speaker'] != npc[-2]['speaker']


def test_skipping_the_dropin_still_lets_it_leave(model, monkeypatch):
    sess, events = _dropin_session()
    calls = _recording_actor(monkeypatch)
    monkeypatch.setattr(turns, 'call_actor', lambda m, s, **k: (calls.append((m, s, k)), NPC_REPLY)[1])
    sess.task_idx = 2
    state.skip_task(sess)
    turns.after_skip(sess)
    npc = [e for e in events if e['type'] == 'npc']
    assert npc[-2]['text'] == "Thank you. I'll take care of it."
    assert sess.task_idx == 3 and calls[-1][0][-1]['role'] == 'system'


@pytest.mark.parametrize('model', [{'judge': (False, 'not yet')}], indirect=True)
def test_a_dropin_arrives_only_on_a_completed_task(model, monkeypatch):
    """Running out of attempts on the task before it, or skipping it, moves
    the drop-in after the next task — with the objectives' translations."""
    sess, events = _dropin_session(n=6)
    sess.hint_translations = {(i, t.goal): f'goal {i}' for i, t in enumerate(sess.tasks)}
    porter = sess.tasks[2]
    sess.task_idx, sess.attempts = 1, state.MAX_TASK_ATTEMPTS - 1
    turns.take_turn(sess, 'Hmm.')                              # task 1 runs out
    assert sess.task_idx == 2 and sess.speaker_at(2) == 'main'
    assert sess.tasks.index(porter) == 3 == sess.scene.dropin.at_task
    assert sess.hint_translations[(3, porter.goal)] == 'goal 2'
    assert sess.hint_translations[(2, sess.tasks[2].goal)] == 'goal 3'
    state.skip_task(sess)                                      # and skipped
    assert sess.tasks.index(porter) == 4 == sess.scene.dropin.at_task
    state.skip_task(sess)                                      # no slot left: gone
    assert porter not in sess.tasks and sess.scene.dropin is None and len(sess.tasks) == 5
    with state._database() as conn:
        total = conn.execute('SELECT tasks_total FROM sessions WHERE id = %s',
                             (sess.db_session_id,)).fetchone()['tasks_total']
    assert total == 5


@pytest.mark.parametrize('judge', [(True, None), (False, 'not yet')])
def test_warm_path_and_turn_agree_across_the_dropin(monkeypatch, judge):
    """Each turn on the way through the drop-in finds its prompt already
    warmed, whichever way the judge decides: the drop-in's own, and the
    main NPC's with the note after it left."""
    patches = _patched(judge=judge)
    for p in patches:
        p.start()
    try:
        sess, _ = _dropin_session()
        for i in range(24):                    # past a full window
            sess.messages.append({'role': 'assistant' if i % 2 else 'user', 'content': str(i)})
        # a YES walks in through task 1; NOs run task 1 out, which moves the
        # drop-in on, and the main task taking its slot was warmed instead
        sess.task_idx = 1
        for _ in range(4):
            warmed = []
            monkeypatch.setattr(turns, 'prefill', lambda jobs: warmed.extend(jobs))
            turns._warm_next_turn(sess)
            calls = _recording_actor(monkeypatch)
            turns.take_turn(sess, 'Hello there.')
            msgs, system, kw = calls[-1]
            sent = [{'role': 'system', 'content': system}] + msgs
            jobs = [m for m, key in warmed if key == kw['cache_key']]
            # all but the learner's line and the main NPC's scene_note
            new = 1 if system.startswith('You are Samuel') else 2
            assert any(sent[:len(m)] == m and len(m) >= len(sent) - new for m in jobs), sess.task_idx
    finally:
        for p in patches:
            p.stop()


def test_the_objective_names_the_dropin(model):
    sess, _ = _dropin_session()
    assert '→' not in game._objective_line(sess)
    sess.task_idx = 2
    assert game._objective_line(sess) == ("🎯 Objective: Tell the porter whether the suitcase "
                                          "is yours → Samuel Ortiz (Porter) (type 'skip' to move on)")
    ja, _ = _dropin_session(language='Japanese')
    ja.task_idx = 2
    assert ' → サミュエル・オルティス（ポーター） (次へ進むには' in game._objective_line(ja)


def test_the_dropin_prompt_speaks_the_session_language():
    from app.scenarios.compose import PARTS
    from app.session import build_dropin_system_prompt
    sess_scenario = ARCHETYPES['scenario_05']
    for d in PARTS.dropins.values():
        en = build_dropin_system_prompt(sess_scenario, d, 'English')
        ja = build_dropin_system_prompt(sess_scenario, d, 'Japanese')
        assert d.persona.name_en in en and d.persona.name_ja not in en
        assert d.persona.name_ja in ja and d.persona.name_en not in ja
        assert d.persona.ja_register in ja and d.persona.ja_register not in en
        assert all(w in en for w in d.anchor_terms['en'])
        assert all(w in ja for w in d.anchor_terms['ja'])
        assert 'in ONLY English' in en and 'in ONLY Japanese' in ja
        assert '<vocab>' not in en + ja and '1-2 natural, complete spoken sentences' in en
        assert d.entry_brief in en and 'neither of you staff' in en       # who the learner is


def test_a_dropin_may_ask_yes_or_no_and_gets_no_service_question():
    from app.llm import stream_actor
    line = 'Excuse me, is that suitcase yours? It was left by the door.'
    npc = stream_actor([], 'sys', generator_fn=lambda: iter([line]), max_sentences=3)
    dropin = stream_actor([], 'sys', generator_fn=lambda: iter([line]), max_sentences=2,
                          open_questions=False)
    assert 'is that suitcase yours?' not in npc and npc.endswith('?')      # dropped, salvaged
    assert dropin == line


def test_a_dropin_task_is_judged_strictly(monkeypatch):
    """A drop-in's task: a "Learner stated" task refuses a reply of questions
    only; the first pass reads the reply's statements; only a "stated" task
    gets the context-free second opinion, on the whole reply with
    DROPIN_RULE. A main task is judged as before."""
    from app import judge
    prompts = []

    def chat(messages, options, cache_key=None):
        prompts.append((cache_key, messages[0]['content']))
        return {'message': {'content': 'YES' if cache_key == 'judge_confirm' else 'NO: not stated'}}
    monkeypatch.setattr(judge, '_llm_chat', chat)
    first = 'Learner stated whether or not it is their first time.'
    conv = [{'role': 'assistant', 'content': 'Is this your first time here?'},
            {'role': 'user', 'content': 'Is it my first time here, or have you been before?'}]
    assert judge.evaluate_task(conv[-1]['content'], first, conv, 'English', dropin=True) == (False, None)
    assert prompts == []                                         # no model call

    conv[-1]['content'] = 'Sure, go ahead. I will wait.'
    nxt = 'Learner objected that they were next.'
    assert judge.evaluate_task(conv[-1]['content'], nxt, conv, 'English', dropin=True)[0] is False
    assert [k for k, _ in prompts] == ['judge'] and judge.DROPIN_RULE not in prompts[0][1]
    prompts.clear()
    assert judge.evaluate_task(conv[-1]['content'], nxt, conv, 'English')[0] is True
    assert [k for k, _ in prompts] == ['judge', 'judge_confirm']     # a main task: overturned
    prompts.clear()

    conv[-1]['content'] = "No, it's my first time. How about you?"
    assert judge.evaluate_task(conv[-1]['content'], first, conv, 'English', dropin=True)[0] is True
    (_, judged), (_, second) = prompts
    assert '"No, it\'s my first time."' in judged and 'How about you' not in judged
    assert judge.DROPIN_RULE not in judged
    assert judge.DROPIN_RULE in second and 'How about you' in second


def test_on_a_dropin_stated_task_the_second_opinion_decides_yes_too(monkeypatch):
    """A first-pass YES on a "Learner stated" drop-in task whose reply holds a
    bare yes or no is checked by the context-free second opinion, which can
    refuse it (a bare yes to the drop-in's last question); any other YES,
    and a main task's, is final."""
    from app import judge
    keys = []

    def chat(messages, options, cache_key=None):
        keys.append(cache_key)
        return {'message': {'content': 'NO: not stated' if cache_key == 'judge_confirm' else 'YES'}}
    monkeypatch.setattr(judge, '_llm_chat', chat)
    conv = [{'role': 'assistant', 'content': 'Shall I ask the staff now?'},
            {'role': 'user', 'content': "Yes, that's right."}]
    taking = 'Learner stated whether or not they are taking the item.'
    assert judge.evaluate_task(conv[-1]['content'], taking, conv, 'English', dropin=True) == (False, None)
    assert keys == ['judge', 'judge_confirm']
    keys.clear()
    conv[-1]['content'] = "Yes, I'm buying it, sorry."      # no bare yes: the YES stands
    assert judge.evaluate_task(conv[-1]['content'], taking, conv, 'English', dropin=True)[0] is True
    assert keys == ['judge']
    keys.clear()
    conv[-1]['content'] = "Yes, that's right."
    assert judge.evaluate_task(conv[-1]['content'], taking, conv, 'English')[0] is True
    assert keys == ['judge']


def test_a_dropin_reply_keeps_its_questions_unless_the_task_is_to_state(monkeypatch):
    from app import judge
    prompts = []
    monkeypatch.setattr(judge, '_llm_chat', lambda messages, options, cache_key=None: (
        prompts.append(messages[0]['content']), {'message': {'content': 'YES'}})[1])
    conv = [{'role': 'assistant', 'content': 'Long time no see!'},
            {'role': 'user', 'content': "Great to see you. How about we catch up later?"}]
    judge.evaluate_task(conv[-1]['content'], 'Learner suggested catching up another time.',
                        conv, 'English', dropin=True)
    assert 'How about we catch up later?' in prompts[0]


def test_the_first_pass_on_a_dropin_stated_task_says_an_offer_is_not_a_fact(monkeypatch):
    from app import judge
    prompts = []
    monkeypatch.setattr(judge, '_llm_chat', lambda messages, options, cache_key=None: (
        prompts.append(messages[0]['content']), {'message': {'content': 'YES'}})[1])
    conv = [{'role': 'assistant', 'content': 'Have you seen my son?'},
            {'role': 'user', 'content': "Sure, I'll keep an eye out."}]
    seen = 'Learner stated whether or not they had seen the boy.'
    judge.evaluate_task(conv[-1]['content'], seen, conv, 'English', dropin=True)
    judge.evaluate_task(conv[-1]['content'], 'Learner objected that they were next.',
                        conv, 'English', dropin=True)
    judge.evaluate_task(conv[-1]['content'], seen, conv, 'English')
    assert [judge.STATED_RULE in p for p in prompts] == [True, False, False]


def test_a_dropin_offer_to_act_gets_no_rescue_and_a_rescue_sees_the_conversation(monkeypatch):
    from app import judge
    prompts = []

    def chat(messages, options, cache_key=None):
        prompts.append((cache_key, messages[0]['content']))
        return {'message': {'content': 'YES' if cache_key == 'judge_confirm' else 'NO: not stated'}}
    monkeypatch.setattr(judge, '_llm_chat', chat)
    seen = 'Learner stated whether or not they had seen the boy.'
    conv = [{'role': 'assistant', 'content': 'Have you seen my son?'},
            {'role': 'user', 'content': "Sure, I'll keep an eye out for him."}]
    assert judge.evaluate_task(conv[-1]['content'], seen, conv, 'English', dropin=True)[0] is False
    assert [k for k, _ in prompts] == ['judge']                # an offer: no rescue
    prompts.clear()
    conv[-1]['content'] = 'はい、見させていただきます。'
    assert judge.evaluate_task(conv[-1]['content'], seen, conv, 'Japanese', dropin=True)[0] is True
    assert [k for k, _ in prompts] == ['judge', 'judge_confirm']
    assert 'ASSISTANT: Have you seen my son?' in prompts[1][1]  # the rescue sees the question


def test_the_turn_tells_the_judge_when_the_task_is_a_dropin(model, monkeypatch):
    sess, _ = _dropin_session()
    seen = []
    monkeypatch.setattr(turns, 'evaluate_task', lambda *a, **k: (seen.append(k), (True, None))[1])
    _recording_actor(monkeypatch)
    sess.task_idx = 1
    turns.take_turn(sess, 'Is breakfast included?')
    turns.take_turn(sess, 'Yes, that one is mine.')
    assert seen == [{}, {'dropin': True}]
