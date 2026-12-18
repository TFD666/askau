"""HTML -> structured sections (heading path + blocks), tables kept whole.

AU pages are Adobe AEM; the mega-menu (header/nav) and footer repeat on every
page and would swamp retrieval, so they are removed before extraction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from selectolax.lexbor import LexborHTMLParser

DROP_TAGS = ["script", "style", "noscript", "svg", "header", "footer", "nav", "iframe",
             "form", "button", "select", "template", "picture", "img", "video"]
# Recurring UI furniture seen on AU pages.
DROP_SELECTORS = ["[class*=breadcrumb]", "[class*=cookie]", "[class*=share]", "[class*=social]",
                  "[class*=search-overlay]", "[class*=searchbar]", "[class*=language]",
                  "[aria-hidden=true]", "[class*=modal]", "[class*=popup]", "[class*=toast]",
                  "[class*=related-blog]", "[class*=recommended]", "[class*=toc]"]
BLOCK_TAGS = {"p", "li", "dt", "dd", "blockquote", "pre", "address", "figcaption", "summary",
              "div", "section", "article", "main", "aside", "ul", "ol", "dl", "details", "br", "tr"}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
JUNK_LINES = {"cancel", "top searches", "table of contents", "read more", "know more", "apply now",
              "•", "share", "copy link", "next", "previous", "close", "view all", "click here"}


FOOTER_RE = re.compile(r"^(©|copyright|download au 0101|pci dss|registered with dicgc|"
                       r"\d+ min read\b|follow us|scan the qr|disclaimer privacy policy$)", re.I)
RELATED_RE = re.compile(r"(also read|popular topics|related (articles|blogs|posts|products)|recommended|"
                        r"you may also like|latest blogs|trending|explore more blogs)", re.I)


@dataclass
class Section:
    path: list[str]
    blocks: list[str] = field(default_factory=list)
    kind: str = "text"  # text | table | faq

    @property
    def text(self) -> str:
        return "\n".join(self.blocks).strip()


def _clean(s: str) -> str:
    s = s.replace("\xa0", " ").replace("\u200b", "")
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


def _table_to_text(node) -> str:
    rows = []
    for tr in node.css("tr"):
        cells = [_clean(c.text(separator=" ", strip=True)) for c in tr.css("th, td")]
        cells = [c for c in cells if c]
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


class _Walker:
    def __init__(self, title: str):
        self.title = title
        self.stack: list[tuple[int, str]] = []
        self.sections: list[Section] = [Section(path=[])]
        self.buf: list[str] = []

    def path(self) -> list[str]:
        return [t for _, t in self.stack]

    def flush(self):
        line = re.sub(r"\s+", " ", " ".join(self.buf)).replace("\xa0", " ").strip()
        self.buf = []
        if (line and line.lower() not in JUNK_LINES and not re.fullmatch(r"[\W\d]{0,3}", line)
                and not FOOTER_RE.match(line)):
            self.sections[-1].blocks.append(line)

    def heading(self, level: int, text: str):
        self.flush()
        text = _clean(text)
        if not text:
            return
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        self.stack.append((level, text))
        self.sections.append(Section(path=self.path()))

    def table(self, node):
        self.flush()
        t = _table_to_text(node)
        if not t:
            return
        rows = t.split("\n")
        single_col = all(" | " not in r for r in rows)
        if single_col or (len(rows) <= 12 and len(t) < 1000):
            # layout/list tables and small tables stay inside their section so the lead-in
            # sentence ("documents you need:") and the items end up in the same chunk
            self.sections[-1].blocks.extend(rows)
            return
        # carry the lead-in line (e.g. "Applicable rates w.e.f. 16 December 2026") into the table's
        # label so every table chunk keeps its effective date / context
        cur = self.sections[-1]
        lead = cur.blocks[-1] if cur.blocks and len(cur.blocks[-1]) <= 200 else None
        self.sections.append(Section(path=self.path() + ([lead] if lead else []), blocks=[t], kind="table"))
        self.sections.append(Section(path=self.path()))

    def walk(self, node):
        for child in node.iter(include_text=True):
            tag = child.tag
            if tag == "-text":
                self.buf.append(child.text_content or "")
                continue
            if tag in HEADINGS:
                self.heading(HEADINGS[tag], child.text(separator=" ", strip=True))
                continue
            if tag == "table":
                self.table(child)
                continue
            if tag in BLOCK_TAGS:
                self.flush()
                self.walk(child)
                self.flush()
            else:
                self.walk(child)


def parse_html(html: str) -> dict:
    tree = LexborHTMLParser(html)
    title_node = tree.css_first("title")
    title = _clean(title_node.text()) if title_node else ""
    title = re.sub(r"\s*\|\s*AU Small Finance Bank\s*$", "", title)
    meta = tree.css_first('meta[name="description"]')
    description = _clean(meta.attributes.get("content") or "") if meta else ""
    canonical = tree.css_first('link[rel="canonical"]')
    canonical = canonical.attributes.get("href") if canonical else None
    lang = (tree.css_first("html").attributes.get("lang") if tree.css_first("html") else None) or "en"

    care = tree.css_first(".customer-care-number")
    care_number = _clean(care.text(separator=" ", strip=True)) if care else ""
    for t in DROP_TAGS:
        for n in tree.css(t):
            n.decompose()
    for sel in DROP_SELECTORS:
        try:
            for n in tree.css(sel):
                n.decompose()
        except Exception:
            pass

    body = tree.body
    w = _Walker(title)
    if body is not None:
        w.walk(body)
        w.flush()
    sections = [s for s in w.sections if s.text and not any(RELATED_RE.search(p) for p in s.path)]
    # FAQ detection: a heading that ends with '?' followed by its answer
    for s in sections:
        if s.path and s.path[-1].endswith("?") and s.kind == "text":
            s.kind = "faq"
    return {"title": title, "description": description, "canonical": canonical, "lang": lang,
            "sections": sections, "care_number": care_number}
