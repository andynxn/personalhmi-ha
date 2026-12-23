<img src="custom_components/personalhmi/brand/icon.png" alt="" width="96" align="right">

# Personal HMI for Home Assistant

Show your Home Assistant sensors in the **Personal HMI** Android app, and let the app switch
lights, set the thermostat and more. Pick your entities from a list, with no YAML.

It sends each entity you pick to your MQTT broker straight away, and again whenever it changes.
In the app, **Browse topics** lists them by name, so you just tap the one you want.

## What you need

- Home Assistant 2024.11 or newer, with the **MQTT** integration set up (for example with the
  Mosquitto broker app, called an add-on in older versions).
- The Personal HMI app with an MQTT connection to the same broker.

## Install

### From the Marketplace (newer Home Assistant)

1. In Home Assistant's **Marketplace**, choose **Add from a GitHub link**.
2. Paste `https://github.com/andynxn/personalhmi-ha` and press **Add**.
3. Restart Home Assistant if asked.

### With HACS (older Home Assistant)

1. HACS → ⋮ → **Custom repositories**, add this repository's URL, type **Integration**.
2. Find **Personal HMI** in HACS and download it.
3. Restart Home Assistant.

### By hand

Copy the `custom_components/personalhmi` folder into your Home Assistant `config/custom_components`
folder (create `custom_components` if it isn't there), then restart Home Assistant.

## Set up

1. **Settings → Devices & services → Add integration → Personal HMI.**
2. **Show in the app:** pick the sensors and anything else you want to see, e.g. your battery level,
   solar power, temperatures, door sensors.
3. **The app may control:** pick what the app is allowed to switch or set, e.g. lights, switches,
   a thermostat. These are shown in the app too.
4. Submit. To change the list later, open the integration and press **Configure**.

## In the app

1. Add an **MQTT broker** connection to the same broker Home Assistant uses.
2. Add an item, open its settings and tap **Browse topics…**. Your entities are listed by their
   Home Assistant names with their current value and unit, e.g. *Solar battery 62 %*. Tap one.
3. The app fills in the item for you: the topic, its name, the unit, the range (for bars, dials
   and sliders) and, for things the app may control, the topic it sends commands to.

## Topics

`personalhmi` is the default prefix; you can change it when setting up.

| What | Topic | Example |
|---|---|---|
| State | `personalhmi/<domain>/<name>/state` | `personalhmi/sensor/solar_battery_soc/state` → `62` |
| Attribute | `personalhmi/<domain>/<name>/<attribute>` | `personalhmi/climate/living_room/temperature` → `21.5` |
| Command | `personalhmi/<domain>/<name>/set` | `personalhmi/light/kitchen/set` ← `1` |
| Attribute command | `personalhmi/<domain>/<name>/<attribute>/set` | `personalhmi/light/kitchen/brightness/set` ← `40` |
| Bridge status | `personalhmi/status` | `online` / `offline` |
| Catalogue | `personalhmi/catalog` | JSON: every topic above with its name, unit, range and command topic |

States and attributes are retained, so the app shows them as soon as it connects. When you
take an entity off the list, its topics are cleared from the broker, so it disappears from the
app's Browse topics.

Attributes sent: thermostats (`temperature`, `current_temperature`, `target_temp_low`,
`target_temp_high`, `current_humidity`), lights (`brightness` in %), covers
(`current_position`), fans (`percentage`), humidifiers (`humidity`), media players
(`volume_level` in %), water heaters (`temperature`, `current_temperature`).

### Commands the app can send

| Entity | Message | Does |
|---|---|---|
| switch, light, fan, input_boolean, automation, siren, humidifier, media player | `1`/`0`, `on`/`off`, `true`/`false`, `toggle` | Turn on / off / toggle |
| light `…/brightness/set` | `0`–`100` | Brightness in % (`0` turns it off) |
| climate, water heater | a number | Set the target temperature |
| number, input_number | a number | Set the value |
| cover, valve | `open`, `close`, `stop`, `1`/`0`; cover `…/current_position/set` `0`–`100` | Move |
| lock | `lock`, `unlock`, `1`/`0` | Lock / unlock |
| button, input_button, scene, script | `1` / `on` | Press / run |
| select, input_select | the option's name | Choose it |
| fan `…/percentage/set` | `0`–`100` | Speed |

Only entities in **The app may control** accept commands. Anything else is ignored and logged.

### Catalogue

`personalhmi/catalog` (retained) describes every published topic, so apps can show friendly
names. It's re-sent only when a name, unit or range changes.

```json
{"version": 1, "entities": [
  {"entity_id": "sensor.solar_battery_soc", "name": "Solar battery", "topic": "personalhmi/sensor/solar_battery_soc/state",
   "unit": "%", "min": 0.0, "max": 100.0},
  {"entity_id": "climate.living_room", "attribute": "temperature", "name": "Living room setpoint",
   "topic": "personalhmi/climate/living_room/temperature", "unit": "°C", "min": 7.0, "max": 35.0,
   "command_topic": "personalhmi/climate/living_room/temperature/set"}
]}
```

It works with any MQTT client: Node-RED, ESP32 displays or your own scripts can use the same
topics.

## Security

Anyone who can publish to your MQTT broker can send these commands, so keep the broker
password-protected and don't open port 1883 to the internet. For access away from home, use a
VPN or a broker with TLS.

## Licence

MIT. See [LICENSE](LICENSE).
