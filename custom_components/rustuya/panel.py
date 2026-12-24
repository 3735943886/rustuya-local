"""The advanced panel: a page for `<config>/rustuya_converters` and the bridge's device list against the cloud list.

Like rusthinq's backup page, the panel is not in the sidebar: it is an administrator-only page at `/rustuya`, which the
integration's Configure links to. It is registered as soon as the entry sets up, before the service starts, so that its
Settings remain available when the start fails, and it is removed only when the entry is disabled or deleted. The API
views and the static path cannot be unregistered in Home Assistant, so they are registered once; views that need the
running service answer 404 while it is not running. The files are the same ones the manager plugin tab edits
(`rustuya_local.manager_plugin.api`); they change how every device is driven, so every view is for administrators only.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import secrets
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from pathlib import Path
from typing import Any

import voluptuous as vol
from aiohttp import web
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from . import broker
from .const import (
    BRIDGE_EMBEDDED,
    BRIDGE_LOG_LEVELS,
    CONF_BRIDGE_LOG_LEVEL,
    CONF_BRIDGE_MODE,
    CONF_BRIDGE_ROOT,
    CONF_BRIDGE_STATE_FILE,
    CONF_DEVICES_PATH,
    CONF_PACK,
    CONVERTERS_DIR,
    DEFAULT_OPTIONS,
    DOMAIN,
)

PANEL_URL = "rustuya"
STATIC_URL = "/rustuya_static"
WWW = Path(__file__).parent / "www"
_VIEWS_KEY = f"{DOMAIN}_panel_views"
_CLOUD_KEY = f"{DOMAIN}_cloud_fetch"         # the panel's running (or last) cloud fetch


async def async_setup(hass: HomeAssistant, entry: Any) -> None:
    if getattr(hass, "http", None) is None:          # no web server (a headless test instance): nothing to serve
        return
    if not hass.data.get(_VIEWS_KEY):
        hass.data[_VIEWS_KEY] = True
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(WWW), False)])
        for view in (ConvertersView, ConverterView, PackView, BridgeView, GatewayView, QueryView, SettingsView, OptionsView, CloudView):
            hass.http.register_view(view())
        websocket_api.async_register_command(hass, ws_subscribe_links)
    if PANEL_URL not in hass.data.get(frontend.DATA_PANELS, {}):
        # the file's own hash, not only the release: a changed file is never served from a browser's cache
        version = (await async_get_integration(hass, DOMAIN)).version
        digest = await hass.async_add_executor_job(_digest, WWW / "rustuya-panel.js")
        # no `sidebar_title`: the page stays out of the sidebar. No `config_panel_domain` either: it would make the
        # integration's Configure open this page instead of the options flow, which holds the cloud login and sync.
        await panel_custom.async_register_panel(
            hass, frontend_url_path=PANEL_URL, webcomponent_name="rustuya-panel",
            module_url=f"{STATIC_URL}/rustuya-panel.js?v={version}-{digest}", require_admin=True)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def async_remove(hass: HomeAssistant) -> None:
    frontend.async_remove_panel(hass, PANEL_URL, warn_if_unknown=False)
    fetch = hass.data.pop(_CLOUD_KEY, None)
    if fetch is not None and fetch.running:         # the entry goes away: its session must not outlive it
        hass.async_create_task(fetch.cancel())


def _runtime(hass: HomeAssistant) -> tuple[Any, Any] | None:
    """(entry, runtime) of the loaded entry; None otherwise (the views then answer 404)."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id)
            if runtime is not None:
                return entry, runtime
    return None


async def _json_body(request: web.Request) -> Any:
    """The request's JSON body; None when there is none or it is not JSON."""
    try:
        return await request.json()
    except ValueError:
        return None


def _entry_view(handler: Callable[..., Awaitable[web.Response]]) -> Callable[..., Awaitable[web.Response]]:
    """A view method for administrators, while a loaded entry has the panel on (403 / 404 otherwise): called with
    that entry and its runtime after the request."""

    @functools.wraps(handler)
    async def view(self: _View, request: web.Request, **match: str) -> web.Response:
        if not request["hass_user"].is_admin:
            return self.json_message("administrators only", HTTPStatus.FORBIDDEN)
        found = _runtime(request.app["hass"])
        if found is None and self.allow_unloaded:
            found = next(((entry, None) for entry in request.app["hass"].config_entries.async_entries(DOMAIN)
                          if entry.disabled_by is None), None)
        if found is None:
            return self.json_message("rustuya is not running", HTTPStatus.NOT_FOUND)
        try:
            return await handler(self, request, *found, **match)
        except RestartFailed as e:
            return self.json_message(str(e), HTTPStatus.SERVICE_UNAVAILABLE)

    return view


class _View(HomeAssistantView):
    requires_auth = True
    allow_unloaded = False

    async def _files(self, request: web.Request, fn: Callable[..., dict[str, Any]], *args: Any,
                     extend: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> web.Response:
        """`fn(<config>/rustuya_converters, *args)` in the executor, its errors as 400 / 404."""
        from rustuya_local.manager_plugin.api import Invalid

        hass: HomeAssistant = request.app["hass"]
        try:
            result = await hass.async_add_executor_job(fn, Path(hass.config.path(CONVERTERS_DIR)), *args)
        except Invalid as e:
            return self.json_message(str(e), HTTPStatus.BAD_REQUEST)
        except FileNotFoundError as e:
            return self.json_message(f"no such file: {e}", HTTPStatus.NOT_FOUND)
        return self.json(extend(result) if extend else result)


class ConvertersView(_View):
    url = "/api/rustuya/converters"
    name = "api:rustuya:converters"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        from rustuya_local.manager_plugin.api import list_converters

        pack = {"enabled": entry.options.get(CONF_PACK, DEFAULT_OPTIONS[CONF_PACK]),
                "status": runtime.service.pack_status}
        return await self._files(request, list_converters, extend=lambda result: {**result, "pack": pack})


class ConverterView(_View):
    url = "/api/rustuya/converters/{name}"
    name = "api:rustuya:converter"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any, name: str) -> web.Response:
        from rustuya_local.manager_plugin.api import read_converter

        return await self._files(request, read_converter, name)

    @_entry_view
    async def put(self, request: web.Request, entry: Any, runtime: Any, name: str) -> web.Response:
        from rustuya_local.manager_plugin.api import save_converter

        body = await _json_body(request)
        if body is None:
            return self.json_message('the body is JSON: {"content": "..."}', HTTPStatus.BAD_REQUEST)
        return await self._files(request, save_converter, name, body.get("content") if isinstance(body, dict) else None)

    @_entry_view
    async def delete(self, request: web.Request, entry: Any, runtime: Any, name: str) -> web.Response:
        from rustuya_local.manager_plugin.api import delete_converter

        return await self._files(request, delete_converter, name)


class OptionsView(_View):
    """GET / PUT the entry's options: remote control of hazardous devices, exposing unused data points, the override pack. A change is an options
    update, which reloads the entry as Configure's did."""

    allow_unloaded = True
    url = "/api/rustuya/options"
    name = "api:rustuya:options"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        return self.json({k: bool(entry.options.get(k, default)) for k, default in DEFAULT_OPTIONS.items()})

    @_entry_view
    async def put(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        body = await _json_body(request)
        if (not isinstance(body, dict) or set(body) - set(DEFAULT_OPTIONS)
                or not all(isinstance(v, bool) for v in body.values())):
            return self.json_message(f"the options are {sorted(DEFAULT_OPTIONS)}, each true or false",
                                     HTTPStatus.BAD_REQUEST)
        async with _settings_lock(request.app["hass"]):
            options = {**entry.options, **body}
            if options == dict(entry.options):
                return self.json({"restarting": False})
            await _restart(request.app["hass"], entry, options=options)        # answered once it has restarted
            return self.json({"restarting": True})


def settings_of(data: Any) -> dict[str, Any]:
    """The entry's settings the panel edits (setup leaves them at their defaults); the embedded bridge's only with it."""
    keys = [CONF_BRIDGE_ROOT, CONF_DEVICES_PATH]
    if data.get(CONF_BRIDGE_MODE) == BRIDGE_EMBEDDED:
        keys += [CONF_BRIDGE_STATE_FILE, CONF_BRIDGE_LOG_LEVEL]
    return {k: data.get(k) for k in keys}


def validate_settings(hass: HomeAssistant, data: Any, body: Any) -> dict[str, Any]:
    """`body` over the current settings, checked; raises ValueError with what is wrong."""
    current = settings_of(data)
    if not isinstance(body, dict) or set(body) - set(current):
        raise ValueError(f"the settings are {sorted(current)}")
    new = {**current, **body}
    for key, value in new.items():
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{key} is a non-empty text without surrounding spaces")
    if not broker.topic_ok(new[CONF_BRIDGE_ROOT]):
        raise ValueError(f"{CONF_BRIDGE_ROOT} is an MQTT topic without wildcards or empty levels")
    for key in (CONF_DEVICES_PATH, CONF_BRIDGE_STATE_FILE):
        if key in new:
            new[key] = hass.config.path(new[key])       # relative to the config directory; an absolute path as is
    if CONF_BRIDGE_LOG_LEVEL in new and new[CONF_BRIDGE_LOG_LEVEL] not in BRIDGE_LOG_LEVELS:
        raise ValueError(f"{CONF_BRIDGE_LOG_LEVEL} is one of {', '.join(BRIDGE_LOG_LEVELS)}")
    return new


class SettingsView(_View):
    """GET / PUT the settings setup leaves at their defaults: the bridge topic root, the device file, the embedded bridge's state file and log level. A change restarts the integration (`_apply`); a new
    root for an external bridge is checked first, as setup does."""

    allow_unloaded = True
    url = "/api/rustuya/settings"
    name = "api:rustuya:settings"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        return self.json({"mode": entry.data.get(CONF_BRIDGE_MODE), "settings": settings_of(entry.data),
                          "log_levels": list(BRIDGE_LOG_LEVELS)})

    @_entry_view
    async def put(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        hass = request.app["hass"]
        body = await _json_body(request)
        async with _settings_lock(hass):
            try:
                new = validate_settings(hass, entry.data, body)
            except ValueError as e:
                return self.json_message(str(e), HTTPStatus.BAD_REQUEST)
            old = dict(entry.data)
            if new == settings_of(old):
                return self.json({"restarting": False})
            external = old.get(CONF_BRIDGE_MODE) != BRIDGE_EMBEDDED
            if external and new[CONF_BRIDGE_ROOT] != old[CONF_BRIDGE_ROOT]:
                from .config_flow import _probe_bridge

                error = await _probe_bridge(hass, {**old, **new})
                if error is not None:
                    return self.json_message(
                        f"no rustuya-bridge answers on {new[CONF_BRIDGE_ROOT]}" if error == "bridge_not_found"
                        else "cannot connect to the broker", HTTPStatus.BAD_REQUEST)
            await _apply(hass, entry, old, {**old, **new})                       # answered once it has restarted
            return self.json({"restarting": True})


def _settings_lock(hass: HomeAssistant) -> asyncio.Lock:
    return hass.data.setdefault(f"{DOMAIN}_settings_lock", asyncio.Lock())


async def _apply(hass: HomeAssistant, entry: Any, old: dict[str, Any], data: dict[str, Any]) -> None:
    """Stop, clear what an embedded bridge's old root left retained, which would otherwise stay on the broker, then
    start with the new settings."""
    from . import async_clear_retained

    bridge_moved = old.get(CONF_BRIDGE_MODE) == BRIDGE_EMBEDDED and old[CONF_BRIDGE_ROOT] != data[CONF_BRIDGE_ROOT]
    async def clear() -> None:
        if bridge_moved:
            await async_clear_retained(hass, old, il=False, bridge=True)

    await _restart(hass, entry, data=data, between=clear)


class RestartFailed(RuntimeError):
    """A settings restart failed; the previous configuration was restored."""


async def _restart(hass: HomeAssistant, entry: Any, *, data: dict[str, Any] | None = None,
                   options: dict[str, Any] | None = None, between: Callable[[], Any] | None = None) -> None:
    """Stop the entry, run `between`, store the new data / options, start it again — all awaited, so the panel's save
    answers once the restart is over (the page then reloads onto the restarted entry, not onto one about to go).
    Stopped, the entry has no update listener, so storing does not start a second reload. A running entry's options
    change restarts the service alone, which keeps the entities (`_restart_service`); new data may move the broker.
    The request handler holds `_settings_lock` from reading the current entry through this restart."""
    old_data, old_options = dict(entry.data), dict(entry.options)
    if data is None and entry.entry_id in hass.data.get(DOMAIN, {}):
        await _restart_service(hass, entry, options)
        return
    if not await hass.config_entries.async_unload(entry.entry_id):
        raise RestartFailed("Could not stop the integration; settings were not changed")
    try:
        if between is not None:
            await between()
        changes = {k: v for k, v in (("data", data), ("options", options)) if v is not None}
        hass.config_entries.async_update_entry(entry, **changes)
        if not await hass.config_entries.async_setup(entry.entry_id):
            raise RestartFailed("The integration could not start with these settings")
    except Exception as e:
        # Failed setup leaves SETUP_ERROR/SETUP_RETRY, which cannot be set up
        # directly. Unload also cancels any scheduled retry with the bad data.
        await hass.config_entries.async_unload(entry.entry_id)
        hass.config_entries.async_update_entry(entry, data=old_data, options=old_options)
        try:
            restored = await hass.config_entries.async_setup(entry.entry_id)
        except Exception:  # noqa: BLE001 -- keep the recovery API usable even if rollback startup fails
            restored = False
        suffix = "Previous settings restored" if restored else "Previous settings restored, but startup still fails"
        raise RestartFailed(f"{e}. {suffix}; settings remain editable") from e


async def _restart_service(hass: HomeAssistant, entry: Any, options: dict[str, Any]) -> None:
    """Store the new options and start the service over; the previous options again if it cannot start."""
    from . import async_restart_service

    runtime = hass.data[DOMAIN][entry.entry_id]
    old_options = dict(entry.options)
    runtime.options = dict(options)                     # the update listener then has no restart of its own to do
    hass.config_entries.async_update_entry(entry, options=options)
    try:
        await async_restart_service(hass, entry)
    except Exception as e:
        runtime.options = old_options
        hass.config_entries.async_update_entry(entry, options=old_options)
        try:
            await async_restart_service(hass, entry)
            suffix = "Previous settings restored"
        except Exception:  # noqa: BLE001 -- keep the recovery API usable even if rollback startup fails
            hass.config_entries.async_schedule_reload(entry.entry_id)
            suffix = "Previous settings restored, but startup still fails"
        raise RestartFailed(f"The integration could not start with these settings: {e}. {suffix}") from e


class PackView(_View):
    """GET checks for updates without writes; POST requests a sync."""

    url = "/api/rustuya/pack"
    name = "api:rustuya:pack"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        return self.json(await runtime.service.check_pack())

    @_entry_view
    async def post(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        return self.json({"started": runtime.service.sync_pack_now()})


def _online(service: Any) -> dict[str, bool]:
    """Whether the bridge has each device connected, as the running service follows it (live, unlike the manager
    session opened per request): the devices both in the device file and on the bridge."""
    hub = getattr(service, "hub", None)
    return {device_id: bool(driver.linked) for device_id, driver in hub.drivers.items()} if hub is not None else {}


def _wizard_state(session: Any) -> str:
    return str(getattr(session.state, "value", session.state))


def _outcome(state: str, message: str = "", error: str | None = None) -> dict[str, Any]:
    return {"state": state, "message": message, "qr": None, "error": error}


class CloudFetch:
    """The panel's fetch of the device list from Tuya Cloud: rustuya-manager's wizard in a session held open while it
    runs (a saved login is reused; without one it shows a QR to scan). The page polls `status()`; a page that stops
    polling (closed) or a fetch that runs on too long closes the session, since it holds the one-session lock the
    options flow and the bridge list share. Once done the new device file goes to the running entry."""

    IDLE_TIMEOUT = 30.0         # seconds without a poll before the session is closed
    MAX_TIME = 600.0            # a QR not scanned in 10 minutes is given up

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        self.hass, self.entry = hass, entry
        self.manager: Any = None
        self.final: dict[str, Any] | None = None       # the outcome, once the session is closed
        self._polled = self._started = 0.0
        self._task: asyncio.Task | None = None
        self._finishing = False

    @property
    def running(self) -> bool:
        return self.final is None

    async def start(self, user_code: str | None) -> None:
        from . import manager_session

        self.manager = await manager_session.open_for_entry(self.hass, self.entry.data)
        try:
            await self.manager.wizard.start(user_code or None, scan=False)
        except BaseException:
            await manager_session.close_manager(self.manager)
            raise
        self._polled = self._started = self.hass.loop.time()
        self._task = self.hass.async_create_background_task(self._watch(), "rustuya cloud fetch")

    def status(self) -> dict[str, Any]:
        self._polled = self.hass.loop.time()
        if self.final is not None:
            return self.final
        session = self.manager.wizard.session
        state = _wizard_state(session)
        if state in ("done", "error"):              # the outcome is reported once the session has closed (`_finish`)
            state = "finishing"
        return {"state": state, "message": session.message or "", "qr": session.qr_image_data_url,
                "error": session.error}

    async def cancel(self) -> None:
        if self.running and not self._finishing:
            await self._finish(_outcome("cancelled", "Cancelled"))

    async def _watch(self) -> None:
        while self.running and not self._finishing:
            session = self.manager.wizard.session
            state = _wizard_state(session)
            if state in ("done", "error"):
                await self._finish(_outcome(state, session.message or "", session.error))
                return
            now = self.hass.loop.time()
            remaining = min(self._polled + self.IDLE_TIMEOUT, self._started + self.MAX_TIME) - now
            if remaining <= 0:
                await self._finish(_outcome("cancelled", "Stopped: the page stopped asking, or it took too long"))
                return
            try:
                await asyncio.wait_for(self.manager.wizard.wait_state_change(session.state), remaining)
            except TimeoutError:
                # A page poll may have extended the idle deadline while we waited.
                continue

    async def _finish(self, final: dict[str, Any]) -> None:
        from . import async_refresh_devices, manager_session

        if self._finishing:                         # finishing already (a cancel racing the watcher)
            return
        self._finishing = True
        try:
            await manager_session.close_manager(self.manager)
            if final["state"] == "done":
                await async_refresh_devices(self.hass, self.entry)   # after the session: the new file to the entry
        finally:
            # reported only now: the page reloads the bridge list on `done`, which needs the session lock this held
            self.final = final
            if self._task is not None and self._task is not asyncio.current_task():
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)


def _fetch_status(fetch: CloudFetch | None) -> dict[str, Any]:
    return fetch.status() if fetch is not None else {"state": "idle"}


class CloudView(_View):
    """The panel's cloud fetch (`CloudFetch`). GET: its status (`{"state": "idle"}` before any). POST
    `{"user_code": "..."}` (optional, only for a first login): start one. DELETE: cancel it. While none runs, GET also
    has the saved login's `user_code` (or null), for the form to start from."""

    url = "/api/rustuya/cloud"
    name = "api:rustuya:cloud"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        from . import manager_session

        hass = request.app["hass"]
        fetch: CloudFetch | None = hass.data.get(_CLOUD_KEY)
        status = _fetch_status(fetch)
        if fetch is None or not fetch.running:          # the form shows: not read on every poll of a running fetch
            status = {**status, "user_code": await manager_session.saved_user_code(hass, entry.data)}
        return self.json(status)

    @_entry_view
    async def post(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        from . import manager_session

        if not await manager_session.available(request.app["hass"]):
            return self.json_message("rustuya-manager is not installed", HTTPStatus.NOT_IMPLEMENTED)
        hass = request.app["hass"]
        body = await _json_body(request)
        user_code = body.get("user_code") if isinstance(body, dict) else None
        if user_code is not None and not isinstance(user_code, str):
            return self.json_message('the body is {"user_code": "..."} (optional)', HTTPStatus.BAD_REQUEST)
        current: CloudFetch | None = hass.data.get(_CLOUD_KEY)
        if current is not None and current.running:
            return self.json_message("a fetch is already running", HTTPStatus.CONFLICT)
        fetch = CloudFetch(hass, entry)
        try:
            await fetch.start((user_code or "").strip() or None)
        except manager_session.Busy:
            return self.json_message("a Tuya Cloud fetch or device sync window is open; close it and try again",
                                     HTTPStatus.CONFLICT)
        except Exception as e:  # noqa: BLE001 -- broker down, bridge not answering: any of it is a 502
            return self.json_message(f"cannot start the fetch: {e}", HTTPStatus.BAD_GATEWAY)
        hass.data[_CLOUD_KEY] = fetch
        return self.json(fetch.status())

    @_entry_view
    async def delete(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        fetch: CloudFetch | None = request.app["hass"].data.get(_CLOUD_KEY)
        if fetch is not None:
            await fetch.cancel()
        return self.json(_fetch_status(fetch))


def _selection_ok(body: Any) -> bool:
    """`{"add": [ids], "update": [ids], "remove": [ids]}`, each optional."""
    from . import bridge_sync

    return isinstance(body, dict) and all(
        isinstance(ids := body.get(k, []), list) and all(isinstance(i, str) for i in ids)
        for k in (bridge_sync.ADD, bridge_sync.UPDATE, bridge_sync.REMOVE))


def _manual_device(body: Any) -> dict[str, str]:
    allowed = {"id", "name", "type", "key", "ip", "version", "cid", "parent_id"}
    if not isinstance(body, dict) or set(body) - allowed or not all(isinstance(v, str) for v in body.values()):
        raise ValueError("invalid manual device fields")
    device = {k: v.strip() for k, v in body.items() if v.strip()}
    kind = device.pop("type", "WiFi")
    if kind not in ("WiFi", "SubDevice"):
        raise ValueError("type must be WiFi or SubDevice")
    fields = {"key", "ip", "version"} if kind == "WiFi" else {"cid", "parent_id"}
    if set(device) - fields - {"id", "name"}:
        raise ValueError("fields do not match the device type")
    if kind == "SubDevice" and not device.get("cid"):
        raise ValueError("a sub-device needs cid")
    if not device.get("id"):
        base = device.get("ip" if kind == "WiFi" else "cid")
        if not base:
            raise ValueError("device id is required")
        device["id"] = base + ("_" + device["name"] if device.get("name") else "")
    return device


class BridgeView(_View):
    """The cloud list against the running service's complete bridge registry, sharing the management session lock.
    GET: every device with its category. POST
    `{"add": [...], "update": [...], "remove": [...]}`: those commands (only for ids the diff has in that category),
    then the list again. PATCH edits an existing device; PUT registers a manual device (id/name, WiFi key/ip/version or SubDevice cid/parent_id).
    `online` is the running service's link state by id."""

    url = "/api/rustuya/bridge"
    name = "api:rustuya:bridge"

    @_entry_view
    async def get(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        return await self._session(request, entry, runtime, None)

    @_entry_view
    async def post(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        body = await _json_body(request)
        if not _selection_ok(body):
            return self.json_message('the body is {"add": [ids], "update": [ids], "remove": [ids]}',
                                     HTTPStatus.BAD_REQUEST)
        return await self._session(request, entry, runtime, body)

    @_entry_view
    async def put(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        try:
            device = _manual_device(await _json_body(request))
        except ValueError as e:
            return self.json_message(str(e), HTTPStatus.BAD_REQUEST)
        return await self._session(request, entry, runtime, None, manual=device)

    @_entry_view
    async def patch(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        try:
            body = await _json_body(request)
            if not isinstance(body, dict) or not isinstance(body.get("id"), str) or not body["id"].strip():
                raise ValueError("device id is required")
            device = _manual_device(body)
        except ValueError as e:
            return self.json_message(str(e), HTTPStatus.BAD_REQUEST)
        return await self._session(request, entry, runtime, None, manual=device, editing=True)

    async def _session(self, request: web.Request, entry: Any, runtime: Any,
                       selection: dict[str, list[str]] | None, *, manual: dict[str, str] | None = None,
                       editing: bool = False) -> web.Response:
        from . import bridge_sync, manager_session

        if not await manager_session.available(request.app["hass"]):
            return self.json_message("rustuya-manager is not installed", HTTPStatus.NOT_IMPLEMENTED)
        try:
            manager = await manager_session.open_panel_for_entry(request.app["hass"], entry.data, runtime.service)
        except manager_session.Busy:
            return self.json_message("a Tuya login or device sync window is open; close it and try again",
                                     HTTPStatus.CONFLICT)
        except Exception as e:  # noqa: BLE001 -- broker down, bridge not answering: any of it is a 502
            return self.json_message(f"cannot reach the bridge: {e}", HTTPStatus.BAD_GATEWAY)
        try:
            diff = await manager.sync()
            sent = 0
            if manual is not None:
                existing = bridge_sync._on_bridge(diff).get(manual["id"])
                if editing and existing is None:
                    return self.json_message("device is no longer registered on the bridge", HTTPStatus.NOT_FOUND)
                if editing and (existing.type == "SubDevice") != ("cid" in manual):
                    return self.json_message("device type cannot be changed", HTTPStatus.BAD_REQUEST)
                if not editing and existing is not None:
                    return self.json_message("device is already registered on the bridge", HTTPStatus.CONFLICT)
                await manager.publish_command("add", target_id=manual["id"], target_name=manual.get("name"),
                                              extra={k: v for k, v in manual.items() if k not in ("id", "name")} or None)
                sent = 1
                await manager.wait_registry_refresh()
                diff = await manager.sync()
            if selection is not None:
                sent = await bridge_sync.apply(manager, diff, selection)      # gateways first, as the flows do
                if sent:
                    await manager.wait_registry_refresh()
                    diff = await manager.sync()
            state = getattr(manager, "state", None)
            choices = getattr(manager, "gateway_choices", None)
            return self.json({"gateways": choices() if choices is not None else {"gateways": [], "groups": []},
                              "devices": bridge_sync.listing(diff, getattr(state, "bridge", None)), "sent": sent,
                              "cloud_loaded": bool(getattr(state, "cloud", True)),
                              "online": _online(runtime.service)})
        except TimeoutError:
            return self.json_message("timed out waiting for the bridge registry refresh",
                                     HTTPStatus.BAD_GATEWAY)
        except RuntimeError as e:                                  # a publish failed
            return self.json_message(f"could not send the command to the bridge: {e}", HTTPStatus.BAD_GATEWAY)
        finally:
            await manager_session.close_manager(manager)


class GatewayView(_View):
    """POST `{"subdevice": id, "gateway": id, "force": bool}`: link the group of sub-devices `subdevice` is in to a
    gateway the cloud sent without a key (the `gateways` of the bridge list), after trying the key on the gateway
    (gateways.py). Answers `{"result": "connected" | "rejected" | "unreachable", "saved": bool}`."""

    url = "/api/rustuya/gateway"
    name = "api:rustuya:gateway"

    @_entry_view
    async def post(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        from . import async_refresh_devices, gateways, manager_session

        body = await _json_body(request)
        if (not isinstance(body, dict) or not isinstance(body.get("subdevice"), str)
                or not isinstance(body.get("gateway"), str) or not isinstance(body.get("force", False), bool)):
            return self.json_message('the body is {"subdevice": id, "gateway": id, "force": bool}',
                                     HTTPStatus.BAD_REQUEST)
        hass = request.app["hass"]
        if not await manager_session.available(hass):
            return self.json_message("rustuya-manager is not installed", HTTPStatus.NOT_IMPLEMENTED)
        try:
            session = await manager_session.open_panel_for_entry(hass, entry.data, runtime.service)
        except manager_session.Busy:
            return self.json_message("a Tuya login or device sync window is open; close it and try again",
                                     HTTPStatus.CONFLICT)
        except Exception as e:  # noqa: BLE001 -- broker down, bridge not answering: any of it is a 502
            return self.json_message(f"cannot reach the bridge: {e}", HTTPStatus.BAD_GATEWAY)
        try:
            outcome = await gateways.choose(session, body["subdevice"], body["gateway"],
                                            force=body.get("force", False))
            await session.wait_registry_refresh()
        except ValueError as e:
            return self.json_message(str(e), HTTPStatus.BAD_REQUEST)
        except TimeoutError:
            return self.json_message("timed out waiting for the bridge", HTTPStatus.BAD_GATEWAY)
        except OSError as e:
            return self.json_message(f"could not save the device file: {e}", HTTPStatus.INTERNAL_SERVER_ERROR)
        except RuntimeError as e:
            return self.json_message(f"could not send the command to the bridge: {e}", HTTPStatus.BAD_GATEWAY)
        finally:
            await manager_session.close_manager(session)
            await async_refresh_devices(hass, entry)          # the file may have changed, also when a later step failed
        return self.json(outcome)


class QueryView(_View):
    """POST `{"id": device}`: ask that device for its current values, through the running service. Nothing waits for
    the device; what it answers reaches its entities like any other report."""

    url = "/api/rustuya/query"
    name = "api:rustuya:query"

    @_entry_view
    async def post(self, request: web.Request, entry: Any, runtime: Any) -> web.Response:
        body = await _json_body(request)
        device_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(device_id, str) or not device_id:
            return self.json_message('the body is {"id": device id}', HTTPStatus.BAD_REQUEST)
        client = getattr(runtime.service, "bridge_client", None)
        if client is None:
            return self.json_message("rustuya is not running", HTTPStatus.NOT_FOUND)
        try:
            if device_id not in await client.registry():
                return self.json_message("device is not registered on the bridge", HTTPStatus.NOT_FOUND)
            await client.query(device_id)
        except TimeoutError:
            return self.json_message("timed out waiting for the bridge", HTTPStatus.BAD_GATEWAY)
        except Exception as e:  # noqa: BLE001 -- broker down, or a command topic that cannot carry it
            return self.json_message(f"could not send the command to the bridge: {e}", HTTPStatus.BAD_GATEWAY)
        return self.json({"sent": 1})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "rustuya/subscribe_links"})
@websocket_api.async_response
async def ws_subscribe_links(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                             msg: dict[str, Any]) -> None:
    """Every device's bridge connection, live, for as long as the panel is open: its own MQTT connection listening
    to the bridge's messages (`LinkWatcher`, topics resolved the way `BridgeClient` does), closed when the panel
    unsubscribes or its websocket goes. Events are `{"links": {id: {"online", "code", "message"}}}`: all of them
    first, then each change."""
    from rustuya_local.bridge_client import LinkWatcher

    found = _runtime(hass)
    if found is None:
        connection.send_error(msg["id"], "not_found", "rustuya is not running")
        return
    data = await broker.resolve(hass, found[0].data)
    transport = broker.transport(data, f"rustuya-panel-{secrets.token_hex(4)}")
    watcher = LinkWatcher(transport, data[CONF_BRIDGE_ROOT])
    try:
        await transport.connect()
        await watcher.start()
    except Exception as e:  # noqa: BLE001 -- broker down, refused credentials: the panel keeps the service's view
        with contextlib.suppress(Exception):
            await transport.close()
        connection.send_error(msg["id"], "cannot_connect", f"cannot reach the broker: {e}")
        return

    def send(links: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"links": links}))

    def close() -> None:
        watcher.stop()
        hass.async_create_task(transport.close())

    connection.subscriptions[msg["id"]] = close
    connection.send_result(msg["id"])
    send(dict(watcher.links))                     # what the retained messages said so far; later ones come as changes
    watcher.on_change = lambda device_id, link: send({device_id: link})
