"""The Japanese vocabulary card: the code picks the word, the model defines it.

The 7B's own Japanese cards were bad three times in four (issue #61, 119 cards
read by hand): everyday words (走る, 財布), pieces of sentences (出発の前に),
definitions in Chinese or English, circular or wrong ones (財布 "holds
recordings and cash"). Most of that comes from writing the card at the end of a
long English role-play prompt, after a history of earlier cards. So the word is
chosen here, from what the NPC said, with the word list in app/lexicon; the
model is then asked for that one word in a short Japanese prompt of its own,
and `japanese_card_rejected` drops what still comes out wrong.
"""
import re
from typing import Optional

from ..lexicon import ja_level
from ..llm import client
from ..llm.guards import find_wrong_script, sanitize
from .tables import JA_FORMULA_WORDS

EASIEST_LEVEL = 2                 # N3 and below: an N2 learner knows them
_OPTS = {'temperature': 0.2, 'max_tokens': 110, 'script': 'Japanese'}

_SYS = ('あなたは国語辞典の編集者です。単語の意味を、使われた文に合う意味で、その単語を使わずに、'
        'やさしい日本語で短く説明します。次に、その単語をそのまま使った、会話の例文を一つ書きます。'
        '例文は、使われた文とは違う文にします。')
_SHOTS = (
    ('弁償', '割れた花瓶は弁償していただきます。',
     '壊したり、なくしたりした物の代わりに、お金や同じ物を返すこと。',
     'お皿を割ってしまったので、弁償させてください。'),
    ('値上がり', 'ガソリンの値上がりで、送料も高くなりました。',
     '物の値段が前より高くなること。', '最近、野菜の値上がりがひどくて困っています。'),
    ('頑固', 'この汚れは頑固で、普通の洗剤では落ちません。',
     '汚れなどが、なかなか取れない様子。', '台所の油汚れが頑固で、何度こすっても落ちません。'),
)

# A run of kanji on its own: 「朝日ヨガ」 is a name and 「1人用」 a count, so a
# run touching katakana, Latin or a digit is not taken as a word.
_KANJI_RUN = re.compile('(?<![゠-ヿA-Za-z0-9０-９一-鿿々])'
                        '[一-鿿々]{2,}(?![゠-ヿA-Za-z0-9０-９])')
_PERSON = re.compile('(?:様|さん|さま|氏|と申し|と言い|といい)')
_HIRAGANA = re.compile('[ぁ-ゖ]')
_NOT_PROSE = re.compile(r'[A-Za-z]{3,}|[${}<>\\]')
_FIELDS = re.compile(r'意味[：:]\s*(.+?)\s*\n+\s*例文[：:]\s*([^\n]+)')


def pick_word(spoken: str, avoid=(), scenario=None) -> Optional[str]:
    """The word of `spoken` most worth a card, or None: in the dictionary,
    harder than N3, no name, venue or job, and not in `avoid`. N1 words come
    first, then words on no JLPT list, then N2."""
    from . import _is_venue_noun
    label = (getattr(scenario, 'speaker_translations', None) or {}).get('Japanese', '')
    found = []
    for m in _KANJI_RUN.finditer(spoken):
        word, after = m.group(), spoken[m.end():]
        if _PERSON.match(after) or word[0] == '何':
            continue
        if (ja_level(word) or 0) > EASIEST_LEVEL:
            continue              # before the kana: 説明 + し is in JMdict too
        # 手続 + き, 水漏 + れ: the dictionary form carries the kana
        for n in (2, 1):
            if _HIRAGANA.match(after) and len(after) >= n and ja_level(word + after[:n]) is not None:
                word += after[:n]
                break
        level = ja_level(word)
        if (level is None or level > EASIEST_LEVEL or word in avoid or word in label
                or word in JA_FORMULA_WORDS or _is_venue_noun(word)):
            continue
        found.append(({1: 0, 0: 1, 2: 2}[level], m.start(), word))
    return min(found)[2] if found else None


def _stem(word: str) -> str:
    """The word without its trailing kana, which changes with use."""
    return re.sub('[ぁ-ゖ]+$', '', word) or word


def japanese_card_rejected(word: str, explanation: str, encourage: str) -> bool:
    """True when a Japanese card is not worth showing: the word is not a
    dictionary word or is an easy one, the text is not all Japanese, the
    meaning repeats the word it explains, or the example never uses it."""
    level = ja_level(re.sub('する$', '', word))
    text = explanation + encourage
    return (level is None or level > EASIEST_LEVEL
            or not (_HIRAGANA.search(explanation) and _HIRAGANA.search(encourage))
            or bool(_NOT_PROSE.search(text)) or bool(find_wrong_script(text, 'Japanese'))
            or _stem(word) in explanation
            or _stem(word) not in encourage)


def write_card(spoken: str, avoid=(), scenario=None) -> str:
    """The vocabulary block for what the NPC just said, or '' when it said
    nothing worth teaching or the model's card is not good enough to show."""
    word = pick_word(spoken, avoid, scenario)
    if word is None:
        return ''
    sentence = next(s for s in re.split('(?<=[。？！?])', spoken) if _stem(word) in s)
    messages = [{'role': 'system', 'content': _SYS}]
    for w, used, meaning, example in _SHOTS:
        messages += [{'role': 'user', 'content': f'単語：{w}\n使われた文：{used}'},
                     {'role': 'assistant', 'content': f'意味：{meaning}\n例文：{example}'}]
    messages.append({'role': 'user', 'content': f'単語：{word}\n使われた文：{sentence}'})
    fields = _FIELDS.search(client._llm_chat(messages=messages, options=_OPTS)['message']['content'])
    if not fields:
        return ''
    meaning, example = (sanitize(x).strip() for x in fields.groups())
    if japanese_card_rejected(word, meaning, example):
        return ''
    return f'<vocab>\nword: {word}\nexplanation: {meaning}\nencourage: {example}\n</vocab>'
