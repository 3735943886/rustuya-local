"""Gateways Tuya Cloud sends without a `local_key`: the user's choice of which sub-devices belong to which.

A sub-device has its gateway's key, so choosing a gateway for a group of sub-devices also gives the gateway its key.
tuyawizard knows the device list's side of it (`gateway_groups`, `assign_gateway`); this module tries a choice on the
bridge before keeping it. A kept choice is in the device file, where the next cloud fetch finds it again, so a wrong one
would come back every time: a key the gateway refuses is not kept, and one that could not be tried only on request.

A gateway that connects has not proved the key with every protocol version (3.3 has no handshake), so a choice can
always be made again.
"""

from __future__ import annotations

import asyncio
from typing import Any

CHECK_TIMEOUT = 20.0            # for the bridge to find the gateway on the LAN and connect

CONNECTED, REJECTED, UNREACHABLE = "connected", "rejected", "unreachable"


def choices(records: list[dict[str, Any]]) -> dict[str, Any]:
    """`{"gateways": [{id, name, gateway}], "groups": [{parent, subdevices: [{id, name}]}]}`; no keys."""
    from tuyawizard import gateway_groups  # loaded already, with rustuya_manager

    return gateway_groups(records)


def _registration(record: dict[str, Any], held: Any) -> dict[str, Any]:
    """The `add` fields of a gateway: its key, and the address the bridge has been given for it, if any."""
    from .bridge_sync import AUTO

    extra = {"key": record["local_key"]}
    if held is not None:
        extra.update({k: v for k in ("ip", "version") if (v := getattr(held, k)) and v != AUTO})
    return extra


async def _restore(session: Any, gateway_ids: list[str]) -> None:
    """Put the bridge's registration of these gateways back as it was before the try."""
    from .bridge_sync import add_extra

    for gateway_id in gateway_ids:
        held = session.state.bridge.get(gateway_id)
        if held is None:
            await session.remove_device(gateway_id)
        else:
            await session.publish_command("add", target_id=gateway_id, target_name=held.name, extra=add_extra(held))


async def choose(session: Any, subdevice_id: str, gateway_id: str, *, force: bool = False) -> dict[str, Any]:
    """Link the group of `subdevice_id` to `gateway_id`; a group that has that gateway already swaps with it.

    Returns `{"result": connected | rejected | unreachable, "saved": bool}`. Unless the gateways connect with their new
    keys, nothing is kept and the bridge is put back; `force` keeps the choice without trying it. ValueError for ids
    that are not on offer (`choices`)."""
    from tuyawizard import assign_gateway

    # read now, not as last heard: undoing a failed try would remove a gateway registered since
    await session.wait_registry_refresh()
    await session.sync()
    data, records = session.records_copy()
    before = {r["id"]: (r.get("local_key"), r.get("parent")) for r in records if "id" in r}
    assign_gateway(records, subdevice_id, gateway_id)
    by_id = {r["id"]: r for r in records if "id" in r}
    changed = {i for i, r in by_id.items() if (r.get("local_key"), r.get("parent")) != before[i]}
    offered = {g["id"] for g in choices(records)["gateways"]}
    tried = [i for i in by_id if i in offered and by_id[i].get("local_key") and (i in changed or i == gateway_id)]

    result, saved = CONNECTED, False
    try:
        if force:
            for i in tried:
                await session.publish_command("add", target_id=i, target_name=by_id[i].get("name"),
                                              extra=_registration(by_id[i], session.state.bridge.get(i)))
            result = UNREACHABLE
        else:
            codes = await asyncio.gather(*(
                session.add_and_check(i, name=by_id[i].get("name"), timeout=CHECK_TIMEOUT,
                                      extra=_registration(by_id[i], session.state.bridge.get(i))) for i in tried))
            if session.LINK_REJECTED in codes:
                result = REJECTED
            elif any(code != session.LINK_OK for code in codes):
                result = UNREACHABLE
        if force or result == CONNECTED:
            await session.save(data)
            saved = True
    finally:
        if not saved:
            await _restore(session, tried)
    if saved:
        group = next(g for g in choices(records)["groups"] if subdevice_id in {d["id"] for d in g["subdevices"]})
        wanted = {d["id"] for d in group["subdevices"]} | {i for i in changed if i in session.state.bridge}
        for i, record in by_id.items():
            if i in wanted and i not in offered and record.get("parent") and record.get("node_id"):
                await session.publish_command("add", target_id=i, target_name=record.get("name"),
                                              extra={"cid": record["node_id"], "parent_id": record["parent"]})
    return {"result": result, "saved": saved}
