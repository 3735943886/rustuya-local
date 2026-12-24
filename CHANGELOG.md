# Changelog

Release notes are read by the release workflow before publishing.

## [Unreleased]

- Gateways that Tuya Cloud sends without a `local_key` (#13): with more than one, their sub-devices could not be linked,
  and adding any of them failed with *Device must have either (cid & parent_id) … or (key)*. The panel now shows such
  sub-devices together with *Choose gateway*: the key is taken from the sub-devices and tried on the gateway, and the
  choice is saved only if it connects (or, when the gateway does not answer, on request). *Choose the gateway again*
  on the gateway corrects a choice, swapping two that were the wrong way round. A later fetch from Tuya Cloud keeps
  the choice. Requires rustuya-manager 0.2.5.
- Setup has a *Use TLS* option for the MQTT broker (`mqtts`, checked against the system's CA certificates), and a broker
  given as an IPv6 address, with or without brackets, is connected to.
- Refresh: a metering plug that leaves power, current and voltage unreported on a steady load can be asked periodically to
  report them again (Tuya `UPDATEDPS`, #10). A device with such DPs has a *Refresh interval* setting (seconds, `0` off, at
  least 15). It is off until you set it. For the 25 products in tuya-interpreter's list of those known to need it the
  setting is shown; for any other metering device its entity is registered disabled, to be enabled if needed. A `refresh`
  block in an override sets the DPs and the interval; see tuya-interpreter's device customization docs.
  The bridge is sent `{"action": "request", "cmd": 18, "data": [<dp ids>]}` with the DP ids always given.
- The panel's device list has a *Query status* button: it asks that one device for its current values (`get`).
- A send channel from a newer tuya-interpreter that this version cannot handle is skipped with a warning, instead of
  dropping the rest of that device's update.
- A writable text of class `time` is a Home Assistant time entity, as ildevice-homeassistant has it since 0.2.5.
- Require tuya-interpreter 0.1.5 and ildevice-homeassistant 0.2.9, which registers such an entity disabled. The rule
  pack level is now 5: pack files that use `refresh` reach only this version and later, since an older tuya-interpreter
  refuses the key.

## [0.2.5] — 2026-12-12

- After every reconnection to the IL broker, publish every device's descriptor and current values again, not only the
  producer's presence. A broker that lost its retained messages (Homey's in-app broker after a restart, or any broker
  without persistence) was left with devices that were online but had no descriptor or value (ildevice il-mqtt.md
  M-17).
- Require tuya-interpreter 0.1.3, so an existing installation upgrades too. It brings 0.1.2's classification (a plug or
  one-gang switch is an IL `switch` with `role: on`; a battery percentage has `role: battery`) and 0.1.3's battery
  level: a `battery_state` select (low, middle, high) has class `battery`, so a consumer can warn of a low battery.
  **Its value `middle` is now `medium`**: an automation that compares it needs the new word.

## [0.2.4] — 2026-12-03

- The rustuya panel is no longer in the sidebar. It is an administrator page at `/rustuya`, opened from *Configure →
  Open the rustuya panel* (or a bookmark), and the *Add to the sidebar* option and the panel's *Hide panel* are gone;
  its close button returns to the integration's page. A sidebar entry added before disappears on upgrade. The panel is
  now registered before the service starts, so its *Settings* stay reachable when the start fails.
- A device that sends its values as pushes rather than as a state snapshot is no longer logged as *connected but has
  sent no state*, nor counted as not connected in the line a minute after the start: it was available all along.
- Accept any ildevice-homeassistant 0.2.x from 0.2.4 on, instead of exactly 0.2.1: another integration on the same Home
  Assistant that pins its own version (rusthinq does) replaced it, or had its own replaced.

## [0.2.3] — 2026-11-17

- Log why a device is unavailable, once per reason: a warning naming the device, the bridge's error (with the `reason`
  rustuya-bridge 0.4.6 adds to an unreachable device); a warning when a device is connected but its state never
  arrives; and a warning, once per device, when an event's dps cannot be read. Before, all of these were silent or
  debug-only, so a device could stay unavailable with nothing in the log.
- The bridge's error text, in the log and on the panel's device cards, leaves out the `id` and `name` the bridge adds.
- Require pyrustuyabridge 0.4.6, whose embedded bridge gives an unreachable device's `reason` and keeps a device that
  rejects the local key reported as such (914) instead of unreachable (905).
- Let Home Assistant start without waiting for rustuya (on a NanoPi R5C, setting up the entry held the start for
  47.7 s; 10 s now): the integration's modules load with it instead of queueing behind every other integration's
  imports.
- A minute after the start, one line under `custom_components.rustuya` says how many of the bridge's devices report:
  a warning, pointing at the `rustuya_local` warnings, when the bridge reports devices as not connected or nothing
  reports at all, and otherwise at info level. Filtering the log by the integration's name showed nothing of them.
- A failure to start (the broker unreachable, for one) now leaves the entry *retrying setup*, which Home Assistant
  retries with backoff, instead of failed.
- The panel's *Edit device* and *Register manually* say that a device whose LAN broadcasts do not reach this host
  needs both its IP and its version, and ask before saving a Wi-Fi device with an IP but no version (the bridge does
  not connect until it knows the version). The README says the same under *Requirements* and *Troubleshooting*.

## [0.2.2] — 2026-11-13

- Fix setup failing now and then (about one Home Assistant start in 64) with the built-in MQTT broker: its per-start
  password could begin with `-`, which the broker took for an option ("unexpected argument '-A' found"). The password
  no longer can, and the integration requires pymqttd 0.1.0, which accepts any password.
- Spell the integration's name in lowercase, *rustuya*: in the integration list, the sidebar, the panel, and the title
  of a newly added entry. An existing entry keeps its title.

## [0.2.1] — 2026-11-10

- Add a setup choice for users without an MQTT broker: *Beginner: everything inside Home Assistant* (recommended) runs the
  embedded bridge on a broker of the integration's own ([pymqttd](https://github.com/3735943886/pymqttd), rumqttd in a
  child process), on `127.0.0.1` with per-start credentials. It is first in the setup menu, with the two expert choices
  (your own MQTT broker) after it.
- Fix Home Assistant freezing when the Tuya login's QR form was submitted before the login had finished: the submit
  now shows progress while the login is checked, and the QR again if nothing was scanned.
- Fix a scene, or any single action that sets a light's colour and brightness together, changing only the brightness
  and leaving the light on the previous colour or white (#3): require tuya-interpreter 0.1.1, which computes each
  write on the values it has just sent as well as those the device reported.

## [0.2.0]

### Breaking Changes

- **Device and entity management moved from `ildevice` to `rustuya`**:
  Home Assistant entities and devices are now created directly by the Rustuya integration using an embedded IL device hub (via an in-process transport) instead of publishing IL over MQTT to the external IL device integration.
  - The standalone IL device (`ildevice`) integration is no longer needed.
  - **Migration Note**: Existing entities are not automatically taken over. When upgrading from a version before 0.2, delete the existing entity entries from Home Assistant first before updating/enabling the integration. Doing so ensures new entities are created cleanly with their original entity IDs without unintended `_2` suffixes or collisions. (See *Upgrading from a version before 0.2* in the README for details.)
  - Removed IL topic prefix and source settings from the setup flow and management panel.

### Features & Improvements

- Update the embedded IL device hub to `ildevice-homeassistant` 0.2.1 and add support for the image platform.
- Retain the last known values across Home Assistant restarts in the integration's own storage.
- Options flow changes now restart the service only, preserving entities without reloading platforms.
- Allow deleting Home Assistant devices that are no longer driven; devices still held by the bridge are refused with a reason.

## [0.1.4]

- Fix the embedded bridge connecting without a username to a broker that requires one: it passed `mqtt_username`
  where the bridge takes `mqtt_user`, and an unknown option is silently ignored.
- Load `rustuya_local.validation` and the panel's `rustuya_local.manager_plugin.api` in Home Assistant's import
  executor as well, and before the setup flow first checks a topic, instead of on the event loop at first use.

## [0.1.3]

- Load rustuya-manager and pyrustuyabridge in Home Assistant's import executor, once, instead of importing them on
  the event loop from the config flow, the panel and the embedded bridge's start.

## [0.1.2]

- Lower the minimum Home Assistant version to 2025.3.
- Rewrite the README for Home Assistant (HACS) users, with guidance on choosing the IL topic prefix; the daemon,
  manager plugin and development notes move to their own pages under `docs/`.

## [0.1.1]

- Use the Rustuya gear-and-t brand icon in the Home Assistant sidebar, following theme and selection colors.
- Load the sidebar icon on every Home Assistant page, with content-based cache invalidation.

## [0.1.0]

Initial release.

- Local Tuya control through rustuya-bridge and tuya-interpreter, published as IL over MQTT.
- Standalone daemon, Home Assistant integration and rustuya-manager plugin sharing one service.
- Device registration, cloud device import and administrator panels in English and Korean.
- JSON rule layers, builtin rule updates, live device/configuration reload and persistent cover settings.
- Retained device discovery, availability, command validation and source-scoped cleanup.
