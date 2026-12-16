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

    def test_factorial_and_exclamation(self):
        self.check_splits('5!', ['5!'])
        self.check_splits('先算 5!。5! = 120。好了!', ['先算 5!', '5! = 120', '好了'])

    def test_url_query_and_following_sentence(self):
        for url in ('https://example.org/p?a=1&b=2', 'http://example.org/a,b;c?x=1'):
            self.check_splits('見 ' + url + '。下一句。', ['見 ' + url, '下一句'])
            self.check_splits(url + '. Done.', [url, 'Done'])

    def test_inch_mark_and_quoted_number(self):
        self.check_splits('螢幕 6"。寬 2.5"。', ['螢幕 6"', '寬 2.5"'])
        self.check_splits('Say "6". Done.', ['Say "6"', 'Done'])

    def test_sentence_after_abbreviation(self):
        self.check_splits('U.S. Now what?', ['U.S', 'Now what'])
        self.check_splits('A. Next step.', ['A', 'Next step'])
        self.check_splits('Dr. Smith met J. Smith.', ['Dr. Smith met J. Smith'])

        self.check_splits('A. Nowak left. Done.', ['A. Nowak left', 'Done'])

    def test_early_inch(self):
        def stream():
            yield '長 6'
            yield '"。'
            raise RuntimeError('not ready')

        self.assertEqual(next(phrases(stream())), '長 6"。')

    def test_unfinished_url(self):
        def truncated():
            yield 'https://example.org/p?'
            yield 'a=1&b='
            raise RuntimeError('truncated')

        with self.assertRaisesRegex(RuntimeError, 'truncated'):
            next(phrases(truncated()))


if __name__ == '__main__':
    unittest.main()
