"""Page-to-text and scope helpers shared by site files (needs the scrape extra).

`text` turns an already scoped element into plain text a model can read. `scope` and
`generic_scope` pick that element; `facts_under_title` and `bounded` are small helpers
site files use while listing and scoping.
"""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, Doctype, NavigableString, Tag

_SKIP = {"script", "style", "noscript", "svg", "template", "form", "button", "iframe", "head"}
_BLOCK = {
    "address",
    "article",
    "aside",
    "blockquote",
    "dd",
    "details",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "footer",
    "header",
    "hr",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "summary",
    "table",
    "tr",
    "ul",
}
_CHROME = "nav, header, footer"


def bounded(name: str, what: str, limit: int = 20):
    """Pages 1..limit for a paged listing's loop; running past the last raises, so a listing
    that never ends fails instead of hanging: `for page in bounded(...): ...`."""
    yield from range(1, limit + 1)
    raise ValueError(f"{name}: {what} exceeds {limit}")


def scope(
    soup: BeautifulSoup,
    name: str,
    block: str,
    title: str,
    drop: str = "",
    rename: dict[str, str] | None = None,
) -> Tag:
    """The `block` selector's element, which must hold a `title` element; every `drop`
    selector's matches removed; each `rename` selector's matches turned into the named tag
    (forms and buttons text skips, into plain blocks it keeps)."""
    found = soup.select_one(block)
    if found is None or found.select_one(title) is None:
        raise ValueError(f"{name}: page lacks its block or title")
    if drop:
        for node in found.select(drop):
            node.decompose()
    for selector, tag in (rename or {}).items():
        for node in found.select(selector):
            node.name = tag
    return found


def facts_under_title(title: Tag, *facts: Tag) -> None:
    """Move `facts` (in the given order) to sit right after `title`, first in the text."""
    for fact in reversed(facts):
        title.insert_after(fact.extract())


def _usable_href(href: str) -> bool:
    return bool(href) and not href.startswith(("#", "javascript:", "mailto:", "tel:"))


def text(scope: Tag, base_url: str) -> str:
    """The element as text a model can read: one line per block, headings as '#'-prefixed
    lines of their own, list items as '- ' lines, links as 'text (url)', images as
    '[image: url]' lines. Whitespace inside a line is collapsed; empty lines are dropped."""
    out: list[str] = []

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, (Comment, Doctype)):
                continue
            if isinstance(child, NavigableString):  # source line breaks are spaces, as in a browser
                out.append(str(child).replace("\n", " "))
                continue
            if child.name in _SKIP:
                continue
            if child.name == "br":
                out.append("\n")
                continue
            if child.name == "img":
                src = child.get("src") or ""
                if src and not src.startswith("data:"):
                    out.append(f"\n[image: {urljoin(base_url, src)}]\n")
                continue
            heading = re.fullmatch(r"h([1-6])", child.name)
            block = bool(heading) or child.name in _BLOCK
            if block:
                out.append("\n")
            if heading:
                out.append("#" * int(heading[1]) + " ")
            if child.name == "li":
                out.append("- ")
            walk(child)
            href = (child.get("href") or "") if child.name == "a" else ""
            if _usable_href(href):
                url = urljoin(base_url, href)
                if url not in child.get_text():
                    out.append(f" ({url})")
            if block:
                out.append("\n")

    walk(scope)
    lines = (" ".join(line.split()) for line in "".join(out).split("\n"))
    return "\n".join(line for line in lines if line and line.strip("#- "))


def generic_scope(soup: BeautifulSoup) -> Tag:
    """The content of a page with no site-specific scope: its one main region, else the body;
    site navigation, header and footer removed. Mutates `soup`."""
    mains = soup.select("main, [role=main]")
    found = mains[0] if len(mains) == 1 else soup.body
    if found is None:
        raise ValueError("page has no body")
    for node in found.select(_CHROME):
        node.decompose()
    return found
