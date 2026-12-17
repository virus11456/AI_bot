"""No network, external speech engines, model downloads or microphone."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prime_voice as v


class Pronunciation(unittest.TestCase):
    def test_reference(self):
        seq = v.phones('你好，我是小芽。', {'你好': ['ㄋㄧˇ', 'ㄏㄠˇ'],
                       '我是小芽': ['ㄨㄛˇ', 'ㄕˋ', 'ㄒㄧㄠˇ', 'ㄧㄚˊ']}.__getitem__, {})
        args = v.feed(seq)
        self.assertEqual(set(args), {'x', 'tone', 'lang', 'sid', 'x_lengths', 'noise_scale', 'length_scale'})
        for field, ids in [('x', [10,38,14,31,80,39,26,20,17,38,31,38,25,81]),
                           ('tone', [3,3,3,3,0,3,3,4,3,3,3,2,2,0]), ('lang', [0]*14)]:
            expect = [0] + [x for i in ids for x in (i, 0)]
            np.testing.assert_array_equal(args[field], np.array([expect], np.int64), strict=True)
        for field, value in [('sid', 0), ('x_lengths', 29), ('noise_scale', .667), ('length_scale', 1.)]:
            dtype = np.float32 if isinstance(value, float) else np.int64
            np.testing.assert_array_equal(args[field], np.array([value], dtype), strict=True)

    def test_mix(self):
        zh = lambda _: ['ㄇㄚ', 'ㄇㄚ˙']
        table = {'hi': [['HH', 'AY1']], 'x': [['EH1', 'K', 'S']], 'o': [['OW2']]}
        self.assertEqual(v.phones('媽媽 Hi!', zh, table),
                         [(6,1,0), (25,1,0), (6,5,0), (25,5,0), (3,0,0),
                          (56,0,1), (46,1,1), (3,0,1), (83,0,0)])
        self.assertEqual(v.phones('XO', zh, table),
                         [(51,1,1), (60,0,1), (69,0,1), (65,2,1), (3,0,1)])

    def test_numbers(self):
        self.assertEqual(v.numbers('零0與1,001和12.5及007，2026年，12345。'),
                         '零零與一千零一和十二點五及零零七，二零二六年，一二三四五。')
        self.assertEqual(v.numbers('負值-10%'), '負值負百分之十')
        self.assertEqual(v.numbers('K79.'), 'K seven nine .')
        self.assertEqual(v.numbers('第9999個'), '第九千九百九十九個')

    def test_bad_phrase(self):
        for text in ['', None, '😅！', 'a', '嗯', '你們', '다', '1'*181]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                v.phones(text, lambda _: ['wrong'], {})
        with self.assertRaises(ValueError):
            v.phones('A', None, {'a': [['UNKNOWN']]})
        with self.assertRaises(ValueError):
            v.phones('好'*129, lambda s: ['ㄏㄠˇ'] * len(s), {})
        self.assertEqual(len(v.phones('好'*128, lambda s: ['ㄏㄠˇ'] * len(s), {})), 256)

    def test_wave(self):
        signal = np.tile(np.array([.5, -.5], np.float32), 800)
        self.assertEqual(v.pcm(signal[None, None, :]), b'\0\x40\0\xc0'*800)
        spike = np.zeros(2000, np.float32)
        spike[0] = 1e7
        for a in [signal[:-1], np.zeros(3200), np.full(3200, .4), spike,
                  signal.reshape(2,800), signal*2, np.tile(signal, 201),
                  np.r_[signal, np.float32(np.nan)], np.r_[signal, np.float32(np.inf)]]:
            with self.assertRaises(ValueError):
                v.pcm(a.astype(np.float32))
        with self.assertRaises(ValueError):
            v.pcm(signal.astype(np.float64))

    def test_session(self):
        model = b'fake onnx'
        ort = Mock()
        ort.InferenceSession.return_value.run.return_value = [np.tile(np.array([.5,-.5], np.float32), 800)]
        zh = Mock(return_value=['ㄧ'])
        fake = {'onnxruntime': ort, 'cmudict': Mock(),
                'pypinyin': SimpleNamespace(lazy_pinyin=zh, Style=SimpleNamespace(BOPOMOFO=1))}
        with tempfile.TemporaryDirectory() as td, patch.dict(sys.modules, fake):
            base = Path(td)
            spec = dict(symbols=v.SYMBOLS, sym2id=v.IDS, lang={'ZH':0, 'EN':1},
                        n_symbols=87, max_tone=5)
            tab = base / 'symbol_table.json'
            tab.write_text(json.dumps(spec))
            (base / v.MODEL).write_bytes(model)
            with self.assertRaisesRegex(ValueError, 'symbol file'):
                v.Voice(base)
            self.enterContext(patch.object(v, 'TABLE_DIGEST', sha256(tab.read_bytes()).hexdigest()))
            with self.assertRaises(ValueError):
                v.Voice(base)
            ort.InferenceSession.assert_not_called()
            with patch.object(v, 'DIGEST', sha256(model).hexdigest()):
                voice = v.Voice(base)
                self.assertEqual(len(voice('一')), 3200)
                zh.assert_called_once_with('一', style=1)
                self.assertEqual(len(voice('一')), 3200)
                ort.InferenceSession.assert_called_once_with(
                    model, sess_options=ort.SessionOptions.return_value, providers=['CPUExecutionProvider'])
                spec['lang']['ZH'] = 1
                tab.write_text(json.dumps(spec))
                with patch.object(v, 'TABLE_DIGEST', sha256(tab.read_bytes()).hexdigest()), self.assertRaisesRegex(ValueError, 'symbol table'):
                    v.Voice(base)


if __name__ == '__main__':
    unittest.main()
