"""Speech boundaries must not depend on GPT's choice of delta sizes."""
import unittest

from sprout_gpt.phrases import phrases, spoken_text


class PhraseTest(unittest.TestCase):
    def check_splits(self, answer, expected):
        for size in range(1, len(answer) + 1):
            chunks = (answer[i:i + size] for i in range(0, len(answer), size))
            raw = list(phrases(chunks))
            self.assertEqual(''.join(raw), answer)
            self.assertEqual(list(filter(None, map(spoken_text, raw))), expected)

    def test_titles_initials_and_decimals(self):
        self.check_splits('Dr. J. Smith paid 1,280.50. Try v2.0. 好嗎？',
                          ['Dr. J. Smith paid 1,280.50', 'Try v2.0', '好嗎'])
        self.check_splits("It's a U.S. City. Ask Ms. Lee.", ["It's a U.S. City", 'Ask Ms. Lee'])

    def test_numeric_lookahead(self):
        self.check_splits('15：30 到站，票價 1，280 元。', ['15：30 到站', '票價 1，280 元'])
        self.check_splits('請搭 3，往北走。-3.5°C。+2°C。', ['請搭 3', '往北走', '-3.5°C', '+2°C'])
        self.check_splits('.5 percent. 20 more.', ['.5 percent', '20 more'])

    def test_nested_quotes_and_brackets(self):
        self.check_splits('「他說『好啊！』，真的嗎？」她問。再聽一次。',
                          ['「他說『好啊！』，真的嗎？」她問', '再聽一次'])
        self.check_splits('Say "yes, please" (or no!). Done.', ['Say "yes, please" (or no!)', 'Done'])

    def test_only_first_comma_and_no_empty_speech(self):
        self.check_splits('你好，這是小芽，今天好嗎？！ 下次見', ['你好', '這是小芽，今天好嗎', '下次見'])
        self.check_splits('？！。🙂', [])

    def test_first_clause_does_not_pull_more_deltas(self):
        def stream():
            yield '現在，'
            raise RuntimeError('not ready')

        self.assertEqual(next(phrases(stream())), '現在，')

    def test_failure_drops_unfinished_tail(self):
        def stream():
            yield '先說一句。未完成的 1,'
            raise RuntimeError('incomplete')

        result = phrases(stream())
        self.assertEqual(next(result), '先說一句。')
        with self.assertRaises(RuntimeError):
            next(result)


if __name__ == '__main__':
    unittest.main()
