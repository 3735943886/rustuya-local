"""Choosing the gateway of sub-devices whose gateways Tuya Cloud sent without a key (gateways.py, the panel's
`gateway` API): tried on the bridge first, kept only when it connects."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from test_panel import loaded  # noqa: F401 -- fixture

OK, REJECTED, OFFLINE = 0, 914, 905


def gateway(id):
    return {"id": id, "name": id.upper(), "category": "wg2", "sub": True, "node_id": "n", "ip": "203.0.113.1", "local_key": ""}


def sub(id, key):
    return {"id": id, "name": id.upper(), "category": "mcs", "sub": True, "node_id": f"c-{id}", "ip": "", "local_key": key}


class Client:
    """The bridge: each gateway's real key decides the code it answers with."""

    def __init__(self, real):
        self.real, self.held, self.log = real, {}, []
        self.unread = {}                    # registered on the bridge since the last `status`

    async def registry(self, *, refresh=False):
        if refresh:
            self.held.update(self.unread)
            self.unread = {}
        return {i: dict(r) for i, r in self.held.items()}

    async def publish_command(self, action, *, target_id, target_name=None, extra=None):
        self.log.append((action, target_id))
        if action == "remove":
            self.held.pop(target_id, None)
        else:
            self.held[target_id] = {"id": target_id, "name": target_name, **(extra or {})}

    async def add_and_check(self, device_id, *, name, extra, timeout):
        await self.publish_command("add", target_id=device_id, target_name=name, extra=extra)
        real = self.real[device_id]
        return real if isinstance(real, int) else OK if real == extra["key"] else REJECTED


@pytest.fixture
async def panel_api(hass, loaded, hass_client, tmp_path, monkeypatch):  # noqa: F811
    import custom_components.rustuya as integration

    refreshed = AsyncMock()
    monkeypatch.setattr(integration, "async_refresh_devices", refreshed)
    path = tmp_path / "tuyadevices.json"
    path.write_text(json.dumps([gateway("g1"), gateway("g2"), sub("s1", "A"), sub("s2", "A"), sub("s3", "B")]))
    _, service = await loaded({})
    client = await hass_client()

    class Api:
        bridge = service.bridge_client = Client({"g1": "A", "g2": "B"})

        def file(self):
            return {d["id"]: d for d in json.loads(path.read_text())}

        async def groups(self):
            body = await (await client.get("/api/rustuya/bridge")).json()
            assert "local_key" not in json.dumps(body["gateways"])
            return {g["subdevices"][0]["id"]: g["parent"] for g in body["gateways"]["groups"]}

        async def choose(self, subdevice, gateway, status=200, **kw):
            r = await client.post("/api/rustuya/gateway", json={"subdevice": subdevice, "gateway": gateway, **kw})
            assert r.status == status, await r.text()
            return await r.json()

    api = Api()
    api.refreshed = refreshed
    return api


async def test_a_right_choice_is_saved_and_registered_gateway_first(panel_api):
    assert await panel_api.groups() == {"s1": None, "s3": None}
    assert await panel_api.choose("s1", "g1") == {"result": "connected", "saved": True}
    file = panel_api.file()
    assert file["g1"]["local_key"] == "A" and file["s2"]["parent"] == "g1" and "parent" not in file["s3"]
    assert panel_api.bridge.log == [("add", "g1"), ("add", "s1"), ("add", "s2")]
    assert panel_api.bridge.held["s1"] == {"id": "s1", "name": "S1", "cid": "c-s1", "parent_id": "g1"}
    assert await panel_api.groups() == {"s1": "g1", "s3": None}
    panel_api.refreshed.assert_awaited_once()


async def test_a_refused_key_changes_nothing(panel_api):
    before = panel_api.file()
    assert await panel_api.choose("s1", "g2") == {"result": "rejected", "saved": False}
    assert panel_api.file() == before and panel_api.bridge.held == {}
    assert panel_api.bridge.log == [("add", "g2"), ("remove", "g2")]


async def test_a_refused_key_puts_the_earlier_registration_back(panel_api):
    held = {"id": "g2", "name": "Mine", "key": "typed", "ip": "10.0.0.2", "version": "3.4"}
    panel_api.bridge.held["g2"] = dict(held)
    assert (await panel_api.choose("s1", "g2"))["result"] == "rejected"
    assert panel_api.bridge.held["g2"] == held


async def test_a_gateway_registered_moments_ago_is_not_removed(panel_api):
    panel_api.bridge.unread["g2"] = held = {"id": "g2", "name": "Mine", "key": "typed"}
    assert (await panel_api.choose("s1", "g2"))["result"] == "rejected"
    assert panel_api.bridge.held["g2"] == held and ("remove", "g2") not in panel_api.bridge.log


async def test_an_unreachable_gateway_is_saved_only_on_request(panel_api):
    panel_api.bridge.real["g1"] = OFFLINE
    before = panel_api.file()
    assert await panel_api.choose("s1", "g1") == {"result": "unreachable", "saved": False}
    assert panel_api.file() == before and panel_api.bridge.held == {}
    assert await panel_api.choose("s1", "g1", force=True) == {"result": "unreachable", "saved": True}
    assert panel_api.file()["s1"]["parent"] == "g1" and set(panel_api.bridge.held) == {"g1", "s1", "s2"}


async def test_choosing_again_swaps_two_the_wrong_way_round(panel_api):
    await panel_api.choose("s1", "g2", force=True)
    await panel_api.choose("s3", "g1", force=True)
    assert await panel_api.groups() == {"s1": "g2", "s3": "g1"}
    assert await panel_api.choose("s1", "g1") == {"result": "connected", "saved": True}
    assert await panel_api.groups() == {"s1": "g1", "s3": "g2"}
    held = panel_api.bridge.held
    assert (held["g1"]["key"], held["g2"]["key"]) == ("A", "B")
    assert {i: held[i]["parent_id"] for i in ("s1", "s2", "s3")} == {"s1": "g1", "s2": "g1", "s3": "g2"}


async def test_a_swap_is_undone_when_either_gateway_refuses(panel_api):
    await panel_api.choose("s1", "g1")
    await panel_api.choose("s3", "g2")
    file, held = panel_api.file(), dict(panel_api.bridge.held)
    assert await panel_api.choose("s1", "g2") == {"result": "rejected", "saved": False}
    assert panel_api.file() == file and panel_api.bridge.held == held


async def test_a_bridge_error_changes_nothing(panel_api):
    panel_api.bridge.add_and_check = AsyncMock(side_effect=RuntimeError("bridge said no"))
    before = panel_api.file()
    assert "bridge said no" in (await panel_api.choose("s1", "g1", status=502))["message"]
    assert panel_api.file() == before


@pytest.mark.parametrize("ids", [("s1", "s3"), ("s1", "nope"), ("nope", "g1"), ("g1", "g2")])
async def test_only_what_is_on_offer_can_be_chosen(panel_api, ids):
    await panel_api.choose(*ids, status=400)
    assert panel_api.bridge.log == []


@pytest.mark.parametrize("body", [{"subdevice": 1}, {"gateway": None}, {"force": "yes"}])
async def test_a_malformed_choice_is_refused(panel_api, body):
    await panel_api.choose(**{"subdevice": "s1", "gateway": "g1", **body}, status=400)
