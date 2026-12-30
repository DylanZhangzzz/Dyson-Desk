"""One BLE connection per panel, owned entirely by its asyncio thread."""

import asyncio
from contextlib import AsyncExitStack, suppress
from dataclasses import replace

import lamp
from lamp_protocol.const import CHAR_AUTH
from ui_language import tr

IDLE_SECONDS = 30
POLL_SECONDS = 4
BEACON_SECONDS = 6


class Controller:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._expiry = None
        self._stack = AsyncExitStack()
        self._light = self._session = self._client = self._state = None
        self.pinned = False
        self.on_power = None
        self._subscribed = False
        self._watch = self._recorder = None
        self.on_sample = None
        self._power_revision = 0
        self._latest_power = None

    async def monitor(self, light, recorder):
        if self._watch is not None:
            return
        self._disarm()
        self.pinned = True
        self._recorder = recorder
        self._watch = asyncio.create_task(self._poll(light))

    async def _poll(self, light):
        delay = POLL_SECONDS
        if self._lock.locked():
            await asyncio.sleep(POLL_SECONDS)
        while True:
            try:
                state = await self.execute(light)
                if self.on_sample:
                    self.on_sample(state)
                delay = POLL_SECONDS
            except Exception:
                delay = min(60, max(8 * POLL_SECONDS, delay * 2))
                if delay >= BEACON_SECONDS and self._recorder:
                    await self._beacons(light, delay)
                    continue
            await asyncio.sleep(delay)

    async def _beacons(self, light, delay):
        """Track only this lamp's advertisements while the GATT link is down."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + delay
        levels = []

        def seen(device, adv):
            if (adv.local_name or device.name or "").upper() == light.serial.upper():
                levels.append(adv.rssi)

        try:
            async with lamp.BleakScanner(seen):
                while deadline - loop.time() > 0:
                    await asyncio.sleep(min(BEACON_SECONDS, deadline - loop.time()))
                    if self._client and self._session and self._client.is_connected:
                        return
                    if self._recorder:
                        self._recorder.beacon(len(levels), max(levels, default=None))
                    levels.clear()
        except Exception:
            if self._recorder and not self._session:
                self._recorder.gap("无法扫描蓝牙广播")
            await asyncio.sleep(max(0, deadline - loop.time()))

    def _lost(self, client):
        if self._recorder and self._client is client:
            self._recorder.gap("蓝牙连接断开")

    def _disarm(self):
        if self._expiry is not None:
            self._expiry.cancel()
            self._expiry = None

    async def _expire(self):
        await asyncio.sleep(IDLE_SECONDS)
        async with self._lock:
            if self._expiry is asyncio.current_task():
                self._expiry = None
                await self._disconnect()

    async def _disconnect(self):
        self._subscribed = False
        self._client = self._session = self._state = None
        stack, self._stack = self._stack, AsyncExitStack()
        with suppress(Exception):
            async with asyncio.timeout(4):
                await stack.aclose()

    async def close(self):
        if self._watch:
            task, self._watch = self._watch, None
            self._recorder.stop()
            self._recorder = None
            self.pinned = False
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        async with self._lock:
            self._disarm()
            await self._disconnect()
            self._light = None

    async def _open(self, light):
        if self._light == light and self._client and self._client.is_connected:
            return
        if self._client:
            self._lost(self._client)
        await self._disconnect()
        self._light = light
        # Windows sometimes returns an incomplete service table after disconnect.
        # Rediscover once before authentication. Never retry an issued command.
        for attempt in range(2):
            device = await lamp.find(light.serial)
            if self._recorder:
                self._recorder.discovered()
            try:
                options = {"winrt": {"use_cached_services": False}} if attempt else {}
                self._client = await self._stack.enter_async_context(
                    lamp.BleakClient(device, timeout=7, disconnected_callback=self._lost, **options)
                )
                if not lamp._has_characteristic(self._client, CHAR_AUTH):
                    raise lamp.BleakError("missing authentication service")
                break
            except (lamp.BleakError, TimeoutError, OSError) as error:
                await self._disconnect()
                if attempt or getattr(error, "code", None) == 0x11:
                    raise
                await asyncio.sleep(0.25)
        self._session = await lamp.DysonSession.authenticate(
            self._client, lamp.derive_aes_key(light.key), light.account
        )
        self._stack.push_async_callback(self._session.close)

    async def _observe_power(self):
        if self._subscribed or self.on_power is None:
            return
        client = self._client

        def changed(_sender, data):
            if client is self._client and data in (b"\x00", b"\x01"):
                self._power_revision += 1
                self._latest_power = bool(data[0])
                if self._recorder:
                    self._recorder.power(self._latest_power)
                self.on_power(self._latest_power)

        with suppress(lamp.BleakError, TimeoutError, OSError):
            async with asyncio.timeout(1.5):
                await client.start_notify(lamp.CHAR_PRODUCT_ON, changed)
                self._subscribed = True

    async def _power(self, target):
        await self._session.write_char(lamp.CHAR_PRODUCT_ON, bytes([target]))
        # No retries of the write. A short additional read allows firmware settling.
        if self._state is None:
            state = await lamp.read_state(self._client)
            if state.power == target:
                return state
        else:
            state = self._state
        for delay in (0, 0.12, 0.25):
            if delay:
                await asyncio.sleep(delay)
            value = await self._client.read_gatt_char(lamp.CHAR_PRODUCT_ON, use_cached=False)
            if value == bytes([target]):
                return replace(state, power=bool(target))
        raise lamp.LampError(
            tr("开关状态未改变，请刷新确认。", "The power state did not change. Refresh to confirm.")
        )

    async def _request(self, light, changes, source="面板"):
        async with self._lock:
            self._disarm()
            try:
                async with asyncio.timeout(32):
                    await self._open(light)
                    await self._observe_power()
                    if changes is None:
                        return
                    if self._recorder and "power" in changes:
                        self._recorder.command(source, changes["power"])
                    revision = self._power_revision
                    if not changes:
                        self._state = await lamp.read_state(self._client)
                    elif changes.keys() == {"power"}:
                        self._state = await self._power(changes["power"])
                    else:
                        self._state = await lamp.apply_changes(self._client, self._session, changes)
                    # Power is read first. Do not overwrite a newer notification
                    # received while fetching the remaining state fields.
                    if not changes and revision != self._power_revision:
                        self._state = replace(self._state, power=self._latest_power)
                    if self._recorder:
                        if changes.keys() == {"power"}:
                            self._recorder.power(self._state.power)
                        elif self._recorder.sample(self._state) and self.on_power:
                            self.on_power(self._state.power)
                    return self._state
            except BaseException as error:
                if self._recorder:
                    reason = type(error).__name__
                    if getattr(error, "code", None) == 0x11:
                        reason = "GATT 0x11 · 蓝牙资源不足"
                    self._recorder.gap(reason)
                await self._disconnect()
                raise
            finally:
                if self._session and not self.pinned:
                    self._expiry = asyncio.create_task(self._expire())

    async def prepare(self, light):
        # Opportunistic only. Visible commands give their own actionable errors.
        with suppress(lamp.LampError, lamp.DysonAuthFailed, lamp.BleakError, TimeoutError, OSError):
            await self._request(light, None)
            return True
        return False

    async def output(self, light):
        # Refresh a ramping light's brightness without holding up power confirmation.
        async with self._lock:
            if self._light != light or not self._session or not self._state or not self._state.power:
                return None
            async with asyncio.timeout(1.5):
                data = await self._client.read_gatt_char(lamp.CHAR_BRIGHTNESS_LUMENS, use_cached=False)
            if len(data) == 2:
                self._state = replace(self._state, lumens=int.from_bytes(data, "little"))
                return self._state

    async def set_pinned(self, light, enabled):
        self.pinned = enabled
        if enabled:
            return await self.prepare(light)
        await self.close()
        return False

    async def execute(self, light, *, source="面板", **changes):
        lamp.validate(changes)
        try:
            return await self._request(light, changes, source)
        except lamp.DysonAuthFailed:
            raise lamp.LampError(
                tr(
                    "蓝牙验证失败。请退出手机 MyDyson 后刷新。",
                    "Bluetooth authentication failed. Quit MyDyson on your phone, then refresh.",
                )
            ) from None
        except (TimeoutError, lamp.BleakError, OSError):
            raise lamp.LampError(
                tr(
                    "蓝牙连接中断。请退出手机 MyDyson 后点“刷新”确认灯光状态。",
                    "The Bluetooth connection was interrupted. Quit MyDyson on your phone, then click Refresh to confirm the lamp state.",
                )
            ) from None
