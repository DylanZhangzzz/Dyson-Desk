import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import lamp
from lamp_protocol.const import (
    CHAR_BRIGHTNESS_LUMENS,
    CHAR_CMD_BUS,
    CHAR_COLOUR_TEMP,
    CHAR_PRODUCT_ON,
)


SERIAL = "ABC123456789"
AUTO = lamp.MODE_CHANNELS["auto"]
MOTION = lamp.MODE_CHANNELS["motion"]


class Services:
    def __init__(self, *uuids):
        self.uuids = {uuid.lower() for uuid in uuids}

    def get_characteristic(self, uuid):
        return uuid if uuid.lower() in self.uuids else None


class FakeClient:
    def __init__(self, *, auto=0, motion=0, daylight=0, preset_ack=0, services=True):
        self.values = {
            CHAR_PRODUCT_ON: b"\x00",
            CHAR_BRIGHTNESS_LUMENS: (450).to_bytes(2, "little"),
            CHAR_COLOUR_TEMP: (4000).to_bytes(2, "little"),
            AUTO: bytes([auto]),
            MOTION: bytes([motion]),
        }
        self.attributes = {lamp.DAYLIGHT_ATTRIBUTE: bytes([daylight])}
        self.services = (
            Services(
                CHAR_PRODUCT_ON,
                CHAR_BRIGHTNESS_LUMENS,
                CHAR_COLOUR_TEMP,
                AUTO,
                MOTION,
                CHAR_CMD_BUS,
            )
            if services
            else None
        )
        self.preset_ack = preset_ack
        self.reads = []
        self.bus_writes = []
        self.notify_callback = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def read_gatt_char(self, uuid, *, use_cached=False):
        self.reads.append((uuid, use_cached))
        return self.values[uuid]

    async def write_gatt_char(self, uuid, data, *, response=False):
        if uuid != CHAR_CMD_BUS:
            self.values[uuid] = data
            return

        data = bytes(data)
        self.bus_writes.append(data)
        if data[:2] == b"\x80\x90":
            attribute = int.from_bytes(data[2:4], "little")
            value = self.attributes.get(attribute, b"")
            reply = (
                b"\x80\x91"
                + attribute.to_bytes(2, "little")
                + b"\x00"
                + len(value).to_bytes(2, "little")
                + value
            )
        elif data[:2] == b"\x80\x93":
            attribute = int.from_bytes(data[2:4], "little")
            length = int.from_bytes(data[4:6], "little")
            value = data[6 : 6 + length]
            if attribute == lamp.DAYLIGHT_ATTRIBUTE:
                self.attributes[attribute] = value
            reply = b"\x80\x94" + attribute.to_bytes(2, "little") + bytes([self.preset_ack])
        else:
            raise AssertionError(f"Unexpected command-bus request: {data!r}")
        if self.notify_callback:
            self.notify_callback(CHAR_CMD_BUS, bytearray(reply))

    async def start_notify(self, uuid, callback):
        self.notify_callback = callback

    async def stop_notify(self, uuid):
        self.notify_callback = None


class FakeSession:
    def __init__(self, client):
        self.client = client
        self.writes = []
        self.closed = False

    async def write_char(self, uuid, data):
        self.writes.append((uuid, data))
        self.client.values[uuid] = data

    async def close(self):
        self.closed = True


class ModeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lamp = lamp.Lamp(SERIAL, b"ltk bytes", b"account bytes")

    async def test_optional_modes_are_none_when_services_are_not_present(self):
        client = FakeClient(services=False)
        state = await lamp.read_state(client)

        self.assertIsNone(state.auto)
        self.assertIsNone(state.motion)
        self.assertIsNone(state.daylight)
        self.assertEqual(
            client.reads,
            [
                (CHAR_PRODUCT_ON, False),
                (CHAR_BRIGHTNESS_LUMENS, False),
                (CHAR_COLOUR_TEMP, False),
            ],
        )
        self.assertEqual(client.bus_writes, [])

    async def test_read_state_reads_supported_switches_and_daylight_attribute(self):
        client = FakeClient(auto=1, motion=0, daylight=1)

        state = await lamp.read_state(client)

        self.assertIs(state.auto, True)
        self.assertIs(state.motion, False)
        self.assertIs(state.daylight, True)
        self.assertEqual(client.bus_writes, [b"\x80\x90\x13\x20"])

    async def test_operate_sets_and_confirms_native_modes(self):
        client = FakeClient(auto=0, motion=1, daylight=0)
        session = FakeSession(client)

        with (
            patch.object(
                lamp.BleakScanner,
                "find_device_by_filter",
                new=AsyncMock(return_value=SimpleNamespace(name=SERIAL)),
            ),
            patch("lamp.BleakClient", return_value=client),
            patch.object(lamp.DysonSession, "authenticate", new=AsyncMock(return_value=session)),
            patch("lamp.asyncio.sleep", new=AsyncMock()),
        ):
            state = await lamp.operate(self.lamp, auto=1, motion=0, daylight=1)

        self.assertIs(state.auto, True)
        self.assertIs(state.motion, False)
        self.assertIs(state.daylight, True)
        self.assertEqual(session.writes, [(AUTO, b"\x01"), (MOTION, b"\x00")])
        self.assertEqual(
            client.bus_writes,
            [b"\x80\x90\x13\x20", b"\x80\x93\x13\x20\x01\x00\x01", b"\x80\x90\x13\x20"],
        )
        self.assertTrue(session.closed)

    async def test_preset_uses_attribute_write_and_checks_success_ack(self):
        client = FakeClient()
        session = FakeSession(client)

        with (
            patch.object(
                lamp.BleakScanner,
                "find_device_by_filter",
                new=AsyncMock(return_value=SimpleNamespace(name=SERIAL)),
            ),
            patch("lamp.BleakClient", return_value=client),
            patch.object(lamp.DysonSession, "authenticate", new=AsyncMock(return_value=session)),
            patch("lamp.asyncio.sleep", new=AsyncMock()),
        ):
            await lamp.operate(self.lamp, preset=2)

        self.assertIn(b"\x80\x93\x1f\x20\x01\x00\x01", client.bus_writes)

    async def test_failed_preset_ack_is_reported_after_core_write(self):
        client = FakeClient(preset_ack=1)
        session = FakeSession(client)

        with (
            patch.object(
                lamp.BleakScanner,
                "find_device_by_filter",
                new=AsyncMock(return_value=SimpleNamespace(name=SERIAL)),
            ),
            patch("lamp.BleakClient", return_value=client),
            patch.object(lamp.DysonSession, "authenticate", new=AsyncMock(return_value=session)),
            patch("lamp.asyncio.sleep", new=AsyncMock()),
        ):
            with self.assertRaisesRegex(lamp.LampError, "模式未能确认"):
                await lamp.operate(self.lamp, preset=1, power=1)

        self.assertIn((CHAR_PRODUCT_ON, b"\x01"), session.writes)
        self.assertTrue(session.closed)

    async def test_invalid_mode_values_fail_before_discovery(self):
        scanner = AsyncMock()
        with patch.object(lamp.BleakScanner, "find_device_by_filter", new=scanner):
            for changes in ({"auto": 2}, {"motion": -1}, {"daylight": 2}, {"preset": 4}):
                with self.subTest(changes=changes):
                    with self.assertRaises(ValueError):
                        await lamp.operate(self.lamp, **changes)
        scanner.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
