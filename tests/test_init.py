"""Runs the integration inside Home Assistant's test harness with a mocked MQTT broker."""

import json
from datetime import timedelta

from unittest.mock import call

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.personalhmi.const import DOMAIN

OPTIONS = {
    "publish": ["sensor.solarinv_battery_soc", "climate.living_room"],
    "control": ["light.kitchen", "climate.living_room"],
    "base_topic": "personalhmi",
}


async def _setup(hass: HomeAssistant, options=OPTIONS) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options, title="Personal HMI")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _published(mqtt_mock) -> dict[str, str]:
    """topic -> last payload published (retained ones only)."""
    out = {}
    for c in mqtt_mock.async_publish.call_args_list:
        topic, payload, _qos, retain = c.args
        if retain:
            out[topic] = payload
    return out


async def test_publishes_current_values_and_changes(hass: HomeAssistant, mqtt_mock) -> None:
    hass.states.async_set("sensor.solarinv_battery_soc", "62", {"unit_of_measurement": "%"})
    hass.states.async_set("climate.living_room", "heat", {"temperature": 21.5, "current_temperature": 19.2})
    hass.states.async_set("light.kitchen", "on", {"brightness": 128})
    await _setup(hass)

    sent = _published(mqtt_mock)
    assert sent["personalhmi/sensor/solarinv_battery_soc/state"] == "62"
    assert sent["personalhmi/climate/living_room/state"] == "heat"
    assert sent["personalhmi/climate/living_room/temperature"] == "21.5"
    assert sent["personalhmi/climate/living_room/current_temperature"] == "19.2"
    # Controllable entities are shown too.
    assert sent["personalhmi/light/kitchen/state"] == "on"
    assert sent["personalhmi/light/kitchen/brightness"] == "50"
    assert sent["personalhmi/status"] == "online"
    catalog = json.loads(sent["personalhmi/catalog"])
    names = {e["topic"]: e for e in catalog["entities"]}
    assert names["personalhmi/sensor/solarinv_battery_soc/state"]["unit"] == "%"
    assert names["personalhmi/light/kitchen/state"]["command_topic"] == "personalhmi/light/kitchen/set"
    assert names["personalhmi/climate/living_room/temperature"]["command_topic"] == "personalhmi/climate/living_room/temperature/set"

    mqtt_mock.async_publish.reset_mock()
    hass.states.async_set("sensor.solarinv_battery_soc", "61", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    # Only the value: the catalogue hasn't changed, so it isn't re-sent.
    assert _published(mqtt_mock) == {"personalhmi/sensor/solarinv_battery_soc/state": "61"}

    # A renamed entity re-sends the catalogue.
    mqtt_mock.async_publish.reset_mock()
    hass.states.async_set("sensor.solarinv_battery_soc", "61", {"unit_of_measurement": "%", "friendly_name": "Battery"})
    await hass.async_block_till_done()
    sent = _published(mqtt_mock)
    assert '"name":"Battery"' in sent["personalhmi/catalog"]

    # Entities that weren't picked are never sent.
    mqtt_mock.async_publish.reset_mock()
    hass.states.async_set("sensor.other", "5")
    await hass.async_block_till_done()
    assert _published(mqtt_mock) == {}


async def test_commands_from_the_app(hass: HomeAssistant, mqtt_mock) -> None:
    hass.states.async_set("light.kitchen", "off")
    hass.states.async_set("switch.pump", "off")
    hass.states.async_set("climate.living_room", "heat", {"temperature": 20})
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    temp = async_mock_service(hass, "climate", "set_temperature")
    pump = async_mock_service(hass, "switch", "turn_on")
    await _setup(hass)

    async_fire_mqtt_message(hass, "personalhmi/light/kitchen/set", "1")
    async_fire_mqtt_message(hass, "personalhmi/light/kitchen/brightness/set", "30")
    async_fire_mqtt_message(hass, "personalhmi/light/kitchen/set", "OFF")
    async_fire_mqtt_message(hass, "personalhmi/climate/living_room/temperature/set", "22.5")
    # Not in the control list: ignored.
    async_fire_mqtt_message(hass, "personalhmi/switch/pump/set", "1")
    # Nonsense: ignored, no crash.
    async_fire_mqtt_message(hass, "personalhmi/light/kitchen/set", "banana")
    await hass.async_block_till_done()

    assert [c.data for c in on] == [{"entity_id": "light.kitchen"}, {"entity_id": "light.kitchen", "brightness_pct": 30}]
    assert [c.data for c in off] == [{"entity_id": "light.kitchen"}]
    assert [c.data for c in temp] == [{"entity_id": "climate.living_room", "temperature": 22.5}]
    assert pump == []


async def test_unload_marks_offline(hass: HomeAssistant, mqtt_mock) -> None:
    hass.states.async_set("sensor.solarinv_battery_soc", "62")
    entry = await _setup(hass)
    mqtt_mock.async_publish.reset_mock()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert call("personalhmi/status", "offline", 0, True) in mqtt_mock.async_publish.call_args_list
    # No more updates after unloading.
    mqtt_mock.async_publish.reset_mock()
    hass.states.async_set("sensor.solarinv_battery_soc", "10")
    await hass.async_block_till_done()
    assert _published(mqtt_mock) == {}


async def test_setup_screens(hass: HomeAssistant, mqtt_mock) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"publish": [], "control": []})
    assert result["errors"] == {"base": "nothing_selected"}
    hass.states.async_set("sensor.solarinv_battery_soc", "62")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"publish": ["sensor.solarinv_battery_soc"], "control": [], "base_topic": " personalhmi/ "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {"publish": ["sensor.solarinv_battery_soc"], "control": [], "base_topic": "personalhmi"}
    await hass.async_block_till_done()
    assert _published(mqtt_mock)["personalhmi/sensor/solarinv_battery_soc/state"] == "62"

    # Only one bridge.
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "single_instance_allowed"

    # Configure: add a sensor; the bridge reloads and sends it.
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    hass.states.async_set("sensor.solarinv_load_power", "0.47")
    opt = await hass.config_entries.options.async_init(entry.entry_id)
    assert opt["type"] is FlowResultType.FORM
    opt = await hass.config_entries.options.async_configure(
        opt["flow_id"], {"publish": ["sensor.solarinv_battery_soc", "sensor.solarinv_load_power"], "control": [], "base_topic": "personalhmi"}
    )
    assert opt["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _published(mqtt_mock)["personalhmi/sensor/solarinv_load_power/state"] == "0.47"


async def test_clears_topics_of_removed_entities(hass: HomeAssistant, mqtt_mock) -> None:
    hass.states.async_set("sensor.solarinv_battery_soc", "62")
    await _setup(hass, {"publish": ["sensor.solarinv_battery_soc"], "control": [], "base_topic": "personalhmi"})
    # What the broker still holds from before: one removed sensor, one kept, a retained command.
    async_fire_mqtt_message(hass, "personalhmi/sensor/old_sensor/state", "5", retain=True)
    async_fire_mqtt_message(hass, "personalhmi/climate/old/temperature", "21", retain=True)
    async_fire_mqtt_message(hass, "personalhmi/sensor/solarinv_battery_soc/state", "62", retain=True)
    async_fire_mqtt_message(hass, "personalhmi/light/kitchen/set", "1", retain=True)
    async_fire_mqtt_message(hass, "personalhmi/sensor/live_only/state", "1", retain=False)
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert _published(mqtt_mock) == {
        "personalhmi/sensor/old_sensor/state": "",
        "personalhmi/climate/old/temperature": "",
    }


async def test_needs_mqtt(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "mqtt_required"
