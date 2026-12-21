"""Where the owner is, for prayer times (roadmap 10; owner approved 2026-12-21).

In order: Windows' own location service (the laptop has no GPS; Windows uses nearby Wi-Fi; EVI
itself sends nothing anywhere), then the last place EVI knew (data/location.json), then a city the
owner names ("I am in Medina"). Online (ipapi.co, the approximate city of this internet
connection) only when the owner asks for it in words ("find my location online").
Positions are kept rounded to 0.01 degree (about 1 km: prayer times move by under a minute).
data/ is git-ignored: the location never goes to GitHub, the model or anything else.
"""
import json
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCATION_FILE = ROOT / "data" / "location.json"
ONLINE_SERVICE = "https://ipapi.co/json/"

# Windows' location service through .NET (System.Device), which every Windows PowerShell has.
# Measured on the owner's laptop 2026-12-21: 3.9 s including PowerShell's start, about 120 m.
WINDOWS_SCRIPT = r"""
Add-Type -AssemblyName System.Device
$w = New-Object System.Device.Location.GeoCoordinateWatcher
if (-not $w.TryStart($false, [TimeSpan]::FromSeconds(15))) { 'none'; exit }
$end = (Get-Date).AddSeconds(15)
while ($w.Position.Location.IsUnknown -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 200 }
$l = $w.Position.Location
if ($l.IsUnknown) { 'none' } else {
  [string]::Format([Globalization.CultureInfo]::InvariantCulture, '{0} {1} {2}',
                   $l.Latitude, $l.Longitude, $l.HorizontalAccuracy) }
$w.Stop()
"""


@dataclass
class Place:
    lat: float
    lng: float
    city: str = ""
    country: str = ""            # ISO code, picks the calculation method
    source: str = ""             # "windows", "online", "named", "saved"
    at: float = 0.0              # when it was found (seconds since 1970)
    km_to_city: float = 0.0      # how far the position is from the named city

    def rounded(self) -> "Place":
        return Place(round(self.lat, 2), round(self.lng, 2), self.city, self.country,
                     self.source, self.at, round(self.km_to_city))

    def spoken(self) -> str:
        return self.city or f"{self.lat:.2f}, {self.lng:.2f}"


def windows_position(run=subprocess.run, timeout: float = 40) -> tuple[float, float, float] | None:
    """(latitude, longitude, accuracy in metres) from Windows, or None (switched off, no
    answer, or not Windows)."""
    try:
        out = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SCRIPT],
                  capture_output=True, text=True, timeout=timeout,
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    parts = (out.stdout or "").strip().split()
    if len(parts) != 3:
        return None
    try:
        lat, lng, accuracy = map(float, parts)
    except ValueError:
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return lat, lng, accuracy


def online_place(client) -> Place | None:
    """The approximate place of this internet connection (ipapi.co). Only when the owner
    asked in words. None if the service does not answer."""
    try:
        r = client.get(ONLINE_SERVICE)
        data = r.json() if r.status_code == 200 else {}
        lat, lng = float(data["latitude"]), float(data["longitude"])
    except Exception:
        return None
    return Place(lat, lng, str(data.get("city") or ""), str(data.get("country_code") or ""),
                 "online", time.time()).rounded()


def save(place: Place, path: Path = LOCATION_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(place.rounded()), indent=1), encoding="utf-8")


def load(path: Path = LOCATION_FILE) -> Place | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Place(**{k: data[k] for k in Place.__dataclass_fields__ if k in data})
    except (OSError, ValueError, TypeError, KeyError):
        return None
