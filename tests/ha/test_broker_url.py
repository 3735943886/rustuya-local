"""The broker an entry names, as a URL (the embedded bridge, rustuya-manager) and as a connection (`MqttTransport`)."""
from urllib.parse import urlsplit

import pytest

from custom_components.rustuya import broker
from custom_components.rustuya.const import (
    CONF_BROKER_HOST,
    CONF_BROKER_PORT,
    CONF_BROKER_TLS,
)


def entry(host: str, port: int = 1883, **extra):
    return {CONF_BROKER_HOST: host, CONF_BROKER_PORT: port, **extra}


@pytest.mark.parametrize(("data", "url", "host"), [
    (entry("localhost"), "mqtt://localhost:1883", "localhost"),
    (entry("192.168.0.5", 1884), "mqtt://192.168.0.5:1884", "192.168.0.5"),
    (entry("::1"), "mqtt://[::1]:1883", "::1"),
    (entry("[fd00::5]"), "mqtt://[fd00::5]:1883", "fd00::5"),        # typed in brackets, as in a URL
    (entry("broker.lan", 8883, **{CONF_BROKER_TLS: True}), "mqtts://broker.lan:8883", "broker.lan"),
    (entry("fd00::5", 8883, **{CONF_BROKER_TLS: True}), "mqtts://[fd00::5]:8883", "fd00::5"),
    (entry("localhost", **{CONF_BROKER_TLS: False}), "mqtt://localhost:1883", "localhost"),
])
def test_the_url_names_the_host_port_and_tls_the_embedded_bridge_reads_back(data, url, host):
    assert broker.url(data) == url
    assert broker.host(data) == host
    # what bridge_supervisor.EmbeddedBridge takes from it for its startup observer
    address = urlsplit(broker.url(data))
    assert (address.hostname, address.port, address.scheme == "mqtts") == (host, data[CONF_BROKER_PORT],
                                                                            bool(data.get(CONF_BROKER_TLS)))


@pytest.mark.parametrize(("data", "expected"), [
    (entry("[::1]"), ("::1", 1883, False)),
    (entry("broker.lan", 8883, **{CONF_BROKER_TLS: True}), ("broker.lan", 8883, True)),
])
def test_the_connection_takes_the_bare_host_and_the_tls_setting(monkeypatch, data, expected):
    import rustuya_local.host

    seen = {}

    def fake(host, port, **kwargs):
        seen.update(host=host, port=port, tls=kwargs.get("tls"))

    monkeypatch.setattr(rustuya_local.host, "MqttTransport", fake)
    broker.transport(data, "test")
    assert (seen["host"], seen["port"], seen["tls"]) == expected
