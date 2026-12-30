import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import httpx

import dyson_cloud
from dyson_cloud import CloudError


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


class FakeSession:
    def __init__(self):
        self.requests = []

    def get(self, url, *, headers, timeout):
        self.requests.append((url, headers, timeout))
        return FakeResponse({"ltk": "00112233445566778899aabbccddeeff"})


class FakeClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.session = FakeSession()
        self.calls = []
        self.closed = False
        self.devices = []
        self.login_info = SimpleNamespace(account=UUID("12345678-1234-5678-1234-567812345678"))
        self.login_error = None

    def provision(self):
        self.calls.append("provision")

    def get_user_status(self):
        self.calls.append("get_user_status")

    def begin_login(self):
        self.calls.append("begin_login")
        return SimpleNamespace(challenge_id="challenge-id")

    def complete_login(self, challenge_id, otp, *, email, password):
        self.calls.append(("complete_login", challenge_id, otp, email, password))
        if self.login_error:
            raise self.login_error
        return self.login_info

    def get_devices(self):
        self.calls.append("get_devices")
        return self.devices

    def close(self):
        self.closed = True


def make_device(serial, *, category="light", connection="lecOnly", kind="552"):
    return SimpleNamespace(
        category=SimpleNamespace(value=category),
        connection_category=SimpleNamespace(value=connection),
        type=kind,
        serial_number=serial,
    )


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(dyson_cloud, "_API_AUTH_CODE", ""))

    def test_real_client_carries_account_session_to_lamp_without_app_code(self):
        requests = []

        def respond(request):
            requests.append(request)
            if request.method == "POST":
                return httpx.Response(200, json={
                    "account": "12345678-1234-5678-1234-567812345678",
                    "token": "example-token",
                    "tokenType": "Bearer",
                })
            return httpx.Response(200, json={"ltk": "01" * 16})

        client = dyson_cloud.DysonClient(email="test@example.invalid", country="GB")
        client.session.close()
        client.session = httpx.Client(transport=httpx.MockTransport(respond))
        self.addCleanup(client.close)
        client._provisioned = True
        challenge = dyson_cloud.LoginChallenge(client, "example", "test@example.invalid", "GB")
        with patch.object(client, "get_devices", return_value=[make_device("DEMO")]):
            lamps = dyson_cloud.finish(challenge, "example", "000000")
        self.assertEqual(len(lamps), 1)
        self.assertEqual([r.method for r in requests], ["POST", "GET"])
        self.assertEqual(requests[1].url.path, "/v1/lec/DEMO/ltk")
        self.assertEqual(requests[1].headers["Authorization"], "Bearer example-token")
        for request in requests:
            self.assertNotIn("X-Dyson-ApiAuthCode", request.headers)
        self.assertTrue(client.session.is_closed)

    def test_legacy_configuration_is_optional_and_only_sent_to_lamp_endpoint(self):
        fake = FakeClient()
        fake.devices = [make_device("DEMO")]
        with patch.object(dyson_cloud, "_API_AUTH_CODE", "demo-only"), patch.object(
            dyson_cloud, "DysonClient", return_value=fake
        ):
            challenge = dyson_cloud.begin("test@example.invalid", "US")
            self.assertNotIn("demo-only", repr(challenge))
            self.assertNotIn("demo-only", str(fake.kwargs))
            dyson_cloud.finish(challenge, "example", "000000")
            self.assertEqual(fake.session.requests[0][1], {"X-Dyson-ApiAuthCode": "demo-only"})

    def test_pairing_denied_does_not_blame_password_or_ask_for_app_code(self):
        for status in (401, 403):
            fake = FakeClient()
            fake.devices = [make_device("DEMO")]
            error = RuntimeError("private device details")
            error.response = SimpleNamespace(status_code=status)
            with patch.object(dyson_cloud, "DysonClient", return_value=fake):
                challenge = dyson_cloud.begin("test@example.invalid", "GB")
            with patch.object(fake.session, "get", side_effect=error) as request:
                with self.assertRaisesRegex(CloudError, f"账号登录成功.*蓝牙权限.*{status}") as raised:
                    dyson_cloud.finish(challenge, "example", "000000")
                request.assert_called_once()
            self.assertNotIn("private", str(raised.exception))
            self.assertNotIn("密码", str(raised.exception))
            self.assertTrue(fake.closed)

    def test_begin_normalizes_gb_and_uses_two_step_challenge(self):
        fake = FakeClient()
        constructor_args = {}

        def make_client(**kwargs):
            constructor_args.update(kwargs)
            return fake

        with patch.object(dyson_cloud, "DysonClient", side_effect=make_client):
            challenge = dyson_cloud.begin(" user@example.com ", "gb")

        self.assertEqual(constructor_args["country"], "GB")
        self.assertEqual(constructor_args["culture"], "en-GB")
        self.assertEqual(fake.calls, ["provision", "get_user_status", "begin_login"])
        self.assertEqual(challenge._challenge_id, "challenge-id")
        self.assertNotIn("user@example.com", repr(challenge))

        dyson_cloud.cancel(challenge)
        self.assertTrue(fake.closed)

    def test_finish_returns_only_lec_lamps_and_account_uuid(self):
        fake = FakeClient()
        fake.devices = [
            make_device("E5R-GB-0000001"),
            make_device("wifi-light", connection="wifiOnly"),
            make_device("other-lec", kind="not-552"),
        ]
        with patch.object(dyson_cloud, "DysonClient", return_value=fake):
            challenge = dyson_cloud.begin("user@example.com", "GB")

        result = dyson_cloud.finish(challenge, "local-test-password", " 123456 ")

        self.assertEqual(
            result,
            [
                (
                    "E5R-GB-0000001",
                    bytes.fromhex("00112233445566778899aabbccddeeff"),
                    UUID("12345678-1234-5678-1234-567812345678").bytes,
                )
            ],
        )
        self.assertEqual(
            fake.calls[-2:],
            [
                (
                    "complete_login",
                    "challenge-id",
                    "123456",
                    "user@example.com",
                    "local-test-password",
                ),
                "get_devices",
            ],
        )
        self.assertEqual(
            fake.session.requests,
            [
                (
                    "https://appapi.cp.dyson.com/v1/lec/E5R-GB-0000001/ltk",
                    {},
                    dyson_cloud._REQUEST_TIMEOUT,
                )
            ],
        )
        self.assertTrue(fake.closed)

        with self.assertRaises(CloudError):
            dyson_cloud.finish(challenge, "local-test-password", "123456")

    def test_finish_sanitizes_login_errors_and_closes_session(self):
        fake = FakeClient()
        fake.login_error = RuntimeError("private OTP and password details")
        with patch.object(dyson_cloud, "DysonClient", return_value=fake):
            challenge = dyson_cloud.begin("user@example.com", "GB")

        with self.assertRaises(CloudError) as caught:
            dyson_cloud.finish(challenge, "local-test-password", "123456")

        self.assertNotIn("private OTP", str(caught.exception))
        self.assertTrue(fake.closed)

    def test_cancel_is_safe_to_repeat(self):
        fake = FakeClient()
        with patch.object(dyson_cloud, "DysonClient", return_value=fake):
            challenge = dyson_cloud.begin("user@example.com", "GB")

        dyson_cloud.cancel(challenge)
        dyson_cloud.cancel(challenge)

        self.assertTrue(fake.closed)

    def test_verification_reports_stage_without_disclosing_details(self):
        client = FakeClient()
        error = RuntimeError("private message")
        error.response = SimpleNamespace(status_code=401)
        client.login_error = error
        with patch.object(dyson_cloud, "DysonClient", return_value=client):
            challenge = dyson_cloud.begin("test@example.invalid", "GB")
        with self.assertRaisesRegex(CloudError, "账号验证失败.*401") as raised:
            dyson_cloud.finish(challenge, "example", "123456")
        self.assertNotIn("private", str(raised.exception))
        self.assertNotIn("get_devices", client.calls)

    def test_manifest_failure_does_not_blame_password(self):
        client = FakeClient()
        with patch.object(dyson_cloud, "DysonClient", return_value=client):
            challenge = dyson_cloud.begin("test@example.invalid", "GB")
        with patch.object(client, "get_devices", side_effect=RuntimeError("private message")):
            with self.assertRaisesRegex(CloudError, "设备列表") as raised:
                dyson_cloud.finish(challenge, "example", "123456")
        self.assertNotIn("密码", str(raised.exception))
        self.assertNotIn("private", str(raised.exception))
