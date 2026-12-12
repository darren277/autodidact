"""Markdown to safe HTML for lesson content (rendered with |safe in templates)."""
import markdown as _markdown
import nh3

_ALLOWED_TAGS = {
    "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote",
    "ul", "ol", "li", "dl", "dt", "dd", "strong", "em", "b", "i", "u", "s", "del", "sub", "sup",
    "code", "pre", "kbd", "samp", "span", "div", "a", "img",
    "table", "thead", "tbody", "tr", "th", "td", "caption",
}
_ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title"},
    "code": {"class"},   # language-xyz, for highlighting
    "span": {"class"},
    "div": {"class"},
    "th": {"align"}, "td": {"align"},
}


def markdown_to_html(text: str | None) -> str:
    """Render Markdown and strip anything that isn't plain content (scripts, handlers, ...)."""
    if not text:
        return ""
    html = _markdown.markdown(text, extensions=["fenced_code", "tables", "sane_lists"])
    return nh3.clean(html, tags=_ALLOWED_TAGS, attributes=_ALLOWED_ATTRIBUTES,
                     url_schemes={"http", "https", "mailto"}, link_rel="noopener noreferrer")
