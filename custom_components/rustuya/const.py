"""Keys and defaults shared by config_flow.py and __init__.py."""

from __future__ import annotations

DOMAIN = "rustuya"

# --- entry data (set at setup, changed only through a reconfigure flow) ----------------
CONF_BRIDGE_MODE = "bridge_mode"
BRIDGE_EXTERNAL = "external"          # an already-running rustuya-bridge
BRIDGE_EMBEDDED = "embedded"          # this integration spawns pyrustuyabridge itself

CONF_BROKER_HOST = "broker_host"
CONF_BROKER_PORT = "broker_port"
CONF_BROKER_USERNAME = "broker_username"
CONF_BROKER_PASSWORD = "broker_password"
CONF_BROKER_TLS = "broker_tls"                  # TLS with the system CA certificates (mqtts://); absent is off
CONF_BRIDGE_ROOT = "bridge_root"
CONF_BROKER_BUILTIN = "broker_builtin"          # no broker of the user's: run one (builtin_broker.py); embedded only,
                                                 # and then the broker fields above are not stored

CONF_BRIDGE_STATE_FILE = "bridge_state_file"    # embedded only
CONF_BRIDGE_LOG_LEVEL = "bridge_log_level"      # embedded only

# Only in entries from before the embedded hub: where they left IL on the broker, cleared when the entry is deleted.
CONF_IL_PREFIX = "il_prefix"
CONF_IL_SOURCE = "il_source"

CONF_DEVICES_PATH = "devices_path"              # tuyadevices.json; the cloud wizard (config/options flow) writes
                                                 # it through rustuya-manager's Manager, the always-on Runner/Hub
                                                 # side only ever reads it

# --- entry options (changed any time through the options flow) -------------------------
CONF_ALLOW_HAZARDOUS = "allow_hazardous"
CONF_EXPOSE_UNUSED = "expose_unused"
CONF_PACK = "pack"                          # sync tuya-interpreter's override pack into CONVERTERS_DIR

DEFAULT_OPTIONS = {CONF_ALLOW_HAZARDOUS: False, CONF_EXPOSE_UNUSED: False, CONF_PACK: True}

DEFAULT_BROKER_HOST = "localhost"
DEFAULT_BROKER_PORT = 1883
DEFAULT_BRIDGE_ROOT = "rustuya"
IL_PREFIX = "il"                            # on the in-process transport, where nothing else shares them
IL_SOURCE = "tuya"
BRIDGE_LOG_LEVELS = ("error", "warn", "info", "debug")
DEFAULT_BRIDGE_LOG_LEVEL = "warn"
STORAGE_DIR = ".storage/rustuya"            # not user-facing config: our own subdirectory of HA's storage area, so
                                            # these plain files stay apart from HA's own `Store` files
DEFAULT_DEVICES_FILE = f"{STORAGE_DIR}/tuyadevices.json"
DEFAULT_BRIDGE_STATE_FILE = f"{STORAGE_DIR}/bridge_state.json"
CREDS_FILE = "tuyacreds.json"               # rustuya-manager keeps the Tuya login beside the device file
LEGACY_DEVICES_FILE = ".storage/rustuya_tuyadevices.json"          # the defaults before entry version 1.2
LEGACY_BRIDGE_STATE_FILE = ".storage/rustuya_bridge_state.json"
CONVERTERS_DIR = "rustuya_converters"       # <config>/rustuya_converters: user rule files (overrides, declarative converters), followed live

PLATFORMS = [
    "alarm_control_panel",
    "binary_sensor",
    "button",
    "climate",
    "cover",
    "event",
    "fan",
    "humidifier",
    "image",
    "light",
    "lock",
    "number",
    "select",
    "sensor",
    "siren",
    "switch",
    "text",
    "time",
    "vacuum",
    "valve",
]
"""ildevice's platforms (`ildevice_ha.const.PLATFORMS`); each needs a module here."""
