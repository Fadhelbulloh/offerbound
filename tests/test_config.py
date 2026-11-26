import os

from offerbound import config, paths


def test_load_missing_returns_defaults():
    cfg = config.load()
    assert cfg["preferences"]["min_score"] == 60
    assert cfg is not config.DEFAULTS
    assert cfg["profile"]["links"] is not config.DEFAULTS["profile"]["links"]


def test_home_uses_env_and_creates(tmp_path):
    assert paths.home() == tmp_path
    assert paths.file("a", "b.txt") == tmp_path / "a" / "b.txt"


def test_save_sets_0600():
    config.save(config.load())
    assert oct(paths.file("config.json").stat().st_mode)[-3:] == "600"


def test_save_roundtrip():
    cfg = config.load()
    cfg["profile"]["name"] = "Ada"
    config.save(cfg)
    assert config.load()["profile"]["name"] == "Ada"
    assert not [p for p in os.listdir(paths.home()) if p.startswith("config.json.")]


def test_load_invalid_json_renames_and_returns_defaults():
    paths.file("config.json").write_text("{nope")
    cfg = config.load()
    assert cfg["preferences"]["min_score"] == 60
    assert paths.file("config.json.bad").read_text() == "{nope"
    assert not paths.file("config.json").exists()


def test_llm_for_inherits_default():
    c = config.load()
    c["llm"]["default"] = {"base_url": "u", "api_key": "k", "model": "m"}
    c["llm"]["features"]["rank"] = {"model": "small"}
    assert config.llm_for(c, "rank") == {"base_url": "u", "api_key": "k", "model": "small"}
    assert config.llm_for(c, "tailor")["model"] == "m"


def test_features():
    assert config.FEATURES == ("extract", "rank", "tailor", "qa")


def test_first_incomplete_step():
    c = config.load()
    assert config.first_incomplete_step(c) == 1
    c["onboarding"]["done_steps"] = [1, 2, 4]
    assert config.first_incomplete_step(c) == 3
    c["onboarding"]["done_steps"] = list(range(1, 9))
    assert config.first_incomplete_step(c) is None


def test_mask():
    assert config.mask("sk-abcdef1234") == "••••1234"
    assert config.mask("") == ""
    assert config.mask("abc") == ""


def test_load_merges_missing_keys_over_defaults():
    paths.file("config.json").write_text('{"profile": {"name": "Ada"}, "llm": {"default": {"model": "m"}}}')
    cfg = config.load()
    assert cfg["profile"]["name"] == "Ada" and cfg["profile"]["links"] == []
    assert cfg["llm"]["default"] == {"base_url": "", "api_key": "", "model": "m"}
    assert cfg["onboarding"]["done_steps"] == [] and cfg["browser"] == {"enabled": False}


def test_load_non_object_json_renames_and_returns_defaults():
    paths.file("config.json").write_text("[]")
    cfg = config.load()
    assert cfg["preferences"]["min_score"] == 60
    assert paths.file("config.json.bad").read_text() == "[]"
    assert not paths.file("config.json").exists()
