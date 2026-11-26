from importlib.resources import files
from pathlib import Path

import markdown

def _import_weasyprint():
    import weasyprint
    return weasyprint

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
