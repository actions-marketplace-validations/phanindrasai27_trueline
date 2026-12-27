"""Tests for the retry timing in the local LLM client."""
from __future__ import annotations

import unittest
from unittest import mock
import urllib.error

from trueline_gate import llm


class ChatRetryTest(unittest.TestCase):
    def test_failed_retries_sleep_only_between_attempts(self) -> None:
        with (
            mock.patch(
                "trueline_gate.llm.urllib.request.urlopen",
                side_effect=urllib.error.URLError("connection refused"),
            ) as urlopen,
            mock.patch("trueline_gate.llm.time.sleep") as sleep,
        ):
            with self.assertRaises(llm.LLMError):
                llm.chat([], retries=2)

        self.assertEqual(urlopen.call_count, 3)
        sleep.assert_has_calls([mock.call(2), mock.call(4)])
        self.assertEqual(sleep.call_count, 2)

    def test_connection_reset_is_retried(self) -> None:
        with (
            mock.patch(
                "trueline_gate.llm.urllib.request.urlopen",
                side_effect=ConnectionResetError
            ) as urlopen,
            mock.patch("trueline_gate.llm.time.sleep") as sleep,
        ):
            with self.assertRaises(llm.LLMError):
                llm.chat([], retries=2)

        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(sleep.call_args_list, [mock.call(2), mock.call(4)])


if __name__ == "__main__":
    unittest.main()
