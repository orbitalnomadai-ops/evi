"""Measure the floating bar's light in both toolkits before choosing one.

  python -m ui.glow_test [--seconds 10]

Opens a small always-on-top window for each toolkit in turn (tkinter, then PySide6), animates
the light at 30 frames a second through every state, and prints this program's CPU use and how
regular the frames were. Target: under 3% CPU, so the bar never slows down speech-to-text.
Look at the edges too: that is the part the numbers cannot judge.
"""
import argparse
import math
import statistics
import time

import psutil

from ui.glow import STATES, rgb, rings

FPS = 30
SIZE = 120
ORDER = list(STATES)


def state_at(t: float, seconds: float) -> tuple[str, float]:
    state = ORDER[min(len(ORDER) - 1, int(t / seconds * len(ORDER)))]
    level = abs(math.sin(t * 7.3)) * 0.8 if state in ("listening", "speaking") else 0.0
    return state, level


def report(name: str, frames: list[float], cpu: float) -> dict:
    gaps = [b - a for a, b in zip(frames, frames[1:])] or [0.0]
    result = {"toolkit": name, "cpu_percent": cpu, "fps": len(frames) / (frames[-1] - frames[0]),
              "worst_gap_ms": max(gaps) * 1000, "median_gap_ms": statistics.median(gaps) * 1000}
    print(f"  {name}: CPU {cpu:.1f}% of one core, {result['fps']:.0f} frames/s, "
          f"gap median {result['median_gap_ms']:.0f} ms, worst {result['worst_gap_ms']:.0f} ms")
    return result


def run_tk(seconds: float) -> dict:
    import tkinter as tk
    key = "#010203"                                        # this colour is made see-through
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", key)
    root.geometry(f"{SIZE}x{SIZE}+200+200")
    canvas = tk.Canvas(root, width=SIZE, height=SIZE, bg=key, highlightthickness=0)
    canvas.pack()
    frames, t0 = [], time.perf_counter()

    def draw():
        t = time.perf_counter() - t0
        if t > seconds:
            root.destroy()
            return
        state, level = state_at(t, seconds)
        colour, ring_list = rings(state, level, t)
        r, g, b = rgb(colour)
        canvas.delete("all")
        for ring in reversed(ring_list):
            # tkinter has no see-through drawing: mix the colour toward black instead
            a = ring.alpha
            fill = f"#{int(r * a) + 4:02x}{int(g * a) + 4:02x}{int(b * a) + 4:02x}"
            rad = ring.radius * SIZE / 2
            canvas.create_oval(SIZE / 2 - rad, SIZE / 2 - rad, SIZE / 2 + rad, SIZE / 2 + rad,
                               fill=fill, outline="")
        frames.append(time.perf_counter())
        root.after(int(1000 / FPS), draw)

    proc = psutil.Process()
    proc.cpu_percent(None)
    root.after(0, draw)
    root.mainloop()
    return report("tkinter", frames, proc.cpu_percent(None))


def run_qt(seconds: float) -> dict:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QPainter
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    frames, t0 = [], time.perf_counter()

    class Light(QWidget):
        def __init__(self):
            super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setGeometry(360, 200, SIZE, SIZE)

        def paintEvent(self, _):
            t = time.perf_counter() - t0
            state, level = state_at(t, seconds)
            colour, ring_list = rings(state, level, t)
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            for ring in reversed(ring_list):
                c = QColor(colour)
                c.setAlphaF(min(1.0, ring.alpha))
                p.setBrush(c)
                rad = ring.radius * SIZE / 2
                p.drawEllipse(SIZE / 2 - rad, SIZE / 2 - rad, 2 * rad, 2 * rad)
            p.end()
            frames.append(time.perf_counter())

    w = Light()
    w.show()
    timer = QTimer()
    timer.timeout.connect(w.update)
    timer.start(int(1000 / FPS))
    QTimer.singleShot(int(seconds * 1000), app.quit)
    proc = psutil.Process()
    proc.cpu_percent(None)
    app.exec()
    cpu = proc.cpu_percent(None)
    w.close()
    return report("PySide6", frames, cpu)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=float, default=10.0)
    args = ap.parse_args()
    print(f"Each toolkit animates for {args.seconds:.0f} s through: {', '.join(ORDER)}")
    run_tk(args.seconds)
    run_qt(args.seconds)


if __name__ == "__main__":
    main()
