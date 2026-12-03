import logging

import aiohttp
import voluptuous as vol
from homeassistant import config_entries

from .api import InvalidAuth, KsemClient
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required("host"): str,
        vol.Required("password"): str,
    }
)


class KsemConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for KSEM."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input:
            host = user_input["host"].strip().rstrip("/")
            client = KsemClient(self.hass, host, user_input["password"])
            try:
                info = await client.get_device_info()
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("KSEM %s nicht erreichbar: %s", host, err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unerwarteter Fehler beim Verbinden mit %s", host)
                errors["base"] = "unknown"
            else:
                serial = (info or {}).get("Serial")
                if serial:
                    await self.async_set_unique_id(str(serial))
                    self._abort_if_unique_id_configured(updates={"host": host})
                return self.async_create_entry(
                    title=(info or {}).get("ProductName") or host,
                    data={"host": host, "password": user_input["password"]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                DATA_SCHEMA, {"host": (user_input or {}).get("host", "")}
            ),
            errors=errors,
        )
