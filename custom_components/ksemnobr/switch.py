import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .helper import setup_wallbox_entities

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator = data["wallbox_coordinator"]
    client = data["client"]

    def _entities(_wb, device_info):
        entities = [
            BatteryUsageSwitch(coordinator, client, device_info, entry.entry_id)
        ]
        for evse in (coordinator.data or {}).get("evse") or []:
            if evse.get("uuid"):
                entities.append(
                    KsemChargePauseSwitch(
                        coordinator, client, device_info, entry.entry_id, evse["uuid"]
                    )
                )
        return entities

    setup_wallbox_entities(hass, entry, _entities, async_add_entities)


class BatteryUsageSwitch(CoordinatorEntity, SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Battery usage during PV"

    def __init__(self, coordinator, client, device_info, entry_id: str):
        super().__init__(coordinator)
        self._client = client
        # Unique per config entry, if the integration is installed multiple times
        self._attr_unique_id = f"{entry_id}_ksem_battery_usage"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        # None = energyflow config could not be read in the last update
        return (
            super().available
            and (self.coordinator.data or {}).get("energyflow_config") is not None
        )

    @property
    def is_on(self):
        cfg = (self.coordinator.data or {}).get("energyflow_config") or {}
        return bool(cfg.get("batteryusage", False))

    async def async_turn_on(self, **kwargs):
        await self._client.set_battery_usage(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs):
        await self._client.set_battery_usage(False)
        await self.coordinator.async_request_refresh()


class KsemChargePauseSwitch(CoordinatorEntity, SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Pause charging"
    _attr_icon = "mdi:pause-circle"

    def __init__(self, coordinator, client, device_info, entry_id, uuid):
        super().__init__(coordinator)
        self._client = client
        self._uuid = uuid
        self._attr_device_info = device_info
        self._attr_unique_id = f"{entry_id}_pause_{uuid}"

    def _evse(self) -> dict | None:
        for wb in (self.coordinator.data or {}).get("evse") or []:
            if wb.get("uuid") == self._uuid:
                return wb
        return None

    @property
    def available(self) -> bool:
        return super().available and self._evse() is not None

    @property
    def is_on(self):
        wb = self._evse()
        if not wb:
            return None
        # Unchanged from upstream: any "Paused" in the raw state. Whether a
        # sub-state like "...SubStatePaused..." exists is not verified yet.
        return "Paused" in (wb.get("state") or "")

    async def async_turn_on(self, **kwargs):
        # Schalter AN -> Pause AKTIV -> {"pause": true}.
        await self._client.set_pause_charging(self._uuid, True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs):
        # Schalter AUS -> Pause INAKTIV -> {"pause": false}.
        await self._client.set_pause_charging(self._uuid, False)
        await self.coordinator.async_request_refresh()
