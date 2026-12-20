"""Leesbare kopie van een webpagina (backlog 205, plugin ``links-archief``).

Zoals de leesweergave van Firefox (Readability, die Linkwarden ook gebruikt): uit de HTML van een
pagina enkel het artikel houden. Zonder extra bibliotheek: ``html.parser`` uit de standaardbibliotheek
bouwt een kleine boom, daarna gaat het zoals Readability:

1. weg met wat nooit inhoud is: scripts, stijlen, formulieren, navigatie, verborgen blokken, en
   blokken waarvan de class of id op reclame, menu's, reacties of deelknoppen wijst;
2. elke alinea geeft punten aan haar ouder en grootouder (lengte, komma's); een blok met veel links
   verliest punten. Het blok met de meeste punten is het artikel, met de broers die erbij horen;
3. in dat artikel nog weg wat vooral links zijn of op een zijbalk lijkt;
4. een witte lijst van tags (koppen, alinea's, lijsten, citaten, code, tabellen, links) en
   attributen (enkel ``href``, absoluut gemaakt en enkel http, https of mailto; ``colspan`` en
   ``rowspan`` in tabellen). Geen afbeeldingen: die zouden bij elke weergave de site laten weten dat
   je het artikel leest.

Vindt het zo te weinig tekst, dan nog een keer zonder het filter op class en id (zoals Readability).
Grenzen: de fetch geeft hoogstens 2 MB HTML; hier hoogstens 250.000 elementen en 128 niveaus diep (wat
dieper zit, komt plat in het niveau erboven), 1,5 miljoen tekens HTML en 500.000 tekens tekst.
"""

from __future__ import annotations

import codecs
import contextlib
import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from app.core.i18n import _

MAX_DEPTH = 128
MAX_NODES = 250_000
MAX_CONTENT = 1_500_000
MAX_TEXT = 500_000
MIN_TEXT = 50  # minder = geen leesbare tekst (een pagina die alles met JavaScript laadt?)
RETRY_TEXT = 500  # minder = nog een keer zonder het filter op class en id
TITLE_MAX = 500
EXCERPT_MAX = 300
BYLINE_MAX = 100
HREF_MAX = 8192


class ReadableError(Exception):
    """Geen leesbare kopie mogelijk; ``message`` is een korte uitleg in het Nederlands."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class Readable:
    title: str
    byline: str
    excerpt: str
    site_name: str
    published: str
    lang: str
    dir: str
    content: str
    text: str
    truncated: bool = False
    # Backlog 252: de afbeelding van de pagina (og:image of twitter:image) als absoluut http(s)-adres, of "".
    image: str = ""


def _words(s: str) -> frozenset[str]:
    return frozenset(s.split())


VOID = _words("area base br col embed hr img input link meta param source track wbr keygen image")
# Met inhoud en al weg: dat is nooit tekst om te lezen.
SKIP = _words(
    "script style noscript template svg math iframe frame frameset object applet embed canvas video audio "
    "map select textarea button option optgroup datalist dialog"
)
HEAD_TAGS = _words("meta link title script style base noscript template")
HEADINGS = _words("h1 h2 h3 h4 h5 h6")
KEEP_ATTRS = _words("href id class role hidden aria-hidden style colspan rowspan rel itemprop title start")
# Een open <p> sluit bij deze starttags (zoals in de HTML-standaard).
CLOSES_P = _words(
    "address article aside blockquote center details dialog dir div dl fieldset figcaption figure footer "
    "form h1 h2 h3 h4 h5 h6 header hgroup hr main menu nav ol p pre section summary table ul li dd dt"
)
SCOPE = _words("applet caption html table td th marquee object template button")
TABLE_PARTS = _words("td th tr tbody thead tfoot caption")

# Wat in de kopie blijft, met de tag erbij.
KEEP_BLOCK = _words(
    "p h1 h2 h3 h4 h5 h6 ul ol li dl dt dd blockquote pre table caption thead tbody tfoot tr th td figure "
    "figcaption details summary hr"
)
KEEP_INLINE = _words(
    "a em i strong b u s del ins mark small sub sup q cite abbr dfn code kbd samp var time br"
)
# Enkel de inhoud blijft (de tag zelf valt weg).
INLINE_TRANSPARENT = _words(
    "span font label big tt nobr bdi bdo ruby rt rp data output meter progress acronym blink strike wbr"
)
BLOCK_TRANSPARENT = _words(
    "div section article main header footer center address hgroup body form fieldset legend search #document"
)
# Inhoud met enkel tekst en inline tags (een blok erin komt plat).
PHRASING = _words("p h1 h2 h3 h4 h5 h6 pre dt summary caption figcaption")

ALWAYS_REMOVE = _words("nav aside menu footer")
UNLIKELY_ROLES = _words(
    "menu menubar complementary navigation alert alertdialog dialog banner contentinfo search toolbar tablist"
)
UNLIKELY = re.compile(
    r"-ad-|ai2html|banner|breadcrumbs|combx|comment|community|cover-wrap|disqus|extra|footer|gdpr|header|"
    r"legends|menu|related|remark|replies|rss|shoutbox|sidebar|skyscraper|social|sponsor|supplemental|"
    r"ad-break|agegate|pagination|pager|popup|yom-remote",
    re.I,
)
MAYBE = re.compile(r"and|article|body|column|content|main|shadow", re.I)
POSITIVE = re.compile(
    r"article|body|content|entry|hentry|h-entry|main|page|pagination|post|text|blog|story", re.I
)
NEGATIVE = re.compile(
    r"-ad-|hidden|^hid$| hid$| hid |^hid |banner|combx|comment|com-|contact|footer|gdpr|masthead|media|meta|"
    r"outbrain|promo|related|scroll|share|shoutbox|sidebar|skyscraper|sponsor|shopping|tags|widget",
    re.I,
)
PERMALINK_TEXT = frozenset({"", "#", "¶", "§", "🔗", "∞", "⚓", "Permalink", "Direct link"})
# Beginscore van een blok naar zijn tag (Readability).
TAG_SCORE = {
    "div": 5,
    **dict.fromkeys(("pre", "td", "blockquote"), 3),
    **dict.fromkeys(("address", "ol", "ul", "dl", "dd", "dt", "li", "form"), -3),
    **dict.fromkeys(("h1", "h2", "h3", "h4", "h5", "h6", "th"), -5),
}
BYLINE = re.compile(r"byline|author|dateline|writtenby|p-author", re.I)
SHARE = re.compile(r"(\b|_)(share|sharedaddy)(\b|_)", re.I)
AD_WORDS = re.compile(
    r"^(ad(vertising|vertisement)?|pub(licité)?|werb(ung)?|advertentie|广告|Реклама|Anuncio)$", re.I
)
LOADING_WORDS = re.compile(r"^((loading|laden|正在加载|Загрузка|chargement|cargando)(…|\.\.\.)?)$", re.I)
COMMAS = re.compile("[,،﹐︐︑⹁⸴⸲，]")
SPACE = re.compile(r"\s+")
TITLE_SEPARATOR = re.compile(r"\s[|\-–—»:/\\]\s")
META_CHARSET = re.compile(rb"""<meta[^>]{0,200}?charset\s*=\s*["']?\s*([a-zA-Z0-9_\-:.]{1,40})""", re.I)
HEADER_CHARSET = re.compile(r"""charset\s*=\s*["']?([a-zA-Z0-9_\-:.]{1,40})""", re.I)


class _Node:
    __slots__ = ("attrs", "children", "parent", "tag")

    def __init__(self, tag: str, attrs: dict[str, str], parent: _Node | None) -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[_Node | str] = []
        self.parent = parent


def _elements(node: _Node) -> list[_Node]:
    return [c for c in node.children if isinstance(c, _Node)]


# --- boom bouwen -----------------------------------------------------------------------------------


class _Builder(HTMLParser):
    """HTML naar een kleine boom, vergevingsgezind zoals een browser (impliciete eindtags)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#document", {}, None)
        self.stack: list[_Node] = [self.root]
        # Hoeveel elementen van elke tag open staan: een impliciete eindtag zoekt enkel als er een is.
        self.open: dict[str, int] = {}
        self.head: _Node | None = None
        self.body: _Node | None = None
        self.skip: list[str] = []
        self.flat: dict[str, int] = {}
        self.count = 0
        self.full = False
        self.meta: dict[str, str] = {}
        self.title_parts: list[str] | None = None
        self.title = ""
        self.base = ""
        self.lang = ""
        self.dir = ""

    def _push(self, node: _Node) -> None:
        self.stack.append(node)
        self.open[node.tag] = self.open.get(node.tag, 0) + 1

    def _truncate(self, index: int) -> None:
        for node in self.stack[index:]:
            self.open[node.tag] -= 1
        del self.stack[index:]

    def _close_in_scope(self, tag: str, boundary: frozenset[str]) -> None:
        if not self.open.get(tag):
            return
        for i in range(len(self.stack) - 1, 0, -1):
            current = self.stack[i].tag
            if current == tag:
                self._truncate(i)
                return
            if current in boundary:
                return

    def _leave_head(self) -> None:
        if self.head is not None and self.head in self.stack:
            self._truncate(self.stack.index(self.head))

    def _meta(self, a: dict[str, str]) -> None:
        key = (a.get("property") or a.get("name") or a.get("itemprop") or "").strip().lower()
        content = " ".join((a.get("content") or "").split())
        if key and content and key not in self.meta:
            self.meta[key] = content[:1000]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.full or self.title_parts is not None:
            return
        if self.skip:
            if tag in SKIP and tag not in VOID:
                self.skip.append(tag)
            return
        a = {k: (v or "")[:HREF_MAX] for k, v in attrs}
        if tag == "meta":
            self._meta(a)
            return
        if tag == "title":
            if not self.title:
                self.title_parts = []
            else:
                self.skip.append("title")
            return
        if tag == "base":
            self.base = self.base or a.get("href", "").strip()
            return
        if tag == "html":
            self.lang = self.lang or a.get("lang", "").strip()[:35]
            self.dir = self.dir or a.get("dir", "").strip().lower()
            return
        if tag in SKIP:
            if tag not in VOID:
                self.skip.append(tag)
            return
        if tag == "head":
            if self.head is None and self.body is None:
                self.head = _Node("head", {}, self.root)
                self.root.children.append(self.head)
                self._truncate(1)
                self._push(self.head)
            return
        if tag == "body":
            self._leave_head()
            if self.body is None:
                self.body = _Node("body", {k: v for k, v in a.items() if k in KEEP_ATTRS}, self.root)
                self.root.children.append(self.body)
                self._truncate(1)
                self._push(self.body)
            return
        if self.stack[-1] is self.head and tag not in HEAD_TAGS:
            self._leave_head()
        if tag in CLOSES_P:
            self._close_in_scope("p", SCOPE)
        if tag == "li":
            self._close_in_scope("li", SCOPE | {"ol", "ul"})
        elif tag in ("dd", "dt"):
            self._close_in_scope("dd", SCOPE | {"dl"})
            self._close_in_scope("dt", SCOPE | {"dl"})
        elif tag == "tr":
            self._close_in_scope("tr", frozenset({"table", "tbody", "thead", "tfoot", "template"}))
        elif tag in ("td", "th"):
            self._close_in_scope("td", frozenset({"tr", "table", "template"}))
            self._close_in_scope("th", frozenset({"tr", "table", "template"}))
        elif tag in ("tbody", "thead", "tfoot"):
            for part in ("tbody", "thead", "tfoot"):
                self._close_in_scope(part, frozenset({"table", "template"}))
        elif tag in HEADINGS and self.stack[-1].tag in HEADINGS:
            self._truncate(len(self.stack) - 1)
        elif tag == "a":
            self._close_in_scope("a", SCOPE)
        parent = self.stack[-1]
        if tag in VOID:
            if tag in ("br", "hr"):
                parent.children.append(_Node(tag, {}, parent))
            return  # afbeeldingen, invoervelden, ... vallen weg
        if self.count >= MAX_NODES:
            self.full = True
            return
        if len(self.stack) >= MAX_DEPTH:
            # Te diep: de inhoud komt plat in het huidige niveau.
            self.flat[tag] = self.flat.get(tag, 0) + 1
            return
        node = _Node(tag, {k: v for k, v in a.items() if k in KEEP_ATTRS}, parent)
        parent.children.append(node)
        self._push(node)
        self.count += 1

    def handle_endtag(self, tag: str) -> None:
        if self.full:
            return
        if self.title_parts is not None:
            if tag == "title":
                self.title = " ".join("".join(self.title_parts).split())[:TITLE_MAX]
                self.title_parts = None
            return
        if self.skip:
            if tag in self.skip:
                while self.skip and self.skip.pop() != tag:
                    pass
            return
        if self.flat.get(tag):
            self.flat[tag] -= 1
            return
        if tag in ("html", "body"):
            return  # tekst na </body> hoort nog bij de body, zoals in een browser
        if tag == "head":
            self._leave_head()
            return
        if tag == "table":
            boundary = frozenset({"template"})
        elif tag in TABLE_PARTS:
            boundary = frozenset({"table", "template"})
        else:
            boundary = SCOPE
        self._close_in_scope(tag, boundary)

    def handle_data(self, data: str) -> None:
        if self.full:
            return
        if self.title_parts is not None:
            self.title_parts.append(data)
            return
        if self.skip:
            return
        parent = self.stack[-1]
        if parent is self.head:
            if not data.strip():
                return
            self._leave_head()  # tekst in de head: de body begint (zoals in een browser)
            parent = self.stack[-1]
        children = parent.children
        if children and isinstance(children[-1], str):
            children[-1] += data
        else:
            children.append(data)


# --- tekens en tekst -------------------------------------------------------------------------------


def decode(body: bytes, content_type: str = "") -> str:
    """Bytes naar tekst: charset uit de header, dan een BOM, dan <meta charset>, anders UTF-8 (en
    windows-1252 als dat geen geldige UTF-8 is, zoals browsers bij oude pagina's)."""
    if body.startswith(codecs.BOM_UTF8):
        return body[3:].decode("utf-8", "replace")
    if body.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return body.decode("utf-16", "replace")
    charset = ""
    m = HEADER_CHARSET.search(content_type or "")
    if m:
        charset = m.group(1)
    else:
        found = META_CHARSET.search(body[:4096])
        if found:
            charset = found.group(1).decode("ascii", "ignore")
    if charset:
        with contextlib.suppress(LookupError):
            name = codecs.lookup(charset).name
            # Zoals de HTML-standaard: latin-1 is windows-1252, en een UTF-16 zonder BOM is UTF-8.
            if name in ("latin-1", "iso8859-1", "ascii"):
                name = "cp1252"
            if not name.startswith("utf-16") and not name.startswith("utf-32") and name != "utf-8":
                with contextlib.suppress(LookupError, ValueError):
                    return body.decode(name, "replace")
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        # Afgekapt midden in een teken (2 MB-grens): gewoon UTF-8.
        if exc.start >= len(body) - 4:
            return body.decode("utf-8", "replace")
        return body.decode("cp1252", "replace")


def _norm(s: str) -> str:
    return " ".join(s.split())


def _inner_text(node: _Node, removed: set[int] | None = None, limit: int = 0) -> str:
    """De tekst van een element. Met ``limit``: na zoveel elementen stoppen (leeg antwoord), zodat een
    blok met duizenden lege elementen niets vertraagt."""
    parts: list[str] = []
    todo: list[_Node | str] = [node]
    seen = 0
    while todo:
        item = todo.pop()
        if isinstance(item, str):
            parts.append(item)
        elif removed is None or id(item) not in removed:
            seen += 1
            if limit and seen > limit:
                return ""
            todo.extend(reversed(item.children))
    return _norm(" ".join(parts))


@dataclass(slots=True)
class _Stats:
    text: int
    links: int
    commas: int
    headings: int
    paragraphs: int
    items: int
    list_text: int


def _measure(node: _Node, removed: set[int], out: dict[int, _Stats]) -> _Stats:
    """Per element, één keer per ronde: tekstlengte, tekst in links (een link binnen de pagina telt voor
    0,3 zoals in Readability), komma's, tekst in koppen, alinea's, lijstitems en tekst in lijsten."""
    st = _Stats(0, 0, 0, 0, 0, 0, 0)
    for child in node.children:
        if isinstance(child, str):
            s = _norm(child)
            if s:
                st.text += len(s) + 1
                st.commas += len(COMMAS.findall(s))
        elif id(child) not in removed:
            c = _measure(child, removed, out)
            st.text += c.text
            st.commas += c.commas
            if child.tag == "a":
                st.links += c.text * 3 // 10 if child.attrs.get("href", "").startswith("#") else c.text
            else:
                st.links += c.links
            st.headings += c.text if child.tag in HEADINGS else c.headings
            st.paragraphs += c.paragraphs + (child.tag == "p")
            st.items += c.items + (child.tag == "li")
            st.list_text += c.text if child.tag in ("ul", "ol") else c.list_text
    out[id(node)] = st
    return st


def _class_weight(node: _Node) -> int:
    weight = 0
    for value in (node.attrs.get("class", ""), node.attrs.get("id", "")):
        if value:
            if NEGATIVE.search(value):
                weight -= 25
            if POSITIVE.search(value):
                weight += 25
    return weight


def _has_ancestor(node: _Node, tags: frozenset[str] | set[str], depth: int = 0) -> bool:
    current = node.parent
    level = 0
    while current is not None:
        if depth and level >= depth:
            return False
        if current.tag in tags:
            return True
        current = current.parent
        level += 1
    return False


def _hidden(node: _Node) -> bool:
    a = node.attrs
    if "hidden" in a:
        return True
    if a.get("aria-hidden", "").strip().lower() == "true" and "fallback-image" not in a.get("class", ""):
        return True
    style = a.get("style", "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


# --- het artikel vinden ----------------------------------------------------------------------------


class _Grabber:
    def __init__(self, top: _Node, find_byline: bool) -> None:
        self.top = top
        self.find_byline = find_byline
        self.byline = ""

    def removed(self, strip_unlikely: bool) -> set[int]:
        """Wat nooit inhoud is (stap 1). Met ``strip_unlikely`` ook blokken waarvan class of id op een
        zijbalk, menu, reacties ... wijzen."""
        out: set[int] = set()
        todo = list(reversed(_elements(self.top)))
        while todo:
            node = todo.pop()
            tag = node.tag
            role = node.attrs.get("role", "").strip().lower()
            drop = (
                tag in ALWAYS_REMOVE
                or role in UNLIKELY_ROLES
                or _hidden(node)
                or (tag == "header" and not _has_ancestor(node, {"article", "main"}))
            )
            if not drop and self.find_byline and not self.byline and self._is_byline(node):
                self.byline = _inner_text(node)[:BYLINE_MAX]
                drop = True
            if not drop and strip_unlikely:
                match = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
                drop = (
                    bool(match.strip())
                    and bool(UNLIKELY.search(match))
                    and not MAYBE.search(match)
                    and tag not in ("body", "a", "article", "main")
                    and not _has_ancestor(node, {"table", "code", "pre"}, depth=3)
                )
            if drop:
                out.add(id(node))
            else:
                todo.extend(reversed(_elements(node)))
        return out

    @staticmethod
    def _is_byline(node: _Node) -> bool:
        a = node.attrs
        match = f"{a.get('class', '')} {a.get('id', '')}"
        if (
            "author" not in a.get("rel", "").lower()
            and "author" not in a.get("itemprop", "").lower()
            and not BYLINE.search(match)
        ):
            return False
        text = _inner_text(node, limit=200)
        return 0 < len(text) <= BYLINE_MAX

    def grab(self, strip_unlikely: bool) -> list[_Node]:
        removed = self.removed(strip_unlikely)
        stats: dict[int, _Stats] = {}
        _measure(self.top, removed, stats)
        self._removed = removed
        self._stats = stats
        scores: dict[int, float] = {}
        nodes: dict[int, _Node] = {}

        def init(node: _Node) -> None:
            base = TAG_SCORE.get(node.tag, 0)
            if node.tag in ("article", "main"):
                base += 10
            if "articlebody" in node.attrs.get("itemprop", "").lower():
                base += 25
            scores[id(node)] = base + _class_weight(node)
            nodes[id(node)] = node

        def add(paragraph_len: int, commas: int, ancestors: list[_Node]) -> None:
            if paragraph_len < 25 or not ancestors:
                return
            score = 1 + commas + min(paragraph_len // 100, 3)
            for level, ancestor in enumerate(ancestors):
                if ancestor.tag == "#document":
                    break
                if id(ancestor) not in scores:
                    init(ancestor)
                scores[id(ancestor)] += score / (1 if level == 0 else 2 if level == 1 else level * 3)

        def ancestors_of(node: _Node, limit: int) -> list[_Node]:
            out: list[_Node] = []
            current = node.parent
            while current is not None and len(out) < limit:
                out.append(current)
                current = current.parent
            return out

        todo = list(reversed(_elements(self.top)))
        while todo:
            node = todo.pop()
            if id(node) in removed:
                continue
            st = stats[id(node)]
            if node.tag in ("p", "pre", "td", "section", "h2", "h3", "h4", "h5", "h6") or (
                node.tag in BLOCK_TRANSPARENT and not self._has_block_child(node)
            ):
                add(st.text, st.commas, ancestors_of(node, 5))
            elif node.tag in BLOCK_TRANSPARENT:
                # Een blok met losse tekst tussen andere blokken: die tekst telt als een alinea in dit blok.
                direct = sum(len(_norm(c)) for c in node.children if isinstance(c, str))
                commas = sum(len(COMMAS.findall(c)) for c in node.children if isinstance(c, str))
                add(direct, commas, [node, *ancestors_of(node, 4)])
            todo.extend(reversed(_elements(node)))

        if not scores:
            return [self.top]
        for key in scores:
            st = stats[key]
            density = st.links / st.text if st.text else 0
            scores[key] *= 1 - density
        ranked = sorted(scores, key=lambda k: scores[k], reverse=True)
        best = nodes[ranked[0]]
        best_score = scores[ranked[0]]
        if best_score <= 0:
            return [self.top]

        # Drie of meer kandidaten met bijna dezelfde score in één blok: dat blok (artikel in stukken).
        close = [nodes[k] for k in ranked[1:5] if scores[k] >= best_score * 0.75]
        if len(close) >= 3:
            lineage = [set(map(id, ancestors_of(c, 64))) for c in close]
            parent = best.parent
            while parent is not None and parent is not self.top and parent.tag != "#document":
                if sum(1 for line in lineage if id(parent) in line) >= 3:
                    best = parent
                    break
                parent = parent.parent
        # Stijgt de score nog naar boven toe, dan zit er meer inhoud in de ouder.
        last = scores.get(id(best), 0.0)
        threshold = last / 3
        parent = best.parent
        while parent is not None and parent is not self.top and parent.tag != "#document":
            if id(parent) not in scores:
                parent = parent.parent
                continue
            if scores[id(parent)] < threshold:
                break
            if scores[id(parent)] > last:
                best = parent
                break
            last = scores[id(parent)]
            parent = parent.parent
        # Enig kind: dan de ouder (zodat broers erbij kunnen).
        while best.parent is not None and best.parent is not self.top and best.parent.tag != "#document":
            visible = [c for c in _elements(best.parent) if id(c) not in removed]
            if len(visible) != 1:
                break
            best = best.parent
        if best is self.top or best.parent is None:
            return [best]

        best_score = scores.get(id(best), 0.0)
        sibling_threshold = max(10.0, best_score * 0.2)
        best_class = best.attrs.get("class", "")
        out: list[_Node] = []
        for sibling in _elements(best.parent):
            if id(sibling) in removed:
                continue
            if sibling is best:
                out.append(sibling)
                continue
            bonus = best_score * 0.2 if best_class and sibling.attrs.get("class", "") == best_class else 0
            if id(sibling) in scores and scores[id(sibling)] + bonus >= sibling_threshold:
                out.append(sibling)
            elif sibling.tag == "p":
                st = stats[id(sibling)]
                density = st.links / st.text if st.text else 0
                text = _inner_text(sibling, removed)
                if (len(text) > 80 and density < 0.25) or (
                    0 < len(text) <= 80 and density == 0 and re.search(r"\.( |$)", text)
                ):
                    out.append(sibling)
        return out

    @staticmethod
    def _has_block_child(node: _Node) -> bool:
        return any(
            isinstance(c, _Node) and (c.tag in KEEP_BLOCK or c.tag in BLOCK_TRANSPARENT)
            for c in node.children
        )


# --- opschonen en wegschrijven ---------------------------------------------------------------------


def _data_table(node: _Node, descendants: list[_Node]) -> bool:
    """Een tabel met gegevens (blijft altijd staan) of een tabel voor de opmaak, zoals Readability."""
    if node.attrs.get("role", "").lower() == "presentation":
        return False
    rows = 0
    columns = 0
    for child in descendants:
        if child.tag in ("caption", "thead", "tfoot", "th", "colgroup"):
            return True
        if child.tag == "table":
            return False  # een tabel in een tabel: opmaak
        if child.tag == "tr":
            rows += 1
            columns = max(columns, sum(1 for c in _elements(child) if c.tag in ("td", "th")))
    return rows >= 10 or columns > 4 or rows * columns > 10


class _Writer:
    def __init__(self, base: str, removed: set[int], stats: dict[int, _Stats]) -> None:
        self.base = base
        self.removed = removed
        self.stats = stats
        self.out: list[str] = []
        self.text: list[str] = []
        self.size = 0
        self.text_size = 0
        self.visible = 0
        self.truncated = False
        self.block_memo: dict[int, bool] = {}
        self.tables: dict[int, bool] = {}
        self.roots: set[int] = set()
        # Werkbudget voor het doorlopen van tabellen (een pagina vol geneste tabellen blijft snel).
        self.budget = 2 * MAX_NODES

    # - hulpjes

    def _put(self, piece: str) -> None:
        self.out.append(piece)
        self.size += len(piece)

    def _say(self, piece: str) -> None:
        if self.text_size < MAX_TEXT:
            self.text.append(piece)
            self.text_size += len(piece)

    def _full(self) -> bool:
        if self.size >= MAX_CONTENT:
            self.truncated = True
            return True
        return False

    def is_block(self, node: _Node) -> bool:
        if node.tag in KEEP_BLOCK:
            return True
        if node.tag in KEEP_INLINE or node.tag in INLINE_TRANSPARENT:
            return False
        key = id(node)
        if key not in self.block_memo:
            self.block_memo[key] = node.tag in BLOCK_TRANSPARENT or any(
                isinstance(c, _Node) and id(c) not in self.removed and self.is_block(c) for c in node.children
            )
        return self.block_memo[key]

    def href(self, raw: str) -> str | None:
        raw = re.sub(r"[\t\n\r]", "", raw.strip())
        if not raw or raw.startswith("#"):
            return None
        with contextlib.suppress(ValueError):
            url = urljoin(self.base, raw)
            if urlsplit(url).scheme.lower() in ("http", "https", "mailto") and len(url) <= HREF_MAX:
                return url
        return None

    def drop(self, node: _Node) -> bool:
        """Stap 3: in het artikel nog weg wat vooral links, een formulier of een zijbalk is."""
        if id(node) in self.removed:
            return True
        tag = node.tag
        if id(node) in self.roots:
            return False
        st = self.stats.get(id(node))
        if st is None:
            return False
        weight = _class_weight(node)
        match = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
        if SHARE.search(match) and st.text < 500:
            return True
        if tag in HEADINGS:
            return weight < 0
        if tag not in ("div", "section", "ul", "ol", "table", "form", "fieldset", "figure", "header"):
            return False
        if _has_ancestor(node, {"code", "pre"}):
            return False
        if tag == "table" and self._data_table(node):
            return False
        if weight < 0:
            return True
        if st.commas >= 10:
            return False
        if st.text < 40:
            inner = _inner_text(node, self.removed, limit=50)
            if inner and (AD_WORDS.match(inner) or LOADING_WORDS.match(inner)):
                return True
        is_list = tag in ("ul", "ol") or (bool(st.text) and st.list_text / st.text > 0.9)
        density = st.links / st.text if st.text else 0
        heading_density = st.headings / st.text if st.text else 0
        if not is_list and st.items - 100 > st.paragraphs:
            return True
        if not is_list and heading_density < 0.9 and st.text < 25 and density > 0:
            return True
        if not is_list and weight < 25 and density > 0.2:
            return True
        return weight >= 25 and density > 0.5

    def _descendants(self, node: _Node) -> list[_Node]:
        """Alle zichtbare afstammelingen, binnen een vast werkbudget per pagina (anders leeg)."""
        out: list[_Node] = []
        todo = _elements(node)
        while todo:
            child = todo.pop()
            if id(child) in self.removed:
                continue
            self.budget -= 1
            if self.budget < 0:
                return []
            out.append(child)
            todo.extend(_elements(child))
        return out

    def _data_table(self, node: _Node) -> bool:
        key = id(node)
        if key not in self.tables:
            self.tables[key] = _data_table(node, self._descendants(node))
        return self.tables[key]

    # - schrijven

    def text_node(self, s: str, pre: bool) -> None:
        if self._full():
            return
        if not pre:
            s = SPACE.sub(" ", s)
        if not s:
            return
        room = MAX_CONTENT - self.size
        if len(s) > room:  # één reusachtig stuk tekst
            s = s[:room]
            self.truncated = True
        self._put(html.escape(s, quote=False))
        self._say(s)
        self.visible += len(s.strip())

    def children(self, node: _Node, pre: bool, phrasing: bool) -> None:
        for child in node.children:
            if isinstance(child, str):
                self.text_node(child, pre)
            else:
                self.element(child, pre, phrasing)

    def blocks(self, node: _Node, pre: bool) -> None:
        """De inhoud van een blok zonder eigen tag: losse tekst en inline tags samen in een <p>."""
        run: list[_Node | str] = []

        def flush() -> None:
            if not run:
                return
            if all(isinstance(r, str) and not r.strip() for r in run):
                run.clear()
                return
            self.wrapped("p", run, pre)
            run.clear()

        for child in node.children:
            if isinstance(child, _Node) and id(child) not in self.removed and self.is_block(child):
                flush()
                self.element(child, pre, False)
            else:
                run.append(child)
        flush()

    def wrapped(self, tag: str, items: list[_Node | str], pre: bool) -> None:
        mark, tmark, seen = len(self.out), len(self.text), self.visible
        self._put(f"<{tag}>")
        self._say("\n")
        for item in items:
            if isinstance(item, str):
                self.text_node(item, pre)
            else:
                self.element(item, pre, True)
        if self.visible == seen:
            self._undo(mark, tmark)
            return
        self._put(f"</{tag}>")
        self._say("\n")

    def _undo(self, mark: int, tmark: int) -> None:
        self.size -= sum(len(p) for p in self.out[mark:])
        del self.out[mark:]
        self.text_size -= sum(len(p) for p in self.text[tmark:])
        del self.text[tmark:]

    def element(self, node: _Node, pre: bool, phrasing: bool) -> None:
        if self.drop(node) or self._full():
            return
        tag = node.tag
        if tag == "br":
            self._put("<br>")
            self._say("\n")
            return
        if tag == "hr":
            if not phrasing:
                self._put("<hr>")
            return
        if tag == "a":
            raw = node.attrs.get("href", "").strip()
            small = (st := self.stats.get(id(node))) is not None and st.text < 15
            if raw.startswith("#") and small and _inner_text(node, limit=20) in PERMALINK_TEXT:
                return  # het ankertje naast een kop (#, ¶, 🔗) zegt in een kopie niets
            url = self.href(raw)
            if url is None:
                self.children(node, pre, True)
                return
            mark, tmark, seen = len(self.out), len(self.text), self.visible
            self._put(f'<a href="{html.escape(url, quote=True)}">')
            self.children(node, pre, True)
            if self.visible == seen:
                self._undo(mark, tmark)
                return
            self._put("</a>")
            return
        if tag in KEEP_INLINE:
            mark, tmark, seen = len(self.out), len(self.text), self.visible
            attrs = ""
            if tag == "abbr" and node.attrs.get("title"):
                attrs = f' title="{html.escape(node.attrs["title"][:200], quote=True)}"'
            self._put(f"<{tag}{attrs}>")
            self.children(node, pre, True)
            if self.visible == seen:
                self._undo(mark, tmark)
                return
            self._put(f"</{tag}>")
            return
        if tag in INLINE_TRANSPARENT:
            self.children(node, pre, True)
            return
        if tag in KEEP_BLOCK and not phrasing:
            if tag == "table" and self._single_cell(node):
                cell = self._single_cell(node)
                assert cell is not None
                self.blocks(cell, pre)
                return
            out_tag = "h2" if tag == "h1" else tag
            attrs = self._attrs(node)
            mark, tmark, seen = len(self.out), len(self.text), self.visible
            self._put(f"<{out_tag}{attrs}>")
            self._say(" " if tag in ("td", "th") else "\n")
            inner_pre = pre or tag == "pre"
            if tag in PHRASING:
                self.children(node, inner_pre, True)
            elif tag in ("li", "dd", "td", "th", "blockquote", "figure", "details"):
                self.mixed(node, inner_pre)
            else:
                self.children(node, inner_pre, False)
            if self.visible == seen:
                self._undo(mark, tmark)
                return
            self._put(f"</{out_tag}>")
            self._say(" " if tag in ("td", "th") else "\n")
            return
        if phrasing:
            # Een blok binnen een alinea of kop: enkel de inhoud.
            self.children(node, pre, True)
            return
        if self.is_block(node):
            self.blocks(node, pre)
        else:
            self.children(node, pre, True)

    def mixed(self, node: _Node, pre: bool) -> None:
        """Inhoud van een lijstitem, cel of citaat: inline tekst mag naast blokken staan."""
        for child in node.children:
            if isinstance(child, str):
                self.text_node(child, pre)
            elif id(child) not in self.removed and self.is_block(child):
                self.element(child, pre, False)
            else:
                self.element(child, pre, True)

    def _attrs(self, node: _Node) -> str:
        out = ""
        if node.tag in ("td", "th"):
            for name in ("colspan", "rowspan"):
                value = node.attrs.get(name, "").strip()
                if value.isdigit() and 1 < int(value) <= 100:
                    out += f' {name}="{int(value)}"'
        elif node.tag == "ol":
            value = node.attrs.get("start", "").strip()
            if re.fullmatch(r"-?\d{1,6}", value):
                out += f' start="{int(value)}"'
        return out

    def _single_cell(self, table: _Node) -> _Node | None:
        rows = [n for n in self._descendants(table) if n.tag == "tr"]
        if len(rows) != 1:
            return None
        cells = [c for c in _elements(rows[0]) if c.tag in ("td", "th") and id(c) not in self.removed]
        return cells[0] if len(cells) == 1 else None

    def write(self, roots: list[_Node]) -> tuple[str, str]:
        self.roots = {id(r) for r in roots}
        for root in roots:
            if root.tag in BLOCK_TRANSPARENT or not self.is_block(root):
                if self.is_block(root):
                    self.blocks(root, False)
                else:
                    self.wrapped("p", [root], False)
            else:
                self.element(root, False, False)
        content = "".join(self.out)
        lines = (" ".join(line.split()) for line in "".join(self.text).splitlines())
        text = "\n".join(line for line in lines if line)
        return content, text[:MAX_TEXT]


# --- samen ------------------------------------------------------------------------------------------


def _clean_title(title: str) -> str:
    """De sitenaam achter een scheidingsteken weg ("Artikel | Site"), als er genoeg titel overblijft."""
    cuts = [m.start() for m in TITLE_SEPARATOR.finditer(title)]
    if not cuts:
        return title
    for candidate in (title[: cuts[-1]], title[: cuts[0]]):
        if len(candidate.split()) >= 3:
            return candidate.strip()
    return title


def _first(meta: dict[str, str], *keys: str) -> str:
    return next((meta[k] for k in keys if meta.get(k)), "")


IMAGE_KEYS = ("og:image:secure_url", "og:image", "og:image:url", "twitter:image", "twitter:image:src")
IMAGE_URL_MAX = 2000


def _image(meta: dict[str, str], base: str) -> str:
    """De afbeelding die de pagina zelf voor een voorbeeld opgeeft, als absoluut http(s)-adres."""
    raw = _first(meta, *IMAGE_KEYS).strip()
    if not raw:
        return ""
    try:
        url = urljoin(base, raw)
        scheme = urlsplit(url).scheme
    except ValueError:
        return ""
    return url if scheme in ("http", "https") and len(url) <= IMAGE_URL_MAX else ""


def _excerpt(content_text: str) -> str:
    for line in content_text.splitlines():
        if len(line) >= 40:
            return line if len(line) <= EXCERPT_MAX else line[: EXCERPT_MAX - 1].rsplit(" ", 1)[0] + "…"
    return ""


def extract_html(source: str, url: str) -> Readable:
    """Het artikel uit een HTML-pagina (stappen 1-4 hierboven)."""
    builder = _Builder()
    with contextlib.suppress(Exception):  # kapotte HTML: wat tot daar gelezen is
        builder.feed(source)
        builder.close()
    meta = builder.meta
    base = url
    if builder.base:
        with contextlib.suppress(ValueError):
            candidate = urljoin(url, builder.base)
            if urlsplit(candidate).scheme in ("http", "https"):
                base = candidate
    top = builder.body or builder.root
    byline = _first(meta, "dc.creator", "dcterm:creator", "author", "parsely-author", "article:author")
    if byline.startswith(("http://", "https://")):
        byline = ""
    grabber = _Grabber(top, find_byline=not byline)

    def attempt(strip_unlikely: bool) -> tuple[str, str, bool]:
        roots = grabber.grab(strip_unlikely)
        writer = _Writer(base, grabber._removed, grabber._stats)
        content, text = writer.write(roots)
        return content, text, writer.truncated

    content, text, truncated = attempt(True)
    if len(text) < RETRY_TEXT:
        again = attempt(False)
        if len(again[1]) > len(text):
            content, text, truncated = again
    if len(text) < MIN_TEXT:
        raise ReadableError(
            _("no readable text found (does the page load its content with JavaScript, or is it empty?)")
        )
    title = _first(
        meta, "og:title", "twitter:title", "dc.title", "dcterm:title", "parsely-title"
    ) or _clean_title(builder.title)
    excerpt = _first(
        meta, "dc.description", "dcterm:description", "og:description", "twitter:description", "description"
    )
    published = _first(meta, "article:published_time", "parsely-pub-date", "datepublished", "date")
    direction = builder.dir if builder.dir in ("ltr", "rtl", "auto") else ""
    return Readable(
        title=" ".join(title.split())[:TITLE_MAX],
        byline=" ".join((byline or grabber.byline).split())[:BYLINE_MAX],
        excerpt=(excerpt or _excerpt(text))[:EXCERPT_MAX],
        site_name=_first(meta, "og:site_name")[:TITLE_MAX],
        published=published[:64],
        lang=builder.lang,
        dir=direction,
        content=content,
        text=text,
        truncated=truncated,
        image=_image(meta, base),
    )


def extract_text(source: str, url: str) -> Readable:
    """Een tekstbestand (text/plain): de tekst zoals hij is, in een <pre>."""
    text = source[:MAX_TEXT]
    if len(text.strip()) < MIN_TEXT:
        raise ReadableError(_("the text file is (nearly) empty"))
    name = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] or urlsplit(url).hostname or ""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return Readable(
        title=name[:TITLE_MAX],
        byline="",
        excerpt=_excerpt("\n".join(lines)),
        site_name="",
        published="",
        lang="",
        dir="",
        content="<pre>" + html.escape(text, quote=False) + "</pre>",
        text="\n".join(line for line in (" ".join(x.split()) for x in text.splitlines()) if line),
        truncated=len(source) > MAX_TEXT,
    )


def extract(body: bytes, content_type: str, url: str) -> Readable:
    """Leesbare kopie van wat de fetch gaf: HTML of tekst, op basis van het inhoudstype."""
    kind = (content_type or "").split(";")[0].strip().lower()
    if not kind:
        kind = "text/html" if body.lstrip()[:1] == b"<" else "text/plain"
    if kind in ("text/html", "application/xhtml+xml"):
        return extract_html(decode(body, content_type), url)
    if kind == "text/plain":
        return extract_text(decode(body, content_type), url)
    raise ReadableError(_("not a web page but {value}; VaultX only keeps HTML or text", value=kind[:80]))
