"""Local display metadata tests. No network, device or CLI."""
import asyncio
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge as b
from test_bridge import Wire


def answer(parts, final, report):
    events = [dict(type='response.output_item.added',
                   item=dict(type='message', role='assistant', id='a'))]
    events.extend(dict(type='response.output_text.delta', item_id='a', delta=s)
                  for s in parts)
    events.append(dict(type='response.completed', response=final))
    return b.stream.answer_chunks(events, lambda text: text, on_emotion=report)


class Emotions(unittest.IsolatedAsyncioTestCase):
    def test_stream(self):
        for label in b.brain.EMOTIONS:
            seen = []
            result = answer([label[:2], label[2:], '|', 'Hi', '!'], label + '|Hi!', seen.append)
            self.assertEqual(next(result), 'Hi')
            self.assertEqual(seen, [label])
            self.assertEqual(list(result), ['!'])
            self.assertEqual(seen, [label])

    def test_final_only_and_unrecognized(self):
        for parts, final, emotion in [([], 'sad|Hi', 'sad'), (['Hi'], 'Hi', 'neutral'),
                                      (['warning|Hi'], 'warning|Hi', 'neutral')]:
            seen = []
            self.assertEqual(list(answer(parts, final, seen.append)), ['Hi'])
            self.assertEqual(seen, [emotion])
        seen = []
        with self.assertRaises(RuntimeError):
            list(answer(['cool|'], 'cool|', seen.append))
        self.assertEqual(seen, [])

    async def test_one_event(self):
        for label in ['cool', 'warning', 'sleepy']:
            def fake(*args, on_emotion, **kwargs):
                yield from answer([], label + '|好。Hi!', on_emotion)

            tts, device = Wire(), Wire()
            with patch.object(b.app_server, 'chunks', fake):
                result = await b.generate('q', [], b.stream.Cancellation(), tts,
                                          asyncio.Event(), device, 'current')
            self.assertEqual(result, '好。Hi!')
            self.assertEqual(device.sent, [dict(type='llm', session_id='current',
                                                emotion='cool' if label == 'cool' else 'neutral')])
            self.assertEqual(tts.sent, [dict(type='text', text='好。'),
                                        dict(type='text', text='Hi!'), dict(type='finish')])

    async def test_late_metadata_after_abort(self):
        ready, release, done = threading.Event(), threading.Event(), threading.Event()

        def delayed(*args, on_emotion, **kwargs):
            ready.set()
            release.wait(3)
            on_emotion('sad')
            done.set()
            yield 'Late!'

        tts, device = Wire(), Wire()
        cancel = b.stream.Cancellation()
        with patch.object(b.app_server, 'chunks', delayed):
            task = asyncio.create_task(b.generate('q', [], cancel, tts,
                                                  asyncio.Event(), device, 'interrupted'))
            try:
                self.assertTrue(await asyncio.to_thread(ready.wait, 2))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                release.set()
            self.assertTrue(await asyncio.to_thread(done.wait, 2))
        self.assertTrue(cancel.cancelled)
        self.assertEqual((device.sent, tts.sent), ([], []))


if __name__ == '__main__':
    unittest.main()
