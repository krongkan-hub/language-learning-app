"""How common a word is. English from SCOWL, read by the spelling and plural
nets and by the vocabulary-card filter; Japanese from JMdict and the JLPT
lists, read by the vocabulary card (ja_level, at the end).

level(word) is the word's SCOWL size: 10 for the thousand or so commonest
words of English, rising through 20, 35, 40, 50, 55, 60, 70 to 80 for
large-dictionary rarities; 99 when the word is not in the list at all. The
list is en_words.txt.gz beside this file, rebuilt by
dev/tools/build_en_lexicon.py; SCOWL's licence requires SCOWL-COPYRIGHT to
ship with it.
"""
import functools
import gzip
import os

_DATA = os.path.join(os.path.dirname(__file__), 'en_words.txt.gz')
NOT_A_WORD = 99


@functools.lru_cache(maxsize=1)
def _levels() -> dict:
    with gzip.open(_DATA, 'rt', encoding='ascii') as f:
        return {w: int(lvl) for lvl, w in (line.rstrip('\n').split('\t') for line in f)}


def level(word: str) -> int:
    """The SCOWL size of a lowercase word, or NOT_A_WORD."""
    return _levels().get(word, NOT_A_WORD)


_JA_DATA = os.path.join(os.path.dirname(__file__), 'ja_words.txt.gz')


@functools.lru_cache(maxsize=1)
def _ja_list() -> bytes:
    # Searched as one block: the same words as a dict take several times the
    # memory, on a machine that is also holding the 7B.
    with gzip.open(_JA_DATA, 'rb') as f:
        return b'\n' + f.read()


@functools.lru_cache(maxsize=4096)
def ja_level(word: str):
    """The JLPT level of a Japanese word (5 easiest to 1), 0 for a dictionary
    word on no JLPT list, None when it is not in the dictionary. Rebuilt by
    dev/tools/build_ja_lexicon.py; licence in JMDICT-COPYRIGHT."""
    at = _ja_list().find(f'\t{word}\n'.encode('utf-8'))
    return None if at < 0 else int(_ja_list()[at - 1:at])
