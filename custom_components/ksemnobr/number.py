import logging

from homeassistant.components.number import NumberEntity
from homeassistant.const import PERCENTAGE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ChargeModeUnknown
from .const import DOMAIN
from .helper import first_evse_from_coordinator, setup_wallbox_entities

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    client = data["client"]
    coordinator = data["wallbox_coordinator"]

    def _entities(_wb, device_info):
        last = data.get("last_chargemode") or {}
        min_pv = KsemQuotaNumber(
            coordinator,
            client,
            device_info,
            entry.entry_id,
            key="minpvpowerquota",
            name="Min PV power",
            unique_suffix="ksem_minpvpowerquota",
            step=10,
            initial=last.get("minpvpowerquota"),
        )
        min_charge = KsemQuotaNumber(
            coordinator,
            client,
            device_info,
            entry.entry_id,
            key="mincharginpowerquota",
            name="Min charging power",
            unique_suffix="ksem_mincharginpowerquota",
            step=25,
            initial=last.get("mincharginpowerquota"),
        )
        # select.py pushes WebSocket updates into these
        data["quota_entities"] = {"minpv": min_pv, "mincharge": min_charge}
        return [min_pv, min_charge]

    setup_wallbox_entities(hass, entry, _entities, async_add_entities)


class KsemQuotaNumber(CoordinatorEntity, NumberEntity):
    """Quota of the hybrid charge mode in percent.

    The value comes from the charge mode WebSocket (see select.py); the
    coordinator only drives availability. Until the first WebSocket message
    the value is unknown instead of a misleading 0.
    """

    _attr_has_entity_name = True
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(
        self,
        coordinator,
        client,
        device_info,
        entry_id,
        *,
        key,
        name,
        unique_suffix,
        step,
        initial,
    ):
        super().__init__(coordinator)
        self._client = client
        self._entry_id = entry_id
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry_id}_{unique_suffix}"
        self._attr_device_info = device_info
        self._attr_native_step = step
        self._value = int(initial) if initial is not None else None

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        wb = first_evse_from_coordinator(self.coordinator)
        return bool(wb and wb.get("available", True))

    @property
    def native_value(self):
        return self._value

    async def async_set_native_value(self, value: float):
        try:
            await self._client.set_charge_mode(
                entry_id=self._entry_id, **{self._key: int(value)}
            )
        except ChargeModeUnknown as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="charge_mode_unknown",
            ) from err
        self._value = int(value)
        self.async_write_ha_state()

    def update_value(self, value) -> None:
        self._value = int(value)
        if self.hass:  # WebSocket may deliver before the entity is added
            self.async_write_ha_state()
