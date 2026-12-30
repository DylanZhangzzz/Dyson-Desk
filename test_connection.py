"""Regression: a fresh login must never set the CD06 clock or touch its power."""

import unittest
from unittest.mock import AsyncMock, patch
from lamp_protocol import dyson_ble as ble
from lamp_protocol.const import MSG_AUTH_COMPLETE


class ConnectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_authentication_writes_only_to_auth_characteristic(self):
        client = AsyncMock()
        session = ble.DysonSession(client, b"a" * 16, b"b" * 16)
        # Use a deterministic synthetic peer for the complete handshake.
        session._inbound.put_nowait(ble.InboundMessage(ble.MSG_IDENTITY_RESPONSE, b""))
        session._inbound.put_nowait(
            ble.InboundMessage(
                ble.MSG_PAYLOAD_B,
                b"\0\0" + ble._encrypt_blob(session.aes_key, b"N" * 16 + b"B" * 16),
            )
        )
        session._inbound.put_nowait(ble.InboundMessage(MSG_AUTH_COMPLETE, b""))
        with patch.object(ble.secrets, "token_bytes", side_effect=lambda n: b"N" * n):
            await session._authenticate()
        writes = client.write_gatt_char.await_args_list
        self.assertTrue(writes)
        self.assertEqual({call.args[0] for call in writes}, {ble.CHAR_AUTH})
