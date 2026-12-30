import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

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
        self.enterContext(patch.object(dyson_cloud, "_API_AUTH_CODE", "mock-app-code"))

    def test_no_app_code_never_starts_login(self):
        with patch.object(dyson_cloud, "_API_AUTH_CODE", ""), patch.object(dyson_cloud, "DysonClient") as constructor:
            with self.assertRaisesRegex(CloudError, "DESK_LIGHT_API_AUTH_CODE"):
                dyson_cloud.begin("test@example.invalid", "GB")
            constructor.assert_not_called()

    def test_interactive_app_code_is_scoped_to_one_login(self):
        fake = FakeClient()
        fake.devices = [make_device("DEMO")]
        with patch.object(dyson_cloud, "_API_AUTH_CODE", ""), patch.object(
            dyson_cloud, "DysonClient", return_value=fake
        ):
            challenge = dyson_cloud.begin("test@example.invalid", "US", app_code="demo-only")
            self.assertNotIn("demo-only", repr(challenge))
            dyson_cloud.finish(challenge, "example", "000000")
            self.assertEqual(fake.session.requests[0][1]["X-Dyson-ApiAuthCode"], "demo-only")
            self.assertFalse(challenge._app_code)
            self.assertFalse(dyson_cloud.app_code_configured())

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
                    {"X-Dyson-ApiAuthCode": "mock-app-code"},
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
