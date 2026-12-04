"""Switches of the wallbox: battery usage during PV, pause charging."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import KsemClient
from .coordinator import KsemConfigEntry, KsemWallboxCoordinator
from .entity import KsemEntity, KsemWallboxEntity, ksem_command
from .helper import setup_wallbox_entities

# Writes go to one device: one at a time
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KsemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    data = entry.runtime_data
    coordinator = data.wallbox

    def _entities(_wb: dict, device_info: DeviceInfo) -> list[SwitchEntity]:
        entities: list[SwitchEntity] = [
            BatteryUsageSwitch(coordinator, data.client, device_info, entry.entry_id)
        ]
        entities.extend(
            KsemChargePauseSwitch(
                coordinator, data.client, device_info, entry.entry_id, evse["uuid"]
            )
            for evse in (coordinator.data or {}).get("evse") or []
            if evse.get("uuid")
        )
        return entities

    setup_wallbox_entities(entry, _entities, async_add_entities)


class BatteryUsageSwitch(KsemWallboxEntity, SwitchEntity):
    """Whether the home battery may charge the car in the PV modes."""

    _attr_translation_key = "battery_usage_during_pv"

    def __init__(
        self,
        coordinator: KsemWallboxCoordinator,
        client: KsemClient,
        device_info: DeviceInfo,
        entry_id: str,
    ) -> None:
        # Unique per config entry, if the integration is installed multiple times
        super().__init__(coordinator, device_info, f"{entry_id}_ksem_battery_usage")
        self._client = client

    @property
    def available(self) -> bool:
        # None = energy flow config could not be read in the last update
        return (
            super().available
            and (self.coordinator.data or {}).get("energyflow_config") is not None
        )

    @property
    def is_on(self) -> bool:
        cfg = (self.coordinator.data or {}).get("energyflow_config") or {}
        return bool(cfg.get("batteryusage", False))

    @ksem_command
    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._client.set_battery_usage(True)
        await self.coordinator.async_request_refresh()

    @ksem_command
    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._client.set_battery_usage(False)
        await self.coordinator.async_request_refresh()


class KsemChargePauseSwitch(KsemEntity[KsemWallboxCoordinator], SwitchEntity):
    """Pause charging of one wallbox."""

    _attr_translation_key = "pause_charging"

    def __init__(
        self,
        coordinator: KsemWallboxCoordinator,
        client: KsemClient,
        device_info: DeviceInfo,
        entry_id: str,
        uuid: str,
    ) -> None:
        super().__init__(coordinator, device_info, f"{entry_id}_pause_{uuid}")
        self._client = client
        self._uuid = uuid

    def _evse(self) -> dict[str, Any] | None:
        for wb in (self.coordinator.data or {}).get("evse") or []:
            if wb.get("uuid") == self._uuid:
                return wb
        return None

    @property
    def available(self) -> bool:
        return super().available and self._evse() is not None

    @property
    def is_on(self) -> bool | None:
        wb = self._evse()
        if not wb:
            return None
        # Unchanged from upstream: any "Paused" in the raw state. Whether a
        # sub-state like "...SubStatePaused..." exists is not verified yet.
        return "Paused" in (wb.get("state") or "")

    @ksem_command
    async def async_turn_on(self, **kwargs: Any) -> None:
        # Switch on = pause active
        await self._client.set_pause_charging(self._uuid, True)
        await self.coordinator.async_request_refresh()

    @ksem_command
    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._client.set_pause_charging(self._uuid, False)
        await self.coordinator.async_request_refresh()
