import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import lamp
from lamp_protocol.const import (
    CHAR_BRIGHTNESS_LUMENS,
    CHAR_COLOUR_TEMP,
    CHAR_PRODUCT_ON,
    SERVICE_AUTH,
)
from lamp_protocol.dyson_ble import DysonAuthFailed


SERIAL = "ABC123456789"


class FakeClient:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.reads = []
        self.gatt_writes = []
        self.entered = False
        self.exited = False

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.exited = True

    async def read_gatt_char(self, uuid, *, use_cached=False):
        self.reads.append((uuid, use_cached))
        return self.values[uuid]

    async def write_gatt_char(self, uuid, data, *, response=False):
        self.gatt_writes.append((uuid, data, response))


class FakeSession:
    def __init__(self, client, *, apply_writes=True):
        self.client = client
        self.apply_writes = apply_writes
        self.writes = []
        self.closed = False

    async def write_char(self, uuid, data):
        self.writes.append((uuid, data))
        if self.apply_writes:
            self.client.values[uuid] = data

    async def close(self):
        self.closed = True


def initial_values(*, power=0, lumens=450, kelvin=4000):
    return {
        CHAR_PRODUCT_ON: power.to_bytes(1, "little"),
        CHAR_BRIGHTNESS_LUMENS: lumens.to_bytes(2, "little"),
        CHAR_COLOUR_TEMP: kelvin.to_bytes(2, "little"),
    }


class LampTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lamp = lamp.Lamp(SERIAL, b"ltk bytes", b"account bytes")

    async def test_find_matches_exact_serial_case_insensitively_and_requires_auth_service(self):
        exact = SimpleNamespace(name="abc123456789")
        prefix = SimpleNamespace(name="ABC123")
        wrong_service = SimpleNamespace(name=SERIAL)
        advertisements = {
            id(exact): SimpleNamespace(local_name=None, service_uuids=[SERVICE_AUTH]),
            id(prefix): SimpleNamespace(local_name=None, service_uuids=[SERVICE_AUTH]),
            id(wrong_service): SimpleNamespace(local_name=None, service_uuids=[]),
        }
        candidates = [exact, prefix, wrong_service]

        async def discover(predicate, *, timeout):
            self.assertEqual(timeout, 9)
            return next(
                (device for device in candidates if predicate(device, advertisements[id(device)])),
                None,
            )

        with patch.object(lamp.BleakScanner, "find_device_by_filter", new=discover):
            self.assertIs(await lamp.find(SERIAL), exact)

    async def test_find_raises_when_no_exact_authorized_device_matches(self):
        device = SimpleNamespace(name=f"{SERIAL}-extra")

        async def discover(predicate, *, timeout):
            self.assertFalse(
                predicate(device, SimpleNamespace(local_name=None, service_uuids=[SERVICE_AUTH]))
            )
            self.assertEqual(timeout, 9)
            return None

        with patch.object(lamp.BleakScanner, "find_device_by_filter", new=discover):
            with self.assertRaisesRegex(lamp.LampError, "未找到这盏灯"):
                await lamp.find(SERIAL)

    async def test_read_only_operation_reads_all_state_without_writing(self):
        client = FakeClient(initial_values(power=1, lumens=620, kelvin=5100))
        session = FakeSession(client)
        scanner = AsyncMock(return_value=SimpleNamespace(name=SERIAL))
        authenticate = AsyncMock(return_value=session)

        with (
            patch.object(lamp.BleakScanner, "find_device_by_filter", new=scanner),
            patch("lamp.BleakClient", return_value=client),
            patch.object(lamp.DysonSession, "authenticate", new=authenticate),
            patch("lamp.asyncio.sleep", new=AsyncMock()),
        ):
            state = await lamp.operate(self.lamp)

        self.assertEqual(state, lamp.State(power=True, lumens=620, kelvin=5100))
        self.assertEqual(
            client.reads,
            [
                (CHAR_PRODUCT_ON, False),
                (CHAR_BRIGHTNESS_LUMENS, False),
                (CHAR_COLOUR_TEMP, False),
            ],
        )
        self.assertEqual(session.writes, [])
        self.assertEqual(client.gatt_writes, [])
        self.assertTrue(session.closed)
        self.assertTrue(client.entered)
        self.assertTrue(client.exited)
        authenticate.assert_awaited_once_with(
            client, lamp.derive_aes_key(self.lamp.key), self.lamp.account
        )

    async def test_changes_are_encoded_little_endian_at_supported_endpoints(self):
        client = FakeClient(initial_values())
        session = FakeSession(client)
        device = SimpleNamespace(name=SERIAL)

        async def discover(predicate, *, timeout):
            self.assertTrue(
                predicate(
                    device, SimpleNamespace(local_name=SERIAL.lower(), service_uuids=[SERVICE_AUTH])
                )
            )
            return device

        with (
            patch.object(lamp.BleakScanner, "find_device_by_filter", new=discover),
            patch("lamp.BleakClient", return_value=client),
            patch.object(lamp.DysonSession, "authenticate", new=AsyncMock(return_value=session)),
            patch("lamp.asyncio.sleep", new=AsyncMock()),
        ):
            state = await lamp.operate(self.lamp, power=1, lumens=1000, kelvin=2700)

        self.assertEqual(
            session.writes,
            [
                (CHAR_PRODUCT_ON, b"\x01"),
                (CHAR_BRIGHTNESS_LUMENS, b"\xe8\x03"),
                (CHAR_COLOUR_TEMP, b"\x8c\x0a"),
            ],
        )
        self.assertEqual(state, lamp.State(power=True, lumens=1000, kelvin=2700))
        self.assertTrue(session.closed)

    async def test_invalid_names_and_out_of_range_values_fail_before_discovery(self):
        scanner = AsyncMock()
        invalid = [
            {"unknown": 1},
            {"power": -1},
            {"power": 2},
            {"lumens": 99},
            {"lumens": 1001},
            {"lumens": 100.5},
            {"kelvin": 2699},
            {"kelvin": 6501},
        ]

        with patch.object(lamp.BleakScanner, "find_device_by_filter", new=scanner):
            for changes in invalid:
                with self.subTest(changes=changes):
                    with self.assertRaises(ValueError):
                        await lamp.operate(self.lamp, **changes)

        scanner.assert_not_awaited()

    async def test_authentication_failure_is_reported_and_client_closes(self):
        client = FakeClient(initial_values())

        with (
            patch.object(
                lamp.BleakScanner,
                "find_device_by_filter",
                new=AsyncMock(return_value=SimpleNamespace(name=SERIAL)),
            ),
            patch("lamp.BleakClient", return_value=client),
            patch.object(
                lamp.DysonSession,
                "authenticate",
                new=AsyncMock(side_effect=DysonAuthFailed("rejected")),
            ),
        ):
            with self.assertRaisesRegex(lamp.LampError, "蓝牙验证失败"):
                await lamp.operate(self.lamp)

        self.assertTrue(client.entered)
        self.assertTrue(client.exited)
        self.assertEqual(client.reads, [])

    async def test_power_readback_mismatch_raises_and_closes_session(self):
        client = FakeClient(initial_values(power=0))
        session = FakeSession(client, apply_writes=False)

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
            with self.assertRaisesRegex(lamp.LampError, "开关状态未改变"):
                await lamp.operate(self.lamp, power=1)

        self.assertEqual(session.writes, [(CHAR_PRODUCT_ON, b"\x01")])
        self.assertTrue(session.closed)

    async def test_incompatible_readback_is_reported_and_closes_session(self):
        client = FakeClient(initial_values(power=0))
        session = FakeSession(client)
        reads = 0
        original_read = client.read_gatt_char

        async def malformed_second_power_read(uuid, *, use_cached=False):
            nonlocal reads
            if uuid == CHAR_PRODUCT_ON:
                reads += 1
                if reads == 2:
                    client.reads.append((uuid, use_cached))
                    return b"\x01\x00"
            return await original_read(uuid, use_cached=use_cached)

        client.read_gatt_char = malformed_second_power_read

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
            with self.assertRaisesRegex(lamp.LampError, "不兼容的数据"):
                await lamp.operate(self.lamp, lumens=500)

        self.assertEqual(session.writes, [(CHAR_BRIGHTNESS_LUMENS, b"\xf4\x01")])
        self.assertTrue(session.closed)


if __name__ == "__main__":
    unittest.main()
