import csv
import io
import re

from . import http, paths
from .normalize import normalize_company, strip_html

UK_PAGE = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
NL_PAGE = (
    "https://ind.nl/en/public-register-recognised-sponsors/"
    "public-register-regular-labour-and-highly-skilled-migrants"
)
_UK_CSV_RE = re.compile(r"https://assets\.publishing\.service\.gov\.uk[^\"'\s]*\.csv")
_ROW_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
_CELL_RE = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.DOTALL | re.IGNORECASE)
_HEADER_NAMES = ("organisation", "organisation name", "")

def find_uk_csv_url():
    match = _UK_CSV_RE.search(http.get_text(UK_PAGE))
    if not match:
        raise RuntimeError("could not find the UK sponsor CSV link on " + UK_PAGE)
    return match.group(0)

def parse_uk_csv(text):
    names = set()
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        for key, value in row.items():
            if key and key.strip().lower() == "organisation name":
                name = normalize_company(value or "")
                if name not in _HEADER_NAMES:
                    names.add(name)
                break
    return names

def parse_nl_html(html):
    names = set()
    for row in _ROW_RE.findall(html):
        cells = _CELL_RE.findall(row)
        if cells:
            name = normalize_company(strip_html(cells[0]))
            if name not in _HEADER_NAMES:
                names.add(name)
    return names

def _fetch_uk():
    return parse_uk_csv(http.get_text(find_uk_csv_url()))

def _fetch_nl():
    return parse_nl_html(http.get_text(NL_PAGE))

_REGISTERS = {"nl": _fetch_nl, "uk": _fetch_uk}

def refresh():
    counts = {}
    for key, fetch in _REGISTERS.items():
        try:
            names = fetch()
            if not names:
                raise RuntimeError("empty register")
            target = paths.file("sponsors", key + ".txt")
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_text("\n".join(sorted(names)) + "\n", encoding="utf-8")
            tmp.replace(target)
            counts[key] = len(names)
        except Exception:
            counts[key] = -1
    return counts

def load():
    result = {}
    for key in _REGISTERS:
        try:
            text = paths.file("sponsors", key + ".txt").read_text(encoding="utf-8")
        except FileNotFoundError:
            text = ""
        result[key] = {line.strip() for line in text.splitlines() if line.strip()}
    return result
