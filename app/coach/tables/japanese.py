"""Japanese word tables for the coach's nets. Data only — no functions.

Every list here is deliberately narrow. A net is only as safe as the correct
sentences it is proven to leave alone, and each of these was widened only
when a measurement said to. See BACKLOG OPEN-07 and OPEN-10. The patterns
built from them live in the net that uses them, app/coach/nets/*.py.
"""


# ── particles net  (app/coach/nets/particles.py) ────────────────────────────

_NI_TARGET_VERBS = {
    '会': '「会う」の相手は「に」か「と」で示します',
    # 「バスに乗る」 — the に marks the VEHICLE you board, not where you are
    # going. The reason said 行き先, which would have a learner write
    # 「東京に乗ります」.
    '乗': '「乗る」の乗り物は「に」で示します',
}

_JA_PERSON_NOUNS = (
    '先生', '友達', '友だち', '母', '父', 'お母さん', 'お父さん', '兄', '姉',
    '弟', '妹', '両親', '家族', '彼', '彼女', '上司', '部長', '課長', '社長',
    '同僚', '先輩', '後輩', '店員', '医者', '看護師', 'お客さん', 'お客様',
    '担当者', '日本人', '外国人', '子供', '子ども', '息子', '娘', '奥さん',
    'ご主人', '主人', '妻', '夫', '友人', '知り合い', '警察官', '運転手',
)

_NI_PARTNER_SURU = {
    '質問': '「質問する」相手は「に」で示します',
    '電話': '「電話する」相手は「に」で示します',
    '連絡': '「連絡する」相手は「に」で示します',
    '相談': '「相談する」相手は「に」で示します',
    '挨拶': '「挨拶する」相手は「に」で示します',
    'あいさつ': '「あいさつする」相手は「に」で示します',
    '返事': '「返事する」相手は「に」で示します',
    '報告': '「報告する」相手は「に」で示します',
}

_TO_PARTNER_SURU = {
    '結婚': '「結婚する」相手は「と」で示します',
    '離婚': '「離婚する」相手は「と」で示します',
    '喧嘩': '「喧嘩する」相手は「と」で示します',
    'けんか': '「けんかする」相手は「と」で示します',
    # 約束 deliberately absent: 〜に約束する (the person promised) and
    # 〜と約束する (a mutual arrangement) are BOTH correct, with different
    # meanings, so the net cannot assert one is an error.
}

_JA_PLACE_NOUNS = (
    '図書館', '図書室', '学校', '大学', '教室', '会社', '事務所', '公園',
    'レストラン', 'カフェ', '喫茶店', '食堂', '空港', '病院', '銀行',
    '郵便局', '本屋', 'スーパー', 'コンビニ', 'ホテル', '台所', '教会',
    '工場', '会議室', '体育館', 'プール', '図書館前', '公民館', '自習室',
)

_DE_ACTION_SURU = ('勉強', '練習', '仕事', '食事', '会議', '掃除')

# Where someone lives, for 「Xで住んでいます」 → に. An allowlist, because で
# before 住む is correct whenever X is not the place: 一人で, 家族で, 二人で
# (who with), 安い家賃で (at what price), ルームシェアで (how) — issue #65.
# Any kanji name ending in 都/府/県/市/区/町/村 is matched by the pattern too.
_RESIDENCE_PLACES = _JA_PLACE_NOUNS + (
    '東京', '大阪', '京都', '横浜', '名古屋', '札幌', '福岡', '神戸', '仙台',
    '広島', '沖縄', '北海道', '奈良', '日本', '外国', '海外', '田舎', '都会',
    '近所', '郊外', '実家', '寮', '一軒家', 'アパート', 'マンション', 'シェアハウス',
    'アメリカ', 'イギリス', 'フランス', 'ドイツ', 'タイ', '中国', '韓国', '台湾',
    'ニューヨーク', 'ロンドン', 'パリ', 'ソウル', 'バンコク',
)

_DE_ACTION_STEMS = (
    '働きました', '働きます', '働いて', '働く',
    '食べました', '食べます', '食べた', '食べて', '食べる',
    '飲みました', '飲みます', '飲んだ', '飲んで', '飲む',
    '読みました', '読みます', '読んだ', '読んで', '読む',
    '書きました', '書きます', '書いた', '書いて', '書く',
    '買いました', '買います', '買った', '買って', '買う',
    '待ちました', '待ちます', '待った', '待って', '待つ',
    '遊びました', '遊びます', '遊んだ', '遊んで', '遊ぶ',
)

_BARE_TIME_WORDS = (
    '今日', 'きょう', '明日', 'あした', 'あす', '昨日', 'きのう',
    '今朝', 'けさ', '今晩', '今夜', '毎日', '毎朝', '毎晩', '毎週',
    '毎月', '毎年', '今週', '来週', '先週', '今月', '来月', '先月',
    '今年', '来年', '去年', 'おととい', '一昨日', 'あさって', '明後日',
)

_TIME_NI_OK = ('は', 'も', 'で', 'の', 'か', 'し', '近', '比', '入', '至', '向',
               '続', '備', '関', '対', 'わた', '渡', 'つい', '付', '限', '当',
               'あた', 'なっ', 'なり', 'なる', '変', '及', '間', '引', '延',
               '予', '持', '決', '送', '繰', '回', '合', '先立')


# ── transitivity net  (app/coach/nets/transitivity.py) ──────────────────────

_TI_PAIRS = (
    # (intransitive stems, transitive stems, intransitive citation, transitive citation)
    (('つき', 'つく'), ('つけ', 'つける'), 'つきます', 'つけます'),
    (('閉まり', '閉まる'), ('閉め', '閉める'), '閉まります', '閉めます'),
    (('始まり', '始まる'), ('始め', '始める'), '始まります', '始めます'),
    (('開き', '開く'), ('開け', '開ける'), '開きます', '開けます'),
    (('消え', '消える'), ('消し', '消す'), '消えます', '消します'),
    (('入り', '入る'), ('入れ', '入れる'), '入ります', '入れます'),
    (('止まり', '止まる'), ('止め', '止める'), '止まります', '止めます'),
    (('変わり', '変わる'), ('変え', '変える'), '変わります', '変えます'),
    (('決まり', '決まる'), ('決め', '決める'), '決まります', '決めます'),
    (('壊れ', '壊れる'), ('壊し', '壊す'), '壊れます', '壊します'),
    (('届き', '届く'), ('届け', '届ける'), '届きます', '届けます'),
    (('落ち', '落ちる'), ('落とし', '落とす'), '落ちます', '落とします'),
)

# Rule A (を + intransitive) for these stems fires only when the given text
# follows, and never when it is None. 開く read ひらく is itself transitive —
# 会議を開く, パーティーを開く, 店を開く, 本を開く, 扉を開く (issue #65) — so
# を+開きます is not an error. 開きて is: it is a form of neither verb.
_TI_RULE_A_ONLY_BEFORE = {'開き': 'て', '開く': None}

_TI_PATIENTS = (
    '窓', 'ドア', '扉', '電気', '明かり', '照明', '電源', 'テレビ', 'エアコン',
    '会議', '授業', '試合', '店', '番組', '映画', 'パーティー', '荷物', '予約',
    '火', 'お湯', '音楽', 'ドアベル', 'カーテン',
)

# Endings after which a transitive verb with が is CORRECT, not an error:
# passives, the 〜てある resultative (窓が開けてあります) and が-marked
# objects of 〜たい (窓が開けたいです).
_TI_SUFFIX_BLOCK = ('られ', 'れる', 'れま', 'れた', 'てあ', 'であ', 'たい')


# ── counter net  (app/coach/nets/counter.py) ────────────────────────────────

_COUNTER_RULES = (
    # (nouns, counters that are wrong for them, suggested counters, reason)
    (('水', 'お茶', 'コーヒー', 'ジュース', 'ビール', 'ワイン', '牛乳'),
     ('枚', '冊', '匹', '台', '本人'),
     ('本', '杯'), '液体は瓶なら「本」、グラスなら「杯」で数えます'),
    (('切符', 'チケット', '写真', '紙', 'カード', '切手', 'シャツ', 'お皿'),
     ('本', '冊', '匹', '台', '杯'),
     ('枚',), '薄くて平らなものは「枚」で数えます'),
    (('りんご', 'みかん', '卵', 'たまご', 'ボール', '石鹸'),
     ('本', '枚', '冊', '匹', '台', '杯'),
     ('個', 'つ'), '丸くて小さいものは「つ」か「個」で数えます'),
    (('雑誌', 'ノート', '辞書', '教科書'),
     ('本', '枚', '匹', '台', '杯'),
     ('冊',), '本や雑誌は「冊」で数えます'),
    # Issue #40 (eval_jalearner.py): animals, long things, machines and people
    # were not here, so 犬を三本 and 子供が三つ went through. Only counters
    # that are plainly wrong for the noun: つ and 個 are left alone wherever
    # a native speaker would also use them.
    (('犬', '猫', '子犬', '子猫', '金魚', 'ハムスター', 'うさぎ'),
     ('本', '枚', '冊', '台', '杯', '人', 'つ', '個'),
     ('匹',), '小さい動物は「匹」で数えます'),
    (('鉛筆', 'ペン', 'ボールペン', '傘', 'バナナ', 'ネクタイ'),
     ('枚', '冊', '匹', '台', '人', '杯'),
     ('本',), '細長いものは「本」で数えます'),
    (('車', '自転車', 'パソコン', 'テレビ', '冷蔵庫', 'バイク'),
     ('枚', '本', '冊', '匹', '人', '杯'),
     ('台',), '車や機械は「台」で数えます'),
    (('子供', '子ども', '学生', '友達', '大人', '客', 'お客さん', '店員'),
     ('つ', '個', '本', '枚', '冊', '匹', '台', '杯'),
     ('人',), '人は「人」で数えます'),
)


# ── conjugation net  (app/coach/nets/conjugation.py) ────────────────────────

# 降り is deliberately absent: 降りる is ichidan, so 降りて is correct and
# 「電車を降りて」 is everyday Japanese. 「雨が降りて」 is the rare error;
# catching it would cost the common correct sentence.
_TE_ONBIN = {
    '読み': '読んで', '飲み': '飲んで', '休み': '休んで', '進み': '進んで',
    '住み': '住んで', '呼び': '呼んで', '遊び': '遊んで', '運び': '運んで',
    '選び': '選んで', '喜び': '喜んで', '死に': '死んで',
    '書き': '書いて', '聞き': '聞いて', '歩き': '歩いて', '働き': '働いて',
    '置き': '置いて',
    '泳ぎ': '泳いで', '急ぎ': '急いで', '脱ぎ': '脱いで',
    '買い': '買って', '会い': '会って', '使い': '使って', '払い': '払って',
    '習い': '習って',
    '待ち': '待って', '持ち': '持って', '立ち': '立って', '勝ち': '勝って',
    '取り': '取って', '作り': '作って', '売り': '売って', '帰り': '帰って',
    '走り': '走って', '座り': '座って', '送り': '送って',
    '曲がり': '曲がって', '行き': '行って',
}

_I_ADJECTIVES = (
    '楽しい', '嬉しい', 'うれしい', '悲しい', '面白い', 'おもしろい', '忙しい',
    '寒い', '暑い', '熱い', '冷たい', '高い', '安い', '良い', 'よい', '悪い',
    '難しい', '易しい', '新しい', '古い', '大きい', '小さい', '近い', '遠い',
    '早い', '速い', '遅い', '強い', '弱い', '長い', '短い', '広い', '狭い',
    '多い', '少ない', '怖い', '痛い', 'かわいい', 'すごい', '欲しい', 'ほしい',
    'おいしい', '美味しい', '美しい', '優しい', '厳しい', '眠い',
    'ひどい', '甘い', '辛い', '苦い', '重い', '軽い', '暗い', '明るい', '若い',
    '寂しい', '恥ずかしい', '珍しい', '涼しい', '暖かい', '温かい', '細い', '太い',
)

_I_ADJ_JANAI_TAIL = {
    'ないです': 'くないです',
    'ないんです': 'くないんです',
    'なかったです': 'くなかったです',
    'ありません': 'くありません',
    'ありませんでした': 'くありませんでした',
}

_ADVERBIAL_VERBS = (
    '歩いて', '歩きます', '歩く', '書いて', '書きます', '書く',
    '走って', '走ります', '走る', '食べて', '食べます', '食べる',
    '飲んで', '飲みます', '飲む', '起きて', '起きます', '起きる',
    '寝て', '寝ます', '寝る', '作って', '作ります', '作る',
    'なります', 'なって', 'なりました', 'なる', '切って', '切ります',
    '読んで', '読みます', '読む', '買って', '買います', '買う',
    '洗って', '洗います', '開けて', '開けます', '閉めて', '閉めます',
)


# ── register net  (app/coach/nets/register.py) ──────────────────────────────

_JA_SUPERIOR_ADDRESS = (
    '先生', '部長', '課長', '社長', '店長', '館長', '主任', '先輩',
    'お客様', 'お客さん', '社長さん', '部長さん',
)

# 俺 has a polite counterpart. お前 does NOT: あなた is not what you call a
# superior either — Japanese uses the person's title or name (先生, 部長,
# 田中さん), which this net already has in hand, because it only fires when
# the sentence opens by addressing one. The fix is therefore built from the
# vocative rather than taken from a table, and None marks that.
_CASUAL_PRONOUNS = (('俺', '私'), ('おれ', '私'), ('お前', None), ('おまえ', None))

_JA_POLITE_MARKERS = ('ます', 'です', 'ください', 'ましょう', 'でしょう', 'ございま')

_PLAIN_TO_POLITE = {
    '来る': '来ます', 'くる': 'きます', 'する': 'します', 'ある': 'あります',
    'いる': 'います', '行く': '行きます', '見る': '見ます', '食べる': '食べます',
    '飲む': '飲みます', '書く': '書きます', '読む': '読みます', '買う': '買います',
    '待つ': '待ちます', '帰る': '帰ります', '言う': '言います', '聞く': '聞きます',
    '出る': '出ます', '入る': '入ります', '休む': '休みます', '使う': '使います',
    '持つ': '持ちます', '取る': '取ります', '作る': '作ります', '分かる': '分かります',
    '教える': '教えます', '始める': '始めます', '終わる': '終わります',
}


# ── word order net  (app/coach/nets/word_order.py) ──────────────────────────

_DEGREE_ADVERBS = ('とても', 'すごく', '本当に', 'ほんとうに', 'かなり', '非常に',
                   'ちょっと', '少し', 'たくさん', 'よく')


# ── collocation net  (app/coach/nets/collocation.py) ────────────────────────

_DRINK_NOUNS = ('薬', '水', 'お茶', 'コーヒー', '紅茶', 'ジュース', 'ビール',
                'ワイン', '牛乳', 'ミルク', 'お酒', '日本酒')

_EAT_TO_DRINK = {
    '食べました': '飲みました', '食べます': '飲みます', '食べた': '飲んだ',
    '食べる': '飲む', '食べて': '飲んで', '食べません': '飲みません',
    '食べたい': '飲みたい', '食べなかった': '飲まなかった', '食べよう': '飲もう',
}


# ── existence net  (app/coach/nets/existence.py) ────────────────────────────

# Longest first, so 彼女 is matched before 彼.
# 魚 and 鳥 are deliberately absent: 「魚があります」 is correct when the fish
# is on the menu, and the net cannot tell that from the one in the tank.
# Bare 人 is absent too — too many compounds ride on it.
_JA_ANIMATE = ('猫', 'ねこ', '犬', 'いぬ', '子猫', '子犬',
               '先生', '学生', '生徒', '店員', '医者', '看護師',
               '警察官', '運転手', '男の人', '女の人',
               '友達', '友だち', '子供', 'こども', '赤ちゃん',
               'お母さん', 'お父さん', '母', '父', '兄', '姉', '弟', '妹',
               '彼女', '彼')

_ARU_TO_IRU = {'あります': 'います', 'ありました': 'いました',
               'ありません': 'いません', 'ある': 'いる', 'あった': 'いた'}

_JA_POSITION = ('上', '下', '中', '前', '後ろ', '横', '隣', 'そば', '近く', '奥')

_JA_INANIMATE = ('本', '机', '椅子', 'いす', '鞄', 'かばん', '財布', '傘', 'かさ',
                 '鍵', 'かぎ', '時計', '荷物', '手紙', '新聞', '雑誌', 'パソコン',
                 '冷蔵庫', '洗濯機', '皿', 'コップ', '箱', '靴', '帽子', '切符')

_IRU_TO_ARU = {'います': 'あります', 'いました': 'ありました',
               'いません': 'ありません'}

_EXIST_PLACES = _JA_PLACE_NOUNS + ('部屋', '家', 'うち', 'ここ', 'そこ', 'あそこ',
                                   '駅前', '廊下', '庭', '屋上')


# ── apology net  (app/coach/nets/apology.py) ────────────────────────────────

_APOLOGY_MARKERS = {
    'Japanese': ('すみません', 'すいません', '申し訳', 'ごめん', '恐れ入り', '失礼'),
    'English': ('sorry', 'apolog', 'forgive'),
}

_JA_FIRST_PERSON = ('私', 'わたし', 'わたくし', '僕', 'ぼく', '俺', 'おれ', '自分', 'うち')

_APOLOGY_FIX = {
    'Japanese': ('すみません、', '遅れることを伝えるときは、まずお詫びの言葉を添えます'),
    'English': ("I'm sorry — ", 'when you tell someone you are late, lead with an apology'),
}


# Dictionary-form verbs a learner puts before です (飲めるです for 飲めます), each
# with its ます form. An allowlist on purpose: a pattern for "kanji + okurigana
# ending in an う-row kana" also matched 一つです, 明日どうですか, 山田ゆうです and
# 少しずつです — 23 of 120 correct sentences in review (#53). Spelled out, so
# 出来る/得る/経る (ichidan that look godan) need no rule either.
def _ichidan(*verbs):
    return {v: v[:-1] for v in verbs}


def _godan(*verbs):
    tail = dict(zip('うくぐすつぬぶむる', 'いきぎしちにびみり'))
    return {v: v[:-1] + tail[v[-1]] for v in verbs}


# Verbs by conjugation class. Also what the verb-form nets conjugate from
# (app/coach/nets/ja_verbs.py), so a verb is only ever recognised once.
_ICHIDAN_VERBS = (
    '食べる', '見る', '起きる', '寝る', '着る', '出る', '出かける', '入れる', '開ける',
    '閉める', '始める', '教える', '覚える', '忘れる', '考える', '答える', '借りる',
    '浴びる', '降りる', '生まれる', '疲れる', '晴れる', '遅れる', '慣れる', '決める',
    '続ける', '調べる', '比べる', '集める', '止める', '辞める', '届ける', '伝える',
    '迎える', '変える', '着替える', '片付ける', '見せる', '見つける', '落ちる', '足りる',
    '信じる', '感じる', 'できる', '出来る', '得る', '経る', '付ける', '消える', '増える',
    '並べる', '投げる', '逃げる', '捨てる', '育てる', '建てる', '立てる', '負ける',
    '受ける', '助ける', '答える', '分ける', '抜ける', '痩せる', '似る',
    # potential forms learners reach for: 飲めるですか for 飲めますか
    '飲める', '読める', '書ける', '話せる', '行ける', '帰れる', '使える', '買える',
    '待てる', '泳げる', '歩ける', '作れる', '乗れる', '食べられる', '来られる',
    '見られる', '寝られる', '払える', '会える', '持てる', '休める', '選べる')

_GODAN_VERBS = (
    '行く', '書く', '聞く', '歩く', '働く', '着く', '置く', '泣く', '引く', '弾く', '履く',
    '描く', '泳ぐ', '急ぐ', '脱ぐ', '話す', '出す', '貸す', '返す', '消す', '押す', '探す',
    '渡す', '起こす', '直す', '待つ', '持つ', '立つ', '勝つ', '死ぬ', '遊ぶ', '呼ぶ',
    '飛ぶ', '選ぶ', '並ぶ', '運ぶ', '学ぶ', '飲む', '読む', '住む', '休む', '頼む',
    '楽しむ', '包む', '帰る', '入る', '走る', '知る', '切る', '要る', '分かる', 'わかる',
    '作る', '乗る', '降る', '売る', '送る', '取る', '撮る', '終わる', '始まる', '座る',
    '困る', '止まる', '曲がる', 'かかる', '掛かる', '触る', '登る', '守る', '戻る', '太る',
    '怒る', '減る', '頑張る', '決まる', '集まる', '変わる', '上がる', '下がる', '渡る',
    '通る', '眠る', 'ある', '思う', '言う', '買う', '会う', '使う', '洗う', '歌う', '習う',
    '払う', '手伝う', '違う', '笑う', '拾う', '吸う', 'もらう', '貰う', '向かう', '迷う',
    '誘う')

_DESU_VERBS = {
    **_ichidan(*_ICHIDAN_VERBS),
    **_godan(*_GODAN_VERBS),
    'いる': 'い', 'する': 'し', 'くる': 'き', '来る': '来',
}


# Things a person has with them, for 学生証が持っています. A person or a thing
# that can itself hold something is not here: 私が持っています is correct.
_CARRIED = ('証', '券', 'カード', 'パスポート', '切符', 'チケット', '荷物', 'かばん', '鞄',
            '傘', '財布', '現金', 'お金', '鍵')


# ── adjective-form net  (app/coach/nets/adjective_forms.py) ─────────────────

# な-adjectives a learner conjugates like い-adjectives (きれいくない, 暇かった)
# or links to から/ので without な/だ (便利ので). Not 楽 (楽しかった) or 変
# alone (大変, 変化), and none that are the stem of an い-adjective
# (暖か → 暖かい, 細か → 細かい).
_NA_ADJECTIVES = (
    'きれい', '綺麗', '静か', '元気', '暇', 'ひま', '便利', '不便', '有名', '好き',
    '嫌い', '大丈夫', '簡単', '大変', '親切', '上手', '下手', '心配', '必要', '丁寧',
    '新鮮', '危険', '安全', '残念', '大切', '大事', '無理', '複雑', '素敵', 'にぎやか',
    '賑やか', '幸せ', '自由', '特別', 'まじめ', '真面目', '立派', '不安', '迷惑',
)

# Words after which an い-adjective + な is casual exclamation, not a
# modifier: 寒いな今日は ("cold, today").
_NA_EXCLAIM_NEXT = ('今日', '今', '今年', '今夜', '今朝', '今週', '明日', '昨日', '本当')


# ── marking net  (app/coach/nets/marking.py) ────────────────────────────────

# Question words that cannot be the topic: 誰は, どこは.
_WH_WORDS = ('誰', 'だれ', 'どこ', 'どれ', '何', 'なに', 'どちら', 'どっち')

# Clock times dropping their に: 七時起きます. Verb stems listed, so 七時間
# and 七時ごろ never match, and each must be followed by a verb ending, so the
# noun 七時起きです is left alone.
_CLOCK_VERB_STEMS = ('起き', '会い', '会いましょう', '行き', '来', '帰り', '寝', '出',
                     '始ま', '終わ', '着き', '乗り', '食べ', '飲み', '集ま', '開き', '閉ま',
                     '戻り', '出かけ', '迎え')

# Owner + owned with の dropped: 私本, 友達車. Owned nouns that never form a
# compound with these owners (母犬 is a mother dog, so no animals).
_OWNERS = ('私', 'わたし', '僕', 'ぼく', 'あなた', '彼女', '彼', '友達', '母', '父',
           '兄', '姉', '弟', '妹', '先生')
_OWNED = ('本', '車', 'かばん', '鞄', '傘', '部屋', '名前', '家', '財布', '靴', '携帯',
          'スマホ', '電話番号', '住所', '時計', '辞書', '写真', '自転車', 'パソコン')


# ── tense net  (app/coach/nets/tense.py) ────────────────────────────────────

# Not この前: it is also "in front of this" (この前で待ちます).
_PAST_TIME_WORDS = ('昨日', 'きのう', '先週', '先月', '去年', '昨年', '昨夜', 'ゆうべ',
                    'おととい', '一昨日', 'さっき', '先日')
# The の phrases that still name a past time (昨日の夜), unlike 昨日の宿題.
_PAST_TIME_NO = ('夜', '朝', '晩', '午後', '午前', '昼', '夕方')
# Time words whose presence later in the clause re-anchors it in the present
# or future: 昨日買った本を今日読みます.
_NOW_WORDS = ('今', '明日', 'あした', 'これから', '来週', '来月', '来年', '毎日', '毎朝',
              '毎晩', 'いつも')
# Verbs of a state that has held since a past point: 先月から働きます is
# 働いています.
_CONTINUING_STEMS = {'住み': '住んでいます', '働き': '働いています', '勤め': '勤めています',
                     '勉強し': '勉強しています', '習い': '習っています'}


# ── giving net  (app/coach/nets/giving.py) ──────────────────────────────────

_SUPERIOR_GIVERS = ('先生', '社長', '部長', '課長', '先輩', 'お客様', 'お客さん')


# ── keigo net  (app/coach/nets/keigo.py) ────────────────────────────────────

# お + ます stem + して ください is the humble form turned on the listener.
# Verb stems only: お願いしてください and お電話してください are left alone.
_O_HUMBLE_STEMS = ('待ち', '持ち', '入り', '座り', '掛け', 'かけ', '使い', '読み',
                   '書き', '取り', '帰り', '呼び', '飲み', '試し', '選び', '召し上がり')
