import os
from pathlib import Path


def home() -> Path:
    p = Path(os.environ.get("OFFERBOUND_HOME") or Path.home() / ".offerbound")
    p.mkdir(parents=True, exist_ok=True)
    return p


def file(*parts: str) -> Path:
    return home().joinpath(*parts)
