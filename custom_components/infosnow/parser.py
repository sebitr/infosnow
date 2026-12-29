"""HTML parser for the InfoSnow report pages.

InfoSnow has two layouts. The "classic" page is a set of ``div.block`` tables.
The "portal" page is HTML inside a JavaScript string inside an XML envelope.
Both are parsed into the same model.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
import logging
import re
import unicodedata
from urllib.parse import parse_qs, urljoin, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from .const import SOURCE_TIME_ZONE
from .models import (
    CROSS_COUNTRY,
    FUNPARKS,
    GASTRONOMY,
    LIFTS,
    LINKS,
    OTHER,
    PARKING,
    SLEDGES,
    SLOPES,
    STATUS_CLOSED,
    STATUS_OPEN,
    STATUS_PREPARATION,
    TRAILS,
    AvalancheInfo,
    ForecastDay,
    InfoSnowData,
    OperatingHours,
    SnowLocation,
    StatusItem,
    Totals,
    WeatherStation,
)

AVALANCHE_RE = re.compile(r"/lawine/\d+/(\d+)\.(?:png|svg|gif)")
STATUS_RE = re.compile(r"/(?:status|state)/\d+/(\d+)\.(?:gif|svg|png)")
TYPE_RE = re.compile(
    r"/(?:svg/color|anlage/\d+|pisten/\d+)/(\d+)(?:-\d+)?\.(?:gif|svg|png)"
)
FORECAST_ICON_RE = re.compile(r"/(?:wetter|weather/meteosrf)/")
FORECAST_CONDITION_RE = re.compile(
    r"/(?:wetter/(2|mn/d|srf/\d+)|weather/(meteosrf)/\w+)/(\d+)\.(?:png|svg|gif)"
)
STRING_BUILDER_RE = re.compile(r"sb\[sb\.length\]='((?:\\.|[^'\\])*)';", re.DOTALL)
JS_ESCAPE_RE = re.compile(r"\\(.)", re.DOTALL)
WHITESPACE_RE = re.compile(r"\s+")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
TEMPERATURE_RE = re.compile(r"([-−–]?\s*\d+(?:[.,]\d+)?)\s*°\s*C")
ELEVATION_RE = re.compile(r"(\d{3,4})\s*m\b")
TRAILING_ELEVATION_RE = re.compile(r"\s*\(\s*\d+\s*m[^)]*\)\s*$")
LENGTH_RE = re.compile(r"\(?\s*(\d+(?:[.,]\d+)?)\s*km\s*\)?\s*$")
# The water of a pool, behind its name.
TRAILING_TEMPERATURE_RE = re.compile(r"\s*\((-?\d+(?:[.,]\d+)?\s*°\s*C)\)$")
TRAILING_DEPTH_RE = re.compile(r"\s+\d+\s*cm$")
MAX_NAME_LENGTH = 150
LENGTH_RANGE_RE = re.compile(r"\s*\(\s*[\d.,]+\s*/\s*[\d.,/\s]+km\s*\)\s*$")
ITEM_NUMBER_RE = re.compile(r"^(\S{1,8})\s*•\s*(.+)$")
TITLE_COUNT_RE = re.compile(r"\s*\(.*")
DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")
DATE_TIME_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})")
COUNT_RE = re.compile(r"(\d+)\s+from\s+(\d+)\s+(?!km)")
KM_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s+from\s+(\d+(?:[.,]\d+)?)\s+km")
REPORTED_AT_RE = re.compile(r"(?:Last changes|Mise|Letzte Änderung)")

DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
_DAY = f"(?:{'|'.join(DAYS)})"
PERIOD_RE = re.compile(
    r"(\d{1,2}\.\d{1,2}\.\d{4})\s*-\s*(\d{1,2}\.\d{1,2}\.\d{4})\s*[:-]"
)
HOURS_RE = re.compile(
    rf"(?:\b({_DAY}(?:\s*[-,]\s*{_DAY})*)\s*:\s*)?"
    r"(?:(\d{1,2}:\d{2})\s*(?:h\s*)?(?:until|-)\s*(\d{1,2}:\d{2})"
    # Free text in German; "Uhr" sets it apart from a date.
    r"|(\d{1,2}\.\d{2})\s*Uhr\s*(?:bis|-)\s*(\d{1,2}\.\d{2}))"
)

STATUS_WORDS = {
    "open": STATUS_OPEN,
    "in preparation": STATUS_PREPARATION,
    "closed": STATUS_CLOSED,
    "out of service": STATUS_CLOSED,
}
STATUS_MAP = {"1": STATUS_OPEN, "2": STATUS_PREPARATION, "3": STATUS_CLOSED}
# Status texts that add nothing to the status itself.
PLAIN_STATUS_TEXTS = {"", "open", "in preparation", "closed", "no info"}

# What the numbered weather pictures show. InfoSnow has a set of its own, and uses
# those of MeteoNews and SRF Meteo. 600 means that there is no forecast.
_CONDITIONS_INFOSNOW = {
    601: "sunny",
    602: "partly_cloudy",
    603: "cloudy",
    604: "overcast",
    605: "fog",
    606: "snow",
    607: "rain_and_snow",
    608: "rain_and_snow",
    609: "rain",
    610: "thunderstorm",
}
_CONDITIONS_METEONEWS = {
    1: "sunny",
    2: "fog",
    3: "partly_cloudy",
    4: "cloudy",
    5: "overcast",
    6: "overcast",
    **dict.fromkeys(range(7, 19), "rain"),
    **dict.fromkeys(range(19, 31), "snow"),
    **dict.fromkeys(range(31, 43), "rain_and_snow"),
    **dict.fromkeys(range(43, 55), "thunderstorm"),
    55: "partly_cloudy",
    56: "fog",
    90: "sunny",
}
_CONDITIONS_SRF = {
    1: "sunny",
    2: "fog",
    3: "partly_cloudy",
    10: "partly_cloudy",
    17: "fog",
    18: "overcast",
    19: "overcast",
    **dict.fromkeys((4, 11, 20, 23, 25), "rain"),
    **dict.fromkeys((6, 13, 21, 24, 27), "snow"),
    **dict.fromkeys((8, 15, 22, 29), "rain_and_snow"),
    **dict.fromkeys((5, 7, 9, 12, 14, 16, 26, 28, 30), "thunderstorm"),
}

TYPE_NAMES = {
    "1": "Pony lift",
    "2": "Ski lift",
    "4": "Chairlift - 2 persons",
    "5": "Chairlift - 3 persons",
    "6": "Chairlift - 4 persons",
    "7": "Chairlift - 6 persons",
    "8": "Aerial tramway",
    "9": "Cable car",
    "10": "Aerial cableway",
    "11": "Sledge run",
    "12": "Hiking trail",
    "13": "Slope - blue",
    "14": "Slope - red",
    "15": "Slope - black",
    "16": "Slope - yellow",
    "17": "Slope - blue / red",
    "18": "Slope - red / black",
    "19": "Snowpark",
    "21": "Halfpipe",
    "22": "Cross-country - classic & skating",
    "23": "Highspeed slope",
    "24": "Kids park",
    "26": "Snowshoeing",
    "27": "Restaurant",
    "28": "Cross-country - skating",
    "29": "Cross-country - classic",
    "30": "Slope - orange",
    "33": "Bar",
    "34": "Bus",
    "35": "Curling",
    "36": "Ice rink",
    "39": "Funispace",
    "47": "Parking",
    "53": "Playground",
    "55": "Chairlift - 8 persons",
    "57": "Rack railway",
    "58": "Magic carpet",
    "62": "Snowtube",
    "64": "Night skiing",
    "65": "Babylift",
    "66": "Sports center",
    "75": "Skicross",
    "76": "Slope - black / blue",
    "77": "Cross-country with dogs - skating",
    "78": "Cross-country with dogs - classic",
    "112": "Service center",
    "113": "Ski school",
    "119": "Viewpoint",
    "122": "Combined railway",
    "134": "Infopoint",
    "153": "Avalanche training center",
    "156": "Händschefresser",
    "162": "Funslope",
    "166": "SOS/First aid",
    "182": "Mountain hike",
    "192": "Ticket machine",
    "216": "Touring skis",
}

# Only for a page that has no list of lifts or slopes. Elsewhere the title decides.
TYPE_CATEGORIES = {
    type_id: category
    for category, type_ids in (
        (LIFTS, "1 2 4 5 6 7 8 9 10 55 57 58 65 122"),
        (SLOPES, "13 14 15 16 17 18 23 30 76"),
        (SLEDGES, "11"),
        (CROSS_COUNTRY, "22 28 29 77 78"),
        (FUNPARKS, "19 21 24"),
        (TRAILS, "12 26"),
        (GASTRONOMY, "27"),
        (PARKING, "47"),
    )
    for type_id in type_ids.split()
}

CATEGORY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (category, re.compile(pattern))
    for category, pattern in (
        (LIFTS, r"lifts\b|installations|anlagen"),
        (SLOPES, r"slopes\b|pistes\b|pisten\b"),
        (LINKS, r"liaisons|connection|valley runs?\b"),
        (SLEDGES, r"sledge|sledding|night sledding|luges|schlitt|rodel"),
        (CROSS_COUNTRY, r"cross ?-?country"),
        (FUNPARKS, r"fun|snowpark|children|kids"),
        (
            TRAILS,
            r"trails|hiking|winter (?:hiking|walking)|snow ?shoe|schneeschuh"
            r"|winterwander|ski ?tour|themed trails|routes|walking",
        ),
        (GASTRONOMY, r"gastronomy|restaurants"),
        (PARKING, r"parking"),
    )
)
SNOW_TITLE_RE = re.compile(
    r"(?:weather / )?(?:snow|neige|schnee)(?: height)?(?: /.*)?$"
)
AVALANCHE_TITLE_RE = re.compile(r"avalanche|degre d'avalanche|lawinengefahr")
WEATHER_TITLE_RE = re.compile(r"weather\b")
HOURS_TITLE_RE = re.compile(r"season\b|operati")
NEWS_TITLE_RE = re.compile(r"news\b|tip of the day")
# Hotels are listed like lifts, but are not part of a snow report.
IGNORED_TITLE_RE = re.compile(r"accomm?odation|description|map\b")

KIND = {
    LIFTS: "lift",
    SLOPES: "slope",
    SLEDGES: "sledge",
    LINKS: "link",
    FUNPARKS: "funpark",
    CROSS_COUNTRY: "track",
    TRAILS: "trail",
    GASTRONOMY: "restaurant",
    PARKING: "parking",
    OTHER: "item",
}

_COMPASS = {
    "n": "N", "north": "N", "nord": "N", "norden": "N",
    "e": "E", "east": "E", "est": "E", "ost": "E", "osten": "E",
    "s": "S", "south": "S", "sud": "S", "suden": "S",
    "w": "W", "west": "W", "ouest": "W", "westen": "W",
}  # fmt: skip
_BEARINGS = {
    point: index * 22.5
    for index, point in enumerate(
        [
            "N",
            "NNE",
            "NE",
            "ENE",
            "E",
            "ESE",
            "SE",
            "SSE",
            "S",
            "SSW",
            "SW",
            "WSW",
            "W",
            "WNW",
            "NW",
            "NNW",
        ]
    )
}
_COMPASS_WORD_RE = re.compile(
    "|".join(sorted((w for w in _COMPASS if len(w) > 1), key=len, reverse=True))
)


LOGGER = logging.getLogger(__name__)

type Slots = dict[str, list[str | None]]


class InfoSnowParseError(Exception):
    """Raised when an InfoSnow page holds no recognizable report."""


@dataclass(slots=True)
class _RawItem:
    """A status row before it gets its key."""

    section: str | None
    name: str
    status: str | None
    type_id: str | None = None
    type_name: str | None = None
    number: str | None = None
    length_km: float | None = None
    condition: str | None = None
    detail: str | None = None
    features: tuple[str, ...] = ()


class _Report:
    """Collects blocks of one page, then builds the report."""

    def __init__(self, source_url: str, slots: Slots | None) -> None:
        self.data = InfoSnowData(
            source_url=source_url,
            slots={base: list(types) for base, types in (slots or {}).items()},
        )
        self._raw: dict[str, list[_RawItem]] = defaultdict(list)
        self._headers: dict[str, list[Totals | None]] = defaultdict(list)
        self._incomplete: set[str] = set()

    @contextmanager
    def guard(self, title: str) -> Iterator[None]:
        """Keep a block that cannot be read from taking down the others."""
        try:
            yield
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Cannot read the block %s: %r", title, err)
            self.data.skipped.append(title)
            self._incomplete.add(_category(_split_title(title)[1]))

    def add_items(
        self,
        category: str,
        rows: list[_RawItem | None],
        header: Totals | None = None,
    ) -> None:
        # A longer name is a piece of the page, not a slope.
        items = [row for row in rows if row and len(row.name) <= MAX_NAME_LENGTH]
        if len(items) < len(rows):
            self._incomplete.add(category)
        if not items:
            return
        self._raw[category].extend(items)
        self._headers[category].append(header)

    def finish(self) -> InfoSnowData:
        data = self.data
        for category, raw_items in self._raw.items():
            items = _assign_keys(category, raw_items, data.slots)
            data.items[category] = items
            data.totals[category] = totals = _totals(items, self._headers[category])
            if category in self._incomplete:
                # Better no count than one that leaves something out.
                totals.open = totals.open_km = None

        if not data.items and not data.snow:
            raise InfoSnowParseError("The page holds no lifts, slopes or snow report")
        return data


def parse_classic(
    html: str, source_url: str, today: date, slots: Slots | None = None
) -> InfoSnowData:
    """Parse the classic InfoSnow page."""
    soup = BeautifulSoup(html, "html.parser")
    report = _Report(source_url, slots)
    data = report.data

    if node := soup.find(string=REPORTED_AT_RE):
        data.reported_at = _parse_date_time(str(node))

    statuses = _classic_statuses(soup)
    for block in soup.select("div.block"):
        if title := _classic_title(block):
            with report.guard(title):
                _classic_block(report, block, title, statuses)

    return report.finish()


def portal_markup(document: str) -> str:
    """Return the HTML that the portal builds in JavaScript."""
    return "".join(
        JS_ESCAPE_RE.sub(_unescape_js, part)
        for part in STRING_BUILDER_RE.findall(document)
    )


def parse_portal(
    document: str, source_url: str, today: date, slots: Slots | None = None
) -> InfoSnowData:
    """Parse the portal InfoSnow page."""
    markup = portal_markup(document)
    if not markup:
        raise InfoSnowParseError("The portal answer holds no report")

    soup = BeautifulSoup(markup, "html.parser")
    report = _Report(source_url, slots)
    data = report.data

    if heading := soup.find("div", class_="dlgLinkTit"):
        data.reported_at = _parse_date_time(_text(heading))

    # A box can hold several lists, each behind a title of its own.
    lists = [
        (_text(heading), content)
        for heading in soup.select("div.isBreakBox div.isH1")
        if (content := heading.find_next_sibling("div", class_="isCBox"))
    ]
    by_type = _is_listed_by_place(lists)
    for title, content in lists:
        with report.guard(title):
            _portal_block(report, content, title, today, by_type)

    return report.finish()


def parse_resorts(html: str) -> dict[str, str]:
    """Parse the resort list of the portal into names by ID."""
    soup = BeautifulSoup(html, "html.parser")
    resorts: dict[str, str] = {}

    for anchor in soup.find_all("a", class_="dlgLink", href=True):
        name = _text(anchor)
        resort_id = (parse_qs(urlparse(anchor["href"]).query).get("p") or [""])[0]
        if name and resort_id.isdigit():
            resorts.setdefault(resort_id, name)

    if not resorts:
        raise InfoSnowParseError("The resort list is empty")
    return dict(sorted(resorts.items(), key=lambda item: item[1].casefold()))


def parse_hours(text: str, today: date) -> OperatingHours | None:
    """Return the earliest opening and latest closing time for a day."""
    pieces = PERIOD_RE.split(text)
    if len(pieces) == 1:
        segments = [text]
    else:
        segments = [
            body
            for start, end, body in zip(
                pieces[1::3], pieces[2::3], pieces[3::3], strict=True
            )
            if (first := _parse_date(start))
            and (last := _parse_date(end))
            and first <= today <= last
        ]

    times = [
        (_clock(match[2] or match[4]), _clock(match[3] or match[5]))
        for segment in segments
        for match in HOURS_RE.finditer(segment)
        if match[1] is None or today.weekday() in _weekdays(match[1])
    ]
    if not times:
        return None
    return OperatingHours(
        opens=min(opens for opens, _ in times),
        closes=max(closes for _, closes in times),
    )


def _clock(text: str) -> str:
    return text.replace(".", ":").zfill(5)


# --- Classic page ---------------------------------------------------------


def _classic_block(
    report: _Report, block: Tag, full_title: str, statuses: dict[str, str]
) -> None:
    data = report.data
    content = block.find("div", class_="content")
    prefix, title = _split_title(full_title)
    if content is None or IGNORED_TITLE_RE.match(title):
        return

    if AVALANCHE_TITLE_RE.match(title):
        data.avalanche = _classic_avalanche(content, data.source_url)
        data.slf_region = _slf_region(content)
    elif SNOW_TITLE_RE.match(title):
        # Some resorts use this block for loose text; a table has elevations.
        if "a.s.l" in _classic_header(block):
            data.snow.update(_classic_snow(content))
    elif WEATHER_TITLE_RE.match(title):
        data.forecast = data.forecast or _classic_forecast(content, data.source_url)
        data.weather.update(_classic_weather(content))
    elif NEWS_TITLE_RE.match(title):
        data.news = data.news or _text(content) or None
    else:
        report.add_items(
            _category(title),
            list(_classic_items(content, prefix, statuses)),
            _classic_header_totals(full_title),
        )


def _classic_statuses(soup: BeautifulSoup) -> dict[str, str]:
    """Return what each status icon means, by the legend below the report."""
    statuses = dict(STATUS_MAP)
    for legend in soup.select("div.blockleg td"):
        image = legend.find("img")
        icon = STATUS_RE.search(image.get("src", "")) if image else None
        meaning = legend.find_next_sibling("td")
        if icon and meaning:
            word = _text(meaning).lower()
            if word in STATUS_WORDS:
                statuses[icon[1]] = STATUS_WORDS[word]
    return statuses


def _classic_title(block: Tag) -> str:
    if header := block.find("h1"):
        return _text(header)
    if header := block.find("div", class_="h1"):
        return _text(header.find("div") or header)
    return ""


def _classic_header(block: Tag) -> str:
    header = block.find("h1") or block.find("div", class_="h1")
    return _text(header) if header else ""


def _classic_items(
    content: Tag, prefix: str | None, statuses: dict[str, str]
) -> Iterator[_RawItem]:
    """Read the rows of a status table.

    A row holds one or more groups of cells. Each group starts with a status
    icon, then an optional type icon, the name, and optional extra columns.
    """
    section = prefix

    for node in content.find_all(["h2", "tr"]):
        if node.name == "h2":
            section = _text(node) or prefix
            continue
        if node.find("table"):
            continue

        item: _RawItem | None = None
        for cell in node.find_all("td", recursive=False):
            image = cell.find("img")
            src = image.get("src", "") if image else ""
            if status := STATUS_RE.search(src):
                if item and item.name:
                    yield item
                item = _RawItem(section, "", statuses.get(status[1]))
            elif item is None:
                continue
            elif image and not _text(cell):
                if type_match := TYPE_RE.search(src):
                    item.type_id = type_match[1]
                    item.type_name = TYPE_NAMES.get(type_match[1])
            elif text := _text(cell):
                if not item.name:
                    item.name = text
                elif length := LENGTH_RE.fullmatch(text):
                    item.length_km = _to_float(length[1]) or None
                elif text.lower() != "no info":
                    item.condition = text
        if item and item.name:
            yield item


def _classic_header_totals(title: str) -> Totals | None:
    if not (count := COUNT_RE.search(title)):
        return None
    totals = Totals(open=int(count[1]), total=int(count[2]))
    if km := KM_RE.search(title):
        totals.open_km = _to_float(km[1])
        totals.total_km = _to_float(km[2])
    return totals


def _classic_avalanche(content: Tag, source_url: str) -> AvalancheInfo | None:
    cell = content.find("td")
    label = _text(cell) if cell else None
    link = content.find("a", href=True)
    image = content.find("img", src=AVALANCHE_RE)
    degree = _avalanche_degree(image)
    if degree is None and not label:
        return None
    return AvalancheInfo(
        degree=degree,
        label=label or None,
        source_url=urljoin(source_url, link["href"]) if link else None,
    )


def _slf_region(content: Tag) -> str | None:
    """Read the SLF warning region from the link to the regional bulletin."""
    for link in content.find_all("a", href=True):
        url = urlparse(link["href"])
        if url.hostname and url.hostname.endswith("slf.ch"):
            region = (parse_qs(url.query).get("a") or [""])[0]
            if region.isdigit():
                return f"CH-{region}"
    return None


def _classic_snow(content: Tag) -> dict[str, SnowLocation]:
    rows = []
    for row in content.find_all("tr"):
        cells = [_text(cell) for cell in row.find_all("td", recursive=False)]
        if len(cells) >= 4 and cells[0]:
            rows.append(
                (
                    cells[0],
                    _parse_elevation(cells[1]),
                    _to_cm(cells[2]),
                    _to_cm(cells[3]),
                )
            )
    return _snow_locations(rows)


def _classic_weather(content: Tag) -> dict[str, WeatherStation]:
    stations: dict[str, WeatherStation] = {}
    for row in content.find_all("tr"):
        cells = [_text(cell) for cell in row.find_all("td", recursive=False)]
        # The columns vary by resort, so go by the units.
        if len(cells) < 3 or not cells[0] or not any("°" in cell for cell in cells[1:]):
            continue
        if row.find("img", src=FORECAST_ICON_RE) or cells[0].endswith(":"):
            continue
        values = cells[1:]
        _add_station(
            stations,
            cells[0],
            next((e for cell in values if (e := _parse_elevation(cell))), None),
            next((t for cell in values if (t := _temperature(cell)) is not None), None),
            next((cell for cell in values if "km/h" in cell), None),
            next(
                (d for cell in values if (d := _parse_bearing(cell)) is not None), None
            ),
        )
    return stations


def _classic_forecast(content: Tag, source_url: str) -> list[ForecastDay]:
    return [
        _forecast_day(cell, source_url)
        for cell in content.find_all("td")
        if not cell.find("table") and cell.find("img", src=FORECAST_ICON_RE)
    ][:3]


# --- Portal page ----------------------------------------------------------


def _is_listed_by_place(lists: list[tuple[str, Tag]]) -> bool:
    """Return whether the lifts and slopes are under the names of villages."""
    main = {LIFTS, SLOPES}
    if any(_category(_split_title(title)[1]) in main for title, _ in lists):
        return False
    return any(
        (match := TYPE_RE.search(image.get("src", "")))
        and TYPE_CATEGORIES.get(match[1]) in main
        for _, content in lists
        for image in content.select("div.isRec img")
    )


def _portal_block(
    report: _Report, content: Tag, full_title: str, today: date, by_type: bool
) -> None:
    data = report.data
    prefix, title = _split_title(full_title)
    if IGNORED_TITLE_RE.match(title):
        return

    if SNOW_TITLE_RE.match(title) or AVALANCHE_TITLE_RE.match(title):
        _portal_snow(content, title, data)
    elif WEATHER_TITLE_RE.match(title) or prefix == "Weather":
        data.forecast = data.forecast or _portal_forecast(content, data.source_url)
        data.weather.update(_portal_weather(content))
    elif HOURS_TITLE_RE.match(title):
        data.hours_text = _text(content) or None
        data.hours = parse_hours(data.hours_text or "", today)
    elif NEWS_TITLE_RE.match(title):
        data.news = _text(content) or None
    elif by_type and _category(title) == OTHER:
        place = TITLE_COUNT_RE.sub("", full_title)
        groups: dict[str, list[_RawItem | None]] = defaultdict(list)
        for row in _portal_items(content):
            if row is None:
                # It could be anything, so no count is certain.
                for category in KIND:
                    groups[category].append(None)
                continue
            row.section = row.section or place
            groups[TYPE_CATEGORIES.get(row.type_id or "", OTHER)].append(row)
        for category, rows in groups.items():
            report.add_items(category, rows)
    else:
        report.add_items(_category(title), list(_portal_items(content)))


def _portal_status(icon: str, label: str) -> str | None:
    """Return a status if the icon and its label do not contradict each other."""
    by_icon = STATUS_MAP.get(icon)
    by_label = next(
        (status for word, status in STATUS_WORDS.items() if label.startswith(word)),
        None,
    )
    if label.startswith("occupied"):
        return STATUS_CLOSED  # A full car park has the "in preparation" icon.
    if by_icon and by_label and by_icon != by_label:
        return None
    return by_label or by_icon


def _unescape_js(match: re.Match[str]) -> str:
    return {"n": "\n", "r": "\r", "t": "\t"}.get(match[1], match[1])


def _portal_items(content: Tag) -> Iterator[_RawItem | None]:
    """Yield the rows of a status block, and None for one that is unreadable."""
    section: str | None = None

    for node in content.find_all("div", class_=["isH2", "isRec"]):
        if "isH2" in node["class"]:
            section = _text(node) or None
            continue
        text_nodes = node.find_all("div", class_="isTxt")
        icons = [
            image
            for image in node.find_all("img")
            if STATUS_RE.search(image.get("src", ""))
        ]
        if len(text_nodes) != 1 or len(icons) != 1:
            # Two rows ran together, so the status may not be its own.
            yield None
            continue
        text_node = text_nodes[0]
        name = LENGTH_RANGE_RE.sub("", _text(text_node))
        length = None
        if match := LENGTH_RE.search(name):
            length = _to_float(match[1]) or None
            name = name[: match.start()].strip()
        water = None
        if match := TRAILING_TEMPERATURE_RE.search(name):
            water = match[1]
            name = name[: match.start()]
        number = None
        if match := ITEM_NUMBER_RE.match(name):
            number, name = match[1], match[2]
        if not name:
            continue

        item = _RawItem(
            section, name, None, number=number, length_km=length, condition=water
        )
        for image in node.find_all("img"):
            src = image.get("src", "")
            label = _clean(image.get("title") or image.get("alt") or "")
            if "isIcoR" in (image.get("class") or []):
                if label and label != "Remarks":
                    item.features += (label.lower(),)
            elif status := STATUS_RE.search(src):
                item.status = _portal_status(status[1], label.lower())
                if label.lower() not in PLAIN_STATUS_TEXTS:
                    item.detail = label
            elif type_match := TYPE_RE.search(src):
                item.type_id = type_match[1]
                item.type_name = label or TYPE_NAMES.get(type_match[1])
        yield item


def _portal_rows(content: Tag) -> Iterator[tuple[str, dict[str, str]]]:
    """Yield the name and the labelled values of each row of a portal table."""
    name: str | None = None
    values: dict[str, str] = {}

    for node in content.find_all("div", class_="isM"):
        if "isM1" in node["class"]:
            if name:
                yield name, values
            name, values = _text(node), {}
        elif label_node := node.find("div", class_="isM0"):
            label = _text(label_node)
            value = _text(node).removeprefix(label).strip()
            values[label.rstrip(": ").lower()] = value
    if name:
        yield name, values


def _portal_snow(content: Tag, title: str, data: InfoSnowData) -> None:
    rows = []
    dates = []
    for name, values in _portal_rows(content):
        rows.append(
            (
                TRAILING_DEPTH_RE.sub("", TRAILING_ELEVATION_RE.sub("", name)),
                _parse_elevation(name),
                _to_cm(values.get("snow height", "")),
                _to_cm(values.get("fresh snow", "")),
            )
        )
        if snowfall := _parse_date(values.get("last snowfall", "")):
            dates.append(snowfall)
    data.snow.update(_snow_locations(rows))
    if dates:
        data.last_snowfall = max(dates)

    image = content.find("img", src=AVALANCHE_RE)
    label = content.find("div", class_="isLx")
    if image or (label and AVALANCHE_TITLE_RE.search(title)):
        data.avalanche = AvalancheInfo(
            degree=_avalanche_degree(image),
            label=_text(label) or None if label else None,
        )


def _portal_weather(content: Tag) -> dict[str, WeatherStation]:
    stations: dict[str, WeatherStation] = {}
    for name, values in _portal_rows(content):
        _add_station(
            stations,
            TRAILING_ELEVATION_RE.sub("", name),
            _parse_elevation(name),
            _temperature(values.get("temperature", "")),
            values.get("windforce"),
            _parse_bearing(values.get("winddirection", "")),
        )
    return stations


def _portal_forecast(content: Tag, source_url: str) -> list[ForecastDay]:
    return [
        _forecast_day(node, source_url)
        for node in content.find_all("div", class_="isW")
        if node.find("img", src=FORECAST_ICON_RE)
    ][:3] or [
        _srf_forecast_day(picture, source_url)
        for picture in content.find_all("div", class_="isSRFIcoBox")
    ][:3]


def _srf_forecast_day(picture: Tag, source_url: str) -> ForecastDay:
    """Read a day of the SRF Meteo forecast, which has a table and no words."""
    image = picture.find("img", src=FORECAST_ICON_RE)
    table = picture.find_next_sibling("div")
    low, high = (
        _temperature(_text(label.parent.find_next_sibling("div")))
        if table and (label := table.find(string=re.compile(rf"{name}\. temp")))
        else None
        for name in ("Min", "Max")
    )
    return ForecastDay(
        condition=_forecast_condition(image["src"]) if image else None,
        text=None,
        temperature=high,
        temperature_low=low,
        icon_url=urljoin(source_url, image["src"]) if image else None,
    )


# --- Shared ---------------------------------------------------------------


def _split_title(title: str) -> tuple[str | None, str]:
    """Split "Leysin: Lifts (7 from 13)" into the area and a title to match."""
    plain = TITLE_COUNT_RE.sub("", title)
    prefix, separator, rest = plain.partition(":")
    if separator and rest.strip():
        return prefix.strip(), _ascii(rest).lower().strip()
    return None, _ascii(plain).lower().strip(" :")


def _category(title: str) -> str:
    for category, pattern in CATEGORY_PATTERNS:
        if pattern.match(title):
            return category
    return OTHER


def _assign_keys(
    category: str, raw_items: list[_RawItem], slots: Slots
) -> dict[str, StatusItem]:
    """Give every item a key that keeps standing for the same item.

    Resorts reuse names, such as a blue, a red and a black "Lacs". Those are
    numbered in page order when they are first seen. ``slots`` remembers the type
    behind each number, so a row that moves or drops out does not shift the rest.
    """
    kind = KIND[category]
    groups: dict[str, list[_RawItem]] = defaultdict(list)
    for raw in raw_items:
        # Sledge runs never carried their section in the key.
        section = kind if category == SLEDGES else raw.section or kind
        groups[f"{kind}_{slugify(section)}_{slugify(raw.name)}"].append(raw)

    items: dict[str, StatusItem] = {}
    for base, group in groups.items():
        types = slots.setdefault(base, [])
        for index, raw in _assign_slots(group, types):
            key = base if index == 0 else f"{base}_{index + 1}"
            while key in items:
                key = f"{key}_x"
            name = raw.name
            if len(types) > 1 and len(set(types)) == len(types) and raw.type_name:
                name = f"{name} ({raw.type_name.removeprefix('Slope - ')})"
            elif index > 0:
                name = f"{name} ({index + 1})"
            items[key] = StatusItem(
                key=key,
                section=raw.section,
                name=name,
                raw_name=raw.name,
                status=raw.status,
                type_id=raw.type_id,
                type_name=raw.type_name,
                number=raw.number,
                length_km=raw.length_km,
                condition=raw.condition,
                detail=raw.detail,
                features=raw.features,
            )
    return items


def _assign_slots(
    group: list[_RawItem], types: list[str | None]
) -> list[tuple[int, _RawItem]]:
    """Match items with the same name to their numbers, and add new numbers."""
    if len(group) == 1 and len(types) <= 1:
        # The name is enough, so a slope may change its colour.
        types[:] = [group[0].type_id]
        return [(0, group[0])]

    assigned: list[tuple[int, _RawItem]] = []
    for type_id in dict.fromkeys(raw.type_id for raw in group):
        same_type = [raw for raw in group if raw.type_id == type_id]
        numbers = [index for index, known in enumerate(types) if known == type_id]
        if len(same_type) < len(numbers):
            # One of several look-alikes is missing, and nothing says which one.
            # No status is better than the status of another lift.
            continue
        while len(numbers) < len(same_type):
            types.append(type_id)
            numbers.append(len(types) - 1)
        assigned.extend(zip(numbers, same_type, strict=True))
    return assigned


def _totals(items: dict[str, StatusItem], headers: list[Totals | None]) -> Totals:
    """Use the counts the resort publishes, or count the items without them."""
    published = [header for header in headers if header is not None]
    if (
        published
        and len(published) == len(headers)
        and sum(header.total for header in published) >= len(items)
    ):
        totals = Totals(
            open=sum(header.open for header in published),
            total=sum(header.total for header in published),
        )
        if all(header.total_km is not None for header in published):
            totals.open_km = sum(header.open_km or 0 for header in published)
            totals.total_km = sum(header.total_km or 0 for header in published)
        listed = sum(item.status == STATUS_OPEN for item in items.values())
        if totals.total == len(items) and totals.open != listed:
            # Everything is listed, yet the header says otherwise.
            totals.open = totals.open_km = None
        return totals

    open_items = [item for item in items.values() if item.status == STATUS_OPEN]
    totals = Totals(open=len(open_items), total=len(items))
    # A partial sum would look like a real one, so every length must be known.
    if items and all(item.length_km is not None for item in items.values()):
        totals.open_km = round(
            sum((item.length_km or 0 for item in open_items), 0.0), 1
        )
        totals.total_km = round(
            sum((item.length_km or 0 for item in items.values()), 0.0), 1
        )
    return totals


def _snow_locations(
    rows: list[tuple[str, int | None, int | None, int | None]],
) -> dict[str, SnowLocation]:
    locations: dict[str, SnowLocation] = {}
    for raw_name, elevation, height, fresh in rows:
        key, name = unique(f"snow_snow_{slugify(raw_name)}", raw_name, locations)
        locations[key] = SnowLocation(key, name, raw_name, elevation, height, fresh)
    return locations


def _add_station(
    stations: dict[str, WeatherStation],
    raw_name: str,
    elevation: int | None,
    temperature: float | None,
    wind_text: str | None,
    wind_direction: float | None,
) -> None:
    wind = NUMBER_RE.search(wind_text or "")
    if temperature is None and wind is None:
        return
    key, name = unique(f"weather_{slugify(raw_name)}", raw_name, stations)
    stations[key] = WeatherStation(
        key=key,
        name=name,
        elevation_m=elevation,
        temperature=temperature,
        wind_speed=_to_float(wind[0]) if wind else None,
        wind_direction=wind_direction,
    )


def unique(base: str, name: str, taken: dict[str, object]) -> tuple[str, str]:
    """Return a key and a name that are not taken, numbered if need be."""
    if base not in taken:
        return base, name
    number = 2
    while f"{base}_{number}" in taken:
        number += 1
    return f"{base}_{number}", f"{name} ({number})"


def _forecast_day(node: Tag, source_url: str) -> ForecastDay:
    lines = [_text(child) for child in node.find_all("div", recursive=False)]
    detail = lines[-1] if lines else ""
    temperatures = [_signed(match) for match in TEMPERATURE_RE.findall(detail)]
    text = re.sub(r"(?:M(?:in|ax)\.\s*)?" + TEMPERATURE_RE.pattern, "", detail)
    text = re.sub(r"°\s*C", "", text).strip(" /,")
    image = node.find("img", src=FORECAST_ICON_RE)
    return ForecastDay(
        condition=_forecast_condition(image["src"]) if image else None,
        text=text if text and text.lower() != "no info" else None,
        temperature=max(temperatures) if temperatures else None,
        temperature_low=min(temperatures) if len(temperatures) > 1 else None,
        icon_url=urljoin(source_url, image["src"]) if image else None,
    )


def _forecast_condition(source: str) -> str | None:
    """Return what a weather picture shows, or None if it is not a known one."""
    if (match := FORECAST_CONDITION_RE.search(source)) is None:
        return None
    if match[1] == "2":
        conditions = _CONDITIONS_INFOSNOW
    elif match[1] == "mn/d":
        conditions = _CONDITIONS_METEONEWS
    else:
        conditions = _CONDITIONS_SRF
    return conditions.get(int(match[3]))


def _avalanche_degree(image: Tag | None) -> int | None:
    match = AVALANCHE_RE.search(image.get("src", "")) if image else None
    degree = int(match[1]) if match else 0
    return degree if 1 <= degree <= 5 else None


def _weekdays(text: str) -> set[int]:
    days: set[int] = set()
    for part in text.split(","):
        ends = [DAYS.index(day.strip()) for day in part.split("-")]
        first, last = ends[0], ends[-1]
        if first <= last:
            days.update(range(first, last + 1))
        else:
            days.update(range(first, 7), range(last + 1))
    return days


def _parse_bearing(text: str) -> float | None:
    """Turn "South-West", "Nord" or "NNE" into degrees."""
    plain = _ascii(text).lower().strip()
    if not plain:
        return None
    letters = re.sub(r"[^a-z]", "", plain)
    if letters.upper() in _BEARINGS:
        return _BEARINGS[letters.upper()]
    if _COMPASS_WORD_RE.sub("", letters):
        return None
    points = "".join(_COMPASS[word] for word in _COMPASS_WORD_RE.findall(letters))
    return _BEARINGS.get(points)


def _parse_date(text: str) -> date | None:
    if match := DATE_RE.search(text):
        try:
            return date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            return None
    return None


def _parse_date_time(text: str) -> datetime | None:
    """Parse a Swiss local time."""
    if match := DATE_TIME_RE.search(text):
        day, month, year, hour, minute = map(int, match.groups())
        try:
            return datetime(
                year, month, day, hour, minute, tzinfo=ZoneInfo(SOURCE_TIME_ZONE)
            )
        except ValueError:
            return None
    return None


def _parse_elevation(text: str) -> int | None:
    match = ELEVATION_RE.search(text.replace("'", "").replace("’", ""))
    return int(match[1]) if match else None


def _to_cm(text: str) -> int | None:
    """Read a snow depth, and reject anything that cannot be one."""
    if not (match := NUMBER_RE.search(text)):
        return None
    value = round(_to_float(match[0]))
    return value if 0 <= value <= 1500 else None


def _temperature(text: str) -> float | None:
    if not (match := TEMPERATURE_RE.search(text)):
        return None
    value = _signed(match[1])
    return value if -60 <= value <= 50 else None


def _signed(text: str) -> float:
    return _to_float(re.sub(r"\s+", "", text).replace("−", "-").replace("–", "-"))


def _to_float(text: str) -> float:
    return float(text.replace(",", "."))


def _text(node: Tag) -> str:
    return _clean(node.get_text(" ", strip=True))


def _clean(value: str) -> str:
    # The pages contain invisible zero-width characters.
    value = re.sub("[\u200b\ufeff]", "", value.replace("\xa0", " "))
    return WHITESPACE_RE.sub(" ", value).strip()


def _ascii(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return normalized.encode("ascii", "ignore").decode("ascii")


def slugify(value: str) -> str:
    """Return a name in the form that keys are made of."""
    return re.sub(r"[^a-z0-9]+", "_", _ascii(value).lower()).strip("_") or "item"
