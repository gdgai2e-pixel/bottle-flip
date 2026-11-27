"""Bottle Flip на рабочем столе. Windows, Python 3.8+, без сторонних библиотек."""
import array
import io
import json
import math
import random
import sys
import tempfile
import time
import tkinter as tk
import wave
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


# ---------- магазин: (id, название, цена, цвета) ----------
SKINS = [  # цвета: корпус, обводка, жидкость, этикетка, крышка
    ("water", "Вода", 0, ("#d6f1ff", "#2b6f94", "#2f9fe8", "#e8403a", "#1d4fbf")),
    ("cola", "Кола", 30, ("#e9d9d0", "#4a2418", "#4b1f12", "#d8232a", "#d8232a")),
    ("lemon", "Лимонад", 60, ("#fffbd1", "#9a8a12", "#ffe03a", "#35a853", "#35a853")),
    ("slime", "Слизь", 120, ("#e3ffe0", "#1f6b2a", "#52e02f", "#7b2fbf", "#7b2fbf")),
    ("lava", "Лава", 200, ("#3a2a2a", "#ff7a18", "#ff4a00", "#ffd000", "#ffd000")),
    ("gold", "Золото", 500, ("#fff0a8", "#9c6f00", "#f2b705", "#fff7d6", "#c98f00")),
]
TRAILS = [  # цвета частиц следа
    ("none", "Без следа", 0, ()),
    ("bubbles", "Пузыри", 40, ("#7fd4ff", "#c9efff")),
    ("fire", "Огонь", 100, ("#ff3b00", "#ff9500", "#ffd500")),
    ("stars", "Звёзды", 150, ("#fff27a", "#ffffff")),
    ("rainbow", "Радуга", 300, ("#ff3b3b", "#ff9f1c", "#ffe600", "#2ecc40", "#1e90ff", "#9b59ff")),
]
CONFETTI = ("#ff3b3b", "#ff9f1c", "#ffe600", "#2ecc40", "#1e90ff", "#c44dff")


def reward(result, streak):
    """Монеты за удачное приземление: база плюс бонус за серию."""
    return (20 if result == "cap" else 5) + min(streak, 10)


class Sound:
    """Звуки синтезируются при запуске, внешние файлы не нужны."""
    RATE = 22050

    def __init__(self):
        self.enabled = True
        self.files = {}
        try:
            import winsound
        except ImportError:
            self.winsound = None
            return
        self.winsound = winsound
        self.dir = tempfile.TemporaryDirectory(prefix="bottleflip")
        for name, data in self.make().items():
            path = Path(self.dir.name) / (name + ".wav")
            path.write_bytes(data)
            self.files[name] = str(path)

    def tone(self, f0, f1, sec, vol=0.35, noise=0.0):
        n = int(self.RATE * sec)
        out, phase = [], 0.0
        for i in range(n):
            k = i / n
            phase += 2 * math.pi * (f0 + (f1 - f0) * k) / self.RATE
            v = math.sin(phase) * (1 - noise) + random.uniform(-1, 1) * noise
            env = min(1.0, i / 100) * (1 - k)
            out.append(int(32767 * vol * env * v))
        return out

    def wav(self, samples):
        buf = io.BytesIO()
        data = array.array("h", samples)
        if sys.byteorder == "big":
            data.byteswap()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(data.tobytes())
        return buf.getvalue()

    def make(self):
        t = self.tone
        notes = lambda fs, d: [v for f in fs for v in t(f, f, d)]
        return {name: self.wav(s) for name, s in {
            "throw": t(250, 800, 0.18, 0.2, 0.3),
            "flip": notes((523, 659, 784), 0.09),
            "cap": notes((523, 659, 784, 1047, 784, 1047), 0.1),
            "stand": t(300, 280, 0.12),
            "fall": t(220, 60, 0.3, 0.5, 0.35),
            "buy": notes((988, 1319), 0.1),
            "no": notes((200, 150), 0.12),
        }.items()}

    def play(self, name):
        if self.enabled and name in self.files:
            w = self.winsound
            w.PlaySound(self.files[name], w.SND_FILENAME | w.SND_ASYNC | w.SND_NODEFAULT)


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
        self.load()
        self.sound = Sound()
        self.sound.enabled = self.sound_on
        self.particles = []
        self.shop_open = False
        self.streak = 0
        self.message = "Схвати бутылку и подбрось вверх!"
        self.trail_time = 0.0
        self.samples = []
        self.reset()
        self.build_items()
        self.apply_skin()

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
        except Exception:
            d = {}
        if not isinstance(d, dict):
            d = {}
        self.best = int(d.get("best", 0))
        self.total = int(d.get("total", 0))
        # у игроков прошлой версии монеты начисляются за уже сделанные флипы
        self.coins = int(d.get("coins", self.total * 5))
        self.owned = set(d.get("owned", [])) | {"water", "none"}
        self.skin = d.get("skin", "water")
        if self.skin not in [i[0] for i in SKINS]:
            self.skin = "water"
        self.trail = d.get("trail", "none")
        if self.trail not in [i[0] for i in TRAILS]:
            self.trail = "none"
        self.sound_on = bool(d.get("sound", True))

    def save(self):
        try:
            SAVE.write_text(json.dumps({
                "best": self.best, "total": self.total, "coins": self.coins,
                "owned": sorted(self.owned), "skin": self.skin, "trail": self.trail,
                "sound": self.sound.enabled}))
        except OSError:
            pass

    def quit(self):
        self.save()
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
        cv.create_rectangle(x, 16, x + 340, 156, fill="#1e1f26", outline="#4a4d5c", width=2, tags="ui")
        self.score = cv.create_text(x + 16, 30, anchor="nw", fill="white",
                                    font=("Segoe UI", 12, "bold"), tags="ui")
        self.info = cv.create_text(x + 16, 60, anchor="nw", fill="#ffd54a",
                                   font=("Segoe UI", 11), width=310, tags="ui")
        self.button(x + 306, 22, 26, 26, "✕", "#c0392b", "close")
        self.button(x + 16, 112, 150, 32, "Магазин", "#2d7dd2", "shopbtn")
        self.sound_label = self.button(x + 174, 112, 150, 32, "", "#4a4d5c", "soundbtn")
        cv.tag_bind("shopbtn", "<Button-1>", lambda e: self.toggle_shop())
        cv.tag_bind("soundbtn", "<Button-1>", lambda e: self.toggle_sound())

    def button(self, x, y, w, h, text, color, tag):
        tags = ("ui", tag)
        self.cv.create_rectangle(x, y, x + w, y + h, fill=color, outline="", tags=tags)
        return self.cv.create_text(x + w / 2, y + h / 2, text=text, fill="white",
                                   font=("Segoe UI", 10, "bold"), tags=tags)

    def toggle_sound(self):
        self.sound.enabled = not self.sound.enabled
        self.sound.play("buy")
        self.save()

    def apply_skin(self):
        body, line, liquid, label, cap = next(i[3] for i in SKINS if i[0] == self.skin)
        ids = [item for item, _ in self.parts]
        self.cv.itemconfigure(ids[0], fill=body, outline=line)
        self.cv.itemconfigure(ids[1], fill=liquid)
        self.cv.itemconfigure(ids[2], fill=label)
        self.cv.itemconfigure(ids[3], fill=cap, outline=line)

    # ---------- магазин ----------
    def toggle_shop(self):
        self.shop_open = not self.shop_open
        self.draw_shop()

    def draw_shop(self):
        cv = self.cv
        cv.delete("shop")
        if not self.shop_open:
            return
        x, y = self.w - 360, 168
        height = 76 + 30 * (len(SKINS) + len(TRAILS))
        cv.create_rectangle(x, y, x + 340, y + height, fill="#1e1f26",
                            outline="#4a4d5c", width=2, tags=("shop", "ui"))
        row = y + 10
        for title, items, kind in (("Бутылки", SKINS, "skin"), ("Следы", TRAILS, "trail")):
            cv.create_text(x + 16, row, anchor="nw", text=title, fill="white",
                           font=("Segoe UI", 12, "bold"), tags=("shop", "ui"))
            row += 28
            for key, name, price, colors in items:
                if getattr(self, kind) == key:
                    label, color = "Выбрано", "#2e9e57"
                elif key in self.owned:
                    label, color = "Выбрать", "#4a4d5c"
                else:
                    label = f"{price} монет"
                    color = "#b8860b" if self.coins >= price else "#6b3b3b"
                swatch = (colors[2] if kind == "skin" else colors[0]) if colors else "#777777"
                cv.create_oval(x + 16, row + 6, x + 30, row + 20, fill=swatch,
                               outline="white", tags=("shop", "ui"))
                cv.create_text(x + 40, row + 4, anchor="nw", text=name, fill="white",
                               font=("Segoe UI", 11), tags=("shop", "ui"))
                tag = f"buy_{key}"
                self.button(x + 214, row, 110, 25, label, color, tag)
                for item in cv.find_withtag(tag):
                    cv.addtag_withtag("shop", item)
                cv.tag_bind(tag, "<Button-1>",
                            lambda e, k=kind, i=key, p=price: self.buy(k, i, p))
                row += 30

    def buy(self, kind, key, price):
        if key not in self.owned:
            if self.coins < price:
                self.message = f"Не хватает монет: нужно ещё {price - self.coins}"
                self.sound.play("no")
                return
            self.coins -= price
            self.owned.add(key)
            self.sound.play("buy")
        setattr(self, kind, key)
        self.apply_skin()
        self.save()
        self.draw_shop()

    # ---------- эффекты ----------
    def emit(self, x, y, color, vx, vy, size, life, gravity=900.0):
        if len(self.particles) >= 220:
            return
        item = self.cv.create_oval(x - size, y - size, x + size, y + size,
                                   fill=color, outline="", tags="fx")
        self.cv.tag_lower(item)
        self.particles.append([item, x, y, vx, vy, size, life, life, gravity])

    def burst(self, count, colors, power):
        for _ in range(count):
            a = random.uniform(math.pi * 1.05, math.pi * 1.95)
            v = random.uniform(0.3, 1.0) * power
            self.emit(self.x, self.floor - 6, random.choice(colors), v * math.cos(a),
                      v * math.sin(a), random.uniform(3, 6), random.uniform(0.6, 1.4))

    def popup(self, text, color):
        y = self.floor - 200
        item = self.cv.create_text(self.x, y, text=text, fill=color, tags="fx",
                                   font=("Segoe UI", 28, "bold"))
        self.particles.append([item, self.x, y, 0.0, -70.0, None, 1.2, 1.2, 0.0])

    def update_effects(self, dt):
        colors = next(i[3] for i in TRAILS if i[0] == self.trail)
        if colors and self.state == "air":
            self.trail_time += dt
            while self.trail_time >= 0.015:
                self.trail_time -= 0.015
                # след вылетает из дна бутылки
                (px, py), = rotate([(random.uniform(-18, 18), 46)], self.x, self.y, self.angle)
                self.emit(px, py, random.choice(colors), random.uniform(-30, 30),
                          random.uniform(-30, 30), random.uniform(3, 7), 0.5,
                          -250.0 if self.trail in ("bubbles", "fire") else 120.0)
        alive = []
        for p in self.particles:
            item, x, y, vx, vy, size, life, full, gravity = p
            life -= dt
            if life <= 0:
                self.cv.delete(item)
                continue
            vy += gravity * dt
            x += vx * dt
            y += vy * dt
            p[1:5] = x, y, vx, vy
            p[6] = life
            if size is None:
                self.cv.coords(item, x, y)
            else:
                r = size * (0.3 + 0.7 * life / full)
                self.cv.coords(item, x - r, y - r, x + r, y + r)
            alive.append(p)
        self.particles = alive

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
        self.trail_time = 0.0
        if self.omega:
            self.sound.play("throw")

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
            gain = reward(result, self.streak)
            self.coins += gain
            self.message = "НА КРЫШКУ!!!" if result == "cap" else "ФЛИП!"
            self.popup(f"{self.message} +{gain}", "#ff2d95" if result == "cap" else "#ffb300")
            self.burst(140 if result == "cap" else 60, CONFETTI, 900 if result == "cap" else 650)
            self.save()
            if self.shop_open:
                self.draw_shop()
        elif result == "stand":
            self.message = "Стоит, но без переворота"
            self.burst(8, ("#bbbbbb", "#dddddd"), 250)
        else:
            self.streak = 0
            self.message = "Упала! Попробуй ещё"
            liquid = next(i[3] for i in SKINS if i[0] == self.skin)[2]
            self.burst(35, (liquid,), 450)
        self.sound.play(result)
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
        self.cv.itemconfigure(self.score, text=f"Монеты: {self.coins}   Серия: {self.streak}   Рекорд: {self.best}")
        self.cv.itemconfigure(self.info, text=self.message + "\nПКМ по бутылке: сброс, Esc: выход")

    def tick(self):
        now = time.perf_counter()
        dt = min(now - self.last, 0.04)
        self.last = now
        for _ in range(4):
            self.step(dt / 4)
        self.update_effects(dt)
        self.draw()
        self.cv.tag_raise("bottle")
        self.cv.tag_raise("ui")
        for item in self.cv.find_withtag("fx"):
            if self.cv.type(item) == "text":
                self.cv.tag_raise(item)
        self.cv.itemconfigure(self.sound_label,
                              text="Звук: вкл" if self.sound.enabled else "Звук: выкл")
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
