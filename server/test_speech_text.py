import unittest

from speech_text import pronunciation, split_reply


class SpeechTextTest(unittest.TestCase):
    def test_temperature_and_percentage(self):
        self.assertEqual(pronunciation('溫度 -2.5°C，濕度80％。'), '溫度 攝氏零下2.5度，濕度百分之80。')
        self.assertEqual(pronunciation('氣溫25℃，降雨率30%。'), '氣溫攝氏25度，降雨率百分之30。')

    def test_units(self):
        self.assertEqual(pronunciation('高20 cm、重2kg、距離3km。'), '高20公分、重2公斤、距離3公里。')
        self.assertEqual(pronunciation('The chance is 30%.'), 'The chance is 30%.')
        self.assertEqual(pronunciation('型號A5kgX、版本1.2.3mm'), '型號A5kgX、版本1.2.3mm')

    def test_natural_pauses(self):
        self.assertEqual(split_reply('天空看起來是藍色，因為空氣會散射陽光。'),
                         ('天空看起來是藍色，', '因為空氣會散射陽光。'))
        self.assertEqual(split_reply('The sky looks blue because air scatters blue light.'),
                         ('The sky looks blue', 'because air scatters blue light.'))

    def test_balanced_break_instead_of_first_possible_break(self):
        text = 'The train is fast because it moves on rails more efficiently than a truck.'
        self.assertEqual(split_reply(text), ('The train is fast because it moves on rails',
                                             'more efficiently than a truck.'))

    def test_keep_short_or_unpunctuated_replies(self):
        for text in ('好的，沒問題。', 'The value is 3.14.', 'Hello, how are you?', '總金額為12,345元。'):
            self.assertEqual(split_reply(text), (text, ''))


if __name__ == '__main__':
    unittest.main()
