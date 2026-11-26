from typing import Any
from urllib.parse import urlsplit

import requests

from offerbound import __version__

BLOCKED_HOSTS = ("linkedin.com", "wellfound.com", "angel.co")
TIMEOUT = 20
HEADERS = {"User-Agent": f"offerbound/{__version__} (+https://github.com/Fadhelbulloh/offerbound)"}

class Blocked(RuntimeError):
    pass

def is_blocked(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS)

def _get(url: str, params=None, **kwargs) -> requests.Response:
    if is_blocked(url):
        raise Blocked(f"refusing to fetch blocked host: {url}")
    r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT, **kwargs)
    r.raise_for_status()
    return r

def get_json(url: str, params=None, **kwargs) -> Any:
    return _get(url, params, **kwargs).json()

def get_text(url: str) -> str:
    return _get(url).text
