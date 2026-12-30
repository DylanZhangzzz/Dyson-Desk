"""Machine-readable local control for a skill, from any working directory."""

import asyncio
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLockFile

import lamp
from fast_ble import Controller
from lamp_actions import DEMO, perform, plan
from lamp_ipc import send


async def direct(args):
    light = lamp.recall()
    if not light:
        raise lamp.LampError("请先在 Desk Light 托盘面板登录并选择台灯。")
    radio = Controller()
    try:
        return await perform(radio, light, args)
    finally:
        await radio.close()


def execute(args):
    dry = args[:1] == ["--dry-run"]
    if dry:
        args = args[1:]
    changes = plan(args, DEMO)
    if dry:
        return {"ok": True, "dry_run": True, "action": args[0], "requested": changes}
    lock = QLockFile(
        str(Path.home() / "AppData" / "Local" / "DeskLightTray-command.lock")
    )
    lock.setStaleLockTime(0)
    if not lock.tryLock(10000):
        raise RuntimeError("另一条台灯指令尚未完成，请稍后再试。")
    try:
        response = send(args)
        # Only retry an explicit rejection before dispatch. A dropped response
        # is ambiguous, and replaying a relative command would double its effect.
        for _ in range(20):
            if not response or not response.get("busy"):
                break
            time.sleep(0.5)
            response = send(args)
            if response is None:
                raise RuntimeError("托盘已退出，未继续发送台灯指令。")
        if response is not None:
            return dict(response, via="tray")
        return dict(asyncio.run(direct(args)), via="direct")
    finally:
        lock.unlock()


if __name__ == "__main__":
    app = QCoreApplication([sys.argv[0]])
    try:
        result = execute(sys.argv[1:])
    except (lamp.LampError, ValueError, RuntimeError) as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception:  # noqa: BLE001 - Never expose raw backend details to the agent.
        result = {"ok": False, "error": "未能确认台灯状态，请检查本机授权和蓝牙连接。"}
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result.get("ok") else 1)
