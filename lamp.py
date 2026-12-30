"""Short, serialized Bluetooth sessions for a MyDyson-authorized Morph desk lamp."""

import asyncio
import json
from dataclasses import dataclass, field

import pywintypes
import win32cred
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from lamp_protocol.const import (
    CHAR_BRIGHTNESS_LUMENS,
    CHAR_CMD_BUS,
    CHAR_COLOUR_TEMP,
    CHAR_PRODUCT_ON,
    SERVICE_AUTH,
)
from lamp_protocol.dyson_ble import DysonAuthFailed, DysonSession, derive_aes_key
from ui_language import tr

TARGET = "DeskLightTray/MyDyson/v1"


class LampError(Exception):
    """Safe to display to the user."""


@dataclass(frozen=True, repr=False)
class Lamp:
    serial: str
    key: bytes = field(repr=False)
    account: bytes = field(repr=False)

    @property
    def label(self):
        return f"{self.serial[:3]} ··· {self.serial[-3:]}"


def remember(lamp: Lamp):
    data = json.dumps([lamp.serial, lamp.key.hex(), lamp.account.hex()])
    win32cred.CredWrite(
        dict(
            Type=win32cred.CRED_TYPE_GENERIC,
            TargetName=TARGET,
            UserName="Solarcycle",
            CredentialBlob=data,
            Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE,
        ),
        0,
    )


def recall() -> Lamp | None:
    try:
        data = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror == 1168:
            return None
        raise
    serial, key, account = json.loads(data["CredentialBlob"].decode("utf-16-le"))
    return Lamp(serial, bytes.fromhex(key), bytes.fromhex(account))


def forget():
    try:
        win32cred.CredDelete(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror != 1168:
            raise


@dataclass(frozen=True)
class State:
    power: bool
    lumens: int
    kelvin: int
    auto: bool | None = None
    motion: bool | None = None
    daylight: bool | None = None


CHANNELS = {
    "power": (CHAR_PRODUCT_ON, 1, 0, 1),
    "lumens": (CHAR_BRIGHTNESS_LUMENS, 2, 100, 1000),
    "kelvin": (CHAR_COLOUR_TEMP, 2, 2700, 6500),
}
MODE_CHANNELS = {
    "auto": "2dd11006-1c37-452d-8979-d1b4a787d0a4",
    "motion": "2dd11007-1c37-452d-8979-d1b4a787d0a4",
}
DAYLIGHT_ATTRIBUTE = 0x2013
PRESET_ATTRIBUTES = {
    1: 0x201E,  # Study
    2: 0x201F,  # Relax
    3: 0x2021,  # Precision
}
ATTRIBUTE_REPLY_TIMEOUT = 2.0


async def find(serial):
    def matches(device, adv):
        name = adv.local_name or device.name or ""
        return name.upper() == serial.upper() and SERVICE_AUTH in adv.service_uuids

    device = await BleakScanner.find_device_by_filter(matches, timeout=9)
    if not device:
        raise LampError(
            tr(
                "未找到这盏灯。请检查供电和蓝牙，退出手机 MyDyson 后点“刷新”。",
                "Could not find this lamp. Check its power and Bluetooth, quit MyDyson on your phone, then click Refresh.",
            )
        )
    return device


def _has_characteristic(client, uuid):
    """Return whether discovery found a characteristic before trying optional modes."""
    try:
        services = client.services
    except Exception:  # noqa: BLE001
        return False
    if services is None:
        return False

    get_characteristic = getattr(services, "get_characteristic", None)
    if get_characteristic is not None:
        try:
            return get_characteristic(uuid) is not None
        except Exception:  # noqa: BLE001
            return False

    try:
        return any(
            str(getattr(characteristic, "uuid", "")).lower() == uuid.lower()
            for service in services
            for characteristic in service.characteristics
        )
    except (AttributeError, TypeError):
        return False


async def _attribute_reply(client, attribute, request, reply_type):
    """Exchange one short attribute message over the acknowledged command bus."""
    replies = asyncio.Queue()

    def on_reply(_sender, data):
        replies.put_nowait(bytes(data))

    await client.start_notify(CHAR_CMD_BUS, on_reply)
    try:
        await client.write_gatt_char(CHAR_CMD_BUS, request, response=False)
        async with asyncio.timeout(ATTRIBUTE_REPLY_TIMEOUT):
            while True:
                frame = await replies.get()
                # These mode attributes and acknowledgements fit in a single frame.
                if len(frame) < 2 or frame[0] != 0x80 or frame[1] != reply_type:
                    continue
                if len(frame) < 4 or int.from_bytes(frame[2:4], "little") != attribute:
                    continue
                return frame
    finally:
        try:
            await client.stop_notify(CHAR_CMD_BUS)
        except Exception:  # noqa: BLE001
            pass


async def _read_attribute(client, attribute):
    request = b"\x80\x90" + attribute.to_bytes(2, "little")
    frame = await _attribute_reply(client, attribute, request, 0x91)
    if len(frame) < 7:
        raise LampError(
            tr(
                "灯具返回了不兼容的属性数据，请刷新重试。",
                "The lamp returned incompatible attribute data. Refresh and try again.",
            )
        )
    if frame[4] != 0:
        raise LampError(
            tr(
                "灯具未能读取该模式，请刷新重试。",
                "The lamp could not read this mode. Refresh and try again.",
            )
        )
    length = int.from_bytes(frame[5:7], "little")
    if len(frame) < 7 + length:
        raise LampError(
            tr(
                "灯具返回了不兼容的属性数据，请刷新重试。",
                "The lamp returned incompatible attribute data. Refresh and try again.",
            )
        )
    return frame[7 : 7 + length]


async def _write_attribute(client, attribute, value):
    request = b"\x80\x93" + attribute.to_bytes(2, "little") + len(value).to_bytes(2, "little") + value
    frame = await _attribute_reply(client, attribute, request, 0x94)
    if len(frame) < 5:
        raise LampError(
            tr(
                "灯具返回了不兼容的写入确认，请刷新重试。",
                "The lamp returned an incompatible write confirmation. Refresh and try again.",
            )
        )
    if frame[4] != 0:
        raise LampError(
            tr(
                "灯具没有接受该模式设置，请刷新重试。",
                "The lamp did not accept this mode setting. Refresh and try again.",
            )
        )


async def read_state(client):
    values = {}
    for name, (uuid, size, _, _) in CHANNELS.items():
        data = await client.read_gatt_char(uuid, use_cached=False)
        if len(data) != size:
            raise LampError(
                tr(
                    "灯具返回了不兼容的数据，请刷新重试。",
                    "The lamp returned incompatible data. Refresh and try again.",
                )
            )
        values[name] = int.from_bytes(data, "little")
    if values["power"] not in (0, 1):
        raise LampError(
            tr("无法识别开关状态，请刷新重试。", "Could not read the power state. Refresh and try again.")
        )
    values["power"] = bool(values["power"])

    # These additions are optional on some firmware and must not make core
    # controls unavailable when an optional characteristic or bus read fails.
    for name, uuid in MODE_CHANNELS.items():
        if not _has_characteristic(client, uuid):
            continue
        try:
            data = await client.read_gatt_char(uuid, use_cached=False)
            if len(data) == 1 and data[0] in (0, 1):
                values[name] = bool(data[0])
        except Exception:  # noqa: BLE001
            pass

    if _has_characteristic(client, CHAR_CMD_BUS):
        try:
            data = await _read_attribute(client, DAYLIGHT_ATTRIBUTE)
            if len(data) == 1 and data[0] in (0, 1):
                values["daylight"] = bool(data[0])
        except Exception:  # noqa: BLE001
            pass
    return State(**values)


def validate(changes):
    for name, value in changes.items():
        if name in CHANNELS:
            _, _, low, high = CHANNELS[name]
        elif name in MODE_CHANNELS or name == "daylight":
            low, high = 0, 1
        elif name == "preset":
            low, high = 1, 3
        else:
            raise ValueError(name)
        if not isinstance(value, int) or not low <= value <= high:
            raise ValueError(name)


async def apply_changes(client, session, changes):
    mode_failures = []
    for name, value in changes.items():
        if name in CHANNELS:
            uuid, size, _, _ = CHANNELS[name]
            await session.write_char(uuid, value.to_bytes(size, "little"))
        elif name in MODE_CHANNELS:
            try:
                uuid = MODE_CHANNELS[name]
                if not _has_characteristic(client, uuid):
                    raise LampError(tr("该灯具不支持此模式。", "This lamp does not support this mode."))
                await session.write_char(uuid, bytes([value]))
            except Exception:  # noqa: BLE001
                mode_failures.append(name)
        elif name == "daylight":
            try:
                if not _has_characteristic(client, CHAR_CMD_BUS):
                    raise LampError(
                        tr("该灯具不支持日光同步。", "This lamp does not support daylight sync.")
                    )
                await _write_attribute(client, DAYLIGHT_ATTRIBUTE, bytes([value]))
            except Exception:  # noqa: BLE001
                mode_failures.append(name)
        else:  # preset
            try:
                if not _has_characteristic(client, CHAR_CMD_BUS):
                    raise LampError(tr("该灯具不支持预设模式。", "This lamp does not support presets."))
                await _write_attribute(client, PRESET_ATTRIBUTES[value], b"\x01")
            except Exception:  # noqa: BLE001
                mode_failures.append(name)
        await asyncio.sleep(0.2)
    await asyncio.sleep(0.55)
    state = await read_state(client)
    if "power" in changes and state.power != changes["power"]:
        raise LampError(
            tr("开关状态未改变，请刷新后重试。", "The power state did not change. Refresh and try again.")
        )
    for name in ("auto", "motion", "daylight"):
        if name in changes:
            expected = bool(changes[name])
            if getattr(state, name) is not expected:
                mode_failures.append(name)
    if mode_failures:
        raise LampError(
            tr(
                "部分灯光模式未能确认，请刷新后检查状态。",
                "Some lighting modes could not be confirmed. Refresh to check their states.",
            )
        )
    return state


async def operate(lamp: Lamp, **changes: int) -> State:
    validate(changes)
    try:
        async with asyncio.timeout(40):
            device = await find(lamp.serial)
            async with BleakClient(device, timeout=10) as client:
                session = await DysonSession.authenticate(client, derive_aes_key(lamp.key), lamp.account)
                try:
                    # Ensure the protected service is accessible before changing anything.
                    state = await read_state(client)
                    if not changes:
                        return state
                    return await apply_changes(client, session, changes)
                finally:
                    await session.close()
    except DysonAuthFailed:
        raise LampError(
            tr(
                "蓝牙验证失败。请先退出手机 MyDyson 再刷新，仍失败可移除本机授权后重新登录。",
                "Bluetooth authentication failed. Quit MyDyson on your phone and refresh. If it still fails, remove this computer's authorization and log in again.",
            )
        ) from None
    except (TimeoutError, BleakError, OSError):
        raise LampError(
            tr(
                "蓝牙通信未完成。请靠近台灯，退出手机 MyDyson 后点“刷新”确认状态。",
                "Bluetooth communication did not finish. Move closer to the lamp, quit MyDyson on your phone, then click Refresh to confirm its state.",
            )
        ) from None
