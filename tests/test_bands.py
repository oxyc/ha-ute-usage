"""Tests for the price bands."""

from datetime import datetime

import pytest

from custom_components.ute_usage.bands import band


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        ("2027-01-05T00:00-03:00", "valle"),  # Tuesday
        ("2027-01-05T06:00-03:00", "valle"),
        ("2027-01-05T07:00-03:00", "llano"),
        ("2027-01-05T16:00-03:00", "llano"),
        ("2027-01-05T17:00-03:00", "punta"),
        ("2027-01-05T20:00-03:00", "punta"),
        ("2027-01-05T21:00-03:00", "llano"),
        ("2027-01-09T18:00-03:00", "llano"),  # Saturday
        ("2027-01-09T03:00-03:00", "valle"),
        ("2027-01-01T18:00-03:00", "llano"),  # New Year's Day, a Friday
        ("2027-01-01T03:00-03:00", "valle"),
    ],
)
def test_band(hour: str, expected: str) -> None:
    assert band(datetime.fromisoformat(hour), 17) == expected


def test_later_peak() -> None:
    hours = [datetime(2027, 1, 5, hour) for hour in range(24)]
    assert [hour.hour for hour in hours if band(hour, 19) == "punta"] == [19, 20, 21, 22]
