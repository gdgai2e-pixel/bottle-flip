"""Bottle Flip на рабочем столе. Windows, Python 3.8+, без сторонних библиотек."""
import json
import math
import sys
import time
import tkinter as tk
from pathlib import Path

# ---------- настройки (можно менять) ----------
GRAVITY = 2500.0       # пикс/с^2
TOLERANCE = 30         # допуск приземления на дно, градусы (больше = легче)
CAP_TOLERANCE = 10     # допуск приземления на крышку
SPIN_BASE = 5.8        # вращение при хвате за низ, рад/с
SPIN_GRAB = 1.6        # добавка при хвате ближе к крышке
THROW_POWER = 1.0      # множитель силы броска
MAX_SPEED = 2200.0

KEY = "#ff00fe"        # этот цвет становится прозрачным
SAVE = Path.home() / ".bottle_flip.json"

# Контуры бутылки: (0, 0) = центр тяжести, ось y вниз
BODY = [(-24, 48), (-27, 40), (-27, -45), (-22, -58), (-10, -72), (-10, -84),
        (10, -84), (10, -72), (22, -58), (27, -45), (27, 40), (24, 48)]
WATER = [(-23, 44), (-24, 40), (-24, 4), (24, 4), (24, 40), (23, 44)]
LABEL = [(-27, -34), (27, -34), (27, -8), (-27, -8)]
CAP = [(-12, -96), (12, -96), (12, -84), (-12, -84)]
HULL = BODY + CAP


def rotate(points, x, y, a):
    c, s = math.cos(a), math.sin(a)
    return [(x + px * c - py * s, y + px * s + py * c) for px, py in points]


def lowest(a):
    """На сколько пикселей нижняя точка бутылки ниже центра тяжести."""
    return max(y for _, y in rotate(HULL, 0, 0, a))


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def judge(angle, turned):
    """Итог касания пола: 'flip', 'cap', 'stand' или 'fall'."""
    a = math.degrees(wrap(angle))
    full = abs(math.degrees(turned))
    if abs(a) <= TOLERANCE:
        return "flip" if full >= 300 else "stand"
    if 180 - abs(a) <= CAP_TOLERANCE and full >= 150:
        return "cap"
    return "fall"


def spin_for(vx, grab):
    """grab: 0 = взяли за дно, 1 = за крышку. Направление зависит от взмаха."""
    direction = -1 if vx < -80 else 1
    return direction * (SPIN_BASE + SPIN_GRAB * grab)


class Game:
    def __init__(self, root):
        self.root = root
        left, top, self.w, self.h = self.work_area()
        root.overrideredirect(True)
        root.geometry(f"{self.w}x{self.h}+{left}+{top}")
        root.attributes("-topmost", True)
        try:
            root.attributes("-transparentcolor", KEY)  # только Windows
            bg = KEY
        except tk.TclError:
            bg = "#2b2f38"
        self.cv = tk.Canvas(root, bg=bg, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)

        self.floor = self.h - 2
        self.best, self.total = self.load()
        self.streak = 0
        self.message = "Схвати бутылку и подбрось вверх!"
        self.samples = []
        self.reset()
        self.build_items()

        self.cv.tag_bind("bottle", "<ButtonPress-1>", self.press)
        self.cv.bind("<B1-Motion>", self.drag)
        self.cv.bind("<ButtonRelease-1>", self.release)
        self.cv.tag_bind("bottle", "<Button-3>", lambda e: self.reset())
        self.cv.tag_bind("close", "<Button-1>", lambda e: self.quit())
        root.bind("<Escape>", lambda e: self.quit())
        root.bind("r", lambda e: self.reset())

        self.last = time.perf_counter()
        self.tick()

    def work_area(self):
        """Экран без панели задач, чтобы бутылка стояла прямо на ней."""
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):
                return r.left, r.top, r.right - r.left, r.bottom - r.top
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def load(self):
        try:
            d = json.loads(SAVE.read_text())
            return int(d["best"]), int(d["total"])
        except Exception:
            return 0, 0

    def quit(self):
        try:
            SAVE.write_text(json.dumps({"best": self.best, "total": self.total}))
        except OSError:
            pass
        self.root.destroy()

    def reset(self):
        self.state = "rest"    # rest, held, air, tip
        self.angle = 0.0
        self.x = self.w / 2
        self.y = self.floor - lowest(0)
        self.vx = self.vy = self.omega = self.turned = 0.0
        self.target = 0.0

    def build_items(self):
        cv = self.cv
        def poly(fill, outline="", width=1):
            return cv.create_polygon(0, 0, 0, 0, 0, 0, fill=fill, outline=outline,
                                     width=width, tags="bottle")
        self.parts = [
            (poly("#d6f1ff", "#2b6f94", 2), BODY),
            (poly("#2f9fe8"), WATER),
            (poly("#e8403a"), LABEL),
            (poly("#1d4fbf", "#12306f", 2), CAP),
        ]
        x = self.w - 360
        cv.create_rectangle(x, 16, x + 340, 112, fill="#1e1f26", outline="#4a4d5c", width=2)
        self.score = cv.create_text(x + 16, 30, anchor="nw", fill="white",
                                    font=("Segoe UI", 13, "bold"))
        self.info = cv.create_text(x + 16, 62, anchor="nw", fill="#ffd54a",
                                   font=("Segoe UI", 11), width=310)
        cv.create_rectangle(x + 306, 22, x + 332, 48, fill="#c0392b", outline="", tags="close")
        cv.create_text(x + 319, 35, text="✕", fill="white", tags="close")

    # ---------- мышь ----------
    def press(self, e):
        self.root.focus_force()
        # координата точки хвата вдоль оси бутылки
        local = -(e.x - self.x) * math.sin(self.angle) + (e.y - self.y) * math.cos(self.angle)
        self.grab = min(1.0, max(0.0, (48 - local) / 144))
        self.offset = (self.x - e.x, self.y - e.y)
        self.state = "held"
        self.angle = 0.0
        self.samples = [(time.perf_counter(), e.x, e.y)]

    def drag(self, e):
        if self.state != "held":
            return
        now = time.perf_counter()
        self.x = e.x + self.offset[0]
        self.y = min(e.y + self.offset[1], self.floor - lowest(0))
        self.samples = [s for s in self.samples if now - s[0] < 0.1] + [(now, e.x, e.y)]

    def release(self, e):
        if self.state != "held":
            return
        now = time.perf_counter()
        recent = [s for s in self.samples if now - s[0] < 0.1]
        vx = vy = 0.0
        if recent:
            t, x, y = recent[0]
            dt = max(now - t, 0.016)
            vx, vy = (e.x - x) / dt, (e.y - y) / dt
        clamp = lambda v: max(-MAX_SPEED, min(MAX_SPEED, v * THROW_POWER))
        self.vx, self.vy = clamp(vx), clamp(vy)
        self.omega = spin_for(self.vx, self.grab) if self.vy < -300 else 0.0
        self.turned = 0.0
        self.state = "air"

    # ---------- физика ----------
    def step(self, dt):
        if self.state == "air":
            self.vy += GRAVITY * dt
            self.x += self.vx * dt
            self.y += self.vy * dt
            self.angle += self.omega * dt
            self.turned += self.omega * dt
            if self.x < 50 or self.x > self.w - 50:
                self.x = min(max(self.x, 50), self.w - 50)
                self.vx *= -0.5
            if self.vy > 0 and self.y + lowest(self.angle) >= self.floor:
                self.land()
        elif self.state == "tip":
            diff = self.target - self.angle
            move = 7 * dt
            if abs(diff) <= move:
                self.angle, self.state = self.target, "rest"
            else:
                self.angle += math.copysign(move, diff)
            self.y = self.floor - lowest(self.angle)

    def land(self):
        result = judge(self.angle, self.turned)
        self.angle = wrap(self.angle)
        if result in ("flip", "cap"):
            points = 3 if result == "cap" else 1
            self.streak += points
            self.total += 1
            self.best = max(self.best, self.streak)
            self.message = "НА КРЫШКУ!!! +3" if result == "cap" else "ФЛИП! +1"
        elif result == "stand":
            self.message = "Стоит, но без переворота"
        else:
            self.streak = 0
            self.message = "Упала! Попробуй ещё"
        if result == "fall":
            self.target = math.copysign(math.pi / 2, self.angle or 1)
        elif result == "cap":
            self.target = math.copysign(math.pi, self.angle)
        else:
            self.target = 0.0
        self.state = "tip"
        self.y = self.floor - lowest(self.angle)

    def draw(self):
        for item, shape in self.parts:
            pts = rotate(shape, self.x, self.y, self.angle)
            self.cv.coords(item, *[v for p in pts for v in p])
        self.cv.itemconfigure(self.score, text=f"Серия: {self.streak}   Рекорд: {self.best}   Всего: {self.total}")
        self.cv.itemconfigure(self.info, text=self.message + "\nПКМ по бутылке: сброс, Esc: выход")

    def tick(self):
        now = time.perf_counter()
        dt = min(now - self.last, 0.04)
        self.last = now
        for _ in range(4):
            self.step(dt / 4)
        self.draw()
        self.root.after(10, self.tick)


def main():
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    root = tk.Tk()
    root.title("Bottle Flip")
    Game(root)
    root.mainloop()


if __name__ == "__main__":
    main()
