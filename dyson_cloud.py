"""In-memory Dyson cloud login helpers for registered Lightcycle lamps."""

from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator
from urllib.parse import quote
from uuid import UUID

from libdyson_rest import DysonClient

from ui_language import tr

_REQUEST_TIMEOUT = 20
_API_AUTH_CODE = os.environ.get("DESK_LIGHT_API_AUTH_CODE", "").strip()
_GLOBAL_API = "https://appapi.cp.dyson.com"
_CHINA_API = "https://appapi.cp.dyson.cn"


class CloudError(RuntimeError):
    """Sanitized cloud login error safe to show in the desktop UI."""


@dataclass(slots=True)
class LoginChallenge:
    """Short-lived login state with all fields omitted from its repr."""

    _client: DysonClient = field(repr=False)
    _challenge_id: str = field(repr=False)
    _email: str = field(repr=False)
    _country: str = field(repr=False)
    _app_code: str = field(repr=False)
    _used: bool = field(default=False, repr=False)


def app_code_configured() -> bool:
    return bool(_API_AUTH_CODE)


def begin(email: str, country: str, *, app_code: str = "") -> LoginChallenge:
    """Start a Dyson email OTP login and return its in-memory challenge."""
    if not isinstance(email, str) or not email.strip():
        raise ValueError(tr("请输入有效的 Dyson 账户邮箱。", "Enter a valid Dyson account email."))
    if not isinstance(country, str):
        raise ValueError(
            tr(
                "国家/地区代码需为两位字母（例如 GB）。",
                "The country or region code must be two letters (for example, GB).",
            )
        )

    code = app_code.strip() or _API_AUTH_CODE
    if not code or not code.isascii() or not code.isprintable() or any(c.isspace() for c in code):
        raise CloudError(
            tr(
                "需要应用授权码（DESK_LIGHT_API_AUTH_CODE）。请勿输入密码或邮件验证码。",
                "Enter your app authorization code (DESK_LIGHT_API_AUTH_CODE). Never use your password or email verification code here.",
            )
        )
    normalized_country = country.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", normalized_country):
        raise ValueError(
            tr(
                "国家/地区代码需为两位字母（例如 GB）。",
                "The country or region code must be two letters (for example, GB).",
            )
        )

    normalized_email = email.strip()
    culture = (
        "zh-CN" if normalized_country == "CN" else ("en-GB" if normalized_country == "GB" else "en-US")
    )
    try:
        client = DysonClient(
            email=normalized_email,
            country=normalized_country,
            culture=culture,
            timeout=_REQUEST_TIMEOUT,
        )
    except Exception:
        raise CloudError(
            tr(
                "无法初始化 Dyson 云端登录，请检查依赖和地区设置。",
                "Could not initialize Dyson cloud login. Check the dependencies and region settings.",
            )
        ) from None

    try:
        with _quiet_client_logs():
            client.provision()
            client.get_user_status()
            remote_challenge = client.begin_login()
        return LoginChallenge(
            _client=client,
            _challenge_id=str(remote_challenge.challenge_id),
            _email=normalized_email,
            _country=normalized_country,
            _app_code=code,
        )
    except Exception:
        _close(client)
        raise CloudError(
            tr(
                "无法开始 Dyson 登录，请检查网络和国家/地区设置后重试。",
                "Could not start Dyson login. Check the network and country or region settings, then try again.",
            )
        ) from None


def finish(challenge: LoginChallenge, password: str, otp: str) -> list[tuple[str, bytes, bytes]]:
    """Verify Dyson credentials and return each LEC lamp's serial, LTK, and account UUID bytes."""
    if not isinstance(challenge, LoginChallenge) or challenge._used:
        raise CloudError(
            tr("登录请求已失效，请重新开始登录。", "The login request has expired. Start login again.")
        )
    if not isinstance(password, str) or not password:
        raise ValueError(tr("请输入 Dyson 账户密码。", "Enter the Dyson account password."))
    if not isinstance(otp, str) or not otp.strip():
        raise ValueError(tr("请输入邮件中的验证码。", "Enter the verification code from the email."))

    challenge._used = True
    client = challenge._client
    stage = "账号验证"
    try:
        # libdyson-rest 0.18.0 emits the OTP at DEBUG level; keep its network
        # operations silent even when the host application enables that logger.
        with _quiet_client_logs():
            login_info = client.complete_login(
                challenge._challenge_id,
                otp.strip(),
                email=challenge._email,
                password=password,
            )
            account_uuid = UUID(str(login_info.account)).bytes
            stage = "读取账号下的设备列表"
            devices = client.get_devices()
            api_base = _CHINA_API if challenge._country == "CN" else _GLOBAL_API
            lamps: list[tuple[str, bytes, bytes]] = []

            for device in devices:
                category = getattr(device.category, "value", device.category)
                connection = getattr(
                    device.connection_category,
                    "value",
                    device.connection_category,
                )
                if category != "light" or connection != "lecOnly" or device.type != "552":
                    continue

                serial = device.serial_number
                stage = "读取台灯蓝牙授权"
                url = f"{api_base}/v1/lec/{quote(serial, safe='')}/ltk"
                response = client.session.get(
                    url,
                    headers={"X-Dyson-ApiAuthCode": challenge._app_code},
                    timeout=_REQUEST_TIMEOUT,
                )
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise ValueError("invalid LTK response")

                ltk_value = data.get("ltk") or data.get("LTK")
                if not isinstance(ltk_value, str):
                    raise ValueError("missing LTK")
                ltk = bytes.fromhex(ltk_value)
                if len(ltk) != 16:
                    raise ValueError("invalid LTK length")
                lamps.append((serial, ltk, account_uuid))

        return lamps
    except Exception as error:
        cause = error.__cause__ or error
        status = getattr(getattr(cause, "response", None), "status_code", None)
        if status == 429:
            raise CloudError(
                tr(
                    "Dyson 暂时限制了请求，请稍后再试。",
                    "Dyson has temporarily limited requests. Try again later.",
                )
            ) from None
        hint_zh = "请核对账号密码和最新验证码。" if stage == "账号验证" else "请检查手机绑定和网络。"
        hint_en = (
            "Check the account password and latest verification code."
            if stage == "账号验证"
            else "Check the MyDyson pairing and your network connection."
        )
        stage_en = {
            "账号验证": "account verification",
            "读取账号下的设备列表": "device lookup",
            "读取台灯蓝牙授权": "Bluetooth authorization",
        }[stage]
        suffix = (
            tr("（HTTP {status}）", " (HTTP {status})").format(status=status)
            if isinstance(status, int)
            else ""
        )
        raise CloudError(
            tr("Dyson {stage}失败{suffix}。{hint}", "Dyson {stage} failed{suffix}. {hint}").format(
                stage=tr(stage, stage_en), suffix=suffix, hint=tr(hint_zh, hint_en)
            )
        ) from None
    finally:
        challenge._app_code = ""
        _close(client)


def cancel(challenge: LoginChallenge) -> None:
    """Close an unused challenge and release its in-memory HTTP session."""
    if not isinstance(challenge, LoginChallenge):
        raise CloudError(tr("登录请求无效。", "The login request is invalid."))
    if challenge._used:
        return
    challenge._used = True
    challenge._app_code = ""
    _close(challenge._client)


@contextmanager
def _quiet_client_logs() -> Iterator[None]:
    """Prevent the Dyson client from logging authentication data or errors."""
    package_logger = logging.getLogger("libdyson_rest.client")
    was_disabled = package_logger.disabled
    package_logger.disabled = True
    try:
        yield
    finally:
        package_logger.disabled = was_disabled


def _close(client: DysonClient) -> None:
    """Close a client without surfacing cleanup details to the caller."""
    try:
        client.close()
    except Exception:
        pass
    try:
        client.session.headers.pop("Authorization", None)
    except Exception:
        pass
