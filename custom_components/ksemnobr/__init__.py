"""Kostal Smart Energy Meter (KSEM) and ENECTOR wallbox."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo

from .api import InvalidAuth, KsemClient
from .const import DOMAIN
from .coordinator import (
    REST_ERRORS,
    KsemConfigEntry,
    KsemData,
    KsemModbusCoordinator,
    KsemSmartmeterCoordinator,
    KsemWallboxCoordinator,
)
from .helper import build_wallbox_device_info, first_evse_from_coordinator
from .modbus_helper import KsemModbusClient

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.NUMBER, Platform.SELECT, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: KsemConfigEntry) -> bool:
    """Set up the KSEM from a config entry."""
    host = entry.data[CONF_HOST]
    client = KsemClient(hass, host, entry.data[CONF_PASSWORD])
    modbus_client = KsemModbusClient(host)

    # Device info first: without it there is no serial for the unique IDs
    try:
        info = await client.get_device_info() or {}
    except InvalidAuth as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_auth"
        ) from err
    except REST_ERRORS as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"host": host},
        ) from err

    # Fallback keeps identifiers valid; (DOMAIN, None) would break the registry
    serial = info.get("Serial") or entry.entry_id

    smartmeter = KsemSmartmeterCoordinator(hass, entry, client)
    wallbox = KsemWallboxCoordinator(hass, entry, client)
    modbus = KsemModbusCoordinator(hass, entry, modbus_client)

    await smartmeter.async_config_entry_first_refresh()
    # Best effort: these recover on their own, entities stay unavailable meanwhile
    await wallbox.async_refresh()
    await modbus.async_refresh()

    device_info = DeviceInfo(
        identifiers={(DOMAIN, serial)},
        name="Smartmeter",
        manufacturer="Kostal",
        model=info.get("ProductName"),
        hw_version=info.get("DeviceType"),
        sw_version=info.get("FirmwareVersion"),
        serial_number=serial,
        configuration_url=f"http://{host}",
    )
    if mac := info.get("Mac"):
        device_info["connections"] = {(CONNECTION_NETWORK_MAC, mac)}

    wb = first_evse_from_coordinator(wallbox)
    entry.runtime_data = KsemData(
        client=client,
        modbus_client=modbus_client,
        smartmeter=smartmeter,
        wallbox=wallbox,
        modbus=modbus,
        serial=serial,
        device_info=device_info,
        wallbox_device_info=build_wallbox_device_info(wb, serial) if wb else None,
    )

    _remove_version_sensor(hass, serial)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _remove_version_sensor(hass: HomeAssistant, serial: str) -> None:
    """Remove the "KSEMNOBR Version" sensor of versions before 0.7.0.

    The version is shown on the integration page; the sensor had no device
    and only duplicated it.
    """
    registry = er.async_get(hass)
    if entity_id := registry.async_get_entity_id(
        Platform.SENSOR, DOMAIN, f"{serial}_integration_version"
    ):
        registry.async_remove(entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: KsemConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.modbus_client.disconnect()
    return unload_ok


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: KsemConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow removing a wallbox device the KSEM no longer lists.

    The meter itself and a listed wallbox can't be removed; they would come
    back with the next update.
    """
    listed = {
        (DOMAIN, f"wallbox-{wb.get('uuid')}")
        for wb in (entry.runtime_data.wallbox.data or {}).get("evse") or []
    }
    return not any(
        ident in listed or ident == (DOMAIN, entry.runtime_data.serial)
        for ident in device.identifiers
    )
