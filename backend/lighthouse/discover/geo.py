"""Distance between two places, for "within 200 miles of Austin".

The filter bar has a state box, which is not the question someone targeting
Austin actually asks -- Round Rock and San Antonio are the same search, and
Houston is four hours away in the same state.

A static table, no API and no new dependency. Coordinates are city centres to
about a mile, which is far finer than a filter measured in tens of miles needs,
and the table only holds places that appear in job postings. Anything not in it
does not resolve, and a posting whose location cannot be resolved is *not*
matched -- the radius is a claim about distance, and guessing one would put a
job in the list on the strength of a name nobody checked. The count of what was
matched is reported so the operator can see the filter's reach rather than
trust it.

Multi-word states are keyed by their postal code, which is what postings use.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

Coord = tuple[float, float]

# (city, state-or-country-code) -> (latitude, longitude).
CITIES: dict[tuple[str, str], Coord] = {
    # Texas
    ("austin", "tx"): (30.27, -97.74),
    ("round rock", "tx"): (30.51, -97.68),
    ("san antonio", "tx"): (29.42, -98.49),
    ("houston", "tx"): (29.76, -95.37),
    ("dallas", "tx"): (32.78, -96.80),
    ("fort worth", "tx"): (32.76, -97.33),
    ("plano", "tx"): (33.02, -96.70),
    ("irving", "tx"): (32.81, -96.95),
    ("richardson", "tx"): (32.95, -96.73),
    ("el paso", "tx"): (31.76, -106.49),
    # Bay Area
    ("san francisco", "ca"): (37.77, -122.42),
    ("south san francisco", "ca"): (37.65, -122.42),
    ("oakland", "ca"): (37.80, -122.27),
    ("berkeley", "ca"): (37.87, -122.27),
    ("san jose", "ca"): (37.34, -121.89),
    ("palo alto", "ca"): (37.44, -122.14),
    ("mountain view", "ca"): (37.39, -122.08),
    ("sunnyvale", "ca"): (37.37, -122.04),
    ("santa clara", "ca"): (37.35, -121.95),
    ("cupertino", "ca"): (37.32, -122.03),
    ("menlo park", "ca"): (37.45, -122.18),
    ("redwood city", "ca"): (37.49, -122.23),
    ("foster city", "ca"): (37.56, -122.27),
    ("san mateo", "ca"): (37.56, -122.32),
    ("fremont", "ca"): (37.55, -121.99),
    ("milpitas", "ca"): (37.43, -121.90),
    ("pleasanton", "ca"): (37.66, -121.88),
    ("emeryville", "ca"): (37.83, -122.29),
    ("sacramento", "ca"): (38.58, -121.49),
    # Southern California
    ("los angeles", "ca"): (34.05, -118.24),
    ("hawthorne", "ca"): (33.92, -118.35),
    ("el segundo", "ca"): (33.92, -118.42),
    ("santa monica", "ca"): (34.02, -118.49),
    ("pasadena", "ca"): (34.15, -118.14),
    ("irvine", "ca"): (33.68, -117.83),
    ("san diego", "ca"): (32.72, -117.16),
    ("carlsbad", "ca"): (33.16, -117.35),
    ("long beach", "ca"): (33.77, -118.19),
    # Pacific Northwest
    ("seattle", "wa"): (47.61, -122.33),
    ("bellevue", "wa"): (47.61, -122.20),
    ("redmond", "wa"): (47.67, -122.12),
    ("kirkland", "wa"): (47.68, -122.21),
    ("tacoma", "wa"): (47.25, -122.44),
    ("spokane", "wa"): (47.66, -117.43),
    ("portland", "or"): (45.52, -122.68),
    ("hillsboro", "or"): (45.52, -122.99),
    ("beaverton", "or"): (45.49, -122.80),
    ("boise", "id"): (43.62, -116.20),
    # Mountain and southwest
    ("denver", "co"): (39.74, -104.99),
    ("boulder", "co"): (40.01, -105.27),
    ("colorado springs", "co"): (38.83, -104.82),
    ("salt lake city", "ut"): (40.76, -111.89),
    ("phoenix", "az"): (33.45, -112.07),
    ("tempe", "az"): (33.43, -111.94),
    ("chandler", "az"): (33.31, -111.84),
    ("tucson", "az"): (32.22, -110.97),
    ("albuquerque", "nm"): (35.08, -106.65),
    ("las vegas", "nv"): (36.17, -115.14),
    ("reno", "nv"): (39.53, -119.81),
    # Midwest
    ("chicago", "il"): (41.88, -87.63),
    ("evanston", "il"): (42.05, -87.69),
    ("naperville", "il"): (41.79, -88.15),
    ("urbana", "il"): (40.11, -88.21),
    ("champaign", "il"): (40.12, -88.24),
    ("milwaukee", "wi"): (43.04, -87.91),
    ("madison", "wi"): (43.07, -89.40),
    ("minneapolis", "mn"): (44.98, -93.27),
    ("saint paul", "mn"): (44.95, -93.09),
    ("rochester", "mn"): (44.02, -92.47),
    ("detroit", "mi"): (42.33, -83.05),
    ("ann arbor", "mi"): (42.28, -83.74),
    ("columbus", "oh"): (39.96, -83.00),
    ("cleveland", "oh"): (41.50, -81.69),
    ("cincinnati", "oh"): (39.10, -84.51),
    ("indianapolis", "in"): (39.77, -86.16),
    ("west lafayette", "in"): (40.43, -86.91),
    ("saint louis", "mo"): (38.63, -90.20),
    ("kansas city", "mo"): (39.10, -94.58),
    ("omaha", "ne"): (41.26, -95.93),
    ("des moines", "ia"): (41.59, -93.62),
    ("iowa city", "ia"): (41.66, -91.53),
    ("pittsburgh", "pa"): (40.44, -80.00),
    ("philadelphia", "pa"): (39.95, -75.17),
    ("state college", "pa"): (40.79, -77.86),
    # Northeast
    ("new york", "ny"): (40.71, -74.01),
    ("brooklyn", "ny"): (40.68, -73.94),
    ("jersey city", "nj"): (40.73, -74.07),
    ("newark", "nj"): (40.74, -74.17),
    ("hoboken", "nj"): (40.74, -74.03),
    ("princeton", "nj"): (40.35, -74.66),
    ("stamford", "ct"): (41.05, -73.54),
    ("hartford", "ct"): (41.76, -72.67),
    ("new haven", "ct"): (41.31, -72.93),
    ("boston", "ma"): (42.36, -71.06),
    ("cambridge", "ma"): (42.37, -71.11),
    ("somerville", "ma"): (42.39, -71.10),
    ("waltham", "ma"): (42.38, -71.24),
    ("burlington", "ma"): (42.50, -71.20),
    ("needham", "ma"): (42.28, -71.24),
    ("providence", "ri"): (41.82, -71.41),
    ("portsmouth", "nh"): (43.07, -70.76),
    ("albany", "ny"): (42.65, -73.76),
    ("rochester", "ny"): (43.16, -77.61),
    ("buffalo", "ny"): (42.89, -78.88),
    ("ithaca", "ny"): (42.44, -76.50),
    # Mid-Atlantic and south
    ("washington", "dc"): (38.90, -77.04),
    ("arlington", "va"): (38.88, -77.10),
    ("alexandria", "va"): (38.80, -77.05),
    ("reston", "va"): (38.96, -77.34),
    ("herndon", "va"): (38.97, -77.39),
    ("mclean", "va"): (38.93, -77.18),
    ("chantilly", "va"): (38.89, -77.43),
    ("richmond", "va"): (37.54, -77.44),
    ("baltimore", "md"): (39.29, -76.61),
    ("bethesda", "md"): (38.98, -77.10),
    ("columbia", "md"): (39.20, -76.86),
    ("wilmington", "de"): (39.74, -75.55),
    ("raleigh", "nc"): (35.78, -78.64),
    ("durham", "nc"): (35.99, -78.90),
    ("chapel hill", "nc"): (35.91, -79.06),
    ("charlotte", "nc"): (35.23, -80.84),
    ("atlanta", "ga"): (33.75, -84.39),
    ("savannah", "ga"): (32.08, -81.09),
    ("charleston", "sc"): (32.78, -79.93),
    ("greenville", "sc"): (34.85, -82.39),
    ("nashville", "tn"): (36.16, -86.78),
    ("knoxville", "tn"): (35.96, -83.92),
    ("memphis", "tn"): (35.15, -90.05),
    ("huntsville", "al"): (34.73, -86.59),
    ("birmingham", "al"): (33.52, -86.80),
    ("louisville", "ky"): (38.25, -85.76),
    ("lexington", "ky"): (38.04, -84.50),
    ("new orleans", "la"): (29.95, -90.07),
    ("oklahoma city", "ok"): (35.47, -97.52),
    ("miami", "fl"): (25.76, -80.19),
    ("fort lauderdale", "fl"): (26.12, -80.14),
    ("orlando", "fl"): (28.54, -81.38),
    ("tampa", "fl"): (27.95, -82.46),
    ("jacksonville", "fl"): (30.33, -81.66),
    ("gainesville", "fl"): (29.65, -82.32),
    # Namesakes, held so the bare name refuses to resolve rather than guessing
    # the famous one. None of these appear bare in the posting table, so this
    # costs nothing real and removes a guess.
    ("portland", "me"): (43.66, -70.26),
    ("columbus", "ga"): (32.46, -84.99),
    ("kansas city", "ks"): (39.11, -94.63),
    ("springfield", "ma"): (42.10, -72.59),
    ("springfield", "mo"): (37.21, -93.29),
    # Outside the contiguous states
    ("honolulu", "hi"): (21.31, -157.86),
    ("anchorage", "ak"): (61.22, -149.90),
    # A few non-US metros that appear in these feeds, so "London, UK" is not
    # silently treated as London, Ontario.
    ("london", "uk"): (51.51, -0.13),
    ("dublin", "ie"): (53.35, -6.26),
    ("berlin", "de"): (52.52, 13.41),
    ("amsterdam", "nl"): (52.37, 4.90),
    ("zurich", "ch"): (47.38, 8.54),
    ("paris", "fr"): (48.86, 2.35),
    ("toronto", "on"): (43.65, -79.38),
    ("vancouver", "bc"): (49.28, -123.12),
    ("montreal", "qc"): (45.50, -73.57),
    ("waterloo", "on"): (43.46, -80.52),
    ("singapore", "sg"): (1.35, 103.82),
    ("tokyo", "jp"): (35.68, 139.69),
    ("sydney", "au"): (-33.87, 151.21),
    ("bangalore", "in"): (12.97, 77.59),
    ("hyderabad", "in"): (17.39, 78.49),
    ("tel aviv", "il"): (32.08, 34.78),
}

# Bare city names, only where one city in the table owns the name. "Portland"
# and "Columbus" and "Rochester" are deliberately absent: guessing which one a
# posting meant is how a job in Maine turns up in a Texas radius.
_BY_NAME: dict[str, list[Coord]] = {}
for (_city, _state), _coord in CITIES.items():
    _BY_NAME.setdefault(_city, []).append(_coord)
UNAMBIGUOUS: dict[str, Coord] = {
    city: coords[0] for city, coords in _BY_NAME.items() if len(coords) == 1
}

_NOT_A_PLACE = {"remote", "united states", "usa", "us", "anywhere", "multiple locations"}

# Regions that say which country, not which state. A label carrying only these
# still allows the bare-name fallback; a label naming a real state does not.
_COUNTRY_ONLY = {"usa", "us", "u.s.", "u.s.a.", "united states", "america"}

# Postings write either form.
_STATE_NAMES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca",
    "colorado": "co", "connecticut": "ct", "delaware": "de", "florida": "fl", "georgia": "ga",
    "hawaii": "hi", "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia",
    "kansas": "ks", "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md",
    "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms",
    "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv",
    "new hampshire": "nh", "new jersey": "nj", "new mexico": "nm", "new york": "ny",
    "north carolina": "nc", "north dakota": "nd", "ohio": "oh", "oklahoma": "ok",
    "oregon": "or", "pennsylvania": "pa", "rhode island": "ri", "south carolina": "sc",
    "south dakota": "sd", "tennessee": "tn", "texas": "tx", "utah": "ut", "vermont": "vt",
    "virginia": "va", "washington": "wa", "west virginia": "wv", "wisconsin": "wi",
    "wyoming": "wy", "district of columbia": "dc",
    "ontario": "on", "british columbia": "bc", "quebec": "qc",
    "united kingdom": "uk", "england": "uk", "ireland": "ie", "germany": "de",
    "netherlands": "nl", "switzerland": "ch", "france": "fr", "canada": "ca-country",
    "singapore": "sg", "japan": "jp", "australia": "au", "india": "in-country", "israel": "il",
}
_CLEAN = re.compile(r"\s+")

EARTH_MILES = 3958.8


def resolve(label: str | None) -> Coord | None:
    """Coordinates for a posting's location label, or None if unknown.

    Accepts "Austin, TX", "Austin, TX, USA" and a bare "Austin". Returns None
    for "Remote", "United States" and anything the table does not hold --
    unknown is a real answer here, and the caller must not match on it.
    """
    if not label:
        return None
    text = _CLEAN.sub(" ", label).strip().lower().rstrip(".")
    if not text or text in _NOT_A_PLACE:
        return None

    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return None
    city = parts[0]

    regions = []
    for raw in parts[1:]:
        # "NJ (multiple US)" and "OH + 1 more" are one region with noise on it.
        cleaned = raw.split("(")[0].split("+")[0].strip().rstrip(".")
        if cleaned:
            regions.append(_STATE_NAMES.get(cleaned, cleaned))

    for region in regions:
        hit = CITIES.get((city, region))
        if hit:
            return hit

    # A stated region that is not a match is a different place, not a hint to
    # guess: "Austin, MN" and "Berkeley, MO" both matched their famous namesakes
    # until this stopped falling through. Only a country-level region, or none
    # at all, allows the bare-name fallback.
    if regions and not all(r in _COUNTRY_ONLY for r in regions):
        return None
    return UNAMBIGUOUS.get(city)


def miles_between(a: Coord, b: Coord) -> float:
    """Great-circle distance. Good to a mile or two at these ranges."""
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_MILES * math.asin(math.sqrt(h))


def labels_within(origin: str, miles: float, labels: Iterable[str]) -> list[str]:
    """Which of ``labels`` name a place within ``miles`` of ``origin``.

    Labels that do not resolve are left out rather than assumed near or far.
    """
    centre = resolve(origin)
    if centre is None:
        return []
    near = []
    for label in labels:
        coord = resolve(label)
        if coord is not None and miles_between(centre, coord) <= miles:
            near.append(label)
    return near
