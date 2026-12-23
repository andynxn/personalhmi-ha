"""Topic names, values and commands for the Personal HMI bridge.

Plain Python with no Home Assistant imports, so it can be tested on its own.

Topics (base topic "personalhmi" by default):
  personalhmi/<domain>/<object_id>/state          the entity's state, e.g. 62 or on
  personalhmi/<domain>/<object_id>/<attribute>    a few useful attributes, e.g. a thermostat setpoint
  personalhmi/<domain>/<object_id>/set            commands from the app (controllable entities only)
  personalhmi/<domain>/<object_id>/<attribute>/set
  personalhmi/status                              online / offline
  personalhmi/catalog                             JSON list of everything above with friendly
                                                  names, units and ranges (read by the app)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BASE_TOPIC = "personalhmi"

# Attributes published next to the state, per domain. Light brightness is sent as 0-100 %.
ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "climate": ("current_temperature", "temperature", "target_temp_low", "target_temp_high", "current_humidity"),
    "water_heater": ("current_temperature", "temperature"),
    "light": ("brightness",),
    "cover": ("current_position",),
    "fan": ("percentage",),
    "humidifier": ("humidity", "current_humidity"),
    "media_player": ("volume_level",),
}

TRUE_WORDS = {"1", "on", "true", "yes", "open", "start", "high", "active", "running"}
FALSE_WORDS = {"0", "off", "false", "no", "close", "closed", "stop", "stopped", "low", "inactive"}

# Domains that can be switched on and off.
ON_OFF = {"switch", "light", "fan", "input_boolean", "automation", "siren", "humidifier", "media_player", "remote"}
# Domains where any "on" command presses / runs once.
PRESS = {"button": ("button", "press"), "input_button": ("input_button", "press"),
         "scene": ("scene", "turn_on"), "script": ("script", "turn_on")}
# Domains that can be controlled at all (offered in the "control" list).
CONTROLLABLE = sorted(ON_OFF | set(PRESS) | {
    "number", "input_number", "climate", "water_heater", "cover", "lock", "valve",
    "select", "input_select", "input_text", "text",
})


def clean_base(base: str | None) -> str:
    b = (base or "").strip().strip("/")
    for bad in "+#":
        b = b.replace(bad, "")
    return b or DEFAULT_BASE_TOPIC


def entity_path(entity_id: str) -> str:
    """sensor.solar_soc -> sensor/solar_soc"""
    domain, _, obj = entity_id.partition(".")
    return f"{domain}/{obj}"


def state_topic(base: str, entity_id: str) -> str:
    return f"{base}/{entity_path(entity_id)}/state"


def attribute_topic(base: str, entity_id: str, attribute: str) -> str:
    return f"{base}/{entity_path(entity_id)}/{attribute}"


def status_topic(base: str) -> str:
    return f"{base}/status"


def is_stale(base: str, topic: str, published: set[str]) -> bool:
    """A retained state or attribute topic of ours whose entity is no longer published
    (taken off the list), so it should be cleared. Commands (…/set) are left alone."""
    prefix = base + "/"
    if not topic.startswith(prefix):
        return False
    parts = topic[len(prefix):].split("/")
    if len(parts) != 3 or parts[2] == "set" or not parts[0] or not parts[1]:
        return False
    return f"{parts[0]}.{parts[1]}" not in published


def catalog_topic(base: str) -> str:
    return f"{base}/catalog"


def command_filters(base: str) -> list[str]:
    """MQTT subscriptions that catch every command topic."""
    return [f"{base}/+/+/set", f"{base}/+/+/+/set"]


def format_value(value: Any) -> str:
    """Text for an MQTT message: numbers without needless decimals, True/False as on/off."""
    if value is None:
        return "unknown"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(round(value, 6))
    return str(value)


def attribute_values(domain: str, attributes: dict[str, Any]) -> dict[str, str]:
    """The attributes worth publishing for this domain, as message text."""
    out: dict[str, str] = {}
    for name in ATTRIBUTES.get(domain, ()):
        if name not in attributes or attributes[name] is None:
            continue
        value = attributes[name]
        if domain == "light" and name == "brightness":
            value = round(float(value) * 100 / 255)
        elif domain == "media_player" and name == "volume_level":
            value = round(float(value) * 100)
        out[name] = format_value(value)
    return out


@dataclass
class Command:
    """A Home Assistant service call."""

    domain: str
    service: str
    data: dict[str, Any] = field(default_factory=dict)


class CommandError(ValueError):
    """The message can't be turned into a command; the text says why."""


def parse_topic(base: str, topic: str) -> tuple[str, str | None] | None:
    """personalhmi/light/kitchen/set -> ("light.kitchen", None);
    personalhmi/light/kitchen/brightness/set -> ("light.kitchen", "brightness")."""
    prefix = base + "/"
    if not topic.startswith(prefix) or not topic.endswith("/set"):
        return None
    parts = topic[len(prefix):-len("/set")].split("/")
    if len(parts) == 2:
        return f"{parts[0]}.{parts[1]}", None
    if len(parts) == 3:
        return f"{parts[0]}.{parts[1]}", parts[2]
    return None


def truthy(payload: str) -> bool:
    p = payload.strip().lower()
    if p in TRUE_WORDS:
        return True
    if p in FALSE_WORDS:
        return False
    try:
        return float(p) != 0
    except ValueError as err:
        raise CommandError(f"expected on/off, got {payload!r}") from err


def number(payload: str) -> float:
    try:
        v = float(payload.strip().replace(",", "."))
    except ValueError as err:
        raise CommandError(f"expected a number, got {payload!r}") from err
    if v != v or v in (float("inf"), float("-inf")):
        raise CommandError("expected a number")
    return v


def build_command(entity_id: str, attribute: str | None, payload: str) -> Command:
    """Turns a message from the app into a service call, or raises CommandError."""
    domain = entity_id.partition(".")[0]
    target = {"entity_id": entity_id}
    p = payload.strip()

    if attribute is not None:
        if domain in ("climate", "water_heater") and attribute in ("temperature", "target_temp_low", "target_temp_high"):
            return Command(domain, "set_temperature", {**target, attribute: number(p)})
        if domain == "light" and attribute == "brightness":
            pct = max(0.0, min(100.0, number(p)))
            return Command("light", "turn_on", {**target, "brightness_pct": round(pct)}) if pct > 0 else Command("light", "turn_off", target)
        if domain == "cover" and attribute == "current_position":
            return Command("cover", "set_cover_position", {**target, "position": round(max(0.0, min(100.0, number(p))))})
        if domain == "fan" and attribute == "percentage":
            return Command("fan", "set_percentage", {**target, "percentage": round(max(0.0, min(100.0, number(p))))})
        if domain == "humidifier" and attribute == "humidity":
            return Command("humidifier", "set_humidity", {**target, "humidity": round(number(p))})
        if domain == "media_player" and attribute == "volume_level":
            return Command("media_player", "volume_set", {**target, "volume_level": max(0.0, min(100.0, number(p))) / 100})
        raise CommandError(f"{attribute} of {domain} can't be set")

    if domain in PRESS:
        svc_domain, svc = PRESS[domain]
        if not truthy(p):
            raise CommandError("ignored: only 'on' or 1 runs it")
        return Command(svc_domain, svc, target)
    if domain in ON_OFF:
        if p.lower() == "toggle":
            return Command(domain, "toggle", target)
        return Command(domain, "turn_on" if truthy(p) else "turn_off", target)
    if domain in ("number", "input_number"):
        return Command(domain, "set_value", {**target, "value": number(p)})
    if domain in ("climate", "water_heater"):
        return Command(domain, "set_temperature", {**target, "temperature": number(p)})
    if domain in ("cover", "valve"):
        word = p.lower()
        if word in ("open", "close", "stop"):
            return Command(domain, f"{word}_{domain}", target)
        try:
            return Command(domain, f"{'open' if truthy(p) else 'close'}_{domain}", target)
        except CommandError:
            raise CommandError("expected open, close, stop, 1 or 0") from None
    if domain == "lock":
        word = p.lower()
        if word in ("lock", "unlock", "open"):
            return Command("lock", word, target)
        return Command("lock", "lock" if truthy(p) else "unlock", target)
    if domain in ("select", "input_select"):
        if not p:
            raise CommandError("expected an option")
        return Command(domain, "select_option", {**target, "option": p})
    if domain in ("text", "input_text"):
        return Command(domain, "set_value", {**target, "value": payload})
    raise CommandError(f"{domain} entities can't be controlled")


# ---- Catalogue -------------------------------------------------------------------------------

# Words added to the entity's name for each attribute, e.g. "Living room setpoint".
ATTRIBUTE_NAMES: dict[tuple[str, str], str] = {
    ("climate", "temperature"): "setpoint",
    ("climate", "current_temperature"): "temperature",
    ("climate", "target_temp_low"): "low setpoint",
    ("climate", "target_temp_high"): "high setpoint",
    ("climate", "current_humidity"): "humidity",
    ("water_heater", "temperature"): "setpoint",
    ("water_heater", "current_temperature"): "temperature",
    ("light", "brightness"): "brightness",
    ("cover", "current_position"): "position",
    ("fan", "percentage"): "speed",
    ("humidifier", "humidity"): "humidity setpoint",
    ("humidifier", "current_humidity"): "humidity",
    ("media_player", "volume_level"): "volume",
}

# Attributes the app can set (…/<attribute>/set), matching build_command.
SETTABLE: set[tuple[str, str]] = {
    ("climate", "temperature"), ("climate", "target_temp_low"), ("climate", "target_temp_high"),
    ("water_heater", "temperature"), ("light", "brightness"), ("cover", "current_position"),
    ("fan", "percentage"), ("humidifier", "humidity"), ("media_player", "volume_level"),
}

_PERCENT_ATTRS = {("light", "brightness"), ("cover", "current_position"), ("fan", "percentage"),
                  ("media_player", "volume_level"), ("humidifier", "humidity"), ("humidifier", "current_humidity"),
                  ("climate", "current_humidity")}
_TEMP_ATTRS = {("climate", "temperature"), ("climate", "current_temperature"), ("climate", "target_temp_low"),
               ("climate", "target_temp_high"), ("water_heater", "temperature"), ("water_heater", "current_temperature")}
_PERCENT_CLASSES = {"battery", "humidity", "moisture", "power_factor"}


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _range(lo: Any, hi: Any) -> tuple[float, float] | None:
    a, b = _num(lo), _num(hi)
    return (a, b) if a is not None and b is not None and a < b else None


def catalog_entries(
    base: str, entity_id: str, attributes: dict[str, Any], controllable: bool, temperature_unit: str = "°C",
) -> list[dict[str, Any]]:
    """What the app needs to know about one entity: one entry for its state and one per attribute."""
    domain = entity_id.partition(".")[0]
    name = str(attributes.get("friendly_name") or entity_id.partition(".")[2].replace("_", " "))
    unit = str(attributes.get("unit_of_measurement") or "")
    device_class = str(attributes.get("device_class") or "")

    rng: tuple[float, float] | None = None
    if domain in ("number", "input_number"):
        rng = _range(attributes.get("min"), attributes.get("max"))
    elif unit == "%" or device_class in _PERCENT_CLASSES:
        rng = (0.0, 100.0)
    if domain in ("climate", "water_heater") and not unit:
        unit = temperature_unit

    def entry(topic: str, label: str, unit_: str, range_: tuple[float, float] | None, command: str | None, attribute: str | None):
        e: dict[str, Any] = {"entity_id": entity_id, "name": label, "topic": topic}
        if attribute:
            e["attribute"] = attribute
        if unit_:
            e["unit"] = unit_
        if range_:
            e["min"], e["max"] = range_
        if command:
            e["command_topic"] = command
        return e

    state_cmd = f"{base}/{entity_path(entity_id)}/set" if controllable and domain in CONTROLLABLE else None
    state_unit = unit if domain not in ("climate", "water_heater") else ""  # their state is a mode, e.g. heat
    out = [entry(state_topic(base, entity_id), name, state_unit, rng if domain not in ("climate", "water_heater") else None,
                 state_cmd, None)]

    for attr in ATTRIBUTES.get(domain, ()):
        if attributes.get(attr) is None:
            continue
        key = (domain, attr)
        a_unit = "%" if key in _PERCENT_ATTRS else (temperature_unit if key in _TEMP_ATTRS else "")
        a_range: tuple[float, float] | None = (0.0, 100.0) if key in _PERCENT_ATTRS else None
        if key in _TEMP_ATTRS:
            a_range = _range(attributes.get("min_temp"), attributes.get("max_temp"))
        if key == ("humidifier", "humidity"):
            a_range = _range(attributes.get("min_humidity"), attributes.get("max_humidity")) or a_range
        cmd = f"{attribute_topic(base, entity_id, attr)}/set" if controllable and key in SETTABLE else None
        label = f"{name} {ATTRIBUTE_NAMES.get(key, attr.replace('_', ' '))}"
        out.append(entry(attribute_topic(base, entity_id, attr), label, a_unit, a_range, cmd, attr))
    return out


def catalog_json(entries: list[dict[str, Any]]) -> str:
    """The catalogue message: stable order so an unchanged catalogue gives the same text."""
    ordered = sorted(entries, key=lambda e: (e["entity_id"], e.get("attribute") or ""))
    return json.dumps({"version": 1, "entities": ordered}, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
