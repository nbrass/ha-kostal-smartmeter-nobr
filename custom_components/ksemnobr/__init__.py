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

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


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

    # Registered now, so the wallbox can name it as its parent by device ID
    meter = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **device_info
    )

    wb = first_evse_from_coordinator(wallbox)
    entry.runtime_data = KsemData(
        client=client,
        modbus_client=modbus_client,
        smartmeter=smartmeter,
        wallbox=wallbox,
        modbus=modbus,
        serial=serial,
        device_info=device_info,
        meter_device_id=meter.id,
        wallbox_device_info=(
            build_wallbox_device_info(wb, serial, meter.id) if wb else None
        ),
    )

    _remove_old_entities(hass, entry, serial)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _remove_old_entities(
    hass: HomeAssistant, entry: KsemConfigEntry, serial: str
) -> None:
    """Remove entities of versions before 0.7.0 that were replaced.

    - "KSEMNOBR Version" sensor: the version is shown on the integration
      page; the sensor had no device and only duplicated it.
    - "Min charging power" number: now a select, since the KSEM only knows
      four steps.
    """
    registry = er.async_get(hass)
    for platform, unique_id in (
        (Platform.SENSOR, f"{serial}_integration_version"),
        (Platform.NUMBER, f"{entry.entry_id}_ksem_mincharginpowerquota"),
    ):
        if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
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
