import re
import unicodedata
from dataclasses import dataclass

from .normalize import normalize_company


@dataclass
class Verdict:
    passed: bool
    reason: str = ""


_REFUSAL_PATTERNS = (
    r"\bno visa sponsorship\b",
    r"\bnot able to sponsor\b",
    r"\bunable to sponsor\b",
    r"\bcannot sponsor\b",
    r"\bcan not sponsor\b",
    r"\bdo(?:es)? not sponsor\b",
    r"\bdo(?:es)? not (?:offer|provide) (?:visa )?sponsorship\b",
    r"\b(?:visa )?sponsorship is not (?:currently )?(?:available|provided|offered)\b",
    r"\b(?:cannot|can not|unable to) (?:provide|offer) (?:visa )?sponsorship\b",
    r"\bwithout (?:visa )?sponsorship\b",
    r"\bno sponsorship (?:is )?available\b",
)

_AUTHORISATION_PATTERNS = (
    r"\bmust (?:be )?(?:legally )?authoriz(?:ed|e) to work\b",
    r"\bmust (?:be )?(?:legally )?authoris(?:ed|e) to work\b",
    r"\bmust have the right to work\b",
    r"\brequires? (?:existing )?work authoriz",
    r"\bus only\b",
    r"\busa only\b",
    r"\buk only\b",
    r"\beu only\b",
    r"\b(?:restricted|limited) to [a-z ]{0,20}residents only\b",
    r"\bmust (?:currently )?reside in\b",
)

_RESTRICTED_LOCATIONS = {
    "united states only": "united states", "usa only": "united states", "us only": "united states", "u.s. only": "united states",
    "canada only": "canada",
    "united kingdom only": "united kingdom", "uk only": "united kingdom",
    "europe only": "eu", "eu only": "eu",
}

_ALIASES = {
    "us": "united states", "usa": "united states", "u.s.": "united states", "u.s.a.": "united states",
    "united states of america": "united states",
    "uk": "united kingdom", "u.k.": "united kingdom", "great britain": "united kingdom", "britain": "united kingdom",
    "united kingdom of great britain and northern ireland": "united kingdom",
    "european union": "eu",
}

_EU = frozenset((
    "austria", "belgium", "bulgaria", "croatia", "cyprus", "czechia", "czech republic", "denmark", "estonia",
    "finland", "france", "germany", "greece", "hungary", "ireland", "italy", "latvia", "lithuania", "luxembourg",
    "malta", "netherlands", "poland", "portugal", "romania", "slovakia", "slovenia", "spain", "sweden",
))

_COUNTRY_TERMS = {
    "united states": (r"\bunited states\b", r"\busa\b", r"\bus\b", r"\bu\.s\.(?:a\.)?"),
    "united kingdom": (r"\bunited kingdom\b", r"\buk\b", r"\bu\.k\.", r"\bbritain\b"),
    "eu": (r"\beu\b", r"\beurope\b", r"\beuropean union\b"),
}

_COUNTRIES = frozenset("""
afghanistan|aland islands|albania|algeria|american samoa|andorra|angola|anguilla|antarctica|antigua and barbuda
argentina|armenia|aruba|australia|austria|azerbaijan|bahamas|bahrain|bangladesh|barbados|belarus|belgium|belize|benin|bermuda|bhutan
bolivia|bolivia, plurinational state of|bonaire, sint eustatius and saba|bosnia and herzegovina|botswana|bouvet island|brazil|british indian ocean territory|brunei|brunei darussalam|bulgaria|burkina faso|burundi
cabo verde|cape verde|cambodia|cameroon|canada|cayman islands|central african republic|chad|chile|china|christmas island|cocos (keeling) islands|colombia|comoros|congo|congo, the democratic republic of the|democratic republic of the congo|cook islands|costa rica|cote d'ivoire|ivory coast|croatia|cuba|curacao|cyprus|czechia|czech republic
denmark|djibouti|dominica|dominican republic|ecuador|egypt|el salvador|equatorial guinea|eritrea|estonia|eswatini|ethiopia
falkland islands (malvinas)|faroe islands|fiji|finland|france|french guiana|french polynesia|french southern territories
gabon|gambia|georgia|germany|ghana|gibraltar|greece|greenland|grenada|guadeloupe|guam|guatemala|guernsey|guinea|guinea-bissau|guyana
haiti|heard island and mcdonald islands|holy see|honduras|hong kong|hungary|iceland|india|indonesia|iran|iran, islamic republic of|iraq|ireland|isle of man|israel|italy
jamaica|japan|jersey|jordan|kazakhstan|kenya|kiribati|korea, democratic people's republic of|north korea|korea, republic of|south korea|kuwait|kyrgyzstan
lao people's democratic republic|laos|latvia|lebanon|lesotho|liberia|libya|liechtenstein|lithuania|luxembourg
macao|macau|madagascar|malawi|malaysia|maldives|mali|malta|marshall islands|martinique|mauritania|mauritius|mayotte|mexico|micronesia|micronesia, federated states of|moldova|moldova, republic of|monaco|mongolia|montenegro|montserrat|morocco|mozambique|myanmar
namibia|nauru|nepal|netherlands|new caledonia|new zealand|nicaragua|niger|nigeria|niue|norfolk island|north macedonia|northern mariana islands|norway
oman|pakistan|palau|palestine|palestine, state of|panama|papua new guinea|paraguay|peru|philippines|pitcairn|poland|portugal|puerto rico|qatar
reunion|romania|russian federation|russia|rwanda|saint barthelemy|saint helena, ascension and tristan da cunha|saint kitts and nevis|saint lucia|saint martin (french part)|saint pierre and miquelon|saint vincent and the grenadines|samoa|san marino|sao tome and principe|saudi arabia|senegal|serbia|seychelles|sierra leone|singapore|sint maarten (dutch part)|slovakia|slovenia|solomon islands|somalia|south africa|south georgia and the south sandwich islands|south sudan|spain|sri lanka|sudan|suriname|svalbard and jan mayen|sweden|switzerland|syrian arab republic|syria
taiwan|taiwan, province of china|tajikistan|tanzania|tanzania, united republic of|thailand|timor-leste|togo|tokelau|tonga|trinidad and tobago|tunisia|turkiye|turkey|turkmenistan|turks and caicos islands|tuvalu
uganda|ukraine|united arab emirates|united kingdom|united kingdom of great britain and northern ireland|united states|united states of america|united states minor outlying islands|uruguay|uzbekistan
vanuatu|venezuela|venezuela, bolivarian republic of|viet nam|vietnam|virgin islands, british|virgin islands, u.s.|wallis and futuna|western sahara|yemen|zambia|zimbabwe
""".strip().replace("\n", "|").split("|"))

_COUNTRY_VARIANTS = frozenset((
    "brunei darussalam", "cabo verde", "czech republic", "ivory coast", "lao people's democratic republic", "macao",
    "russian federation", "syrian arab republic", "turkiye", "viet nam", *_ALIASES,
))
COUNTRY_NAMES = sorted({"EU", *(c.title() for c in _COUNTRIES if "," not in c and c not in _COUNTRY_VARIANTS)})

_REJECT_TITLE_PATTERNS = (
    r"\bintern(?:ship)?\b",
    r"\bworking student\b",
    r"\bapprentice\b",
    r"\bvp\b",
    r"\bvice president\b",
    r"\bhead of\b",
    r"\bdirector\b",
    r"\bchief \w+ officer\b",
    r"\bcto\b",
    r"\bceo\b",
)

_SPONSOR_STRONG = (
    r"\bvisa sponsorship\b",
    r"\bwe sponsor\b",
    r"\bsponsor(?:ship)? (?:is )?(?:available|provided|offered)\b",
    r"\bhighly skilled migrant\b",
    r"\bblue card\b",
    r"\bskilled worker visa\b",
    r"\bwork permit (?:provided|sponsored|support)\b",
)


def _any(patterns, text):
    return any(re.search(pattern, text) for pattern in patterns)


def _authorised(profile):
    names = {(name or "").strip().lower() for name in profile.get("work_authorization") or ()}
    names = {_ALIASES.get(name, name) for name in names if name}
    if names & _EU:
        names.add("eu")
    return names


def _terms(countries):
    terms = [term for country in countries
             for term in _COUNTRY_TERMS.get(country, (r"\b" + re.escape(country) + r"\b",))]
    return "(?:" + "|".join(terms) + ")" if terms else None


def screen(job, profile, prefs=None):
    description = (job.description or "").lower()
    title = (job.title or "").lower()
    location = (job.location or "").lower()
    home = (profile.get("location_country") or "").strip().lower()
    authorised = _authorised(profile)
    terms = _terms(authorised)
    # A remote job needs no visa, so a refusal there says nothing about hiring abroad.
    if profile.get("needs_sponsorship") and job.remote_type != "remote" and _any(_REFUSAL_PATTERNS, description):
        return Verdict(False, "posting explicitly refuses sponsorship")
    for pattern in _AUTHORISATION_PATTERNS:
        for match in re.finditer(pattern, description):
            if terms and (re.search(r"(?:^|\bto\s+)" + terms, match.group())
                          or re.match(r"\s*(?:in|for|within)\s+(?:the\s+)?" + terms, description[match.end():])):
                continue
            return Verdict(False, "posting requires existing work authorisation")
    included, *excluded = re.split(r"\b(?:excluding|except|excludes)\b", location, maxsplit=1)
    if home and excluded and re.search(r"\b" + re.escape(home) + r"\b", excluded[0]):
        return Verdict(False, "location excludes " + home)
    included = unicodedata.normalize("NFKD", included).encode("ascii", "ignore").decode()
    locations = [part.strip(" ()") for part in re.split(r"[,;/|]|\bor\b", included)]
    locations = [name for part in locations
                 for name in ([part] if part in _COUNTRIES else part.split(" and "))]
    # Country alternatives are evidence; unknown address components are not.
    eligible = any(part in (home, "worldwide", "global", "anywhere") or part in _COUNTRIES
                   for part in locations if part)
    if not eligible and any(
        re.search(r"(?<!\w)" + re.escape(restricted) + r"(?!\w)", included)
        for restricted, country in _RESTRICTED_LOCATIONS.items() if country not in authorised
    ):
        return Verdict(False, "location restricted to " + included.strip())
    if _any(_REJECT_TITLE_PATTERNS, title):
        return Verdict(False, "seniority mismatch in title")
    return Verdict(True)


def sponsor_signal(job, registers):
    description = (job.description or "").lower()
    if _any(_REFUSAL_PATTERNS, description):
        return None
    company = normalize_company(job.company)
    for name, companies in registers.items():
        if company and company in companies:
            return "register:" + name
    if _any(_SPONSOR_STRONG, description):
        return "text"
    return None
