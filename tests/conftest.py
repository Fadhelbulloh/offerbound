import pytest
import requests


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFERBOUND_HOME", str(tmp_path))

    def _no_network(*args, **kwargs):
        raise RuntimeError("network in test")

    monkeypatch.setattr(requests.Session, "send", _no_network)
