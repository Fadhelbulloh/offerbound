from offerbound import http, paths, sponsors

UK_CSV_URL = "https://assets.publishing.service.gov.uk/x/2026-11-26_Worker_and_Temporary_Worker.csv"
UK_PAGE = f'<a href="{UK_CSV_URL}">CSV</a>'
UK_CSV = (
    "\ufeffOrganisation Name,Town/City,County,Type & Rating,Route\n"
    "Acme Ltd,London,,Worker (A rating),Skilled Worker\n"
    "Acme Ltd,London,,Worker (A rating),Global Business Mobility\n"
    "Beta Systems Limited,Leeds,,Worker (A rating),Skilled Worker\n"
)
NL_HTML = (
    "<table><tr><th>Organisation</th><th>KvK</th></tr>"
    "<tr><td>Booking.com B.V.</td><td>1</td></tr>"
    "<tr><td><a href='#'>Adyen N.V.</a></td><td>2</td></tr></table>"
)

def _fake(monkeypatch, responses):
    def get_text(url):
        value = responses[url]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(http, "get_text", get_text)

def test_parse_uk_csv():
    assert sponsors.parse_uk_csv(UK_CSV) == {"acme", "beta systems"}

def test_parse_nl_html():
    assert sponsors.parse_nl_html(NL_HTML) == {"bookingcom", "adyen"}

def test_find_uk_csv_url(monkeypatch):
    _fake(monkeypatch, {sponsors.UK_PAGE: UK_PAGE})
    assert sponsors.find_uk_csv_url() == UK_CSV_URL

def test_load_empty_home():
    assert sponsors.load() == {"nl": set(), "uk": set()}

def test_refresh_writes_and_loads(monkeypatch):
    _fake(monkeypatch, {sponsors.UK_PAGE: UK_PAGE, UK_CSV_URL: UK_CSV, sponsors.NL_PAGE: NL_HTML})
    assert sponsors.refresh() == {"nl": 2, "uk": 2}
    assert paths.file("sponsors", "uk.txt").read_text() == "acme\nbeta systems\n"
    assert sponsors.load() == {"nl": {"adyen", "bookingcom"}, "uk": {"acme", "beta systems"}}

def test_refresh_failure_keeps_other(monkeypatch):
    _fake(monkeypatch, {sponsors.UK_PAGE: RuntimeError("down"), sponsors.NL_PAGE: NL_HTML})
    assert sponsors.refresh() == {"nl": 2, "uk": -1}
    assert not paths.file("sponsors", "uk.txt").exists()
    assert sponsors.load()["nl"] == {"adyen", "bookingcom"}
