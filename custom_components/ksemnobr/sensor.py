import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .helper import (
    first_evse_from_coordinator,
    parse_wallbox_state,
    setup_wallbox_entities,
)
from .modbus_map import SENSOR_DEFINITIONS

_LOGGER = logging.getLogger(__name__)

# key: (name, unit, device class)
SENSOR_TYPES = {
    "CpuLoad": ("CPU load", "%", None),
    "CpuTemp": ("CPU temperature", "°C", SensorDeviceClass.TEMPERATURE),
    "RamFree": ("RAM free", "kB", SensorDeviceClass.DATA_SIZE),
    "RamTotal": ("RAM total", "kB", SensorDeviceClass.DATA_SIZE),
    "FlashAppFree": ("Flash app free", "B", SensorDeviceClass.DATA_SIZE),
    "FlashAppTotal": ("Flash app total", "B", SensorDeviceClass.DATA_SIZE),
    "FlashDataFree": ("Flash data free", "B", SensorDeviceClass.DATA_SIZE),
    "FlashDataTotal": ("Flash data total", "B", SensorDeviceClass.DATA_SIZE),
}

# Units of counters that only grow (resets are detected by HA)
TOTAL_UNITS = ("Wh", "kWh", "VAh", "varh")


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    smart = data["smart_coordinator"]
    wallbox = data["wallbox_coordinator"]
    modbus = data["modbus_coordinator"]
    device_info = data["device_info"]
    serial = data["serial"]

    entities: list[SensorEntity] = [
        KsemSmartmeterSensor(smart, key, name, unit, device_class, device_info, serial)
        for key, (name, unit, device_class) in SENSOR_TYPES.items()
    ]

    # Integration version sensor (from manifest.json).
    # No device_info on purpose: it must stay visible even if the
    # Smartmeter/Wallbox device is disabled by the user.
    integration = await async_get_integration(hass, DOMAIN)
    entities.append(KsemVersionSensor(str(integration.version), serial))

    # Modbus values. Wallbox registers go to the wallbox device if it is known
    # now; the device is part of the unique ID, so it must not change later.
    wb_device_info = data.get("wallbox_device_info")
    for addr, spec in SENSOR_DEFINITIONS.items():
        info = (
            wb_device_info
            if spec.get("device") == "wallbox" and wb_device_info
            else device_info
        )
        entities.append(KsemObisModbusSensor(modbus, addr, spec, info))

    async_add_entities(entities)

    def _wallbox_entities(wb, wb_info):
        uuid = wb.get("uuid")
        return [
            KsemWallboxSensor(wallbox, uuid, wb_info),
            KsemEvseAvailablePowerSensor(wallbox, wb_info),
            *(
                KsemEvseChargingPowerSensor(wallbox, wb_info, phase)
                for phase in ("l1", "l2", "l3")
            ),
        ]

    setup_wallbox_entities(hass, entry, _wallbox_entities, async_add_entities)


def _evse_state(coordinator) -> dict:
    return (coordinator.data or {}).get("evse_state") or {}


class KsemEvseAvailablePowerSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Available charging power"
    _attr_native_unit_of_measurement = "W"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, device_info):
        super().__init__(coordinator)
        self._attr_unique_id = "ksem_evse_available_power"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        return super().available and bool(_evse_state(self.coordinator))

    @property
    def native_value(self):
        curtail = _evse_state(self.coordinator).get("CurtailmentSetpoint") or {}
        try:
            total_ma = sum(curtail.get(p, 0) for p in ("l1", "l2", "l3"))
        except TypeError:
            return None
        return round((total_ma / 1000) * 230)

    @property
    def extra_state_attributes(self):
        state = _evse_state(self.coordinator)
        curtail = state.get("CurtailmentSetpoint") or {}
        power = state.get("EvChargingPower") or {}
        grid = state.get("GridPowerLimit") or {}
        pv = state.get("PVPowerLimit") or {}
        return {
            "Curtailment_L1": curtail.get("l1", 0),
            "Curtailment_L2": curtail.get("l2", 0),
            "Curtailment_L3": curtail.get("l3", 0),
            "Curtailment_total": curtail.get("total", 0),
            "ChargingPower_L1": power.get("l1", 0),
            "ChargingPower_L2": power.get("l2", 0),
            "ChargingPower_L3": power.get("l3", 0),
            "ChargingPower_total": power.get("total", 0),
            "OverloadProtectionActive": state.get("OverloadProtectionActive"),
            "GridPowerLimit": grid.get("Power"),
            "GridLimitActive": grid.get("Active"),
            "PVPowerLimit": pv.get("Power"),
            "PVLimitActive": pv.get("Active"),
        }


class KsemEvseChargingPowerSensor(CoordinatorEntity, SensorEntity):
    """Sensor for L1/L2/L3 charging power extracted from evse_state.

    TODO: api.md documents EvChargingPower in mW, this sensor reports the raw
    value as W. Compare with the Modbus "Charging power" while a car charges
    before relying on it.
    """

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "W"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, device_info, phase: str):
        super().__init__(coordinator)
        self._phase = phase  # "l1", "l2", "l3"
        self._attr_name = f"Charging power {phase.upper()}"
        self._attr_unique_id = f"ksem_evse_charging_power_{phase}"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        return super().available and bool(_evse_state(self.coordinator))

    @property
    def native_value(self):
        power = _evse_state(self.coordinator).get("EvChargingPower") or {}
        return power.get(self._phase)


class KsemSmartmeterSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key, name, unit, device_class, device_info, serial):
        super().__init__(coordinator)
        self._sensor_key = key
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_unique_id = f"{serial}_{key.lower()}"
        self._attr_device_info = device_info

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self._sensor_key)


class KsemVersionSensor(SensorEntity):
    """Static sensor exposing the installed integration version / GitHub tag."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:tag-outline"
    _attr_should_poll = False

    def __init__(self, version: str, serial):
        self._version = version
        self._attr_name = "KSEMNOBR Version"
        self._attr_unique_id = f"{serial}_integration_version"

    @property
    def native_value(self):
        return self._version

    @property
    def extra_state_attributes(self):
        return {
            "version": self._version,
            "github_tag": f"v{self._version}",
        }


class KsemWallboxSensor(CoordinatorEntity, SensorEntity):
    """Live wallbox state sensor backed by the wallbox coordinator.

    The KSEM REST ``state`` field is a compound value of the form
    ``state<Main>SubState<Sub>``. The sensor state is the *main* part
    (e.g. "Charging", "Finished", "Paused"); the sub-state and the raw
    value are exposed as attributes.
    """

    _attr_has_entity_name = True
    _attr_name = "State"

    def __init__(self, coordinator, uuid, device_info):
        super().__init__(coordinator)
        self._attr_unique_id = f"{uuid}_state"
        self._attr_device_info = device_info
        self._uuid = uuid

    def _current_evse(self) -> dict | None:
        """Find this wallbox in the coordinator data (by uuid, else first)."""
        data = self.coordinator.data or {}
        for wb in data.get("evse") or []:
            if wb.get("uuid") == self._uuid:
                return wb
        return first_evse_from_coordinator(self.coordinator)

    @property
    def native_value(self):
        """Return the main wallbox state parsed from the compound value."""
        wb = self._current_evse()
        if not wb:
            return None
        main, _sub = parse_wallbox_state(wb.get("state", ""))
        return main or "Unknown"

    @property
    def extra_state_attributes(self):
        wb = self._current_evse()
        raw = wb.get("state", "") if wb else ""
        _main, sub = parse_wallbox_state(raw)
        return {"sub_state": sub, "raw_state": raw or None}

    @property
    def available(self) -> bool:
        """Entity is available if coordinator is OK and we found the wallbox."""
        return super().available and self._current_evse() is not None


class KsemObisModbusSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, address, spec, device_info):
        super().__init__(coordinator)
        self._address = address
        self._mapping = spec.get("map")
        self._attr_name = spec["name"]
        self._attr_device_info = device_info
        ident = next(iter(device_info["identifiers"]))[1]
        self._attr_unique_id = f"{ident}_obis_{address}"

        device_class = spec.get("device_class")
        if device_class == "enum":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(self._mapping.values()) if self._mapping else []
            self._attr_native_unit_of_measurement = None
            self._attr_state_class = None
            return

        self._attr_device_class = (
            SensorDeviceClass(device_class) if device_class else None
        )
        self._attr_native_unit_of_measurement = spec.get("unit")
        if spec.get("unit") in TOTAL_UNITS:
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        elif device_class or spec.get("unit"):
            self._attr_state_class = SensorStateClass.MEASUREMENT
        else:
            # Codes without a unit (charge mode, curtailment flag): no statistics
            self._attr_state_class = None

    @property
    def native_value(self):
        val = (self.coordinator.data or {}).get(self._address)
        if not self._mapping:
            return val
        if val is None:
            return None
        mapped = self._mapping.get(int(val))
        if mapped is None:
            _LOGGER.warning(
                "%s: unmapped code %s (address %s)", self.name, val, self._address
            )
            # Return None (HA shows "unknown") instead of an undeclared
            # enum option, which HA would reject and freeze the sensor.
            return None
        return mapped
