"""Personal HMI bridge: shares the entities you pick with the Personal HMI app over MQTT.

Each picked entity's state (and a few useful attributes) is published as a retained message
straight away and again on every change. Entities you allow the app to control accept commands
on .../set topics, which are turned into normal Home Assistant service calls.
"""

from __future__ import annotations

import logging

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from . import logic
from .const import CONF_BASE_TOPIC, CONF_CONTROL, CONF_PUBLISH, DOMAIN

_LOGGER = logging.getLogger(__name__)

# How long to collect the broker's retained messages before clearing old ones.
STALE_LISTEN_SECONDS = 3


def _settings(entry: ConfigEntry) -> tuple[str, list[str], set[str]]:
    data = {**entry.data, **entry.options}
    base = logic.clean_base(data.get(CONF_BASE_TOPIC))
    control = set(data.get(CONF_CONTROL, []))
    # Anything the app may control is also published, so the app can show its state.
    publish = list(dict.fromkeys([*data.get(CONF_PUBLISH, []), *sorted(control)]))
    return base, publish, control


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("MQTT is not set up or not connected")

    base, publish, control = _settings(entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = base

    temperature_unit = hass.config.units.temperature_unit
    catalog: dict[str, list[dict]] = {}
    last_catalog: list[str] = [""]

    async def publish_catalog() -> None:
        text = logic.catalog_json([e for entries in catalog.values() for e in entries])
        if text != last_catalog[0]:
            last_catalog[0] = text
            await mqtt.async_publish(hass, logic.catalog_topic(base), text, qos=0, retain=True)

    async def publish_state(state: State | None, entity_id: str) -> None:
        if state is None:
            return
        await mqtt.async_publish(hass, logic.state_topic(base, entity_id), state.state, qos=0, retain=True)
        domain = entity_id.partition(".")[0]
        attributes = dict(state.attributes)
        for name, text in logic.attribute_values(domain, attributes).items():
            await mqtt.async_publish(hass, logic.attribute_topic(base, entity_id, name), text, qos=0, retain=True)
        catalog[entity_id] = logic.catalog_entries(base, entity_id, attributes, entity_id in control, temperature_unit)

    # Everything picked is sent once now, so the app has values straight away.
    for entity_id in publish:
        await publish_state(hass.states.get(entity_id), entity_id)
    await publish_catalog()
    await mqtt.async_publish(hass, logic.status_topic(base), "online", qos=0, retain=True)

    async def on_change(event: Event[EventStateChangedData]) -> None:
        await publish_state(event.data["new_state"], event.data["entity_id"])
        # Names, units and ranges rarely change; the catalogue is only re-sent when they do.
        await publish_catalog()

    if publish:
        entry.async_on_unload(async_track_state_change_event(hass, publish, on_change))

    # Entities taken off the list leave retained messages on the broker, which would still show
    # in the app. Collect what the broker holds under our prefix and clear those.
    published = set(publish)
    stale: set[str] = set()

    @callback
    def on_retained(msg: mqtt.ReceiveMessage) -> None:
        if msg.retain and msg.payload and logic.is_stale(base, msg.topic, published):
            stale.add(msg.topic)

    unsubscribe = [await mqtt.async_subscribe(hass, f"{base}/+/+/+", on_retained)]

    def stop_listening() -> None:
        if unsubscribe:
            unsubscribe.pop()()

    async def clear_stale(_now) -> None:
        stop_listening()
        for topic in sorted(stale):
            await mqtt.async_publish(hass, topic, "", qos=0, retain=True)
        if stale:
            _LOGGER.info("Cleared %d old topic(s) of entities no longer shared", len(stale))

    entry.async_on_unload(async_call_later(hass, STALE_LISTEN_SECONDS, clear_stale))
    entry.async_on_unload(stop_listening)

    async def on_command(msg: mqtt.ReceiveMessage) -> None:
        parsed = logic.parse_topic(base, msg.topic)
        if parsed is None:
            return
        entity_id, attribute = parsed
        if entity_id not in control:
            _LOGGER.warning("Ignored %s: %s is not in the list of entities the app may control", msg.topic, entity_id)
            return
        payload = msg.payload if isinstance(msg.payload, str) else msg.payload.decode("utf-8", "replace")
        try:
            command = logic.build_command(entity_id, attribute, payload)
        except logic.CommandError as err:
            _LOGGER.warning("Ignored %s = %r: %s", msg.topic, payload, err)
            return
        try:
            await hass.services.async_call(command.domain, command.service, command.data, blocking=False)
        except HomeAssistantError as err:
            _LOGGER.warning("%s.%s for %s failed: %s", command.domain, command.service, entity_id, err)

    if control:
        for topic in logic.command_filters(base):
            entry.async_on_unload(await mqtt.async_subscribe(hass, topic, on_command, qos=1))

    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    base = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if base is not None:
        try:
            await mqtt.async_publish(hass, logic.status_topic(base), "offline", qos=0, retain=True)
        except HomeAssistantError:
            pass
    return True

