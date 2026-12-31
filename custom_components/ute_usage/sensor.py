"""What an account has used since the last bill."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Account
from .const import DOMAIN
from .coordinator import UsageConfigEntry, UsageCoordinator


@dataclass(frozen=True, kw_only=True)
class UsageSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value: Callable[[Account], float | None]


# No state class: the hourly statistics are the ones to use in the Energy dashboard
SENSORS = (
    UsageSensorDescription(
        key="used_this_period",
        translation_key="used_this_period",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=0,
        value=lambda account: account.kwh,
    ),
    UsageSensorDescription(
        key="cost_this_period",
        translation_key="cost_this_period",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="UYU",
        suggested_display_precision=0,
        value=lambda account: account.cost,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UsageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of each account."""
    async_add_entities(
        UsageSensor(entry.runtime_data, account, description)
        for account in entry.runtime_data.data.values()
        for description in SENSORS
    )


class UsageSensor(CoordinatorEntity[UsageCoordinator], SensorEntity):
    """One number of one account."""

    _attr_has_entity_name = True
    entity_description: UsageSensorDescription

    def __init__(
        self,
        coordinator: UsageCoordinator,
        account: Account,
        description: UsageSensorDescription,
    ) -> None:
        """Tie the sensor to its account."""
        super().__init__(coordinator)
        self.entity_description = description
        self._account_id = account.id
        self._attr_unique_id = f"{account.id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, account.id)},
            manufacturer="UTE",
            name=f"UTE {account.name}",
        )

    @property
    @override
    def available(self) -> bool:
        """Return False when the account is gone, for example after moving out."""
        return super().available and self._account_id in self.coordinator.data

    @property
    @override
    def native_value(self) -> float | None:
        """Return the latest number."""
        return self.entity_description.value(self.coordinator.data[self._account_id])

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return when the period started."""
        return {"since": self.coordinator.data[self._account_id].since}
