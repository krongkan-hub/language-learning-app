"""The coach on whole turns (issue #88 section 1), with the model's replies
fixed: what gets drilled, what is dropped, and how eval_coachturns scores it."""
import importlib.util
import json
import pathlib
from unittest.mock import patch

import pytest

from app.coach import call_coach, coach_feedback, correction_targets, is_clean_verdict
from app.coach import check, fit

ROOT = pathlib.Path(__file__).resolve().parents[2]
CLEAN = '💡 Feedback: Perfectly natural!'
DESK = 'The learner is speaking to a hotel receptionist.'


def _coach(text, *replies, language='English', situation=DESK):
    it = iter(replies)
    with patch('app.coach.pipeline._llm_chat', side_effect=lambda messages, options, cache_key=None: {
            'message': {'content': next(it)}}):
        return call_coach(text, language, situation)


# The situation pass's replies below are what the 7B wrote for the #88 inputs.
@pytest.mark.parametrize('text,polish', [
    ("It's okay, I can wait.",
     '- "It\'s okay, I can wait." → "I understand, but may I ask for a blanket?" (a more polite request)'),
    ("If you can't, I will just leave the bags.",
     '- "If you can\'t" → "If you are unable to" (slightly more formal and polite)'),
    ('I need the early check-in because of my meeting at 3pm.',
     '- "I need the early check-in because of my meeting at 3pm." → '
     '"I would like an early check-in due to my 3pm meeting." (more formal and polite)'),
])
def test_a_correct_sentence_is_not_drilled_for_politeness(text, polish):
    for reply in (f'{CLEAN}\n\n⬆️ Level up:\n{polish}',
                  '💡 Feedback:\n' + polish.replace('- "', '- ❌ "').replace('→ "', '→ ✅ "')):
        out = _coach(text, text, reply)
        assert is_clean_verdict(out, 'English') and correction_targets(out) == [], out


def test_a_bare_command_is_still_a_register_correction():
    out = _coach('Bring the bill now.', 'Bring the bill now.',
                 '💡 Feedback:\n- ❌ "Bring the bill now." → ✅ "Could you bring the bill, please?" (more polite)')
    assert correction_targets(out) == ['Could you bring the bill, please?']


def test_a_real_error_is_corrected_not_hidden_under_level_up():
    text = 'I want to stay three nights. How we can fix this problem?'
    out = _coach(text, 'I want to stay three nights.', 'How can we fix this problem?',
                 f'{CLEAN}\n\n⬆️ Level up:\n- "How we can fix this problem?" → '
                 '"How can we fix this problem?" (more natural)')
    assert correction_targets(out) == ['How can we fix']
    assert 'Level up' not in out and 'Perfectly natural' not in out


def test_a_level_up_never_changes_who_is_speaking():
    text = 'I am happy to wait. It is quiet here.'
    out = _coach(text, 'I am happy to wait.', 'It is quiet here.',
                 f'{CLEAN}\n\n⬆️ Level up:\n- "It is quiet here" → "You have it quiet here" (natural)')
    assert out == CLEAN


def test_a_statement_order_question_is_put_in_question_order():
    text = 'It is possible to check in early?'
    assert correction_targets(_coach(text, text, situation=None)) == ['Is it possible']
    text = 'It is possible to check in early.'
    assert is_clean_verdict(_coach(text, text, situation=None), 'English')


def test_three_errors_in_a_sentence_are_one_retype():
    said = 'Your system say two nights, but my email say I paid for three night.'
    out = _coach(said, 'Your system says two nights, but my email says I paid for three nights.',
                 'third-person "-s"', 'third-person "-s"', situation=None)
    assert correction_targets(out) == [
        'Your system says two nights, but my email says I paid for three nights']


@pytest.mark.parametrize('said,reply', [
    ("I don't mind.", 'I do not mind.'), ('Okay, at 3pm.', 'OK, at 3 pm.'),
    ('I don’t mind.', "I don't mind."), ('see you there', 'See you there.'),
    ('Thank you.', 'ありがとう。'), ('Thank you.', ''),
    ('I can wait.', 'I can wait.\n\nThe sentence is correct.'),
])
def test_the_same_words_written_another_way_are_not_a_correction(said, reply):
    assert check.corrections(said, reply) == []


def test_a_reason_that_repeats_the_correction_is_dropped():
    assert check.clean_reason('has an exam', 'has an exam tomorrow') == ''
    assert check.clean_reason('he/she/it takes "-s".', 'she needs') == 'he/she/it takes "-s"'
    assert check.known_reason('is mistake', 'is a mistake') == '"a" is missing before "mistake"'
    assert check.known_reason('How we can fix', 'How can we fix') == 'here "can" comes before "we"'


def test_sentences_are_cut_at_a_terminator_and_nowhere_else():
    assert check.sentences('It was $3.50 at 3 p.m. on Monday. How we pay? ok') == [
        'It was $3.50 at 3 p.m. on Monday.', 'How we pay?', 'ok']


@pytest.mark.parametrize('text,want', [
    ('いくら払うますか？', '払いますか'), ('一日に何回飲むなければなりませんか？', '飲まなければ'),
    ('どうやって申し込むですか？', '申し込みますか'), ('料金が高いになりますか？', '高くなりますか'),
    ('頭が痛いだから、帰ります。', '痛いから'), ('紙の時刻表がください。', '紙の時刻表をください'),
    ('学生証が持っています。', '学生証を持っています'), ('昨日はもっとひどいでした。', 'ひどかったです'),
    ('図書館に勉強するつもりです。', '図書館で勉強する'), ('電気を消すました。', '消しました'),
    ('電源が入るないです。', '入らないです'), ('とてもおいしいだった。', 'おいしかった'),
])
def test_japanese_forms_the_playtest_found_are_corrected(text, want):
    assert want in correction_targets(coach_feedback(CLEAN, text, 'Japanese')), text


def test_the_net_replaces_a_model_fix_that_changes_the_meaning():
    """#88: 払うますか was drilled as 払うべきですか, "should I pay"."""
    out = _coach('いくら払うますか？', '💡 Feedback:\n- ❌ "いくら払うますか？" → ✅ "いくら払うべきですか？" (自然)',
                 language='Japanese', situation=None)
    assert correction_targets(out) == ['払いますか']


def test_a_case_particle_fix_is_promoted_and_lost_politeness_is_dropped():
    block = CLEAN + '\n\n⬆️ Level up:\n- "{}" → "{}" (より自然)'
    assert correction_targets(fit.ja_level_up(block.format('駅を会います', '駅で会います')))
    for said, better in (('持って入る', '持tonesうれる'), ('食べたいです', '食べたい'), ('私は大学生です。', '私は大学生として')):
        assert fit.ja_level_up(block.format(said, better)) == CLEAN
    kept = fit.ja_level_up(block.format('水を飲みたいです', '水が飲みたいです'))
    assert correction_targets(kept) == [] and 'Level up' in kept


def test_a_changed_final_particle_is_never_drilled_and_the_real_error_is():
    block = '💡 Feedback:\n- ❌ "{}" → ✅ "{}" (自然)'
    out = coach_feedback(block.format('勉強しました', '勉強しましたか'), '昨日、図書館に勉強しました。', 'Japanese')
    assert correction_targets(out) == ['図書館で勉強しました'], out
    out = coach_feedback(block.format('早くしてよ', '早くしてね'), '早くしてよ。', 'Japanese')
    assert is_clean_verdict(out, 'Japanese')


def test_the_situation_pass_may_only_fix_register_in_japanese():
    block = '💡 Feedback:\n- ❌ "{}" → ✅ "{}" (丁寧)'
    assert is_clean_verdict(fit.japanese(block.format(
        'お風呂を見てもいいですか？', 'お風呂を見せていただけますか？')), 'Japanese')
    assert correction_targets(fit.japanese(block.format('薬を出して。', '薬を出してください。')))
    assert correction_targets(fit.japanese(block.format(
        'ご都合はいかがでしょうか。', '明日どう？')))


def test_plain_speech_to_a_friend_is_not_made_polite():
    friend = 'The learner is speaking to a close friend, at a university cafeteria.'
    block = '💡 Feedback:\n- ❌ "一緒に来る？" → ✅ "一緒に来られますか？" (丁寧)'
    assert is_clean_verdict(fit.japanese(block, friend), 'Japanese')
    assert correction_targets(fit.japanese(block, DESK))
    bossy = '💡 Feedback:\n- ❌ "Give me that" → ✅ "Could you give me that" (more polite)'
    assert fit.english(bossy, 'Give me that', [], friend)[0] == []


def _suite():
    path = ROOT / 'dev' / 'evals' / 'eval_coachturns.py'
    spec = importlib.util.spec_from_file_location('eval_coachturns', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_turn_suite_scores_good_wrong_and_hidden():
    suite = _suite()
    case = dict(text='I booked deluxe room. How we can fix it?', errors=[
        dict(bad='booked deluxe room', fix=['a deluxe room']),
        dict(bad='How we can', fix=['how can we'])])
    s = suite.score_turn(case, '💡 Feedback:\n- ❌ "booked deluxe room" → ✅ "booked a deluxe room" (a)\n'
                               '- ❌ "fix it" → ✅ "repair it" (b)\n\n⬆️ Level up:\n'
                               '- "How we can fix it?" → "How can we fix it?"')
    assert (len(s['good']), s['fixed']) == (1, 1)
    assert s['wrong'] == ['fix it → repair it'] and s['hidden'] == ['How we can']


def test_the_turn_fixtures_cannot_score_a_quote_as_a_fix():
    turns = json.loads((ROOT / 'dev' / 'fixtures' / 'coach_turn_cases.json').read_text())['turns']
    assert len({t['id'] for t in turns}) == len(turns)
    for t in turns:
        for e in t['errors']:
            assert e['bad'] in t['text'], t['id']
            assert t['id'] == '88-en-6' or not any(
                f.lower() in t['text'].lower() for f in e['fix']), t['id']
