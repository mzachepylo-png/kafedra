"""Windows: вікно «Останні копіпасти» — справжньою мишею (mouse_event), поки активна інша програма."""
import ctypes
import os
import queue
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import customtkinter as ctk  # noqa: E402
import clipboard_manager as cm  # noqa: E402
from store import History, Settings, open_startup_preset  # noqa: E402

d = tempfile.mkdtemp()
st = Settings(os.path.join(d, "s.json"))
preset, _ = open_startup_preset(st, d)
root = ctk.CTk()
app = cm.App(root, preset, History(os.path.join(d, "h.json")), st, queue.Queue(), use_hotkey=False, use_tray=False)
app.relaunch_ok = True
u = ctypes.windll.user32


def pump(ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        root.update()
        time.sleep(0.005)


def drag(x0, y0, x1, y1):
    u.SetCursorPos(x0, y0)
    pump(80)
    u.mouse_event(2, 0, 0, 0, 0)
    pump(80)
    for i in range(1, 9):
        u.SetCursorPos(x0 + (x1 - x0) * i // 8, y0 + (y1 - y0) * i // 8)
        pump(25)
    u.mouse_event(4, 0, 0, 0, 0)
    pump(250)


def mid(w):
    return w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2


pump(1500)
app.set_overlay_count(3)
app.set_overlay(True)
app.hide_window()
pump(600)
for t in ("третя", "друга копіпаста", "найновіша копіпаста"):
    app.note_recent(t)
pump(300)
ov = app.overlay
assert ov and ov.visible and ov.top.winfo_viewable()
top = ov.top
fg0 = u.GetForegroundWindow()

w0, h0 = top.winfo_width(), top.winfo_height()
gx, gy = mid(ov.grip)
drag(gx, gy, gx - 60, gy - 60)
pump(200)
assert (top.winfo_width(), top.winfo_height()) != (w0, h0), "куток ◢ змінює розмір"
print("resize OK", (w0, h0), "->", (top.winfo_width(), top.winfo_height()))
x0, y0 = top.winfo_x(), top.winfo_y()
bx, by = mid(ov.bar)
drag(bx, by, bx - 150, by - 120)
assert (top.winfo_x(), top.winfo_y()) == (x0 - 150, y0 - 120), (x0, y0, top.winfo_x(), top.winfo_y())
print("move OK")
gx, gy = mid(ov.grip)
drag(gx, gy, gx + 140, gy + 110)
pump(300)
x, y = ov.panes[1]["text"].winfo_rootx() + 15, ov.panes[1]["text"].winfo_rooty() + 10
hit = root.winfo_containing(x, y)
drag(x, y, x, y)
print("click", (x, y), "під курсором", hit, "віконце", ov.panes[1]["text"], ov.panes[1]["text"].winfo_height(),
      "останні", [r["text"] for r in app.recent], "кнопка", ov.panes[1]["btn"].cget("text"), flush=True)
assert root.clipboard_get() == "друга копіпаста", root.clipboard_get()
assert ov.visible and top.winfo_viewable(), "після кліку вікно лишається"
drag(x, y, x, y)
drag(x, y, x, y)
assert root.clipboard_get() == "друга копіпаста", "повторний клік — той самий текст"
print("click copies OK")
f2 = ov.panes[2]["frame"]          # порожнє місце комірки: під кнопкою «Copy», далеко від тексту
x, y = f2.winfo_rootx() + f2.winfo_width() - 30, f2.winfo_rooty() + f2.winfo_height() - 4
want = ov.panes[2]["value"]
drag(x, y, x, y)
assert root.clipboard_get() == want, (root.clipboard_get(), want, root.winfo_containing(x, y))
drag(*mid(ov.panes[0]["btn"]), *mid(ov.panes[0]["btn"]))
assert root.clipboard_get() == ov.panes[0]["value"]
print("click anywhere in a pane copies OK")
box = ov.panes[0]["text"]
box.update_idletasks()
end = box.bbox("1.6")           # комірки не міняються місцями, поки курсор над вікном
x, y = box.winfo_rootx() + box.bbox("1.0")[0] + 1, box.winfo_rooty() + end[1] + end[3] // 2
drag(x, y, box.winfo_rootx() + end[0] + 1, y)
assert root.clipboard_get() == "найнов", repr(root.clipboard_get())
print("drag copies a part OK")
drag(*mid(ov.gear), *mid(ov.gear))
assert ov.tools is not None
s = ov.swatches[2]
drag(*mid(s), *mid(s))
assert st["overlay_tint"] == cm.PALETTE[1] and str(ov.panes[0]["text"].cget("bg")) != "#ffffff", st["overlay_tint"]
print("colour OK", st["overlay_tint"])
drag(*mid(ov.frames[0]), *mid(ov.frames[0]))
assert st["overlay_frame"] == "#ffffff" and str(ov.outer.cget("bg")) == "#ffffff"
print("white frame OK")
drag(*mid(ov.bold_btn), *mid(ov.bold_btn))
assert st["overlay_bold"] is False and ov.font.actual("weight") == "normal"
drag(*mid(ov.inks[4]), *mid(ov.inks[4]))
assert st["overlay_ink"] and str(ov.panes[0]["text"].cget("fg")) == st["overlay_ink"]
drag(*mid(ov.gear), *mid(ov.gear))
assert ov.tools is None
print("font OK")
assert ov.visible and not app._app_active() and u.GetForegroundWindow() == fg0, "фокус іншої програми не зачеплено"
print("OVERLAY MOUSE OK")
root.destroy()
