"""Static accessibility and front-end safety checks (WCAG-oriented)."""
import re
from html.parser import HTMLParser
from pathlib import Path

STATIC = Path(__file__).parent.parent / "app" / "static"
HTML, CSS, JS = [(STATIC / n).read_text() for n in ("index.html", "style.css", "app.js")]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.ids, self.labels_for, self.in_label, self.controls, self.buttons = [], [], set(), 0, [], []
        self.headings, self._btn, self.html_lang, self.meta = [], None, None, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append(tag)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "html":
            self.html_lang = a.get("lang")
        if tag == "meta" and "name" in a:
            self.meta[a["name"]] = a.get("content", "")
        if tag == "label":
            self.in_label += 1
            if "for" in a:
                self.labels_for.add(a["for"])
        if tag in ("input", "select", "textarea") and a.get("type") not in ("hidden", "submit"):
            self.controls.append((tag, a, self.in_label > 0))
        if tag == "button":
            self._btn = [a, ""]
        if tag in ("h1", "h2", "h3"):
            self.headings.append(tag)

    def handle_endtag(self, tag):
        if tag == "label":
            self.in_label -= 1
        if tag == "button" and self._btn:
            self.buttons.append(tuple(self._btn))
            self._btn = None

    def handle_data(self, data):
        if self._btn is not None:
            self._btn[1] += data


def page():
    p = Page()
    p.feed(HTML)
    return p


def test_document_basics():
    p = page()
    assert p.html_lang == "en" and "viewport" in p.meta and "width=device-width" in p.meta["viewport"]
    assert "<title>" in HTML and p.headings.count("h1") == 1 and 'href="#main"' in HTML and 'id="main"' in HTML
    assert len(p.ids) == len(set(p.ids)), "duplicate ids"
    assert "user-scalable=no" not in HTML and "maximum-scale" not in HTML


def test_every_control_has_a_label_and_every_button_a_name():
    p = page()
    for tag, a, wrapped in p.controls:
        assert wrapped or a.get("id") in p.labels_for or a.get("aria-label"), f"unlabelled {tag} {a}"
    for a, text in p.buttons:
        assert text.strip() or a.get("aria-label"), f"button without a name {a}"


def test_no_inline_script_style_or_handlers():
    assert not re.search(r"<script(?![^>]*\bsrc=)", HTML) and "<style" not in HTML
    assert not re.search(r"\sstyle=|\son[a-z]+=", HTML)


def test_js_has_no_dangerous_sinks_and_only_relative_requests():
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert bad not in JS, bad
    assert not re.findall(r"fetch\(\s*[\"']https?://", JS)
    assert "localStorage" not in JS and "sessionStorage" not in JS  # nothing about the household is kept


def test_css_accessibility_features():
    assert "[hidden]{display:none!important}" in CSS.replace(" ", "")
    assert ":focus-visible" in CSS and "prefers-reduced-motion" in CSS and "prefers-color-scheme:dark" in CSS.replace(" ", "")
    assert "min-height:44px" in CSS.replace(" ", ""), "touch targets"


def _vars(block: str) -> dict[str, str]:
    out = {}
    for name, hx in re.findall(r"--([\w-]+):#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b", block):
        out[name] = "#" + (hx if len(hx) == 6 else "".join(ch * 2 for ch in hx))
    return out


def _lum(hexcolor: str) -> float:
    r, g, b = (int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def themes():
    css = CSS.replace("\n", "")
    light = _vars(re.search(r":root\{(.*?)\}", css).group(1))
    dark = {**light, **_vars(re.search(r"prefers-color-scheme:dark\)\{:root\{(.*?)\}\}", css).group(1))}
    return {"light": light, "dark": dark}


def test_colour_contrast_meets_wcag_aa():
    cats = ["good", "moderate", "usg", "unhealthy", "very_unhealthy", "hazardous"]
    for name, t in themes().items():
        assert contrast(t["ink"], t["paper"]) >= 7, name
        assert contrast(t["ink"], t["ground"]) >= 7, name
        assert contrast(t["muted"], t["paper"]) >= 4.5, name
        assert contrast(t["muted"], t["ground"]) >= 4.5, f"{name}: footer text on page background"
        assert contrast(t["action-ink"], t["action"]) >= 4.5, name
        assert contrast(t["action"], t["paper"]) >= 4.5, f"{name}: link text"
        assert contrast(t["focus"], t["paper"]) >= 3 and contrast(t["control"], t["paper"]) >= 3
        for c in cats:
            assert contrast(t[c], t["paper"]) >= 3, f"{name}: chart colour {c}"
