"""Exercise the exact playback callback without an audio dependency or speakers."""
import unittest
from unittest.mock import patch

from playback import ReplyPlayer, playback


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        self.player = ReplyPlayer()
        self.stream = self.player.frames()
        next(self.stream)

    def test_no_duplicate_prefix_or_false_gap(self):
        self.assertEqual(self.stream.send(3), bytes(6))
        self.player.submit(b'aabbcc', 1, final=False)
        with patch('playback.time.monotonic', return_value=2.5):
            self.assertEqual(self.stream.send(2), b'aabb')
        self.player.submit(b'aabbccddee', 1, final=True)
        self.assertEqual(self.stream.send(4), b'ccddee' + bytes(2))
        self.assertEqual(self.stream.send(2), bytes(4))
        self.assertEqual(self.player.started, 1.5)
        self.assertEqual(self.player.gap_frames, 0)
        self.player.drain()

    def test_delayed_tail_counts_only_inserted_silence(self):
        self.player.submit(b'aabbcc', 1, final=False)
        self.assertEqual(self.stream.send(5), b'aabbcc' + bytes(4))
        self.assertEqual(self.stream.send(3), bytes(6))
        self.player.submit(b'aabbccdd', 1, final=True)
        self.assertEqual(self.stream.send(4), b'dd' + bytes(6))
        self.assertEqual(self.player.gap_frames, 5)

    def test_complete_only(self):
        self.player.submit(b'abcd', 1, final=True)
        self.assertEqual(self.stream.send(2), b'abcd')
        self.assertEqual(self.stream.send(2), bytes(4))
        self.assertEqual(self.player.gap_frames, 0)

    def test_incomplete_reply(self):
        self.player.submit(b'part', 1, final=False)
        with self.assertRaises(ValueError):
            self.player.drain()
        with self.assertRaises(ValueError):
            self.player.submit(b'changed!', 1, final=True)

    def test_no_audio_by_default(self):
        with playback(None) as player:
            self.assertIsNone(player)


if __name__ == '__main__':
    unittest.main()
