"""Asks for the UTE login, and for a new password when UTE stops accepting it."""

from collections.abc import Mapping
from typing import Any, override

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import InvalidLogin, UteClient, UteError
from .const import DOMAIN


class UsageConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the login dialogs."""

    VERSION = 1

    async def _login_error(self, username: str, password: str) -> dict[str, str]:
        """Try the login. Returns no errors when it works."""
        try:
            await UteClient(async_create_clientsession(self.hass), username, password).login()
        except InvalidLogin:
            return {"base": "invalid_auth"}
        except UteError:
            return {"base": "cannot_connect"}
        return {}

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the login, then create the entry."""
        errors = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_USERNAME])
            self._abort_if_unique_id_configured()
            errors = await self._login_error(**user_input)
            if not errors:
                return self.async_create_entry(title="UTE", data=user_input)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_USERNAME): str,
                probatio.Required(probatio.Secret(CONF_PASSWORD)): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """UTE no longer accepts the password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        errors = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            errors = await self._login_error(entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema({probatio.Required(probatio.Secret(CONF_PASSWORD)): str}),
            errors=errors,
        )
