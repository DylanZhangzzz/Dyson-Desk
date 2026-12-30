"""Small, typed command vocabulary shared by the local skill and tray."""

import asyncio
from dataclasses import asdict

import lamp
from ui_language import tr

PRESETS = {"reading": 1, "relax": 2, "precision": 3}
GAMING = {"lumens": 250, "kelvin": 3500}
STEP = 100
DEMO = lamp.State(True, 500, 4000, False, False, False)


def number(text, low, high):
    if text.isascii() and text.isdecimal() and len(text) <= 4 and low <= int(text) <= high:
        return int(text)
    raise ValueError(
        tr(
            "数值必须是 {low} 到 {high} 之间的整数。",
            "The value must be an integer from {low} to {high}.",
        ).format(low=low, high=high)
    )


def plan(args: list[str], state: lamp.State) -> dict[str, int]:
    if (
        type(args) is not list
        or not 1 <= len(args) <= 2
        or any(type(arg) is not str or len(arg) > 16 for arg in args)
    ):
        raise ValueError(tr("台灯指令格式错误。", "Invalid lamp command format."))
    action, *params = args
    wake = {} if state.power else {"power": 1}
    if action in ("brighter", "dimmer"):
        step = number(params[0], 1, 900) if params else STEP
        if not state.power and action == "dimmer":
            return {}
        target = state.lumens + (step if action == "brighter" else -step)
        clamped = min(1000, max(100, target))
        if state.power and clamped == state.lumens:
            return {}
        return {**wake, "lumens": clamped}
    if action in ("lumens", "kelvin") and params:
        return {**wake, action: number(params[0], *lamp.CHANNELS[action][2:])}
    if action in ("auto", "motion", "daylight") and params and params[0] in ("on", "off"):
        return {action: int(params[0] == "on")}
    if not params:
        if action == "status":
            return {}
        if action in ("on", "off"):
            return {"power": int(action == "on")} if (action == "on") != state.power else {}
        if action in PRESETS:
            return {**wake, "preset": PRESETS[action]}
        if action == "gaming":
            return {**wake, **GAMING}
    raise ValueError(tr("不支持此台灯指令或参数。", "This lamp command or parameter is not supported."))


async def perform(radio, light, args):
    plan(args, DEMO)  # Reject malformed arguments before contacting the device.
    try:
        before = await radio.execute(light)
    except lamp.LampError as exc:
        # No lighting command has been dispatched. Keep this distinct from
        # a lost acknowledgement after the device might already have changed.
        if getattr(exc.__context__, "code", None) == 0x11:
            raise lamp.LampError(
                tr(
                    "蓝牙资源不足，未发送调灯指令。请退出手机 MyDyson，稍后再查询状态。",
                    "Bluetooth resources are unavailable. The lamp command was not sent. Quit MyDyson on your phone, then check the state later.",
                )
            ) from None
        raise lamp.LampError(
            tr("未发送调灯指令。{error}", "The lamp command was not sent. {error}").format(error=exc)
        ) from None
    changes = plan(args, before)
    after = before
    if changes:
        after = await radio.execute(light, source="台灯技能", **changes)
        # BLE writes can return while the lamp is still ramping. Never repeat a write.
        if "lumens" in changes or "kelvin" in changes or "preset" in changes or changes.get("power"):
            await asyncio.sleep(0.5)
            after = await radio.execute(light)
    confirmed = all(getattr(after, key) == value for key, value in changes.items() if key != "preset")
    if args[0] in ("brighter", "dimmer") and changes and before.power:
        confirmed = after.power and (
            after.lumens > before.lumens if args[0] == "brighter" else after.lumens < before.lumens
        )
    data = {
        "ok": True,
        "action": args[0],
        "requested": changes,
        "state": asdict(after),
        "confirmed": confirmed,
    }
    if changes:
        data["before"] = asdict(before)
    if not confirmed:
        data["note"] = tr(
            "指令已发出，读数尚未确认目标。自动模式可能会继续调整亮度。",
            "The command was sent, but the reading has not confirmed the target. Auto mode may continue adjusting brightness.",
        )
    return data
