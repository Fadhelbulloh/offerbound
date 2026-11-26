import socket

import pytest

from offerbound import __version__, cli, config, paths, pipeline, rank


@pytest.fixture
def busy_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    yield s.getsockname()[1]
    s.close()


def test_port_in_use(busy_port, capsys):
    assert cli.main(["--port", str(busy_port), "--no-browser"]) == 1
    out = capsys.readouterr()
    assert f"Port {busy_port} in use. Try: offerbound --port {busy_port + 1}" in out.out + out.err


def test_version(capsys):
    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_fetch_requires_onboarding(capsys):
    assert cli.main(["fetch"]) == 1
    assert "onboarding" in capsys.readouterr().out.lower()


def test_fetch_prints_counts(monkeypatch, capsys):
    cfg = config.load()
    cfg["onboarding"]["done_steps"] = list(range(1, config.ONBOARDING_STEPS + 1))
    config.save(cfg)
    monkeypatch.setattr(pipeline, "run_fetch", lambda conn, cfg: pipeline.FetchResult(fetched=4, inserted=2, updated=1, screened_out=1))
    monkeypatch.setattr(rank, "rank_pending", lambda conn, cfg, **kw: 2)
    assert cli.main(["fetch"]) == 0
    out = capsys.readouterr().out
    assert "fetched 4" in out and "2 new" in out and "ranked 2" in out


def test_fetch_exits_when_another_process_holds_lock(monkeypatch, capsys):
    cfg = config.load()
    cfg["onboarding"]["done_steps"] = list(range(1, config.ONBOARDING_STEPS + 1))
    config.save(cfg)
    lock = paths.file("run", "fetch.lock")
    lock.parent.mkdir(parents=True)
    lock.touch()
    monkeypatch.setattr(pipeline, "run_fetch", lambda *a: pytest.fail("must not fetch"))
    monkeypatch.setattr(rank, "rank_pending", lambda *a: pytest.fail("must not rank"))
    assert cli.main(["fetch"]) == 1
    assert capsys.readouterr().out == "A fetch is already running.\n"
    assert lock.exists()
