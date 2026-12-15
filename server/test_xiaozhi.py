"""Offline tests for the text-only community XiaoZhi provider."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from sprout_gpt.stream import Cancellation
from sprout_gpt.brain import GPTLoginError, GPTTimeoutError, ask as real_ask


def message(role, content):
    return {"role": role, "content": content}


class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"SPROUT_XIAOZHI_BACKEND": "codex"}))
        # The external backend is optional. Only emulate the base class in unit tests.
        base = types.ModuleType("core.providers.llm.base")
        base.LLMProviderBase = object
        with patch.dict(sys.modules, {base.__name__: base}):
            self.module = importlib.import_module("sprout_gpt.sprout_gpt")
        self.provider = self.module.LLMProvider({})
        self.ask = self.enterContext(patch.object(self.provider.backend, "ask", return_value=("happy", "Hello!")))

    def answer(self, dialogue, session="one"):
        return list(self.provider.response(session, dialogue))

    def test_caption_and_speech_text_only(self):
        self.ask.return_value = ("happy", "海水含有鹽分。")
        dialogue = [message("system", "local memory"), message("user", "為什麼？")]
        self.assertEqual(self.answer(dialogue), ["海水含有鹽分。"])
        self.ask.assert_called_once_with("為什麼？", [])

    def test_two_complete_turns_and_no_speaker_metadata(self):
        dialogue = [message("system", "private voiceprint info")]
        for i in range(3):
            content = json.dumps({"speaker": "private name", "content": f"q{i}"})
            dialogue.extend([message("user", content), message("assistant", f"a{i}")])
        dialogue.append(message("user", '{"speaker":"private name","content":"Why?"}'))
        self.answer(dialogue)
        self.ask.assert_called_once_with("Why?", [["q1", "a1"], ["q2", "a2"]])

    def test_tool_boundary_and_separate_sessions(self):
        self.answer([message("user", "old"), message("assistant", "old answer"),
                     message("tool", "private result"), message("user", "new")])
        self.ask.assert_called_with("new", [])
        self.answer([message("user", "another question")], session="two")
        self.ask.assert_called_with("another question", [])

    def test_reject_unsupported_input_without_calling_cli(self):
        for dialogue in ([], [message("assistant", "hello")], [message("user", "  ")],
                         [message("user", "x" * 481)], [message("user", [{"image": "photo"}])]):
            with self.subTest(dialogue=dialogue), self.assertRaises(ValueError):
                self.answer(dialogue)
        with self.assertRaises(NotImplementedError):
            self.provider.response_with_functions("one", [], functions=[{}])
        self.ask.assert_not_called()

    def test_busy_and_failure_do_not_replay_or_block_next_request(self):
        dialogue = [message("user", "hello")]
        with self.provider._busy, self.assertRaisesRegex(RuntimeError, "busy"):
            self.answer(dialogue)
        self.ask.assert_not_called()
        self.ask.side_effect = RuntimeError("unavailable")
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            self.answer(dialogue)
        self.ask.side_effect = None
        self.assertEqual(self.answer(dialogue), ["Hello!"])
        self.assertEqual(self.ask.call_count, 2)

    def test_cancelled_worker_can_finish_after_replacement_starts(self):
        first, second = Cancellation(), Cancellation()
        with patch.object(self.provider.backend, "stream", side_effect=lambda *args: iter(["hello"])):
            old = self.provider.speech_chunks(first, "first", [])
            self.assertEqual(next(old), "hello")
            first.cancel()
            replacement = self.provider.speech_chunks(second, "second", [])
            self.assertEqual(next(replacement), "hello")
            old.close()
            with self.assertRaisesRegex(RuntimeError, "busy"):
                self.answer([message("user", "third")])
            replacement.close()
        self.assertEqual(self.answer([message("user", "third")]), ["Hello!"])

    def test_cli_login_error_is_redacted_and_environment_limited(self):
        with patch("sprout_gpt.brain.subprocess.Popen") as launch, patch.dict(
            os.environ, {"HTTPS_PROXY": "http://proxy.invalid", "PRIVATE_KEY": "secret"}
        ):
            proc = launch.return_value
            proc.returncode = 1
            proc.communicate.return_value = (None, b"unexpected status 401 Unauthorized: secret")
            with self.assertRaises(GPTLoginError) as error:
                real_ask("Hello")
            self.assertEqual(str(error.exception), "GPT authentication failed")
            env = launch.call_args.kwargs["env"]
            self.assertEqual(env["HTTPS_PROXY"], "http://proxy.invalid")
            self.assertNotIn("PRIVATE_KEY", env)
            proc.communicate.return_value = (None, b"spoken question as JSON: 401 Unauthorized")
            with self.assertRaisesRegex(RuntimeError, "^GPT unavailable$"):
                real_ask("Hello")

    def test_cli_timeout_stops_child_and_hides_diagnostics(self):
        with patch("sprout_gpt.brain.subprocess.Popen") as launch, \
                patch("sprout_gpt.brain.os.killpg") as kill:
            proc = launch.return_value
            proc.poll.return_value = None
            proc.communicate.side_effect = [subprocess.TimeoutExpired("cmd", 37), (None, b"secret")]
            with self.assertRaises(GPTTimeoutError) as error:
                real_ask("Hello")
            self.assertEqual(str(error.exception), "GPT timed out")
            kill.assert_called_once()
            self.assertEqual(proc.communicate.call_count, 2)

    def test_cli_invoked_once_per_turn(self):
        # PATH, HOME and the fake executable exist only for the duration of this test.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "codex"
            fake.write_text("""#!/bin/sh
printf x >> "$HOME/calls"
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-o" ]; then
    printf 'neutral|Hello!' > "$2"
    exit 0
  fi
  shift
done
exit 1
""")
            fake.chmod(0o700)
            with patch.dict(os.environ, {"PATH": tmp, "HOME": tmp}, clear=True), \
                    patch.object(self.provider.backend, "ask", real_ask):
                for _ in range(2):
                    self.assertEqual(self.answer([message("user", "Hello")]), ["Hello!"])
            self.assertEqual((root / "calls").read_text(), "xx")


if __name__ == "__main__":
    unittest.main()
