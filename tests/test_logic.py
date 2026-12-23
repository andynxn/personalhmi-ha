import pytest

from custom_components.personalhmi import logic
from custom_components.personalhmi.logic import Command, CommandError, build_command


def test_topics():
    assert logic.state_topic("personalhmi", "sensor.solarinv_battery_soc") == "personalhmi/sensor/solarinv_battery_soc/state"
    assert logic.attribute_topic("hmi", "climate.living_room", "temperature") == "hmi/climate/living_room/temperature"
    assert logic.parse_topic("personalhmi", "personalhmi/light/kitchen/set") == ("light.kitchen", None)
    assert logic.parse_topic("personalhmi", "personalhmi/light/kitchen/brightness/set") == ("light.kitchen", "brightness")
    assert logic.parse_topic("personalhmi", "personalhmi/light/kitchen/state") is None
    assert logic.parse_topic("personalhmi", "other/light/kitchen/set") is None
    assert logic.clean_base(" /home/hmi/ ") == "home/hmi"
    assert logic.clean_base("#") == "personalhmi"
    assert logic.clean_base(None) == "personalhmi"


def test_values():
    assert logic.format_value(21.0) == "21"
    assert logic.format_value(21.5) == "21.5"
    assert logic.format_value(True) == "on"
    assert logic.format_value(None) == "unknown"
    assert logic.attribute_values("light", {"brightness": 255, "friendly_name": "x"}) == {"brightness": "100"}
    assert logic.attribute_values("climate", {"temperature": 21.5, "current_temperature": 19.0, "hvac_modes": ["heat"]}) == {
        "current_temperature": "19", "temperature": "21.5",
    }
    assert logic.attribute_values("sensor", {"unit_of_measurement": "%"}) == {}


@pytest.mark.parametrize(
    ("entity", "attr", "payload", "expected"),
    [
        ("switch.pump", None, "1", Command("switch", "turn_on", {"entity_id": "switch.pump"})),
        ("switch.pump", None, "OFF", Command("switch", "turn_off", {"entity_id": "switch.pump"})),
        ("light.kitchen", None, "true", Command("light", "turn_on", {"entity_id": "light.kitchen"})),
        ("light.kitchen", None, "toggle", Command("light", "toggle", {"entity_id": "light.kitchen"})),
        ("light.kitchen", "brightness", "40", Command("light", "turn_on", {"entity_id": "light.kitchen", "brightness_pct": 40})),
        ("light.kitchen", "brightness", "0", Command("light", "turn_off", {"entity_id": "light.kitchen"})),
        ("climate.living_room", None, "21.5", Command("climate", "set_temperature", {"entity_id": "climate.living_room", "temperature": 21.5})),
        ("climate.living_room", "temperature", "20,5", Command("climate", "set_temperature", {"entity_id": "climate.living_room", "temperature": 20.5})),
        ("number.export_limit", None, "3000", Command("number", "set_value", {"entity_id": "number.export_limit", "value": 3000.0})),
        ("input_number.target", None, "7.5", Command("input_number", "set_value", {"entity_id": "input_number.target", "value": 7.5})),
        ("cover.garage", None, "open", Command("cover", "open_cover", {"entity_id": "cover.garage"})),
        ("cover.garage", None, "0", Command("cover", "close_cover", {"entity_id": "cover.garage"})),
        ("cover.garage", "current_position", "150", Command("cover", "set_cover_position", {"entity_id": "cover.garage", "position": 100})),
        ("lock.front", None, "1", Command("lock", "lock", {"entity_id": "lock.front"})),
        ("lock.front", None, "unlock", Command("lock", "unlock", {"entity_id": "lock.front"})),
        ("button.restart", None, "1", Command("button", "press", {"entity_id": "button.restart"})),
        ("scene.evening", None, "on", Command("scene", "turn_on", {"entity_id": "scene.evening"})),
        ("select.mode", None, "Eco", Command("select", "select_option", {"entity_id": "select.mode", "option": "Eco"})),
        ("fan.bedroom", "percentage", "55", Command("fan", "set_percentage", {"entity_id": "fan.bedroom", "percentage": 55})),
    ],
)
def test_commands(entity, attr, payload, expected):
    assert build_command(entity, attr, payload) == expected


@pytest.mark.parametrize(
    ("entity", "attr", "payload"),
    [
        ("switch.pump", None, "maybe"),
        ("number.limit", None, "lots"),
        ("number.limit", None, "nan"),
        ("button.restart", None, "0"),
        ("sensor.temp", None, "1"),
        ("light.kitchen", "colour", "red"),
        ("select.mode", None, "  "),
    ],
)
def test_bad_commands(entity, attr, payload):
    with pytest.raises(CommandError):
        build_command(entity, attr, payload)


def test_controllable_list():
    assert "switch" in logic.CONTROLLABLE and "climate" in logic.CONTROLLABLE
    assert "sensor" not in logic.CONTROLLABLE


def test_catalog_sensor_battery_and_power():
    soc = logic.catalog_entries("personalhmi", "sensor.solarinv_battery_soc",
                                {"friendly_name": "Solar battery", "unit_of_measurement": "%", "device_class": "battery"}, False)
    assert soc == [{"entity_id": "sensor.solarinv_battery_soc", "name": "Solar battery",
                    "topic": "personalhmi/sensor/solarinv_battery_soc/state", "unit": "%", "min": 0.0, "max": 100.0}]
    pv = logic.catalog_entries("personalhmi", "sensor.solarinv_pv1_power", {"unit_of_measurement": "kW"}, False)
    assert pv == [{"entity_id": "sensor.solarinv_pv1_power", "name": "solarinv pv1 power",
                   "topic": "personalhmi/sensor/solarinv_pv1_power/state", "unit": "kW"}]


def test_catalog_controllable_thermostat_and_light():
    stat = logic.catalog_entries(
        "personalhmi", "climate.living_room",
        {"friendly_name": "Living room", "temperature": 21.5, "current_temperature": 19.0, "min_temp": 7, "max_temp": 35},
        True, "°C",
    )
    by_attr = {e.get("attribute"): e for e in stat}
    assert by_attr[None]["command_topic"] == "personalhmi/climate/living_room/set"
    assert "unit" not in by_attr[None]  # the state is a mode such as "heat"
    assert by_attr["temperature"] == {
        "entity_id": "climate.living_room", "attribute": "temperature", "name": "Living room setpoint",
        "topic": "personalhmi/climate/living_room/temperature", "unit": "°C", "min": 7.0, "max": 35.0,
        "command_topic": "personalhmi/climate/living_room/temperature/set",
    }
    assert "command_topic" not in by_attr["current_temperature"]
    assert by_attr["current_temperature"]["name"] == "Living room temperature"

    light = logic.catalog_entries("personalhmi", "light.kitchen", {"friendly_name": "Kitchen", "brightness": 200}, True)
    assert [e["name"] for e in light] == ["Kitchen", "Kitchen brightness"]
    assert light[1]["command_topic"] == "personalhmi/light/kitchen/brightness/set"
    assert (light[1]["unit"], light[1]["min"], light[1]["max"]) == ("%", 0.0, 100.0)


def test_catalog_number_range_and_read_only():
    n = logic.catalog_entries("hmi", "number.export_limit", {"friendly_name": "Export limit", "min": 0, "max": 5000,
                                                             "unit_of_measurement": "W"}, False)
    assert n[0]["min"] == 0.0 and n[0]["max"] == 5000.0 and "command_topic" not in n[0]
    bad = logic.catalog_entries("hmi", "number.x", {"min": "a", "max": 5}, True)
    assert "min" not in bad[0] and bad[0]["command_topic"] == "hmi/number/x/set"


def test_catalog_json_is_stable():
    a = logic.catalog_entries("p", "sensor.b", {}, False) + logic.catalog_entries("p", "sensor.a", {}, False)
    b = list(reversed(a))
    assert logic.catalog_json(a) == logic.catalog_json(b)
    assert logic.catalog_json(a).startswith('{"entities":[{"entity_id":"sensor.a"')


def test_is_stale():
    pub = {"sensor.solarinv_ambtemp"}
    assert logic.is_stale("personalhmi", "personalhmi/sensor/solarinv_battery_soc/state", pub)
    assert logic.is_stale("personalhmi", "personalhmi/climate/old/temperature", pub)
    assert not logic.is_stale("personalhmi", "personalhmi/sensor/solarinv_ambtemp/state", pub)
    assert not logic.is_stale("personalhmi", "personalhmi/light/kitchen/set", pub)
    assert not logic.is_stale("personalhmi", "personalhmi/catalog", pub)
    assert not logic.is_stale("personalhmi", "personalhmi/light/kitchen/brightness/set", pub)
    assert not logic.is_stale("personalhmi", "other/sensor/x/state", pub)
