"""Offline wake and shutoff schedule calculations for the desktop lamp panel."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

from astral import Observer
from astral.geocoder import database, lookup
from astral.sun import sunrise

from ui_language import tr

_CLOCK_RE = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d\Z")
_DUE_GRACE = timedelta(minutes=10)


def _local_timezone() -> tzinfo:
    """Return the computer's current Windows time zone with its DST rules."""
    try:
        # datetime.now().astimezone().tzinfo is a fixed offset on Windows;
        # win32timezone reads the OS zone and applies historical/future DST.
        from win32timezone import TimeZoneInfo

        return TimeZoneInfo.local()
    except ImportError:
        # Keep this small module usable for offline tests on non-Windows hosts.
        return datetime.now().astimezone().tzinfo


def _parse_clock(value: str, field: str) -> time:
    if not isinstance(value, str) or not _CLOCK_RE.fullmatch(value):
        field_name = tr(field, "Wake time" if field == "固定唤醒时间" else "Shutoff time")
        raise ValueError(
            tr(
                "{field}请使用 24 小时制 HH:mm 格式，例如 07:00。",
                "{field} must use 24-hour HH:mm format, for example 07:00.",
            ).format(field=field_name)
        )
    hour, minute = map(int, value.split(":"))
    return time(hour, minute)


def _observer(place: str) -> Observer:
    text = place.strip()
    if not text:
        raise ValueError(
            tr(
                "日出唤醒请填写城市名称或纬度,经度。",
                "Enter a city name or latitude,longitude for sunrise wake.",
            )
        )

    parts = text.split(",")
    if len(parts) == 2:
        try:
            latitude, longitude = (float(part.strip()) for part in parts)
        except ValueError:
            pass
        else:
            if (
                not math.isfinite(latitude)
                or not math.isfinite(longitude)
                or not -90 <= latitude <= 90
                or not -180 <= longitude <= 180
            ):
                raise ValueError(
                    tr(
                        "坐标范围无效：纬度需在 -90 到 90，经度需在 -180 到 180。",
                        "Invalid coordinates: latitude must be from -90 to 90 and longitude from -180 to 180.",
                    )
                )
            return Observer(latitude=latitude, longitude=longitude)

    try:
        location = lookup(text, database())
    except (KeyError, ValueError):
        raise ValueError(
            tr(
                "找不到这个城市，请检查名称，或输入纬度,经度。",
                "City not found. Check the name or enter latitude,longitude.",
            )
        ) from None
    observer = getattr(location, "observer", None)
    if observer is None:
        raise ValueError(
            tr(
                "请输入具体城市名称，或直接输入纬度,经度。",
                "Enter a specific city name or latitude,longitude.",
            )
        )
    return observer


@dataclass
class Schedule:
    mode: str = "off"
    place: str = ""
    offset: int = 0
    clock: str = "07:00"
    off_time: str = ""

    def validate(self) -> None:
        if self.mode not in ("off", "sunrise", "fixed"):
            raise ValueError(
                tr(
                    "唤醒方式请选择日出、固定时间或关闭。",
                    "Choose sunrise, fixed time, or off for wake mode.",
                )
            )
        if not isinstance(self.offset, int) or isinstance(self.offset, bool):
            raise ValueError(
                tr("日出偏移分钟数必须是整数。", "Sunrise offset must be a whole number of minutes.")
            )
        _parse_clock(self.clock, "固定唤醒时间")
        if self.off_time:
            _parse_clock(self.off_time, "自动关闭时间")
        if self.mode == "sunrise":
            _observer(self.place)

    def wake_time(self, day: date) -> datetime | None:
        self.validate()
        if self.mode == "off":
            return None

        if self.mode == "fixed":
            clock = _parse_clock(self.clock, "固定唤醒时间")
            return datetime.combine(day, clock)

        observer = _observer(self.place)
        try:
            local_sunrise = sunrise(observer, date=day, tzinfo=_local_timezone())
        except ValueError:
            raise ValueError(
                tr(
                    "这个日期和地点没有日出，无法安排日出唤醒。",
                    "There is no sunrise on this date at this location, so sunrise wake cannot be scheduled.",
                )
            ) from None
        return (local_sunrise + timedelta(minutes=self.offset)).replace(tzinfo=None)


def _as_local_naive(value: datetime, local_tz: tzinfo) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value
    return value.astimezone(local_tz).replace(tzinfo=None)


def _date_marker_matches(marker: str | date | None, day: date) -> bool:
    if isinstance(marker, datetime):
        marker = marker.date()
    if isinstance(marker, date):
        return marker == day
    if isinstance(marker, str):
        try:
            return date.fromisoformat(marker) == day
        except ValueError:
            return False
    return False


def due(
    schedule: Schedule,
    now: datetime,
    last_on: str | None,
    last_off: str | None,
) -> str | None:
    """Return a due power action within its 10-minute local-time window.

    Each action is eligible once per local calendar date. Missed windows expire;
    when both windows overlap, shutoff wins. A shutoff that has already elapsed
    also prevents a later wake action on that date.
    """
    schedule.validate()
    local_tz = _local_timezone()
    local_now = _as_local_naive(now, local_tz)
    today = local_now.date()

    off_at = None
    if schedule.off_time:
        off_at = datetime.combine(today, _parse_clock(schedule.off_time, "自动关闭时间"))
    off_is_due = (
        off_at is not None
        and off_at <= local_now <= off_at + _DUE_GRACE
        and not _date_marker_matches(last_off, today)
    )
    if off_is_due:
        return "off"

    wake_at = schedule.wake_time(today)
    if (
        wake_at is not None
        and wake_at <= local_now <= wake_at + _DUE_GRACE
        and not _date_marker_matches(last_on, today)
    ):
        # Do not turn the lamp back on after today's scheduled off time.
        off_already_elapsed = (
            off_at is not None
            and off_at >= wake_at
            and off_at <= local_now
            and _date_marker_matches(last_off, today)
        )
        if not off_already_elapsed:
            return "on"
    return None
