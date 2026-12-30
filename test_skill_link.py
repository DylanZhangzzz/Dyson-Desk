import json
import subprocess
import sys
import time
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from PySide6.QtWidgets import QApplication

import lamp
import lamp_cli
from lamp_actions import perform
from lamp_ipc import Server


class LinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_only_valid_commands_reach_handler(self):
        received = []

        def command(args, reply):
            received.append(args)
            reply({"ok": True, "requested": args})

        channel = "Solarcycle-test-" + uuid4().hex
        server = Server(None, command, channel)
        self.addCleanup(server.close)
        # Use a separate process just like an Agent invocation. Some Qt builds
        # retain the GIL during blocking pipe waits on Windows.
        snippet = """
import json,sys
from PySide6.QtCore import QCoreApplication
from lamp_ipc import send
app=QCoreApplication([])
for action in (["reading"], ["bad"], ["lumens","999999"], ["status"]):
    print(json.dumps(send(action,sys.argv[1],4)))
"""
        process = subprocess.Popen(
            [sys.executable, "-c", snippet, channel], stdout=subprocess.PIPE, text=True
        )
        end = time.monotonic() + 8
        while process.poll() is None and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.002)
        if process.poll() is None:
            process.kill()
        lines, _ = process.communicate(timeout=3)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(
            [json.loads(x)["ok"] for x in lines.splitlines()],
            [True, False, False, True],
        )
        self.assertEqual(received, [["reading"], ["status"]])

    def test_no_retry_after_missing_reply(self):
        with (
            patch.object(lamp_cli, "send", side_effect=RuntimeError("timeout")),
            patch.object(lamp_cli, "direct") as direct,
        ):
            with self.assertRaises(RuntimeError):
                lamp_cli.execute(["brighter"])
            direct.assert_not_called()

    def test_busy_before_dispatch_can_wait_for_panel(self):
        with (
            patch.object(
                lamp_cli,
                "send",
                side_effect=[{"ok": False, "busy": True}, {"ok": True}],
            ) as request,
            patch("lamp_cli.time.sleep"),
        ):
            self.assertTrue(lamp_cli.execute(["brighter"])["ok"])
        self.assertEqual(request.call_count, 2)

    def test_dry_run_never_accesses_device(self):
        with (
            patch.object(lamp_cli, "send") as send_command,
            patch.object(lamp_cli, "direct") as direct,
        ):
            result = lamp_cli.execute(["--dry-run", "gaming"])
            self.assertTrue(result["dry_run"])
            send_command.assert_not_called()
            direct.assert_not_called()


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_resource_error_during_read_does_not_issue_a_write(self):
        async def fail(_):
            try:
                error = OSError()
                error.code = 0x11
                raise error
            except OSError:
                raise lamp.LampError("连接中断") from None

        radio = AsyncMock()
        radio.execute.side_effect = fail
        with self.assertRaisesRegex(lamp.LampError, "蓝牙资源不足，未发送"):
            await perform(radio, "lamp", ["gaming"])
        radio.execute.assert_awaited_once_with("lamp")

    async def test_lost_confirmation_does_not_claim_command_was_unsent(self):
        radio = AsyncMock()
        state = lamp.State(True, 320, 4600)
        radio.execute.side_effect = [state, state, lamp.LampError("读取失败")]
        with (
            patch("lamp_actions.asyncio.sleep", new_callable=AsyncMock),
            self.assertRaisesRegex(lamp.LampError, "^读取失败$"),
        ):
            await perform(radio, "lamp", ["brighter"])
        self.assertEqual(sum(bool(c.kwargs) for c in radio.execute.await_args_list), 1)

    async def test_relative_action_uses_fresh_read_and_reports_actual_result(self):
        radio = AsyncMock()
        start = lamp.State(True, 320, 4600)
        radio.execute.side_effect = [start, start, lamp.State(True, 412, 4600)]
        with patch("lamp_actions.asyncio.sleep", new_callable=AsyncMock):
            result = await perform(radio, "lamp", ["brighter"])
        self.assertEqual(
            radio.execute.await_args_list[1].kwargs,
            {"source": "台灯技能", "lumens": 420},
        )
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["state"]["lumens"], 412)

    async def test_unchanged_brightness_does_not_false_confirm_or_repeat(self):
        radio = AsyncMock()
        radio.execute.return_value = lamp.State(True, 320, 4600)
        with patch("lamp_actions.asyncio.sleep", new_callable=AsyncMock):
            result = await perform(radio, "lamp", ["brighter"])
        self.assertFalse(result["confirmed"])
        self.assertEqual(sum(bool(c.kwargs) for c in radio.execute.await_args_list), 1)

    async def test_read_only_no_identity_in_response(self):
        radio = AsyncMock()
        radio.execute.return_value = lamp.State(False, 120, 4600)
        light = lamp.Lamp("PRIVATE_SERIAL", b"secret", b"account")
        data = await perform(radio, light, ["status"])
        radio.execute.assert_awaited_once_with(light)
        for private in ("PRIVATE_SERIAL", "secret", "account"):
            self.assertNotIn(private, json.dumps(data))
