import asyncio
import datetime
import logging

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import InvalidAuth, KsemClient
from .const import DOMAIN
from .helper import (
    build_wallbox_device_info,
    first_evse_from_coordinator,
    parse_wallbox_state,
)
from .modbus_helper import KsemModbusClient

_LOGGER = logging.getLogger(__name__)

# Errors of optional REST calls: logged and shown as "unknown", never fatal.
# ValueError covers malformed JSON bodies.
_REST_ERRORS = (aiohttp.ClientError, TimeoutError, ValueError, InvalidAuth)
PLATFORMS = ["sensor", "number", "select", "switch"]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    _LOGGER.debug("Setup entry %s", entry.entry_id)
    hass.data.setdefault(DOMAIN, {})

    host = entry.data["host"]
    password = entry.data["password"]
    client = KsemClient(hass, host, password)
    modbus_client = KsemModbusClient(host)

    # Device info first: without it there is no serial for the unique IDs.
    # Raising ConfigEntryNotReady makes HA retry instead of failing for good.
    try:
        info = await client.get_device_info() or {}
    except InvalidAuth as err:
        raise ConfigEntryError(f"KSEM-Passwort ungültig: {err}") from err
    except (aiohttp.ClientError, TimeoutError) as err:
        raise ConfigEntryNotReady(f"KSEM {host} nicht erreichbar: {err}") from err

    # Fallback keeps identifiers valid; (DOMAIN, None) would break the registry
    serial = info.get("Serial") or entry.entry_id
    mac = info.get("Mac")

    async def _update_smartmeter():
        try:
            return await client.get_device_status()
        except Exception as err:
            raise UpdateFailed(f"Smartmeter-Fehler: {err}") from err

    async def _update_wallbox():
        """Robuster WB-Update:
        - /evselist ist 'kritisch' (ohne Liste -> UpdateFailed)
        - /details ist 'best effort' (Fehler/Timeout -> WB marked unavailable, kein UpdateFailed)
        """
        try:
            evse_list = await client.get_evse_list()
        except Exception as err:
            raise UpdateFailed(
                f"EVSE-Liste konnte nicht geladen werden: {err}"
            ) from err

        result = []
        for evse in evse_list or []:
            wb = dict(evse)
            wb["state"] = evse.get("state", "")
            uuid = wb.get("uuid")
            main_state, _sub = parse_wallbox_state(wb.get("state") or "")
            main_state = (main_state or "").lower()

            # Wenn evselist bereits einen Kommunikationsfehler signalisiert, Details überspringen
            if "error" in main_state or main_state == "offline" or not uuid:
                wb["available"] = False
                wb["details"] = None
                result.append(wb)
                continue

            try:
                details = await asyncio.wait_for(
                    client.get_evse_details(uuid), timeout=5.0
                )
                wb["available"] = True
                wb["details"] = details
                # Details must not overwrite the list's own state/label/uuid
                for key, value in (details or {}).items():
                    wb.setdefault(key, value)
            except _REST_ERRORS as err:
                _LOGGER.debug("Wallbox-Details für %s nicht erreichbar: %s", uuid, err)
                wb["available"] = False
                wb["details"] = None
            result.append(wb)

        # Optional data: None means "unknown", never a made-up default
        try:
            res = await client.get_phase_switching()
            phase_usage = (res or {}).get("phase_usage")
        except _REST_ERRORS as err:
            _LOGGER.debug("Phasenumschaltung konnte nicht geladen werden: %s", err)
            phase_usage = None
        try:
            config = await client.get_energyflow_config()
        except _REST_ERRORS as err:
            _LOGGER.debug(
                "Energiefluss-Konfiguration konnte nicht geladen werden: %s", err
            )
            config = None
        try:
            evse_state = await client.get_evse_state()
        except _REST_ERRORS as err:
            _LOGGER.debug("EVSE-Status konnte nicht geladen werden: %s", err)
            evse_state = None

        return {
            "evse": result,  # Liste kann leer sein -> System ohne Wallbox
            "phase_usage_state": phase_usage,
            "energyflow_config": config,
            "evse_state": evse_state,
        }

    async def _update_modbus():
        try:
            return await modbus_client.read_all()
        except Exception as err:
            raise UpdateFailed(f"Modbus-Fehler: {err}") from err

    smart_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name="ksem_smartmeter",
        update_method=_update_smartmeter,
        update_interval=datetime.timedelta(seconds=30),
    )
    wallbox_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name="ksem_wallbox",
        update_method=_update_wallbox,
        update_interval=datetime.timedelta(seconds=30),
    )
    modbus_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name="ksem_modbus_all",
        update_method=_update_modbus,
        update_interval=datetime.timedelta(seconds=10),
    )

    await smart_coordinator.async_config_entry_first_refresh()
    # Best effort: these recover on their own, entities stay unavailable meanwhile
    await wallbox_coordinator.async_refresh()
    await modbus_coordinator.async_refresh()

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
    if mac:
        device_info["connections"] = {(CONNECTION_NETWORK_MAC, mac)}

    wb = first_evse_from_coordinator(wallbox_coordinator)

    hass.data[DOMAIN][entry.entry_id] = {
        "client": client,
        "modbus_client": modbus_client,
        "smart_coordinator": smart_coordinator,
        "wallbox_coordinator": wallbox_coordinator,
        "modbus_coordinator": modbus_coordinator,
        "device_info": device_info,
        # None until a wallbox is known; helper.wallbox_device_info() fills it later
        "wallbox_device_info": build_wallbox_device_info(wb, serial) if wb else None,
        "serial": serial,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data = hass.data[DOMAIN].pop(entry.entry_id, {})
        modbus_client = data.get("modbus_client")
        if modbus_client:
            await modbus_client.disconnect()
    return unload_ok
