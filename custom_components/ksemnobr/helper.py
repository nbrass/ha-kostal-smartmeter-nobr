from __future__ import annotations

import re

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN


def bearer_header(access_token: str) -> dict:
    """Erzeugt Header für Bearer-Token-Authentifizierung"""
    return {"Authorization": f"Bearer {access_token}"}


def first_evse_from_coordinator(coord) -> dict | None:
    """Gib die erste (bevorzugt verfügbare) Wallbox aus coord.data zurück."""
    if not coord or not getattr(coord, "data", None):
        return None
    evses = coord.data.get("evse") or []
    if not evses:
        return None
    for wb in evses:
        if wb.get("available"):
            return wb
    return evses[0]  # Fallback: erste, auch wenn offline


def build_wallbox_device_info(wb: dict, smartmeter_serial: str | None) -> DeviceInfo:
    """Single source of truth for the wallbox device.

    All platforms must attach their wallbox entities to this device; building
    it in several places led to two different wallbox devices in the registry.
    """
    uuid = wb.get("uuid")
    details = wb.get("details") or {}
    info = DeviceInfo(
        identifiers={(DOMAIN, f"wallbox-{uuid}")},
        name=wb.get("label") or "Wallbox",
        manufacturer="Kostal",
        model=wb.get("model") or "Enector",
        serial_number=details.get("serial") or uuid,
        sw_version=details.get("version") or None,
    )
    if smartmeter_serial:
        info["via_device"] = (DOMAIN, smartmeter_serial)
    return info


def wallbox_device_info(hass, entry_id: str) -> DeviceInfo | None:
    """Return the wallbox device info, creating it once a wallbox is known."""
    data = hass.data[DOMAIN][entry_id]
    if data.get("wallbox_device_info") is None:
        wb = first_evse_from_coordinator(data.get("wallbox_coordinator"))
        if wb:
            data["wallbox_device_info"] = build_wallbox_device_info(
                wb, data.get("serial")
            )
    return data.get("wallbox_device_info")


def setup_wallbox_entities(hass, entry, factory, async_add_entities) -> None:
    """Add wallbox entities now, or once as soon as the wallbox shows up.

    ``factory(wb, device_info)`` returns the entities. Before, every platform
    had its own copy of this: the select platform added its entities again on
    every coordinator update, and no platform removed its listener on unload,
    so the old coordinator kept polling after a reload.
    """
    coordinator = hass.data[DOMAIN][entry.entry_id]["wallbox_coordinator"]
    added = False

    @callback
    def _try_add() -> None:
        nonlocal added
        if added:
            return
        device_info = wallbox_device_info(hass, entry.entry_id)
        wb = first_evse_from_coordinator(coordinator)
        if device_info is None or wb is None:
            return
        added = True
        async_add_entities(factory(wb, device_info))

    _try_add()
    if not added:
        entry.async_on_unload(coordinator.async_add_listener(_try_add))


def _split_camel(text: str) -> str:
    """'ChargingNormal' -> 'Charging Normal'."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text or "").strip()


def parse_wallbox_state(raw: str) -> tuple[str | None, str | None]:
    """Parse the KSEM REST ``state`` string into (main, sub) display strings.

    The KSEM e-mobility API returns a compound camelCase value of the form
    ``state<Main>SubState<Sub>`` (the ``SubState<Sub>`` part is optional).

    Examples:
        ``stateChargingSubStateChargingNormal`` -> ("Charging", "Charging Normal")
        ``stateFinishedSubStateChargingEnabled`` -> ("Finished", "Charging Enabled")
        ``stateOffline`` -> ("Offline", None)
        ``""`` -> (None, None)
    """
    if not raw:
        return (None, None)
    body = raw.removeprefix("state")
    if "SubState" in body:
        main, _, sub = body.partition("SubState")
    else:
        main, sub = body, ""
    return (_split_camel(main) or None, _split_camel(sub) or None)
