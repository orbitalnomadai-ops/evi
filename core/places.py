"""World cities, offline: the nearest city to a position, and a city by name (roadmap 10).

    python -m core.places import      # download GeoNames' cities of 15,000+ people (3.4 MB, once)
    python -m core.places find Medina

Source: GeoNames (geonames.org), cities15000, licence CC-BY 4.0. Kept in data/places/ (git-ignored).
Only the columns EVI needs are kept: name, other names, position, country, population.
"""
import io
import math
import sys
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.language import fold

ROOT = Path(__file__).resolve().parents[1]
PLACES_FILE = ROOT / "data" / "places" / "cities.tsv"
SOURCE = "https://download.geonames.org/export/dump/cities15000.zip"
NEAR_KM = 60                     # farther than this from every city: "near <city>"


@dataclass(frozen=True)
class City:
    name: str
    lat: float
    lng: float
    country: str                 # ISO code, e.g. "TR"
    population: int
    names: tuple = ()            # folded names it is known by, the main name first


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, a)))


def parse_line(line: str) -> City | None:
    """One GeoNames row (tab separated) or one row of our own file."""
    f = line.rstrip("\n").split("\t")
    if len(f) >= 15:                                       # GeoNames' own format
        name, ascii_name, alternates = f[1], f[2], f[3]
        lat, lng, country, population = f[4], f[5], f[8], f[14]
    elif len(f) == 6:                                      # ours
        name, alternates, lat, lng, country, population = f
        ascii_name = ""
    else:
        return None
    names = []
    for n in [name, ascii_name] + alternates.split(","):
        key = fold(n).strip()
        if key and key not in names and len(key) <= 40:
            names.append(key)
    try:
        return City(name, float(lat), float(lng), country, int(population or 0), tuple(names))
    except ValueError:
        return None


def import_cities(client=None, target: Path = PLACES_FILE) -> int:
    import httpx
    client = client or httpx.Client(timeout=120, follow_redirects=True)
    r = client.get(SOURCE)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        text = z.read("cities15000.txt").decode("utf-8")
    rows = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 15:
            continue
        rows.append("\t".join([f[1], ",".join([f[2]] + f[3].split(",")), f[4], f[5], f[8], f[14]]))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return len(rows)


@lru_cache(maxsize=1)
def load_cities(path: Path = PLACES_FILE) -> tuple[City, ...]:
    if not path.exists():
        return ()
    cities = (parse_line(line) for line in path.read_text(encoding="utf-8").splitlines())
    return tuple(c for c in cities if c is not None)


def nearest(lat: float, lng: float, cities=None) -> tuple[City | None, float]:
    """(the nearest city, its distance in km); (None, inf) without the city list."""
    best, best_km = None, math.inf
    for c in cities if cities is not None else load_cities():
        if abs(c.lat - lat) > 3:                           # quick skip: far north or south
            continue
        km = distance_km(lat, lng, c.lat, c.lng)
        if km < best_km:
            best, best_km = c, km
    return best, best_km


AREA_KM = 15                     # within this, the largest city names the place (not a district)


def place_name(lat: float, lng: float, cities=None) -> tuple[City | None, float]:
    """The city to name for a position: the most populous within 15 km, else the nearest.
    (Istanbul rather than Uskudar, Paris rather than Pantin.) Returns (city, km to it)."""
    cities = cities if cities is not None else load_cities()
    close = [(c, distance_km(lat, lng, c.lat, c.lng)) for c in cities
             if abs(c.lat - lat) < 0.3 and abs(c.lng - lng) < 0.5]
    close = [(c, km) for c, km in close if km <= AREA_KM]
    if close:
        return max(close, key=lambda ck: ck[0].population)
    return nearest(lat, lng, cities)


def find(name: str, cities=None) -> City | None:
    """A city by any of its names ("Medina", "Al Madinah", "Médine"); the most populous wins."""
    key = fold(name).strip()
    if not key:
        return None
    hits = [c for c in (cities if cities is not None else load_cities()) if key in c.names]
    return max(hits, key=lambda c: c.population) if hits else None


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(sys.argv) > 1 and sys.argv[1] == "import":
        print(f"Downloading {SOURCE} (about 3.4 MB, GeoNames, CC-BY 4.0) ...")
        print(f"Saved {import_cities()} cities to {PLACES_FILE.relative_to(ROOT)}")
    elif len(sys.argv) > 2 and sys.argv[1] == "find":
        city = find(" ".join(sys.argv[2:]))
        print(city if city else "not found")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
