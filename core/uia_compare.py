"""Compare two ways of finding buttons inside apps (roadmap 19, step 2b; read-only, presses nothing).

    python -m core.uia_compare [--runs 5]

For every allowed app that is open (open Calculator, Notepad or File Explorer first), each library
lists the buttons, menu items and tabs in its window. Printed per library: how long the first and
the later searches take, how many controls it found, and a few names. Both read Windows' own
accessibility interface (UI Automation); they differ in speed, size and how they are written.
    pywinauto 0.6.9      (BSD-3)      larger, popular, also drives old Win32 apps
    uiautomation 2.0.29  (Apache-2.0) one file, a thin layer over UI Automation
"""
import argparse
import statistics
import time

from core.config import load_config
from core.desktop import WindowsDesktop, app_matches, find_windows

PRESSABLE = {"Button", "MenuItem", "TabItem", "SplitButton", "CheckBox", "RadioButton",
             "Hyperlink", "ListItem"}
MAX_DEPTH = 12


def with_pywinauto(handle: int) -> list[tuple[str, str]]:
    from pywinauto import Desktop
    window = Desktop(backend="uia").window(handle=handle).wrapper_object()
    found = []
    for c in window.descendants():
        kind = c.element_info.control_type
        if kind in PRESSABLE and c.element_info.name:
            found.append((kind, c.element_info.name))
    return found


def with_uiautomation(handle: int) -> list[tuple[str, str]]:
    import uiautomation as auto
    window = auto.ControlFromHandle(handle)
    found = []
    for c, _depth in auto.WalkControl(window, maxDepth=MAX_DEPTH):
        kind = c.ControlTypeName.removesuffix("Control")
        if kind in PRESSABLE and c.Name:
            found.append((kind, c.Name))
    return found


def measure(name, finder, handle, runs):
    times, found = [], []
    for _ in range(runs):
        t0 = time.perf_counter()
        found = finder(handle)
        times.append(time.perf_counter() - t0)
    later = statistics.median(times[1:]) if len(times) > 1 else times[0]
    print(f"  {name:13} first {times[0]:.2f} s, then median {later:.2f} s, "
          f"{len(found)} controls: {', '.join(n for _, n in found[:8])}")
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=5)
    args = ap.parse_args()
    t0 = time.perf_counter()
    import pywinauto  # noqa: F401
    t1 = time.perf_counter()
    import uiautomation  # noqa: F401
    t2 = time.perf_counter()
    print(f"import: pywinauto {t1 - t0:.2f} s, uiautomation {t2 - t1:.2f} s")
    windows = WindowsDesktop().windows()
    for app, match in app_matches(load_config().get("tools", {})).items():
        hits = find_windows(windows, match)
        if not hits:
            print(f"{app}: not open, skipped")
            continue
        print(f"{app}: '{hits[0].title}'")
        a = measure("pywinauto", with_pywinauto, hits[0].handle, args.runs)
        b = measure("uiautomation", with_uiautomation, hits[0].handle, args.runs)
        only_a = set(a) - set(b)
        only_b = set(b) - set(a)
        if only_a or only_b:
            print(f"  only pywinauto: {sorted(only_a)[:6]}  only uiautomation: {sorted(only_b)[:6]}")


if __name__ == "__main__":
    main()
