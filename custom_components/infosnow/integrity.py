"""Checks that an InfoSnow page is whole and belongs to the right resort.

A parser accepts almost anything, so a page that was cut off or mangled would
still give values: a count that is too low, or a slope with the status of its
neighbour. These checks run first, and refuse such a page.
"""

from __future__ import annotations

import re

from .parser import (
    STRING_BUILDER_RE,
    InfoSnowParseError,
    portal_markup,
)

CLASSIC_REPORT_RE = re.compile(r'class="block[" ]')
CLASSIC_END = 'class="blockleg"'
# A few resorts have a classic page with another layout, which this integration
# does not read. This is the legend at its end.
CLASSIC_OTHER_END = 'class="footerTxt"'
CLASSIC_RESORT_RE = re.compile(r"[?&;]pid=(\d+)&(?:amp;)?tab=web-wi\b")
PORTAL_REPORT = "sb[sb.length]="
PORTAL_END = "</Envelope>"
PORTAL_RESORT_RE = re.compile(r"\bisCBoxTit(\d+)_")
TAG_RE = re.compile(r"<(/?)(div|table|tr|td|h1|h2|a|span)\b[^>]*>", re.IGNORECASE)
# Text before a mismatch that tells one from another.
CONTEXT = 80


class InfoSnowDamagedError(InfoSnowParseError):
    """Raised when a page is incomplete or belongs to another resort."""


def inspect_classic(html: str, resort_id: str) -> str | None:
    """Refuse an incomplete classic page, and return its first tag mismatch."""
    if not CLASSIC_REPORT_RE.search(html) or CLASSIC_OTHER_END in html:
        return None  # There is no report, which is for the parser to say.
    if CLASSIC_END not in html:
        raise InfoSnowDamagedError("The page ends early")
    _check_resort(CLASSIC_RESORT_RE, html, resort_id)
    return find_mismatch(html)


def inspect_portal(document: str, resort_id: str) -> str | None:
    """Refuse an incomplete portal page, and return its first tag mismatch."""
    if (parts := document.count(PORTAL_REPORT)) == 0:
        return None
    if not document.rstrip().endswith(PORTAL_END):
        raise InfoSnowDamagedError("The page ends early")
    if len(STRING_BUILDER_RE.findall(document)) != parts:
        raise InfoSnowDamagedError("A part of the page is not readable")
    markup = portal_markup(document)
    _check_resort(PORTAL_RESORT_RE, markup, resort_id)
    return find_mismatch(markup)


def _check_resort(pattern: re.Pattern[str], text: str, resort_id: str) -> None:
    found = set(pattern.findall(text))
    if found and found != {resort_id}:
        raise InfoSnowDamagedError(
            f"Asked for resort {resort_id}, got {', '.join(sorted(found))}"
        )


def find_mismatch(markup: str) -> str | None:
    """Return the first closing tag without its opening tag, or the reverse.

    The answer includes the text before it, so that the same flaw in the next
    download can be recognized.
    """
    stack: list[str] = []
    for match in TAG_RE.finditer(markup):
        tag = match[2].lower()
        if not match[1]:
            stack.append(tag)
        elif stack and stack[-1] == tag:
            stack.pop()
        else:
            return markup[max(0, match.start() - CONTEXT) : match.end()]
    return f"<{stack[-1]}> is never closed" if stack else None
