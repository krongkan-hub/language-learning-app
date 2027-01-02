"""Rebuild app/lexicon/ja_words.txt.gz from JMdict and the JLPT lists.

The Japanese vocabulary-card filter (app/vocab_card) needs two things from a
word list: is this an ordinary dictionary word at all (フルジン and 三次分 are
not), and is it one an N2 learner has long known (駅, 走る). JMdict answers the
first; Jonathan Waller's JLPT lists, keyed to JMdict entries by stephenmk's
yomitan-jlpt-vocab, answer the second. Both licences ask for the credit in
JMDICT-COPYRIGHT, which ships beside the data.

One line per writing: level, tab, word. The level is the entry's easiest JLPT
level as a number (5 easiest, 1 hardest), 0 for a word on no JLPT list. The
lists miss some everyday words (市内, 高速道路, 具体的), so an unlisted word among
the 3,500 commonest in JMdict's newspaper ranking (nf01 to nf07) counts as 3.
An entry only used in the distant past (every sense archaic or obsolete) is
left out, and so is the kana reading of a word normally written in kanji.

    curl -L -O http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz
    for n in 1 2 3 4 5; do curl -L -O \\
      https://raw.githubusercontent.com/stephenmk/yomitan-jlpt-vocab/main/original_data/n$n.csv; done
    python3 dev/tools/build_ja_lexicon.py JMdict_e.gz <folder with n1.csv ... n5.csv>
"""
import csv
import gzip
import os
import re
import sys

_here = os.path.abspath(__file__)
while not os.path.exists(os.path.join(_here, 'pyproject.toml')):
    _here = os.path.dirname(_here)
OUT = os.path.join(_here, 'app', 'lexicon', 'ja_words.txt.gz')
DEAD = {'&arch;', '&obs;'}
EVERYDAY = re.compile(r'<ke_pri>nf0[1-7]</ke_pri>')


def jlpt_levels(folder: str) -> dict:
    """{JMdict entry id: easiest JLPT level}"""
    levels = {}
    for level in range(1, 6):
        with open(os.path.join(folder, f'n{level}.csv'), encoding='utf-8') as f:
            for row in csv.DictReader(f):
                levels[row['jmdict_seq']] = level      # 1 to 5: the easiest wins
    return levels


def main(jmdict: str, jlpt: str) -> int:
    levels, words = jlpt_levels(jlpt), {}
    with gzip.open(jmdict, 'rt', encoding='utf-8') as f:
        text = f.read()
    for entry in re.findall(r'<entry>.*?</entry>', text, flags=re.DOTALL):
        senses = re.findall(r'<sense>.*?</sense>', entry, flags=re.DOTALL)
        if senses and all(DEAD & set(re.findall(r'<misc>(.*?)</misc>', s)) for s in senses):
            continue
        level = levels.get(re.search(r'<ent_seq>(\d+)', entry).group(1), 0)
        kanji = re.findall(r'<k_ele>.*?</k_ele>', entry, flags=re.DOTALL)
        for writing in kanji:
            own = level or (3 if EVERYDAY.search(writing) else 0)
            word = re.search(r'<keb>(.*?)</keb>', writing).group(1)
            words[word] = max(words.get(word, 0), own)
        if not kanji or '&uk;' in entry:
            for word in re.findall(r'<reb>(.*?)</reb>', entry):
                words[word] = max(words.get(word, 0), level)
    with open(OUT, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, filename='') as f:
        f.write(''.join(f'{lvl}\t{w}\n' for w, lvl in sorted(words.items())).encode('utf-8'))
    print(f'{len(words)} words, {sum(1 for v in words.values() if v)} with a JLPT level, '
          f'{os.path.getsize(OUT)} bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))
