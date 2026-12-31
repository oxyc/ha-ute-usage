"""UTE Usage: your own electricity use, hour by hour."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import UsageConfigEntry, UsageCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: UsageConfigEntry) -> None:
    """Read UTE and add the sensors."""
    entry.runtime_data = UsageCoordinator(hass, entry)
    await entry.runtime_data.async_config_entry_first_refresh()
    # Keeps the hourly usage coming when all sensors are disabled
    entry.async_on_unload(entry.runtime_data.async_add_listener(lambda: None))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: UsageConfigEntry) -> None:
    """Remove the sensors."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
