"""Повторне використання карток: повторно використана картка нічим не відрізняється від щойно створеної.

    xvfb-run -a -s "-screen 0 1920x1080x24" python smoke_reuse.py
"""
import faulthandler
import os
import queue
import random
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import customtkinter as ctk  # noqa: E402
import tkinter as tk  # noqa: E402

import clipboard_manager as cm  # noqa: E402
from store import HISTORY, History, Settings, open_startup_preset  # noqa: E402

faulthandler.dump_traceback_later(150, exit=True)
rnd = random.Random(41)
d = tempfile.mkdtemp()
st = Settings(os.path.join(d, "settings.json"))
st["autohide"] = False
preset, _ = open_startup_preset(st, d)
cats = []
for n in range(7):
    c = preset.add_category(f"Папка {n}")
    cats.append(c["id"])
    for i in range(4 + n * 2):
        kind = rnd.randrange(6)
        s = preset.add_snippet(c["id"], f"папка {n} запис {i} " + "довгий текст " * rnd.choice((0, 3, 40)),
                               v2={"options": [{"text": "аппенд"}]} if kind == 1 else None)
        if kind in (2, 3):
            s["color"] = rnd.choice(("#e88a8a", "#202040", "#8ac6e8"))
        if kind == 3:
            s["border"] = "#aa3300"
preset.add_category("Підпапка", parent=cats[2])
preset.save()
root = ctk.CTk()
root.geometry("1200x800")
history = History(os.path.join(d, "h.json"))
for i in range(25):
    history.add(f"історія {i}")
app = cm.App(root, preset, history, st, queue.Queue(), use_hotkey=False, use_tray=False)
app._report_exception = lambda *a: (_ for _ in ()).throw(a[1])


def pump(ms=120):
    end = time.time() + ms / 1000
    while time.time() < end:
        root.update()
        time.sleep(0.004)


def look(card):
    """Усе, що видно в картці, і чий це запис для клавіш та миші."""
    out = [card.iid, str(card.frame.cget("fg_color")), str(card.frame.cget("border_color")),
           str(card.frame.cget("border_width")), card.frame.winfo_width(), card.frame.winfo_height(), card.checked,
           card.selected, card.hovering, bool(card.badge)]
    for w in (card.body, card.icon, card.more, card.dele, card.bar, card.zone, card.clip, getattr(card, "more_hint", None)):
        if w is None:
            continue
        shown = bool(w.winfo_ismapped())               # місце невидимого віджета значення не має
        out.append((w.cget("bg"), shown, getattr(w, "_cm_iid", None),
                    (w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height()) if shown else None))
        if isinstance(w, tk.Label):
            out.append((w.cget("text"), w.cget("fg"), int(str(w.cget("wraplength")))))
    return out


def same(a, b) -> bool:
    """Однакові; розміри — з точністю до 4 px (сітка округлює колонки; Windows міряє фігури запасним шрифтом)."""
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if type(a) is int and type(b) is int:
        return abs(a - b) <= 4
    return a == b


def scene():
    pump()
    app.flush_render()
    pump()
    return [look(app._card_objs[i]) for i in app._order]


pump(800)
made = [0]
real_init = cm.Card.__init__


def count(self, *a, **k):
    made[0] += 1
    real_init(self, *a, **k)


cm.Card.__init__ = count
for view in ("tiles", "list"):
    if (view == "tiles") != app.rec_tiles:
        app.toggle_rec_view()
        pump(300)
    for step in range(12):
        key = rnd.choice(cats + [HISTORY])
        app.select_category(key)
        used = scene()
        plain = [i for i in app.shown if i.get("folder") is None and not i.get("v2") and i["id"] in app._card_objs]
        if plain:                                      # (запис з аппендами відкрив би вікно вибору)
            app.copy_item(plain[-1]["id"])
            assert root.clipboard_get().strip() == plain[-1]["text"].strip(), root.clipboard_get()
            pump(700)
            used = scene()
        app._reset_cards()
        assert not app._pool
        app.render()
        fresh = scene()
        assert len(used) == len(fresh)
        for a, b in zip(used, fresh):
            assert same(a, b), "\n".join(f"{x}\n{y}" for x, y in zip(a, b) if not same(x, y))
        app.back_to_folders()
        pump(60)
    print(view, "recycled cards look the same as new ones OK")

for key in cats + [HISTORY]:
    app.select_category(key)
    scene()
made[0] = 0
for key in cats[:4]:
    app.select_category(key)
    scene()

assert made[0] <= 6, made                      # картка підпапки і збільшені копії вибраного запису (списком / плиткою)
print("no cards are created when folders are reopened OK", made[0])

# тема змінилась, поки картки чекали
app.select_category(cats[1])
scene()
app.back_to_folders()
app._set_dark(not app._dark)
app._set_dark(not app._dark)
app.select_category(cats[5])
used = scene()
app._reset_cards()
app.render()
assert same(used, scene())
assert len(app._pool) <= app.POOL
app.quit()
print("REUSE CHECKS OK")
