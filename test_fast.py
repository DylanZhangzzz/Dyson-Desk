import asyncio
import json
import tempfile
from pathlib import Path
import monitor
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import fast_ble
import lamp
from lamp_protocol.const import CHAR_PRODUCT_ON


SERIAL = "ABC123456789"
DEVICE = SimpleNamespace(name=SERIAL)
INITIAL_STATE = lamp.State(power=True, lumens=620, kelvin=5100)


class FakeServices:
    def get_characteristic(self, _uuid):
        return object()


class FakeClient:
    def __init__(self, device, *, events, values=None):
        self.device = device
        self.events = events
        self.values = dict(values or {CHAR_PRODUCT_ON: b"\x00"})
        self.services = FakeServices()
        self.is_connected = False
        self.entered = False
        self.exited = False
        self.reads = []

    async def __aenter__(self):
        self.events.append(("enter", self))
        self.entered = True
        self.is_connected = True
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.events.append(("exit", self))
        self.exited = True
        self.is_connected = False

    async def read_gatt_char(self, uuid, *, use_cached=False):
        self.events.append(("read", uuid, use_cached))
        self.reads.append((uuid, use_cached))
        return self.values[uuid]


class FakeSession:
    def __init__(self, client, events):
        self.client = client
        self.events = events
        self.writes = []
        self.closed = False
        self.next_write_error = None

    async def write_char(self, uuid, data):
        self.events.append(("write", uuid, data))
        self.writes.append((uuid, data))
        if self.next_write_error is not None:
            error = self.next_write_error
            self.next_write_error = None
            raise error
        self.client.values[uuid] = data

    async def close(self):
        self.events.append(("session-close", self))
        self.closed = True


class FastBleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lamp = lamp.Lamp(SERIAL, b"ltk bytes", b"account bytes")
        self.events = []
        self.clients = []
        self.sessions = []
        self.controller = fast_ble.Controller()

    async def asyncTearDown(self):
        await self.controller.close()

    def client_factory(self, device, **_kwargs):
        client = FakeClient(device, events=self.events)
        self.clients.append(client)
        return client

    async def authenticate(self, client, _aes_key, _account):
        self.events.append(("authenticate", client))
        session = FakeSession(client, self.events)
        self.sessions.append(session)
        return session

    def dependencies(self, read_state=None):
        find = AsyncMock(return_value=DEVICE)
        authenticate = AsyncMock(side_effect=self.authenticate)
        read_state = read_state or AsyncMock(side_effect=self._record_full_state)
        return (
            patch.object(fast_ble.lamp, "find", new=find),
            patch.object(fast_ble.lamp, "BleakClient", side_effect=self.client_factory),
            patch.object(fast_ble.lamp.DysonSession, "authenticate", new=authenticate),
            patch.object(fast_ble.lamp, "read_state", new=read_state),
            find,
            authenticate,
            read_state,
        )

    async def test_cold_power_execute_writes_before_first_full_state_read(self):
        (find_patch, client_patch, auth_patch, state_patch, find, authenticate, read_state) = (
            self.dependencies()
        )
        with find_patch, client_patch, auth_patch, state_patch:
            result = await self.controller.execute(self.lamp, power=1)

        self.assertEqual(result, INITIAL_STATE)
        self.assertEqual(find.await_count, 1)
        self.assertEqual(authenticate.await_count, 1)
        read_state.assert_awaited_once_with(self.clients[0])
        self.assertEqual(
            [event[0] for event in self.events],
            ["enter", "authenticate", "write", "full-state"],
        )
        self.assertEqual(self.events[2][1:], (CHAR_PRODUCT_ON, b"\x01"))
        self.assertEqual(self.clients[0].reads, [])

    async def test_prepare_and_click_share_one_connection_when_overlapping(self):
        auth_started = asyncio.Event()
        finish_auth = asyncio.Event()

        async def delayed_authenticate(client, _aes_key, _account):
            self.events.append(("authenticate", client))
            auth_started.set()
            await finish_auth.wait()
            session = FakeSession(client, self.events)
            self.sessions.append(session)
            return session

        find = AsyncMock(return_value=DEVICE)
        authenticate = AsyncMock(side_effect=delayed_authenticate)
        read_state = AsyncMock(side_effect=self._record_full_state)
        with (
            patch.object(fast_ble.lamp, "find", new=find),
            patch.object(fast_ble.lamp, "BleakClient", side_effect=self.client_factory),
            patch.object(fast_ble.lamp.DysonSession, "authenticate", new=authenticate),
            patch.object(fast_ble.lamp, "read_state", new=read_state),
        ):
            prepare_task = asyncio.create_task(self.controller.prepare(self.lamp))
            await auth_started.wait()
            click_task = asyncio.create_task(self.controller.execute(self.lamp, power=1))
            # Give the click task a turn while authentication still owns the cold setup.
            await asyncio.sleep(0)
            finish_auth.set()
            await asyncio.gather(prepare_task, click_task)

        self.assertEqual(find.await_count, 1)
        self.assertEqual(authenticate.await_count, 1)
        self.assertEqual(len(self.clients), 1)
        read_state.assert_awaited_once_with(self.clients[0])
        self.assertEqual(
            [event[0] for event in self.events],
            ["enter", "authenticate", "write", "full-state"],
        )

    async def test_warm_power_execute_verifies_only_power_characteristic(self):
        read_state = AsyncMock(side_effect=self._record_full_state)
        (find_patch, client_patch, auth_patch, state_patch, find, authenticate, _) = (
            self.dependencies(read_state=read_state)
        )
        with find_patch, client_patch, auth_patch, state_patch:
            await self.controller.execute(self.lamp, power=1)
            read_state.reset_mock()
            self.clients[0].reads.clear()
            self.events.clear()

            result = await self.controller.execute(self.lamp, power=0)

        self.assertEqual(result, lamp.State(power=False, lumens=620, kelvin=5100))
        self.assertEqual(find.await_count, 1)
        self.assertEqual(authenticate.await_count, 1)
        read_state.assert_not_awaited()
        self.assertEqual(self.clients[0].reads, [(CHAR_PRODUCT_ON, False)])
        self.assertEqual(
            [event[0] for event in self.events],
            ["write", "read"],
        )
        self.assertEqual(self.events[0][1:], (CHAR_PRODUCT_ON, b"\x00"))
        self.assertEqual(self.events[1][1:], (CHAR_PRODUCT_ON, False))

    async def test_idle_timeout_closes_cached_session(self):
        (find_patch, client_patch, auth_patch, state_patch, _, _, _) = self.dependencies()
        with (
            patch.object(fast_ble, "IDLE_SECONDS", 0.02),
            find_patch,
            client_patch,
            auth_patch,
            state_patch,
        ):
            await self.controller.prepare(self.lamp)
            await asyncio.sleep(0.08)

        self.assertEqual(len(self.clients), 1)
        self.assertTrue(self.sessions[0].closed)
        self.assertTrue(self.clients[0].exited)

    async def test_hardware_write_failure_invalidates_session_without_replay(self):
        read_state = AsyncMock(side_effect=self._record_full_state)
        (find_patch, client_patch, auth_patch, state_patch, find, authenticate, _) = (
            self.dependencies(read_state=read_state)
        )
        with find_patch, client_patch, auth_patch, state_patch:
            await self.controller.execute(self.lamp, power=1)
            self.sessions[0].next_write_error = OSError("link dropped")

            with self.assertRaises(lamp.LampError):
                await self.controller.execute(self.lamp, power=0)

            # The failed command is not replayed on an automatic reconnect.
            self.assertEqual(find.await_count, 1)
            self.assertEqual(authenticate.await_count, 1)
            self.assertEqual(
                self.sessions[0].writes, [(CHAR_PRODUCT_ON, b"\x01"), (CHAR_PRODUCT_ON, b"\x00")]
            )
            self.assertTrue(self.sessions[0].closed)
            self.assertTrue(self.clients[0].exited)

            # A later user command may establish a new session after invalidation.
            await self.controller.execute(self.lamp, power=0)

        self.assertEqual(find.await_count, 2)
        self.assertEqual(authenticate.await_count, 2)
        self.assertEqual(len(self.clients), 2)

    async def _record_full_state(self, client):
        self.events.append(("full-state", client))
        return INITIAL_STATE

    async def test_monitor_recovers_without_writing_or_repeating_alerts(self):
        alerts = []
        reads = 0
        complete = asyncio.Event()

        async def poll(_):
            nonlocal reads
            reads += 1
            if reads == 2:
                raise OSError("disconnected")
            if reads >= 4:
                complete.set()
            return lamp.State(reads == 1, 320, 3200, True, False, False)

        deps = self.dependencies(AsyncMock(side_effect=poll))
        with (
            tempfile.TemporaryDirectory() as tmp,
            deps[0],
            deps[1],
            deps[2],
            deps[3],
            patch.object(fast_ble, "POLL_SECONDS", 0.01),
        ):
            tracker = monitor.Recorder(Path(tmp), alerts.append)
            await self.controller.monitor(self.lamp, tracker)
            await asyncio.wait_for(complete.wait(), timeout=2)
            await self.controller.close()
            self.assertEqual(len(alerts), 1)
            self.assertIn("中断", alerts[0])
            self.assertEqual(len(self.sessions), 2)
            self.assertTrue(all(s.closed and not s.writes for s in self.sessions))
            self.assertIsNone(self.controller._watch)
            self.assertFalse(self.controller.pinned)

    async def test_notification_during_read_overrides_old_power(self):
        alerts = []
        updates = []
        self.controller.on_power = updates.append

        async def subscribe(client, uuid, callback):
            client.callback = callback

        async def during_read(client):
            client.callback(None, b"\x00")
            return INITIAL_STATE

        deps = self.dependencies(AsyncMock(side_effect=during_read))
        with (
            tempfile.TemporaryDirectory() as tmp,
            deps[0],
            deps[1],
            deps[2],
            deps[3],
            patch.object(FakeClient, "start_notify", subscribe, create=True),
        ):
            tracker = monitor.Recorder(Path(tmp), alerts.append)
            tracker.sample(INITIAL_STATE)
            self.controller._recorder = tracker
            result = await self.controller.execute(self.lamp)
            self.assertFalse(result.power)
            self.assertEqual(updates, [False])
            self.assertEqual(len(alerts), 1)

    async def test_fallback_only_stores_matched_signal_without_inferring_power(self):
        class Scanner:
            def __init__(self, callback):
                self.callback = callback

            async def __aenter__(self):
                for name, strength in [("other", -15), (SERIAL, -58), (SERIAL, -50)]:
                    self.callback(DEVICE, SimpleNamespace(local_name=name, rssi=strength))

            async def __aexit__(self, *exc):
                pass

        alerts = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(lamp, "BleakScanner", Scanner):
            tracker = monitor.Recorder(Path(tmp), alerts.append)
            tracker.sample(INITIAL_STATE)
            tracker.gap("no connection")
            self.controller._recorder = tracker
            await self.controller._beacons(self.lamp, 0.02)
            log = (Path(tmp) / "events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn(SERIAL, log)
            # The Windows event loop may wake just before the deadline, producing
            # a second, empty scan interval. Check all intervals, not the last one.
            events = [json.loads(line) for line in log.splitlines()]
            scans = [event for event in events if event["event"] == "beacon"]
            self.assertEqual(sum(scan["count"] for scan in scans), 2)
            self.assertEqual([scan["rssi"] for scan in scans if scan["count"]], [-50])
            for scan in scans:
                self.assertNotIn("power", scan)
            self.assertTrue(tracker.interrupted)
            self.assertFalse(alerts)


if __name__ == "__main__":
    unittest.main()
