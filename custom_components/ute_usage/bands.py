"""The price bands of UTE's triple tariff. The double tariff has the same punta."""

from datetime import datetime

BANDS = ("punta", "llano", "valle")

# UTE only says "feriado". These are the holidays on which nobody has to work.
HOLIDAYS = {(1, 1), (5, 1), (7, 18), (8, 25), (12, 25)}


def band(hour: datetime, peak_start: int) -> str:
    """Return the band of an hour in Uruguayan time."""
    if hour.hour < 7:
        return "valle"
    is_workday = hour.weekday() < 5 and (hour.month, hour.day) not in HOLIDAYS
    if is_workday and peak_start <= hour.hour < peak_start + 4:
        return "punta"
    return "llano"
