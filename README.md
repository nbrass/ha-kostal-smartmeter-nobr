# Kostal Smartmeter and Enector Integration for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=white)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/nbrass/ha-kostal-smartmeter-nobr?style=for-the-badge)](https://github.com/nbrass/ha-kostal-smartmeter-nobr/releases)
[![Validate](https://img.shields.io/github/actions/workflow/status/nbrass/ha-kostal-smartmeter-nobr/validate.yml?branch=main&style=for-the-badge&label=validate)](https://github.com/nbrass/ha-kostal-smartmeter-nobr/actions/workflows/validate.yml)

Local integration of the **KOSTAL Smart Energy Meter (KSEM)** and a connected
**KOSTAL ENECTOR** wallbox, using the KSEM's REST API, its WebSocket and
Modbus TCP. No cloud.

Typical uses: grid import/export and PV surplus in the energy dashboard, a
notification when the car is plugged in, switching the charge mode from an
automation (e.g. Solar Pure by day, Power Mode at night), pausing charging.

This is a fork of [MeisterTR/ha-kostal-smartmeter](https://github.com/MeisterTR/ha-kostal-smartmeter)
(via HenrikSte's `ksemhst` fork) with its own domain `ksemnobr`, so it can be
installed next to the original. See the [CHANGELOG](CHANGELOG.md) for what
changed.

---

## 🔌 Supported devices

| Device | Notes |
|---|---|
| KOSTAL Smart Energy Meter **G2** (KSEM G2) | used during development |
| KOSTAL Smart Energy Meter (first generation) | not tested; the Modbus registers are the same, the REST API may differ |
| KOSTAL **ENECTOR AC 3.7/11** (G1) | connected to the KSEM via RS485; the charge modes need the KSEM activation code *KOSTAL Wallbox ENECTOR G1* |
| KOSTAL **ENECTOR AC G2** | connected to the KSEM via LAN, added in the KSEM's device manager; no activation code needed |

The wallbox is always read and controlled **through the KSEM**, never
directly. The KSEM must control the wallbox; mixed control with a PLENTICORE
G3 (MDC) is not supported by KOSTAL.

---

## 📁 Installation

### 📦 Marketplace / HACS (custom repository)

Add `https://github.com/nbrass/ha-kostal-smartmeter-nobr` as a custom
repository of type *Integration*, then download **Kostal Smartmeter NoBr**
and restart Home Assistant:

- Home Assistant 2026.11 and later: *Marketplace* (which replaced HACS) →
  *⋮* (top right) → *Custom repositories*.
- Older versions with HACS: *⋮ → Custom repositories*, or the button below.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nbrass&repository=ha-kostal-smartmeter-nobr&category=Integration)

### 🧰 Manual installation

1. Download the latest release (`ksemnobr.zip`) or clone this repository.
2. Copy the folder `custom_components/ksemnobr/` into the `custom_components/`
   folder of your Home Assistant configuration directory.
3. Restart Home Assistant.

### ⚙️ Setup

A KSEM in the local network is usually found on its own (Zeroconf, it
announces itself as an EEBus/SHIP device): *Settings → Devices & services*
then shows it as discovered, and only the password is asked for.
Otherwise: *Add integration → Kostal Smartmeter NoBr*.

| Parameter | Description |
|---|---|
| Host | IP address or host name of the KSEM, e.g. `192.168.1.60` |
| Password | Password of the KSEM web interface (user `admin`) |

Modbus TCP must be enabled on the KSEM: *Modbus settings → Modbus TCP →
Slave* on, **encryption (TLS) off** (port 502, unit 1).

- **IP address changed:** a discovered KSEM is followed automatically.
  Otherwise use *⋮ → Reconfigure* on the integration.
- **Password changed:** Home Assistant asks for the new one (*Repairs* /
  the integration shows "Reauthentication required").

### 🗑️ Removal

*Settings → Devices & services → Kostal Smartmeter NoBr → ⋮ → Delete*.
This removes the devices and entities; their history stays in the database
until it is purged. If installed via the Marketplace or HACS, also remove the
custom repository there, otherwise delete `custom_components/ksemnobr/`, then restart Home Assistant.
A wallbox the KSEM no longer lists can be deleted on its device page.

---

## 🔧 What you get

Devices: **Smartmeter** and, if the KSEM knows a wallbox, a wallbox device
named after its label in the KSEM (**Wallbox** if it has none). Entity names
are translated (English, German). Home Assistant builds the entity ID of a
new entity from the device name and the entity name in the system language,
and puts the area in front if one is chosen in the setup dialog: e.g. a
wallbox device *Enector* in the area *Stromverteilung* on a German system got
`binary_sensor.stromverteilung_enector_fahrzeug_verbunden`. The entity IDs
below only show the pattern (devices *Smartmeter* and *Wallbox*, no area,
English). Automations should use the IDs shown on the device page.

Data is polled: Modbus every 10 s, REST every 30 s. The charge mode and its
quotas are pushed by the KSEM over a WebSocket.

Values most users don't need are created **disabled**; enable them on the
device page: per-phase values of the meter, reactive and apparent power and
energy, power factor, frequency, CPU/memory of the KSEM, the active and the
configured charge mode, the Time Mode slot mode, the inverter control value
sum, the raw REST wallbox state, the REST per-phase charging power and the
current limits of the wallbox.

| Entity | Source | Notes |
|---|---|---|
| `sensor.smartmeter_active_power_import` / `_export`, per phase, reactive/apparent power, voltage, current, power factor, frequency | Modbus, 10 s | |
| `sensor.smartmeter_active_energy_import` / `_export` (and per phase) | Modbus | `total_increasing`, usable in the energy dashboard |
| `sensor.smartmeter_sum_*`, `sensor.smartmeter_grid_power_total`, `sensor.smartmeter_system_state_of_charge` | Modbus | KOSTAL "sum" registers |
| `sensor.smartmeter_cpu_load`, `_cpu_temperature`, memory | REST, 30 s | diagnostic |
| `binary_sensor.wallbox_vehicle_connected` | Modbus | on while a vehicle is plugged in (EVSE status not "no vehicle") |
| `binary_sensor.wallbox_charging` | Modbus | on while the vehicle charges (EVSE status "charging"; at the start the status can be "probing" for a short time while current already flows) |
| `sensor.wallbox_evse_status` | Modbus | enum, register 49200: `no_vehicle`, `charging`, `probing`, `paused_control`, `paused_manual`, `paused_lock_mode`, `finished_charging_enabled`, `error_communication`, … |
| `sensor.wallbox_status` | Modbus | enum, register 49206: `no_vehicle`, `connected`, `paused`, `probing`, `charging`, `communication_error`, `service_mode`, `unknown` |
| `sensor.wallbox_error_code` | Modbus | diagnostic, event ID of the wallbox, `0` = no error (see [Troubleshooting](#-troubleshooting)) |
| `sensor.wallbox_configured_charge_mode` | Modbus | disabled; enum: `lock`, `power`, `solar_pure`, `solar_plus`, `time`, `none` (no comfort functions). Unavailable where the KSEM refuses the register |
| `sensor.wallbox_raw_state` | REST | disabled, diagnostic; untranslated KSEM text, e.g. `Connected`, `Charging`; sub-state as attribute |
| `sensor.wallbox_charging_power`, `_charged_energy`, `_session_duration` (shown in minutes on new installations), charging current per phase | Modbus | |
| `sensor.wallbox_available_charging_power` | REST | curtailment details as attributes |
| `sensor.wallbox_charging_power_l1/l2/l3` | REST | disabled; showed 0 W while charging in Power Mode on a KSEM G2, use the Modbus charging power and currents instead |
| `select.wallbox_charge_mode` | WebSocket / REST | `lock`, `power`, `solar_pure`, `solar_plus` (shown as Lock/Power/Solar Pure/Solar Plus Mode) |
| `select.wallbox_min_charging_power` | WebSocket / REST | configuration; Solar Plus mode: `minimum`, `percent_50`, `percent_75`, `maximum` of the vehicle's charging power (the only steps the KSEM offers) |
| `number.wallbox_min_pv_power` | WebSocket / REST | configuration; Solar Plus mode: share of PV power before charging starts, 0–100 % in steps of 10 |
| `select.wallbox_phase_switching` | REST | configuration; `three_phases`, `one_phase`, `automatic` |
| `switch.wallbox_pause_charging` | REST / Modbus | on while charging is paused by the user (EVSE status `paused_manual`); after a command it shows the requested state until the KSEM confirms it (at most 60 s) |
| `switch.wallbox_battery_usage_during_pv` | REST | configuration; whether the wallbox may use the home battery (see [below](#battery-usage)). Unavailable if the KSEM does not offer the setting |

Enum states and select options are keys (as above) that automations use;
the UI shows them translated.

The charge mode and the quotas are only sent by the KSEM when they change.
Until the first message after a (re)start they are unknown, and changing a
quota is refused, so the integration never overwrites the charge mode with a
guess.

The minimum charging power and the minimum PV power show the Solar Plus values
in every charge mode, but can only be changed while Solar Plus Mode is active;
otherwise the change is refused with an error. The KSEM (seen on firmware
2.8.1) drops values sent in another mode and restores the last ones when Solar
Plus is selected.

**Phase switching** interrupts charging for about 3 minutes; the select shows
the new value meanwhile. KOSTAL warns that some vehicles do not support a
phase switch while charging (risk of damage): ask the vehicle maker before
using `automatic`.

Selecting a charge mode or changing a quota ends Time Mode and the tariff
control of the KSEM, as it does in the KSEM web interface. While one of them is
active, the select shows the charge mode it currently uses.

#### Battery usage

By default the setting only applies in Solar Pure Mode. According to KOSTAL it
applies in every charge mode with a PLENTICORE G3 from firmware 03.06. In the
KSEM firmware 2.8.1 that depends on two settings in the KSEM *Device manager*:
the inverter is added as a PLENTICORE G3 (not as another series) and *Limit
inverter* is on. Otherwise the wallbox page of the KSEM says that the power of
the battery can't be controlled directly, and the wallbox uses the battery in
all modes but Solar Pure. (Seen on a KSEM G2 with a PLENTICORE M G3 that was
added as "PLENTICORE plus G1/G2": after deleting it and adding it as a G3 the
priority list could be changed.)

If the battery comes before the wallbox in the priority list of the KSEM, the
setting is locked to off; switching it on in Home Assistant gives an error.

### Not verified on a device

- The REST value `EvChargingPower` (per-phase charging power sensors) is in mW
  according to the KSEM web interface and converted to W. On a KSEM G2 it stayed
  0 while charging in Power Mode; whether it is filled in the solar modes is
  open.
- That the error code register (49202) carries the event IDs of the ENECTOR
  manual (only `0` seen so far).
- *Pause charging* with several wallboxes: the Modbus block belongs to one of
  them, so the switch falls back to `Paused` in the raw REST state.

Seen on a KSEM G2 with an ENECTOR AC 3.7/11 (Dec 2026):

- Plugged in while in Lock Mode: EVSE status "paused, waiting for the charge
  to start". Switching to Power Mode: charging about 10 s later.
- Switching to Lock Mode while charging: "paused (control)", the power ramps
  down to 0 W within about a minute; *Pause charging* stays off.
- Pausing and resuming: "paused manually", then charging again.
- The Modbus charging power (about 10.6 kW on three phases at 3 × 15.1 A) is
  plausible against the meter. The Modbus charging power register (49246)
  is in mW as documented.
- The KSEM refuses 41168/41169 (configured charge mode, Time Mode charge
  mode) with ILLEGAL_DATA_ADDRESS, because they need Modbus TLS; the integration then asks only once an hour and shows
  the sensors as unavailable.

Reports with real values are welcome.

### Diagnostics

*Device page → ⋮ → Download diagnostics* gives everything the KSEM delivered
(REST, Modbus, charge mode). Password, host, serial numbers, MAC address and
wallbox UUIDs are removed.

### Known limitations

- Only the first wallbox the KSEM lists gets entities. Its Modbus values are
  read from the first dynamic register block (49152): the KSEM places a new
  block at the lowest free address and keeps blocks of offline devices, so
  with a second or replaced wallbox (or after *Defragment* in the Modbus
  mapping) the block may belong to another wallbox.
- *Time Mode* can't be selected. While it is active the charge mode select
  shows the mode of the current time slot.
- Modbus with TLS (port 802) is not supported.
- Discovery uses the KSEM's SHIP announcement (`_ship._tcp`, model
  `KSEM*`); the number in it is taken as the serial. Seen on a KSEM G2.
- The charge mode is unknown after a restart until the KSEM sends it.

---

## 💡 Examples

Notification when the car is plugged in, with the current charge mode (the
select's state is the option key, e.g. `lock`):

```yaml
alias: Car plugged in
triggers:
  - trigger: state
    entity_id: binary_sensor.wallbox_vehicle_connected
    from: "off"
    to: "on"
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: Car plugged in
      message: >-
        Charge mode: {{ states('select.wallbox_charge_mode') }}
mode: single
```

Solar charging by day, full power at night:

```yaml
alias: Wallbox charge mode by time of day
triggers:
  - trigger: time
    at: "07:00:00"
    id: day
  - trigger: time
    at: "20:00:00"
    id: night
actions:
  - action: select.select_option
    target:
      entity_id: select.wallbox_charge_mode
    data:
      option: "{{ 'solar_pure' if trigger.id == 'day' else 'power' }}"
mode: single
```

The KSEM's own *Time Mode* does the same without Home Assistant; while it is
active the charge mode can't be changed by the optional wallbox button.

---

## 🩺 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| All Modbus entities unavailable, REST entities fine | Modbus TCP slave off, or encryption (TLS) on: with TLS the KSEM only answers on port 802. *Modbus settings → Modbus TCP*. |
| Setup fails with "invalid authentication" | Password of the KSEM web interface (user `admin`). |
| Wallbox Modbus values zero, missing or of another wallbox | See the dynamic register block under *Known limitations*; check *Modbus settings → Modbus mapping → Dynamic*: the wallbox must start at 49152. |
| `sensor.wallbox_status` is `no_vehicle` | Not an error: the KSEM documentation calls it "Offline", meaning no vehicle is connected. |
| Charge mode select unknown | Right after a restart until the KSEM sends the mode, or *Time Mode* is active (see the log). |
| Lock Mode can't be lifted | KOSTAL: restart the wallbox with its circuit breaker. |
| Red LED of the wallbox blinks | Unplug, wait about 20 s, plug in again; let an overheated wallbox cool down. |

`sensor.wallbox_error_code` shows the event ID of the wallbox (ENECTOR
manual, chapter *Troubleshooting*); `0` means no error:

| Event ID | Meaning |
|---|---|
| 2005, 2009 | Vehicle not compatible |
| 2010, 2011, 2050–2052, 2414, 2415, 2426 | Restart charging (2011 "CP EV out of signaled duty range": raise the minimum charging current in the KSEM's wallbox settings, 6–16 A) |
| 2100, 2101 | Plug the cable in again or try another cable |
| 2300–2305 | Check the AC grid connection |
| 450, 2001 | Check the installation |
| 2323 | Check the configuration (DIP switches) |
| 13, 21–23, 25, 2416, 2417, 2421, 2422 | Contact the KOSTAL service |
| 2, 14–19, 32, 1300, 2008, 33072, 33296 | No action; contact support if it persists |

If that does not help, download the diagnostics (see above) and open an
issue.

---

## 🧪 Development

Use Python 3.14: the pinned test requirements bring Home Assistant 2026.10,
which is not available for newer Python versions.

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check custom_components tests
.venv/bin/pytest --cov=custom_components/ksemnobr --cov-branch --cov-report=term-missing
```

The tests mock the KSEM (REST via `aioclient_mock`, Modbus and the charge
mode WebSocket replaced by fakes), no device is needed. Entity attributes are
checked with snapshots (`tests/snapshots/`); after an intended change run
`pytest --snapshot-update` and review the diff. CI fails below 95 % coverage.
`api.md` documents the (unofficial) KSEM API.

The icon is drawn in `assets/icon.svg` and exported to
`custom_components/ksemnobr/brand/icon.png` (256 × 256) and `icon@2x.png`
(512 × 512), e.g. with `resvg`.

---

## 📄 License

```text
MIT License

Copyright (c) 2025 MeisterTR

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.