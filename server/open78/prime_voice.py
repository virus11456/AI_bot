"""Local PrimeTTS v2.1 Xinran. One phrase in, raw 16 kHz mono s16le out."""
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

import numpy as np

MODEL = 'primetts_v21_3voice.onnx'
DIGEST = '0cf64ad010a9b92201222533900ece31562a0181e7a8e435e5de83b3d72b4bdf'
TABLE_DIGEST = 'af0eb8f165f8478d2d171d763dda6facb6fad29705bade75c2c91a604ca153e6'
ZH = ''.join(map(chr, range(0x3105, 0x312a)))
EN = ('AA AE AH AO AW AY B CH D DH EH ER EY F G HH IH IY JH K L M N NG OW OY P '
      'R S SH T TH UH UW V W Y Z ZH').split()
PUNCT = ",.?!…-'"
SYMBOLS = ['_blank', '_pad', 'UNK', 'SP', *ZH, *EN, *PUNCT]
IDS = {s: i for i, s in enumerate(SYMBOLS)}
HAN = r'[㐀-䶿一-鿿]'
TOKENS = re.compile(HAN + r"+|[A-Za-z]+(?:'[A-Za-z]+)*|.", re.S)
TONES = {'ˊ': 2, 'ˇ': 3, 'ˋ': 4, '˙': 5}
DIGITS = '零一二三四五六七八九'
NAMES = 'zero one two three four five six seven eight nine'.split()


def numbers(text):
    chinese = re.search(HAN, text)
    text = re.sub(r'(?<![0-9])[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])',
                  lambda m: m.group().replace(',', ''), text)
    text = re.sub(r'(?<![0-9])[−-](?=[0-9])', '負' if chinese else ' minus ', text)
    text = re.sub(r'([0-9]+(?:\.[0-9]+)?)%', r'百分之\1' if chinese else r'\1 percent ', text)

    def expand(match):
        word = match.group()
        if not chinese:
            return ' ' + ' '.join(NAMES[int(d)] if d != '.' else 'point' for d in word) + ' '
        whole, dot, tail = word.partition('.')
        if (len(whole) > 4 or whole.startswith('0') or
                text[match.end():].startswith('年')):
            result = ''.join(DIGITS[int(d)] for d in whole)
        else:
            result = ''
            for i, digit in enumerate(whole):
                if digit == '0':
                    continue
                if i and whole[i - 1] == '0':
                    result += '零'
                if not (i == 0 and len(whole) == 2 and digit == '1'):
                    result += DIGITS[int(digit)]
                result += ('', '十', '百', '千')[len(whole) - i - 1]
        return result + ('點' if dot else '') + ''.join(DIGITS[int(d)] for d in tail)

    return re.sub(r'[0-9]+(?:\.[0-9]+)?', expand, text)


def phones(text, zhuyin, dictionary):
    if not isinstance(text, str) or not 1 <= len(text) <= 180:
        raise ValueError('invalid phrase length')
    text = unicodedata.normalize('NFKC', text).translate(
        str.maketrans({'。': '.', '、': ',', ';': ',', ':': ',', '’': "'"}))
    seq = []
    for token in TOKENS.findall(numbers(text)):
        if re.match(HAN, token):
            syllables = zhuyin(token)
            if len(syllables) != len(token):
                raise ValueError('missing syllable')
            for syllable in syllables:
                if not re.fullmatch('[ㄅ-ㄩ]{1,3}[ˊˇˋ˙]?', syllable):
                    raise ValueError('invalid zhuyin')
                tone = TONES.get(syllable[-1], 1)
                seq.extend((IDS[s], tone, 0) for s in syllable if s in ZH)
        elif re.match('[A-Za-z]', token):
            # Spell out unknown names and initialisms instead of guessing a voice.
            key = token.lower()
            words = key.replace("'", '') if key not in dictionary or token in ('AI', 'GPT', 'VPS') else [key]
            for word in words:
                entry = dictionary.get(word)
                if not entry or not entry[0]:
                    raise ValueError('missing pronunciation')
                for phone in entry[0]:
                    match = re.fullmatch(r'([A-Z]+)([012]?)', phone)
                    if not match or match[1] not in EN:
                        raise ValueError('invalid ARPABET')
                    seq.append((IDS[match[1]], int(match[2] or 0), 1))
            seq.append((IDS['SP'], 0, 1))
        elif token in PUNCT:
            seq.append((IDS[token], 0, 0))
        elif token.isspace() and seq and seq[-1][0] != IDS['SP']:
            seq.append((IDS['SP'], 0, 0))
        elif token.isalnum():
            raise ValueError('unsupported language')
        if len(seq) > 256:
            raise ValueError('too many phones')
    if not any(IDS['ㄅ'] <= p <= IDS['ZH'] for p, _, _ in seq):
        raise ValueError('empty pronunciation')
    return seq


def feed(seq):
    inputs = np.zeros((3, 1, 2 * len(seq) + 1), dtype=np.int64)
    inputs[:, 0, 1::2] = np.asarray(seq).T
    return dict(x=inputs[0], tone=inputs[1], lang=inputs[2],
                x_lengths=np.array([inputs.shape[-1]], np.int64),
                sid=np.array([0], np.int64), noise_scale=np.array([.667], np.float32),
                length_scale=np.array([1.], np.float32))


def pcm(a):
    if (a.dtype != np.float32 or not 1600 <= a.size <= 320000 or
            a.shape[-1] != a.size or not np.isfinite(a).all()):
        raise ValueError('invalid waveform')
    a = a.reshape(-1)
    frames = a[:a.size // 320 * 320].reshape(-1, 320)
    if ((np.abs(a) >= 1).mean() > .01 or
            np.count_nonzero(frames.std(axis=1, dtype=np.float64) >= .001) < 5):
        raise ValueError('clipped or silent waveform')
    return np.rint(a.clip(-1, 1) * 32767).astype('<i2').tobytes()


class Voice:
    def __init__(self, model_dir):
        directory = Path(model_dir)
        with (directory / 'symbol_table.json').open('rb') as src:
            raw = src.read(8192)
        if sha256(raw).hexdigest() != TABLE_DIGEST:
            raise ValueError('unexpected symbol file')
        table = json.loads(raw)
        if (table['symbols'] != SYMBOLS or table['sym2id'] != IDS or
                table['lang'] != {'ZH': 0, 'EN': 1} or table['n_symbols'] != 87 or
                table['max_tone'] != 5):
            raise ValueError('unexpected symbol table')
        with (directory / MODEL).open('rb') as src:
            data = src.read(120_000_000)
        if sha256(data).hexdigest() != DIGEST:
            raise ValueError('unexpected PrimeTTS model')
        import cmudict
        import onnxruntime as ort
        from pypinyin import lazy_pinyin, Style

        self.dictionary = cmudict.dict()
        self.zhuyin = lambda text: lazy_pinyin(text, style=Style.BOPOMOFO)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(data, sess_options=options,
                                            providers=['CPUExecutionProvider'])

    def __call__(self, text):
        seq = phones(text, self.zhuyin, self.dictionary)
        return pcm(self.session.run(None, feed(seq))[0])
