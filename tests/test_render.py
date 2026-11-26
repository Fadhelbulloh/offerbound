from pathlib import Path

from offerbound import render

def _raise(exc):
    def f():
        raise exc
    return f

def test_pdf_fallback_on_oserror(monkeypatch, tmp_path):
    monkeypatch.setattr(render, "_import_weasyprint", lambda: (_ for _ in ()).throw(OSError("pango")))
    assert render.to_file("# Hi", tmp_path / "cv", "cv").suffix == ".html"

def test_pdf_available_reports_reason(monkeypatch):
    monkeypatch.setattr(render, "_import_weasyprint", _raise(ImportError("no weasyprint")))
    assert render.pdf_available() == (False, "no weasyprint")
    monkeypatch.setattr(render, "_import_weasyprint", _raise(OSError("cannot load library 'libpango-1.0-0'")))
    ok, reason = render.pdf_available()
    assert not ok and "libpango" in reason

def test_html_has_body_and_css(monkeypatch, tmp_path):
    monkeypatch.setattr(render, "_import_weasyprint", _raise(ImportError("x")))
    out = render.to_file("# Hi\n\n- one", tmp_path / "cover", "cover")
    html = out.read_text()
    assert out.name == "cover.html"
    assert "<h1>Hi</h1>" in html and "<li>one</li>" in html
    assert "<style>" in html and "@page" in html
    assert 'class="cover"' in html

def test_pdf_when_weasyprint_works(monkeypatch, tmp_path):
    written = {}

    class HTML:
        def __init__(self, string):
            written["html"] = string

        def write_pdf(self, path):
            written["path"] = path
            Path(path).write_bytes(b"%PDF")

    class WP:
        pass

    WP.HTML = HTML
    monkeypatch.setattr(render, "_import_weasyprint", lambda: WP)
    out = render.to_file("# Hi", tmp_path / "cv", "cv")
    assert out.suffix == ".pdf" and out.read_bytes() == b"%PDF"
    assert "<h1>Hi</h1>" in written["html"]

def test_html_fallback_when_write_pdf_fails(monkeypatch, tmp_path):
    class HTML:
        def __init__(self, string):
            pass

        def write_pdf(self, path):
            Path(path).write_bytes(b"%PDF partial")
            raise OSError("font load failed")

    class WP:
        pass

    WP.HTML = HTML
    monkeypatch.setattr(render, "_import_weasyprint", lambda: WP)
    out = render.to_file("# Hi", tmp_path / "cv", "cv")
    assert out == tmp_path / "cv.html" and out.exists()
    assert not (tmp_path / "cv.pdf").exists()


def test_pdf_available_repeated_real_calls_never_crash():
    import gc
    import threading

    results = []

    def check():
        results.append(render.pdf_available())
        gc.collect()

    for _ in range(4):
        t = threading.Thread(target=check)
        t.start()
        t.join()
    assert len(results) == 4
    assert len(set(results)) == 1


def test_pdf_available_handles_probe_timeout(monkeypatch):
    import subprocess

    monkeypatch.setattr(render, "_cached_wp", None)
    monkeypatch.setattr(render, "_cached_err", None)

    def timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="python", timeout=15)

    monkeypatch.setattr(subprocess, "run", timeout)
    ok, reason = render.pdf_available()
    assert ok is False and "timed out" in reason


