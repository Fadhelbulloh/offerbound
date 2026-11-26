import subprocess
import sys
import threading
from importlib.resources import files
from pathlib import Path

import markdown

_lock = threading.Lock()
_cached_wp = None
_cached_err: Exception | None = None


def _import_weasyprint():
    global _cached_wp, _cached_err
    with _lock:
        if _cached_wp is not None:
            return _cached_wp
        if _cached_err is not None:
            raise _cached_err
        try:
            probe = subprocess.run(
                [sys.executable, "-c", "import weasyprint"],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except subprocess.TimeoutExpired:
            _cached_err = OSError("weasyprint probe timed out")
            raise _cached_err
        except (subprocess.SubprocessError, OSError) as exc:
            _cached_err = OSError(str(exc))
            raise _cached_err
        if probe.returncode != 0:
            lines = [ln.strip() for ln in (probe.stderr or "").splitlines() if ln.strip()]
            msg = next((ln for ln in reversed(lines) if "Error:" in ln), lines[-1] if lines else "weasyprint unavailable")
            if ": " in msg:
                msg = msg.split(": ", 1)[1]
            _cached_err = OSError(msg)
            raise _cached_err
        try:
            import weasyprint
            _cached_wp = weasyprint
            return _cached_wp
        except (ImportError, OSError) as exc:
            _cached_err = exc
            raise


def pdf_available() -> tuple[bool, str]:
    try:
        _import_weasyprint()
        return True, ""
    except (ImportError, OSError) as exc:
        return False, str(exc).splitlines()[0][:200]


def to_html(markdown_text: str, kind: str) -> str:
    css = files("offerbound").joinpath("web", "static", "cv.css").read_text(encoding="utf-8")
    body = markdown.markdown(markdown_text, extensions=["tables"])
    return (
        '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n'
        f"<style>\n{css}\n</style>\n</head>\n"
        f'<body class="{kind}">\n{body}\n</body>\n</html>\n'
    )


def to_file(markdown_text: str, out_base: Path, kind: str) -> Path:
    out_base = Path(out_base)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    html = to_html(markdown_text, kind)
    pdf = out_base.with_suffix(".pdf")
    try:
        _import_weasyprint().HTML(string=html).write_pdf(str(pdf))
        return pdf
    except (ImportError, OSError):
        pdf.unlink(missing_ok=True)
    out = out_base.with_suffix(".html")
    out.write_text(html, encoding="utf-8")
    return out
