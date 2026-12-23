"""The broker an entry's data points at: its URL, its credentials and an MQTT connection to it, and the rule its topic
names (the bridge root, the IL prefix and source) follow. An entry on the built-in broker (`CONF_BROKER_BUILTIN`) stores
no broker fields: `resolve` fills them in from the running one, and the functions here take what it returns."""

from __future__ import annotations

import importlib
import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_BROKER_BUILTIN,
    CONF_BROKER_HOST,
    CONF_BROKER_PASSWORD,
    CONF_BROKER_PORT,
    CONF_BROKER_TLS,
    CONF_BROKER_USERNAME,
    PLATFORMS,
)

_LOGGER = logging.getLogger(__name__)


async def resolve(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """`data` with the broker it uses filled in: the built-in one started if need be (`import_runtime` first)."""
    if not data.get(CONF_BROKER_BUILTIN):
        return dict(data)
    from . import builtin_broker

    endpoint = await builtin_broker.async_ensure(hass)
    return {**data, CONF_BROKER_HOST: endpoint.host, CONF_BROKER_PORT: endpoint.port,
            CONF_BROKER_USERNAME: endpoint.username, CONF_BROKER_PASSWORD: endpoint.password, CONF_BROKER_TLS: False}


def host(data: dict[str, Any]) -> str:
    """The broker's host name or address, as a connection takes it: an IPv6 address typed in brackets, as in a URL,
    without them."""
    value = data[CONF_BROKER_HOST].strip()
    return value[1:-1] if value.startswith("[") and value.endswith("]") else value


def tls(data: dict[str, Any]) -> bool:
    return bool(data.get(CONF_BROKER_TLS))


def url(data: dict[str, Any]) -> str:
    """`mqtt://host:port`, or `mqtts://` with TLS; an IPv6 address in brackets, so its colons are not the port's."""
    name = host(data)
    if ":" in name:
        name = f"[{name}]"
    return f"{'mqtts' if tls(data) else 'mqtt'}://{name}:{data[CONF_BROKER_PORT]}"


def credentials(data: dict[str, Any]) -> tuple[str | None, str | None]:
    """(username, password); an empty field is none."""
    return data.get(CONF_BROKER_USERNAME) or None, data.get(CONF_BROKER_PASSWORD) or None


OPTIONAL = ("rustuya_manager", "pyrustuyabridge", "pymqttd")
_found: dict[str, bool] = {}


def _import_runtime() -> dict[str, bool]:
    """Load host modules in Home Assistant's import executor; Service loads native code and rules off the loop, and
    rustuya_manager pulls in pyrustuyabridge, tuyawizard and qrcode; the ildevice hub imports its entity classes, and
    with them Home Assistant's platforms, when the first device arrives. Which of the `OPTIONAL` packages imported."""
    import ildevice_ha.attach
    import ildevice_ha.entity  # noqa: F401

    import rustuya_local.host
    import rustuya_local.manager_plugin.api  # the panel's converter views
    import rustuya_local.service
    import rustuya_local.validation  # noqa: F401

    # This integration's own platform modules: forwarding the entry imports the ones not loaded yet in the import
    # executor (`Integration.async_get_platforms`), behind every other integration's imports while Home Assistant starts.
    for platform in PLATFORMS:
        importlib.import_module(f"{__package__}.{platform}")

    found = {}
    for name in OPTIONAL:
        try:
            importlib.import_module(name)
        except ImportError:
            found[name] = False
        else:
            found[name] = True
    return found


# With this module, so in the import executor job that loads the integration: an import in setup would queue again behind
# every other integration's while Home Assistant starts. One that fails here must not stop the integration (and its
# config flow) from loading: `import_runtime` tries again where the runtime is needed, and the error shows there.
try:
    _found.update(_import_runtime())
except Exception:
    _LOGGER.debug("could not import the runtime with the integration; retried at setup", exc_info=True)


async def import_runtime(hass: HomeAssistant) -> None:
    """Once loaded, the imports the integration does where it uses these modules are only `sys.modules` lookups. Loaded
    with this module normally; if that failed, imported here (raising what the import raises)."""
    if not _found:
        _found.update(await hass.async_add_import_executor_job(_import_runtime))


async def importable(hass: HomeAssistant, name: str) -> bool:
    """Whether the `OPTIONAL` package `name` is installed and loaded."""
    await import_runtime(hass)
    return _found[name]


def transport(data: dict[str, Any], client_id: str, will: Any = None) -> Any:
    """An `MqttTransport` to the broker, not connected yet (`import_runtime` first)."""
    from rustuya_local.host import MqttTransport

    username, password = credentials(data)
    return MqttTransport(host(data), data[CONF_BROKER_PORT], client_id=client_id, username=username,
                         password=password, will=will, tls=tls(data))


def topic_ok(value: str) -> bool:
    """An MQTT topic to publish on: not empty, no wildcards, no empty levels (`import_runtime` first)."""
    from rustuya_local.validation import topic_ok as valid_topic

    return valid_topic(value)
