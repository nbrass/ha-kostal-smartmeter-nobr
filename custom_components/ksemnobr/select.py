import asyncio
import json
import logging
from datetime import timedelta

import homeassistant.util.dt as dt_util
from aiohttp import WSMsgType
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .helper import first_evse_from_coordinator, setup_wallbox_entities

_LOGGER = logging.getLogger(__name__)

# The KSEM can take up to 3 minutes to actually execute a phase switch.
# Until then we keep showing the just-selected target value optimistically,
# so the 30s coordinator poll doesn't flip the UI back to the old value.
PHASE_SWITCH_PENDING_TIMEOUT = timedelta(seconds=200)

# The charge mode stream only sends on changes. Pings detect a connection
# the KSEM dropped silently; without them the mode would freeze unnoticed.
WS_HEARTBEAT = 55
WS_RECONNECT_DELAY = 30

MODE_MAP = {
    "lock": "Lock Mode",
    "grid": "Power Mode",
    "pv": "Solar Pure Mode",
    "hybrid": "Solar Plus Mode",
}
REVERSE_MODE_MAP = {v: k for k, v in MODE_MAP.items()}

PHASE_MAP = {0: "3 Phases", 1: "1 Phase", 2: "Automatic"}
REVERSE_PHASE_MAP = {v: k for k, v in PHASE_MAP.items()}


async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    client = data["client"]
    coordinator = data["wallbox_coordinator"]

    def _entities(_wb, device_info):
        return [
            KsemChargeModeSelect(entry.entry_id, client, coordinator, device_info),
            KsemPhaseSwitchSelect(entry.entry_id, client, coordinator, device_info),
        ]

    setup_wallbox_entities(hass, entry, _entities, async_add_entities)


class KsemPhaseSwitchSelect(CoordinatorEntity, SelectEntity):
    """Phase Switching (only one wallbox)."""

    _attr_has_entity_name = True
    _attr_name = "Phase switching"

    def __init__(self, entry_id, client, coordinator, device_info):
        super().__init__(coordinator)
        self._attr_options = list(PHASE_MAP.values())
        self._client = client
        self._attr_unique_id = f"{entry_id}_ksem_phase_switch"
        self._attr_device_info = device_info
        self._pending_value: int | None = None
        self._pending_since = None

    @property
    def available(self) -> bool:
        return (
            super().available
            and first_evse_from_coordinator(self.coordinator) is not None
        )

    @property
    def current_option(self) -> str | None:
        # None = could not be read; showing "3 Phases" then would be a guess
        val = (self.coordinator.data or {}).get("phase_usage_state")

        if self._pending_value is not None:
            if val == self._pending_value:
                # KSEM has picked up the switch -> drop the optimistic value
                self._pending_value = None
                self._pending_since = None
            elif dt_util.utcnow() - self._pending_since < PHASE_SWITCH_PENDING_TIMEOUT:
                # Switch may still be in progress (up to 3 min) -> keep showing
                # the target value instead of the still-stale coordinator value
                return PHASE_MAP.get(self._pending_value)
            else:
                _LOGGER.warning(
                    "Phase switch to %s not confirmed after %s, showing actual value",
                    PHASE_MAP.get(self._pending_value),
                    PHASE_SWITCH_PENDING_TIMEOUT,
                )
                self._pending_value = None
                self._pending_since = None

        return PHASE_MAP.get(val)

    async def async_select_option(self, option: str):
        new_value = REVERSE_PHASE_MAP[option]
        await self._client.set_phase_switching(new_value)

        self._pending_value = new_value
        self._pending_since = dt_util.utcnow()
        self.async_write_ha_state()


class KsemChargeModeSelect(CoordinatorEntity, SelectEntity):
    """Lademodus-Auswahl per WebSocket-Backfeed (nur eine WB).

    The mode itself comes from the WebSocket; the coordinator only drives
    availability.
    """

    _attr_has_entity_name = True
    _attr_name = "Charge mode"

    def __init__(self, entry_id, client, coordinator, device_info):
        super().__init__(coordinator)
        self._attr_options = list(MODE_MAP.values())
        self._entry_id = entry_id
        self._client = client
        self._attr_unique_id = f"{entry_id}_ksem_charge_mode"
        self._attr_device_info = device_info
        self._api_mode: str | None = None
        self._ws_task: asyncio.Task | None = None

    @property
    def available(self) -> bool:
        return (
            super().available
            and first_evse_from_coordinator(self.coordinator) is not None
        )

    @property
    def current_option(self) -> str | None:
        return MODE_MAP.get(self._api_mode)

    async def async_select_option(self, option: str):
        mode = REVERSE_MODE_MAP[option]
        # With a mode given, set_charge_mode() can't raise ChargeModeUnknown
        await self._client.set_charge_mode(mode=mode, entry_id=self._entry_id)
        self._api_mode = mode
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._ws_task = self.hass.async_create_background_task(
            self._listen_websocket(), f"{DOMAIN} charge mode websocket"
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._ws_task and not self._ws_task.done():
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
        self._ws_task = None
        await super().async_will_remove_from_hass()

    def _handle_ws_message(self, data) -> None:
        if not isinstance(data, dict):
            return
        if not (data.get("topic") or "").endswith("chargemode"):
            return

        msg_data = data.get("msg") or {}
        entry_data = self.hass.data[DOMAIN].get(self._entry_id)
        if entry_data is None:  # entry is being unloaded
            return
        # Cache first: set_charge_mode() relies on it for unchanged values
        entry_data["last_chargemode"] = msg_data

        mode = msg_data.get("mode")
        if mode and mode != self._api_mode:
            _LOGGER.debug("WebSocket Update: mode=%s", mode)
            self._api_mode = mode
            self.async_write_ha_state()

        quotas = entry_data.get("quota_entities", {})
        if "minpv" in quotas and "minpvpowerquota" in msg_data:
            quotas["minpv"].update_value(msg_data["minpvpowerquota"])
        if "mincharge" in quotas and "mincharginpowerquota" in msg_data:
            quotas["mincharge"].update_value(msg_data["mincharginpowerquota"])

    async def _listen_websocket(self):
        url = (
            f"ws://{self._client.host}"
            "/api/data-transfer/ws/json/json/local/config/e-mobility/chargemode"
        )
        session = async_get_clientsession(self.hass)
        failures = 0  # warn once per outage, not every 30 s

        while True:
            # The coordinators renew the token every 30 s when it expires
            token = getattr(self._client.token, "access_token", None)
            if not token:
                _LOGGER.debug("Kein Token für WebSocket verfügbar, neuer Versuch")
                await asyncio.sleep(WS_RECONNECT_DELAY)
                continue

            try:
                async with session.ws_connect(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    heartbeat=WS_HEARTBEAT,
                ) as ws:
                    await ws.send_str(f"Bearer {token}")
                    if failures:
                        _LOGGER.info("Lademodus-WebSocket wieder verbunden")
                    failures = 0
                    _LOGGER.debug("WebSocket verbunden für Lademodus")

                    async for msg in ws:
                        if msg.type == WSMsgType.TEXT:
                            try:
                                data = json.loads(msg.data)
                            except ValueError as err:
                                _LOGGER.debug("WebSocket JSON decode error: %s", err)
                                continue
                            self._handle_ws_message(data)
                        elif msg.type == WSMsgType.ERROR:
                            _LOGGER.debug("WebSocket-Fehler: %s", msg)
                            break
            except Exception as err:  # noqa: BLE001  (CancelledError passes)
                failures += 1
                _LOGGER.log(
                    logging.WARNING if failures == 1 else logging.DEBUG,
                    "Lademodus-WebSocket fehlgeschlagen (Modus bleibt beim letzten "
                    "Wert, bis die Verbindung wieder steht): %s",
                    err,
                )

            _LOGGER.debug(
                "WebSocket getrennt, Neuverbindung in %s s", WS_RECONNECT_DELAY
            )
            await asyncio.sleep(WS_RECONNECT_DELAY)
