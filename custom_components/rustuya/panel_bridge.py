"""Panel device management through the running service, without another MQTT registry requester."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from rustuya_local.bridge_client import LINK_OK, LINK_REJECTED


def _records(data: Any) -> list[dict[str, Any]]:
    """The device file's records: it is a list, or an object by id."""
    return data if isinstance(data, list) else list(data.values())


class PanelBridge:
    def __init__(self, hass: Any, service: Any, devices_path: str) -> None:
        self.hass = hass
        self.client = getattr(service, "bridge_client", None)
        self.path = Path(devices_path)
        self.state = SimpleNamespace(cloud={}, bridge={})
        self._data: Any = []                    # the device file as read

    async def ready(self) -> None:
        if self.client is None:
            raise RuntimeError("rustuya service is not ready")
        await self.sync()

    async def sync(self):
        # loaded already: setup ran `broker.import_runtime` first
        from rustuya_manager.diff import diff
        from rustuya_manager.models import Device

        def cloud():
            if not self.path.exists():
                return [], {}
            data = json.loads(self.path.read_text("utf-8"))
            return data, {d["id"]: Device.from_dict(d) for d in _records(data) if "id" in d}

        self._data, self.state.cloud = await self.hass.async_add_executor_job(cloud)
        records = await self.client.registry()
        self.state.bridge = {id: Device.from_dict({**record, "id": id}) for id, record in records.items()}
        return diff(self.state.cloud, self.state.bridge)

    # ---- gateways without a key (gateways.py) ----

    LINK_OK, LINK_REJECTED = LINK_OK, LINK_REJECTED

    def gateway_choices(self) -> dict[str, Any]:
        from . import gateways

        return gateways.choices(_records(self._data))

    def records_copy(self) -> tuple[Any, list[dict[str, Any]]]:
        """A copy of the device file's content to change and `save`, and its device records."""
        data = copy.deepcopy(self._data)
        return data, _records(data)

    async def save(self, data: Any) -> None:
        from rustuya_manager.cloud import save_cloud_json

        await self.hass.async_add_executor_job(save_cloud_json, json.dumps(data, ensure_ascii=False), self.path)

    async def add_and_check(self, device_id: str, **kw) -> int | None:
        return await self.client.add_and_check(device_id, **kw)

    async def publish_command(self, action: str, **kw) -> None:
        await self.client.publish_command(action, **kw)

    async def remove_device(self, target_id: str) -> None:
        await self.publish_command("remove", target_id=target_id)

    async def wait_registry_refresh(self) -> None:
        await self.client.registry(refresh=True)

    async def __aexit__(self, *exc) -> None:
        pass
