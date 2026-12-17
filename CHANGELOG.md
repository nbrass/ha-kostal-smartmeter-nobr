# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This file was started with the changes below; see the git history for earlier
changes.

## 0.7.1 - 2026-12-17

Adapted to KSEM firmware 2.8.1. The battery usage switch and the Solar Plus
values are tested on a KSEM G2 with an ENECTOR wallbox (pre-releases 0.7.1b1
and 0.7.1b2). Entity IDs and unique IDs are unchanged.

### Fixed

- **Battery usage had no effect on firmware 2.8.1** (confirmed on a KSEM G2).
  The KSEM still stores the old setting but no longer uses it. The switch now
  reads and writes the setting of the KSEM's own wallbox page. Firmware
  without it keeps using the old one.
- *Min PV power* and *Min charging power* showed the fixed values of the active
  mode outside Solar Plus Mode (0 % in Lock Mode). They show the Solar Plus
  values in every charge mode now, and the integration sends the same values as
  the KSEM web interface.
- `EvChargingPower` is in mW: the disabled per-phase sensors *Charging power
  L1/L2/L3* and the `ChargingPower_*` attributes of *Available charging power*
  were too high by a factor of 1000 and are in W now.

### Changed

- *Min PV power* and *Min charging power* can only be changed while Solar Plus
  Mode is active; otherwise the change gives an error. The KSEM drops values
  sent in another mode, so they jumped back.
- The battery usage switch is unavailable when the KSEM does not offer the
  setting or can't be read. While the battery comes before the wallbox in the
  priority list of the KSEM, switching it on gives an error: the KSEM locks the
  setting then.

### Documentation

- Registers 41168/41169 need Modbus TLS (port 802), also for reading. That is
  why the KSEM refuses them on port 502.
- Time Mode is not a mode of its own (`controlledby: 1`): the charge mode select
  shows the mode of the current time slot, not "unknown".
- When the battery usage setting applies, see the README.

## 0.7.0 - 2026-12-05

A full review of the integration, checked against KOSTAL's documentation
("Interface Description Modbus", KSEM G2 and ENECTOR manuals) and tested on a
KSEM G2 with an ENECTOR AC 3.7/11 (pre-releases 0.7.0b1 and 0.7.0b2). Unique
IDs are unchanged, so existing entities, their history and their entity IDs
are kept.

### Breaking

- **States of the enum sensors and options of the selects are keys now**,
  shown translated in the UI. Automations comparing them need the new
  values:
  - `sensor.*_status` and `sensor.*_evse_status`: e.g. `Connected` →
    `connected`, `Charging` → `charging`, **`Offline` → `no_vehicle`** (the
    KSEM documentation defines it as "no vehicle connected", not an offline
    wallbox).
  - Charge mode: `Lock Mode` → `lock`, `Power Mode` → `power`,
    `Solar Pure Mode` → `solar_pure`, `Solar Plus Mode` → `solar_plus`.
  - Phase switching: `3 Phases` → `three_phases`, `1 Phase` → `one_phase`,
    `Automatic` → `automatic`.
- **Min charging power is a select** (`minimum`, `percent_50`, `percent_75`,
  `maximum`) instead of a number in steps of 25 %: the KSEM only offers these
  four steps, 25 % was not a valid value. The old number entity is removed.
- ***Pause charging* is only on while the user paused charging** (see
  below). Automations that used it to detect any pause, e.g. Lock Mode, can
  use `sensor.*_evse_status` instead.

### Changed

- All entities use `has_entity_name`. Names are now in sentence case and are
  shown together with the device name, e.g. "Smartmeter Active power import"
  or "Wallbox Charging power". The OBIS "+/-" suffixes are spelled out as
  "import/export". **Existing installations keep their entity IDs**; new
  installations get IDs built from the device and entity names (see below),
  e.g. `sensor.smartmeter_active_power_import` or, for a wallbox device named
  "Wallbox", `select.wallbox_charge_mode`.
- The wallbox device is named after its label in the KSEM (fallback
  "Wallbox") and is linked to the Smartmeter device (by device ID; the
  identifier form `via_device` stops working in Home Assistant 2027.8 and is
  only used on releases without `via_device_id`).
- Modbus: adjacent registers are read in one request (about 30 instead of
  about 90 requests every 10 s, values of one block from the same moment),
  as the KSEM documentation recommends. A block the KSEM refuses is read
  value by value from then on.
- The Modbus "Active charge mode" (40994) is an enum (`none`, `lock`,
  `power`, `solar_pure`, `solar_plus`, `time`) instead of a raw number.
- Values that could not be read are shown as unknown/unavailable instead of
  made-up defaults (phase switching, battery usage, available charging power,
  per-phase charging power, quotas before the first WebSocket message).
- Routine log messages moved from info/warning to debug. A dropped charge mode
  WebSocket is reported once per outage instead of every 30 seconds.
- Entity names are translated (English, German) via translation keys; icons
  come from `icons.json`. Home Assistant builds the entity ID of a new entity
  from the device name and the entity name in the system language, with the
  area in front if one is chosen in the setup dialog (e.g.
  `binary_sensor.stromverteilung_enector_fahrzeug_verbunden` for a wallbox
  device *Enector* in the area *Stromverteilung* on a German system);
  existing entities keep their IDs.
- *Pause charging* shows a pause by the user only (EVSE status "paused
  manually", Modbus, every 10 s). Before, it showed any pause from the REST
  wallbox list, read every 30 s: it was on in Lock Mode, and after switching
  it the old state came back for up to a minute. After a command the switch
  now keeps the requested state until the KSEM confirms it (at most 60 s).
- Settings that are set once are configuration entities, so automatically
  generated dashboards don't show them as controls: *Battery usage during PV*,
  *Phase switching*, *Min charging power*, *Min PV power*. *Charge mode* and
  *Pause charging* stay controls.
- The REST wallbox state is called *Raw state*, is a diagnostic entity and is
  created disabled: it shows the untranslated KSEM text, and the Modbus
  *Status* and *EVSE status* show the same translated.
- *Configured charge mode* (41168) is created disabled.
- *Session duration* is shown in whole minutes (new installations; existing
  ones can change the unit in the entity settings).
- **Values most users don't need are created disabled** (new installations
  only; existing entities keep their state): per-phase values of the meter,
  reactive/apparent power and energy, power factor, frequency, CPU/memory of
  the KSEM, the Modbus charge mode code, the inverter control value sum and
  the REST per-phase charging power.
- **The "KSEMNOBR Version" sensor is removed** (also from existing
  installations). The version is shown on the integration page.
- A rejected password now asks for the new one (reauthentication) instead of
  failing for good.
- Minimum Home Assistant version 2025.2.
- Code structure follows Home Assistant core: `coordinator.py`, `entity.py`,
  `entry.runtime_data` instead of `hass.data`, `PARALLEL_UPDATES` on every
  platform, a `quality_scale.yaml` with the state of each rule.

### Fixed

- Changing *Min PV power* or *Min charging power* before the charge mode was
  known (no WebSocket message yet) sent `"mode": "lock"` and stopped charging.
  The change is now refused with an error and nothing is sent.
- Unloading or reloading the integration raised a `TypeError` (pymodbus 3.x
  `close()` is synchronous).
- The Modbus unit ID is passed with the argument name of the installed
  pymodbus version (`device_id`, `slave` or `unit`), chosen once on connect.
  The old chain of `except TypeError` retries per read is gone, as is the
  version-dependent `convert_from_registers` (own big-endian decoder).
- A register the KSEM refuses as unknown (ILLEGAL_DATA_ADDRESS, e.g.
  41168/41169 on a KSEM G2) is no longer requested every 10 s: it is asked
  again after an hour, and its sensor is unavailable meanwhile.
- When the KSEM is unreachable via Modbus, the Modbus sensors become
  unavailable instead of keeping stale values, and the connection is rebuilt
  on the next cycle.
- The select platform added its entities again on every coordinator update
  when no wallbox was known at startup. Late-added wallbox entities are now
  created exactly once on all platforms, and their listeners are removed on
  unload (before, the old coordinator kept polling after a reload).
- Wallbox entities could end up on two different wallbox devices. The device
  is now built in one place (`helper.build_wallbox_device_info`).
- Setup: an unreachable KSEM now makes Home Assistant retry
  (`ConfigEntryNotReady`), a wrong password shows a clear error
  (`ConfigEntryError`). A missing serial or MAC no longer breaks the device
  registry.
- REST client: 15 s request timeout (a hanging request blocked updates for
  minutes), responses are always released, the token is renewed 30 s before
  it expires, and a rejected login (HTTP 400/401/403) is reported as invalid
  authentication. Pausing charging no longer fails on the KSEM's non-JSON
  answer.
- Wallbox details no longer overwrite the state and label from the wallbox
  list.
- The charge mode WebSocket uses a heartbeat, so a connection the KSEM drops
  silently is detected and re-established.
- A failing switch, select or number action showed a raw network error; it
  now shows a translated message ("The KSEM did not accept the command").
- Config flow: the KSEM serial is used as unique ID, so the same meter can't
  be added twice (a changed IP address is updated instead). Spaces and a
  trailing slash in the host are removed. Error messages are translated (the
  old `auth` error had no text).

### Added

- An icon for the integration (`brand/icon.png`, `icon@2x.png`; source
  `assets/icon.svg`): a meter scale with a lightning bolt as the needle. Own
  design, not a KOSTAL logo.
- `binary_sensor.wallbox_vehicle_connected` (plug) and
  `binary_sensor.wallbox_charging`, derived from the EVSE status (49200), for
  automations such as "car plugged in".
- `sensor.wallbox_configured_charge_mode` (41168, shows *Time Mode* too) and
  `sensor.wallbox_time_mode_charge_mode` (41169), both disabled; a KSEM G2
  refuses these registers.
- `sensor.wallbox_error_code` (49202, diagnostic) and, disabled, the current
  limits of the wallbox (49216, 49224–49229).
- A warning in the log when the KSEM reports a charge mode the integration
  does not know (Time Mode), once per value.
- README: supported devices, examples, troubleshooting with the event IDs of
  the ENECTOR manual.
- Device and state classes for reactive/apparent power, power factor,
  frequency, per-phase energy, session duration, CPU temperature and memory
  sizes. Energy counters (Wh, VAh, varh) are `total_increasing` and can be
  used in the energy dashboard.
- English and German translations (`strings.json`, `translations/`).
- `hacs.json`, so the repository can be added to HACS as a custom repository.
- Discovery: a KSEM announcing itself via Zeroconf (`_ship._tcp`) is offered
  for setup, and a configured KSEM's new IP address is taken over.
- Reauthentication and reconfiguration (host, password) flows.
- Diagnostics download without password, host, serials, MAC and UUIDs.
- A wallbox the KSEM no longer lists can be deleted on its device page.
- Test suite with a mocked KSEM (`tests/`, 99 % branch coverage, snapshot
  tests per platform) and a GitHub workflow running hassfest, the HACS
  validation, ruff and the tests (fails below 95 % coverage).

### Not verified on a device

- `EvChargingPower` from the REST API is documented in mW (see `api.md`), the
  per-phase charging power sensors report it as W. On a KSEM G2 it stayed 0
  while charging in Power Mode; the Modbus charging power and currents are
  correct.
- *Pause charging* with several wallboxes (falls back to `Paused` in the raw
  REST state).
- The event IDs in the error code (only `0` seen so far).

### Removed

- `wallbox_dashboard.yaml` and its backup (private dashboards of a previous
  maintainer).

## 0.6.5

### Breaking

- Renamed the integration domain from `ksemhst` to `ksemnobr`. Home Assistant
  keys config entries and entities by domain, so existing installations are
  not migrated automatically: remove the integration and add it again via the
  config UI after updating, and update any dashboards/automations that
  reference `ksemhst_*` entity IDs.

### Fixed

- Phase switching (`Phase Switching` select entity) no longer flips back to
  the previous option while the KSEM is still applying a switch. The KSEM can
  take up to 3 minutes to execute a phase switch; the entity previously read
  the current value straight from the coordinator and forced an immediate
  refresh right after writing the new value, which read back the still-stale
  value and reverted the UI. The just-selected value is now shown
  optimistically until the coordinator confirms it or a 200s timeout is
  reached.
