"""Reads UTE a few times a day and stores the hourly usage in Home Assistant's statistics."""

from datetime import datetime, time, timedelta, timezone
import logging
from typing import override

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .api import Account, InvalidLogin, Meter, UteClient, UteError
from .bands import BANDS, band
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Uruguay has no daylight saving time
URUGUAY = timezone(timedelta(hours=-3))

HISTORY = timedelta(days=365)
# UTE can fill in or correct hours later, so the last days are always read again
REREAD = timedelta(days=7)
# UTE answers a month of hours in one request
STEP = timedelta(days=30)

type UsageConfigEntry = ConfigEntry[UsageCoordinator]


class UsageCoordinator(DataUpdateCoordinator[dict[str, Account]]):
    """Data is the accounts by number."""

    config_entry: UsageConfigEntry

    def __init__(self, hass: HomeAssistant, entry: UsageConfigEntry) -> None:
        """Set the refresh interval. UTE publishes the hours about a day late."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(hours=6),
        )
        self._client = UteClient(
            async_create_clientsession(hass), entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
        )

    @override
    async def _async_update_data(self) -> dict[str, Account]:
        try:
            await self._client.login()
            accounts = await self._client.accounts()
        except InvalidLogin as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except UteError as err:
            raise UpdateFailed(str(err)) from err
        # UTE needs about 10 seconds for a month of hours, so the first year takes minutes
        self.config_entry.async_create_background_task(
            self.hass, self._import_all(accounts), f"{DOMAIN} hourly usage"
        )
        return {account.id: account for account in accounts}

    async def _import_all(self, accounts: list[Account]) -> None:
        for account in accounts:
            for meter in account.meters:
                try:
                    await self._import(meter)
                except UteError as err:
                    _LOGGER.warning("Can't update the hourly usage: %s", err)

    async def _import(self, meter: Meter) -> None:
        recorder = get_instance(self.hass)
        ids = {name: f"{DOMAIN}:{meter.id}_{name}" for name in BANDS}

        yesterday = dt_util.now(URUGUAY).date() - timedelta(days=1)
        start = yesterday - HISTORY
        last = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, ids["llano"], False, set()
        )
        if last:
            newest = datetime.fromtimestamp(last[ids["llano"]][0]["start"], URUGUAY)
            start = newest.date() - REREAD

        usage: dict[datetime, float] = {}
        day = start
        while day <= yesterday:
            end = min(day + STEP - timedelta(days=1), yesterday)
            usage |= await self._client.hourly_usage(meter, day, end)
            day = end + timedelta(days=1)
        if not usage:
            return

        # Each row holds the total so far, so continue from the hour before
        midnight = datetime.combine(start, time(), URUGUAY)
        before = await recorder.async_add_executor_job(
            statistics_during_period,
            self.hass,
            midnight - timedelta(hours=1),
            midnight,
            set(ids.values()),
            "hour",
            None,
            {"sum"},
        )
        sums = {name: before[ids[name]][0]["sum"] if before else 0.0 for name in BANDS}

        # Every hour gets a row in every band, also when it's zero or missing. That way nothing
        # is left of an earlier reading.
        rows: dict[str, list[StatisticData]] = {name: [] for name in BANDS}
        hour = midnight if before else min(usage)
        while hour <= max(usage):
            for name in BANDS:
                kwh = usage.get(hour, 0.0) if name == band(hour, meter.peak_start) else 0.0
                sums[name] += kwh
                rows[name].append(StatisticData(start=hour, state=kwh, sum=sums[name]))
            hour += timedelta(hours=1)

        for name in BANDS:
            metadata = StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"UTE {meter.name} {name}",
                source=DOMAIN,
                statistic_id=ids[name],
                unit_class=EnergyConverter.UNIT_CLASS,
                unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            )
            async_add_external_statistics(self.hass, metadata, rows[name])
