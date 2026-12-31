"""Tests for UTE Usage, against a made-up UTE that answers like the real one."""

from datetime import date, datetime, timedelta
from itertools import pairwise
import re
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import async_wait_recording_done
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.ute_usage.api import API, LOGIN
from custom_components.ute_usage.bands import BANDS, band
from custom_components.ute_usage.const import DOMAIN
from custom_components.ute_usage.coordinator import URUGUAY
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

pytestmark = pytest.mark.usefixtures("recorder_mock")

LOGIN_DATA = {CONF_USERNAME: "12345678", CONF_PASSWORD: "secret"}
USED = "sensor.ute_casa_used_this_period"
COST = "sensor.ute_casa_cost_this_period"


class FakeUte:
    """One account with one smart meter, which has used 1 kWh an hour for 40 days."""

    def __init__(self, mock: AiohttpClientMocker) -> None:
        self.mock = mock
        self.password = "secret"
        self.tariff = "TRT"
        self.hours_fail = False
        self.yesterday = dt_util.now(URUGUAY).date() - timedelta(days=1)
        self.usage: dict[date, list[float | None]] = {
            self.yesterday - timedelta(days=days): [1.0] * 24 for days in range(40)
        }
        self.start()

    def start(self) -> None:
        self.mock.clear_requests()
        app = {"authority": "https://example.com", "client": "app", "secret": "app-secret"}
        self.mock.post(
            f"{API}/customers/setup", json={"uniqueId": "1", "oAuthConfiguration": app}
        )
        self.mock.post(LOGIN, side_effect=self.login)
        account = {
            "accountId": "111",
            "alias": "Casa",
            "address": "EJEMPLO 1234, 1234  , MONTEVIDEO, MONTEVIDEO",
            "isAuthorized": True,
        }
        not_allowed = {
            "accountId": "999",
            "alias": "Configure el nombre",
            "address": "Cuenta de terceros",
            "isAuthorized": False,
        }
        self.mock.get(f"{API}/accounts", json=[account, not_allowed])
        self.mock.post(
            f"{API}/accounts/consumption/simulation",
            json={
                "initialDate": "2026-04-16",
                "finalDate": "2026-05-05",
                "currentSpending": 2622.05,
                "currentConsumption": 314.613,
                "errorMessage": None,
            },
        )
        self.mock.get(f"{API}/accounts/111/services", side_effect=self.services)
        self.mock.get(re.compile("/miConsumptionCurve/333/H/"), side_effect=self.curve)

    def stop(self) -> None:
        self.mock.clear_requests()
        self.mock.post(f"{API}/customers/setup", status=503)

    async def login(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        if data["password"] == self.password:
            return AiohttpClientMockResponse(method, url, json={"access_token": "token"})
        error = {"error": "invalid_grant", "error_description": "invalid_username_or_password"}
        return AiohttpClientMockResponse(method, url, status=400, json=error)

    async def services(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        service = {
            "serviceAgreementId": "222",
            "servicePointId": "333",
            "address": "EJEMPLO 1234",
            "tariff": self.tariff,
            "amiPresent": True,
        }
        no_smart_meter = service | {"servicePointId": "444", "amiPresent": False}
        return AiohttpClientMockResponse(method, url, json=[service, no_smart_meter])

    async def curve(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        if self.hours_fail:
            return AiohttpClientMockResponse(method, url, status=500)
        start, end = (date.fromisoformat(day) for day in url.path.split("/")[-2:])
        points = [
            {
                "date": f"{day}T00:00:00-03:00",
                "period": hour + 1,
                "value": kwh,
                "label": f"{hour:02}:00",
                "magnitudeVO": magnitude,
            }
            for day, hours in self.usage.items()
            if start <= day <= end
            for magnitude in ("IMPORT_ACTIVE_ENERGY", "Q1_REACTIVE_ENERGY")
            for hour, kwh in enumerate(hours)
        ]
        return AiohttpClientMockResponse(method, url, json=points)


@pytest.fixture
def ute(aioclient_mock: AiohttpClientMocker) -> FakeUte:
    fake = FakeUte(aioclient_mock)
    peak = {
        "meterPeakStartDescription": "18:00 a 22:00",
        "selectedPeakStartDescription": "17:00 a 21:00",
    }
    aioclient_mock.get(f"{API}/accounts/111/services/222/peak", json=peak)
    return fake


@pytest.fixture
async def entry(hass: HomeAssistant, ute: FakeUte) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="UTE", unique_id="12345678", data=LOGIN_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def stored(hass: HomeAssistant) -> dict[str, dict[datetime, float]]:
    """Return the kWh of every hour in every band, after checking that the totals add up."""
    await hass.async_block_till_done(wait_background_tasks=True)
    await async_wait_recording_done(hass)
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {f"{DOMAIN}:333_{name}" for name in BANDS},
        "hour",
        None,
        {"state", "sum"},
    )
    hours = {}
    for name in BANDS:
        rows = found[f"{DOMAIN}:333_{name}"]
        assert rows[0]["sum"] == rows[0]["state"]
        for before, after in pairwise(rows):
            assert after["start"] - before["start"] == 3600
            assert after["sum"] == pytest.approx(before["sum"] + after["state"])
        hours[name] = {
            datetime.fromtimestamp(row["start"], URUGUAY): row["state"] for row in rows
        }
    return hours


def total(hours: dict[str, dict[datetime, float]]) -> float:
    return sum(sum(rows.values()) for rows in hours.values())


async def test_setup(hass: HomeAssistant, ute: FakeUte) -> None:
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert form["type"] is FlowResultType.FORM

    ute.password = "something else"
    form = await hass.config_entries.flow.async_configure(form["flow_id"], LOGIN_DATA)
    assert form["errors"] == {"base": "invalid_auth"}

    ute.password = "secret"
    result = await hass.config_entries.flow.async_configure(form["flow_id"], LOGIN_DATA)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(USED).state == "314.613"
    assert hass.states.get(COST).state == "2622.05"
    assert hass.states.get(COST).attributes["since"] == "2026-04-16"

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    again = await hass.config_entries.flow.async_configure(again["flow_id"], LOGIN_DATA)
    assert again["reason"] == "already_configured"


async def test_setup_when_ute_is_down(hass: HomeAssistant, ute: FakeUte) -> None:
    ute.stop()
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    form = await hass.config_entries.flow.async_configure(form["flow_id"], LOGIN_DATA)
    assert form["errors"] == {"base": "cannot_connect"}


async def test_password_only_goes_to_ute(entry: MockConfigEntry, ute: FakeUte) -> None:
    told = [str(url) for _, url, data, _ in ute.mock.mock_calls if "secret" in str(data)]
    assert told == [LOGIN]


async def test_hours_are_split_by_the_meters_peak(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    hours = await stored(hass)
    assert total(hours) == 40 * 24
    for name in BANDS:
        assert all(
            kwh == (1 if band(hour, 18) == name else 0) for hour, kwh in hours[name].items()
        )


async def test_simple_tariff(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """There are no peak hours to ask UTE for, and asking would fail here."""
    FakeUte(aioclient_mock).tariff = "TRS"
    entry = MockConfigEntry(domain=DOMAIN, data=LOGIN_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    hours = await stored(hass)
    assert total(hours) == 40 * 24
    assert all(kwh == 0 or 17 <= hour.hour < 21 for hour, kwh in hours["punta"].items())


async def test_later_corrections(
    hass: HomeAssistant, entry: MockConfigEntry, ute: FakeUte
) -> None:
    first = await stored(hass)

    # UTE corrects the day before yesterday, and yesterday turns out to have gaps
    ute.usage[ute.yesterday - timedelta(days=1)] = [2.0] * 24
    ute.usage[ute.yesterday] = [None, 3.0] * 12
    # Too long ago to be read again
    ute.usage[ute.yesterday - timedelta(days=20)] = [9.0] * 24
    await entry.runtime_data.async_refresh()

    second = await stored(hass)
    assert [len(rows) for rows in second.values()] == [len(rows) for rows in first.values()]
    assert total(second) == 38 * 24 + 2 * 24 + 3 * 12

    # Reading the same again changes nothing
    await entry.runtime_data.async_refresh()
    assert await stored(hass) == second


async def test_hours_fail_at_first(
    hass: HomeAssistant, ute: FakeUte, caplog: pytest.LogCaptureFixture
) -> None:
    ute.hours_fail = True
    entry = MockConfigEntry(domain=DOMAIN, data=LOGIN_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(USED).state == "314.613"
    assert "Can't update the hourly usage: UTE answered with status 500" in caplog.text

    ute.hours_fail = False
    await entry.runtime_data.async_refresh()
    assert total(await stored(hass)) == 40 * 24


async def test_ute_goes_down_and_comes_back(
    hass: HomeAssistant, entry: MockConfigEntry, ute: FakeUte, caplog: pytest.LogCaptureFixture
) -> None:
    ute.tariff = "TRS"
    ute.stop()
    await entry.runtime_data.async_refresh()
    assert hass.states.get(USED).state == STATE_UNAVAILABLE
    assert "UTE answered with status 503" in caplog.text

    ute.start()
    await entry.runtime_data.async_refresh()
    assert hass.states.get(USED).state == "314.613"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_changed_password(
    hass: HomeAssistant, entry: MockConfigEntry, ute: FakeUte
) -> None:
    ute.password = "new"
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    [form] = hass.config_entries.flow.async_progress()
    assert form["step_id"] == "reauth_confirm"

    wrong = await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert wrong["errors"] == {"base": "invalid_auth"}

    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_PASSWORD: "new"}
    )
    await hass.async_block_till_done()
    assert done["reason"] == "reauth_successful"
    assert entry.data == {CONF_USERNAME: "12345678", CONF_PASSWORD: "new"}
    assert hass.states.get(USED).state == "314.613"
