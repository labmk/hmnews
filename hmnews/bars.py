"""The shared bars (MAUI, design/maui.md) as HTML, for an app whose pages Python draws.

CANONICAL COPY: hmkit/ui/bars.py, with bars.css and bars.js. Vendored byte-identical, never edited in an
app. Nothing here knows what the app is about: the page says what stands in each place, and a place it
leaves out stays empty.

It all works with JavaScript off: sections and subjects are links, menus are `<details>`, Search is a
link to its page. bars.js adds what a link cannot do. The controls sit inside the header and CSS moves
the same element to the bottom of a phone, so nothing may put a transform or a filter on the header.
"""
from html import escape as _e
from urllib.parse import urlencode

ON = ' class="on" aria-current="page"'


class Bars:
    """`icon(name)` draws one of ui/icons.json; `words` has home, back, sections, search, close, options."""

    def __init__(self, icon, words):
        self.icon, self.w = icon, words

    def menu(self, icon, label, items, *, cls="", dot=False):
        """One dropdown (P3, P5, P8). `cls` "corner" puts it at the bottom right of a phone."""
        mark = '<i class="dot"></i>' if dot else ""
        return (f'<details class="hdr-menu {_e(cls)}"><summary class="b" aria-haspopup="menu" aria-expanded="false" '
                f'aria-label="{_e(label)}" title="{_e(label)}">{self.icon(icon)}{mark}</summary>'
                f'<div class="hdr-panel" role="menu" aria-label="{_e(label)}">{items}</div></details>')

    def link(self, text, href, on=None):
        """A row of a menu. `on` given makes it one of a choice, ticked when it is the current one."""
        ticked = "true" if on else "false"
        role = 'menuitem"' if on is None else f'menuitemradio" aria-checked="{ticked}"'
        return f'<a role="{role} href="{_e(href)}">{_e(text)}{self.icon("check") if on else ""}</a>'

    def button(self, text, **data):
        """A row that a script of the app answers: data-<key>="<value>"."""
        extra = "".join(f' data-{k.replace("_", "-")}="{_e(str(v))}"' for k, v in data.items())
        return f'<button type="button" role="menuitem"{extra}>{_e(text)}</button>'

    RULE = '<hr role="none">'

    def corner(self, icon, label, href):
        """P8 for a section with exactly one action."""
        return f'<a class="b corner" href="{_e(href)}" aria-label="{_e(label)}" title="{_e(label)}">{self.icon(icon)}</a>'

    def find(self, action, label, *, q="", close="", hidden=(), open_=False):
        """P7. `close` is where the search's own page leads back to; `hidden` is [(name, value)]."""
        keep = "".join(f'<input type="hidden" name="{_e(k)}" value="{_e(str(v))}">' for k, v in hidden)
        ask = action + ("?" + urlencode(hidden) if hidden else "")
        return (f'<form class="find" method="get" action="{_e(action)}" role="search"{" data-open" if open_ else ""}>{keep}{self.icon("search")}'
                f'<input type="search" name="q" value="{_e(q)}" placeholder="{_e(label)}" aria-label="{_e(label)}" autocomplete="off">'
                f'<a class="findx" href="{_e(close)}" aria-label="{_e(self.w["close"])}" title="{_e(self.w["close"])}">{self.icon("close")}</a></form>'
                f'<a class="b findbtn" href="{_e(ask)}" aria-label="{_e(label)}" title="{_e(label)}">{self.icon("search")}</a>')

    def select(self, word, done):
        """P4. bars.js turns the bars over and back; the rows and what is done with them are the app's."""
        return (f'<button type="button" class="b word" id="select" data-done="{_e(done)}" aria-label="{_e(word)}">'
                f'<span>{_e(word)}</span>{self.icon("select")}</button>')

    def header(self, name, context="", *, back="", sections=(), subjects=(), subjects_label="", options="", select="",
               find="", corner="", act="", account="", acts="", offline=""):
        """`sections` is [(label, href, on, count or None)], `subjects` [(label, href, on, count or None)].
        A page below a section gives `back`: Back then stands in the mark's place (P1) and `name` is that page's title."""
        if back:
            lead = f'<a class="b back" href="{_e(back)}" aria-label="{_e(self.w["back"])}" title="{_e(self.w["back"])}">{self.icon("back")}</a>'
        else:
            # <hm-bar> puts HMC's own button first in this slot; the link behind it is the same way home
            # for the moment before that and with no script.
            lead = (f'<div class="lead" data-hm-bar-slot="b hmc"><a class="b hmc hmc0" href="/_hmc/" '
                    f'aria-label="{_e(self.w["home"])}">HMC</a></div>')
        pill = ""
        if len(sections) > 1:
            pill = f'<nav class="pill" aria-label="{_e(self.w["sections"])}">' + "".join(
                f'<a href="{_e(h)}"{ON if on else ""}>{_e(label)}'
                + (f'<span class="n">{int(n)}</span>' if n else "") + "</a>" for label, h, on, n in sections) + "</nav>"
        strip = ""
        if len(subjects) > 1:
            strip = f'<nav class="subjects" aria-label="{_e(subjects_label)}">' + "".join(
                f'<a href="{_e(h)}"{ON if on else ""}>{_e(label)}'
                + (f'<span class="n">{int(n)}</span>' if n else "") + "</a>" for label, h, on, n in subjects) + "</nav>"
        acts = f'<div class="acts">{acts}</div>' if acts else ""
        return (f'<header class="top{" sub-page" if back else ""}" data-offline="{_e(offline)}"><div class="toprow">{lead}'
                f'<div class="name"><h1>{_e(name)}</h1><p id="context">{_e(context)}</p></div>{pill}<span class="sp"></span>'
                f'{find}{options}{select}{acts}{corner}{account}{act}</div>{strip}</header>')
