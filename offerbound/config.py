import copy
import hashlib
import json
import os
import tempfile

from offerbound import paths

FEATURES = ("extract", "rank", "tailor", "qa")
ONBOARDING_STEPS = 8

DEFAULTS = {
    "profile": {
        "name": "",
        "email": "",
        "phone": "",
        "links": [],
        "location_country": "",
        "work_authorization": [],
        "needs_sponsorship": True,
        "notice_period": "",
        "salary_floor": None,
        "salary_currency": "USD",
        "cv_file": "",
    },
    "preferences": {
        "countries": [],
        "lanes": ["relocation", "remote"],
        "roles": [],
        "keywords": [],
        "min_score": 60,
        "max_rank_per_run": 100,
    },
    "llm": {
        "default": {"base_url": "", "api_key": "", "model": ""},
        "features": {f: {} for f in FEATURES},
    },
    "sources": {"enabled": {}, "feeds": [], "keys": {}},
    "telegram": {"enabled": False, "bot_token": "", "chat_id": ""},
    "schedule": {"daily_fetch": "07:00"},
    "browser": {"enabled": False},
    "onboarding": {"done_steps": [], "pinged": []},
}


def _merge(base, over):
    for k, v in over.items():
        base[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def _path():
    return paths.file("config.json")


def load() -> dict:
    p = _path()
    if not p.exists():
        return copy.deepcopy(DEFAULTS)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        p.replace(p.with_name("config.json.bad"))
        return copy.deepcopy(DEFAULTS)
    return _merge(copy.deepcopy(DEFAULTS), data)


def save(cfg: dict) -> None:
    p = _path()
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".config.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(cfg, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        os.unlink(tmp)
        raise


def llm_for(cfg: dict, feature: str) -> dict:
    return {**cfg["llm"]["default"], **cfg["llm"]["features"].get(feature, {})}


def first_incomplete_step(cfg: dict) -> int | None:
    done = set(cfg["onboarding"]["done_steps"])
    return next((s for s in range(1, ONBOARDING_STEPS + 1) if s not in done), None)


def conn_hash(cfg_llm: dict) -> str:
    """Fingerprint of a connection (never the raw key) so a successful ping is not repeated on every re-save."""
    raw = "|".join((cfg_llm.get("base_url", ""), cfg_llm.get("model", ""), mask(cfg_llm.get("api_key", ""))))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def mask(secret: str) -> str:
    return "••••" + secret[-4:] if len(secret) >= 4 else ""
