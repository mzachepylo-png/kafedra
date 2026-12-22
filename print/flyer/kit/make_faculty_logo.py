"""Векторне відтворення логотипа факультету захисту рослин, біотехнологій та екології (за растровим зразком).

Текст переведено в контури (шрифт Inter Display ExtraBold, OFL), тож файл не залежить від шрифтів.
Результат: kit/faculty-logo2.svg (окремий файл) і kit/faculty-logo-symbols.svg (символи для макетів):
  #faculty-logo2       — логотип на прозорому фоні (viewBox 0 0 600 520)
  #faculty-logo2-disc  — логотип на білому колі (viewBox 0 0 100 100)
Запуск: python3 kit/make_faculty_logo.py (з папки print/flyer), потім python3 kit/make_kit.py
"""
import math, pathlib
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

KIT = pathlib.Path(__file__).parent
FONT = TTFont("/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf")
GS = FONT.getGlyphSet()
CMAP = FONT.getBestCmap()
UPM = FONT["head"].unitsPerEm
HMTX = FONT["hmtx"]

def glyph_path(ch, size, sx, x, y, rot=0.0):
    """Контур літери ch розміром size (px), стиснення sx, базова точка (x,y), поворот rot (рад)."""
    name = CMAP.get(ord(ch))
    if name is None:
        return "", 0
    k = size / UPM
    c, s = math.cos(rot), math.sin(rot)
    # font units → px: (u*k*sx, -v*k), потім поворот і зсув
    a, b = k * sx * c, k * sx * s
    cc, d = k * s, -k * c
    pen = SVGPathPen(GS)
    GS[name].draw(TransformPen(pen, (a, b, cc, d, x, y)))
    return pen.getCommands(), HMTX[name][0] * k * sx

def text_line(txt, size, sx, cx, y, track=0.0):
    w = sum(glyph_path(ch, size, sx, 0, 0)[1] + track for ch in txt) - track
    x = cx - w / 2
    out = []
    for ch in txt:
        d, adv = glyph_path(ch, size, sx, x, y)
        out.append(d)
        x += adv + track
    return " ".join(out)

def text_arc(txt, size, sx, cx, cy, r, track=0.0):
    """Текст по дузі над центром (зліва направо, читається ззовні), центрований угорі."""
    advs = [glyph_path(ch, size, sx, 0, 0)[1] + track for ch in txt]
    total = sum(advs) - track
    ang = -math.pi / 2 - (total / r) / 2       # початковий кут (рад), -90° = верх
    out = []
    for ch, adv in zip(txt, advs):
        mid = ang + (adv - track) / 2 / r
        # базова точка літери — на колі; літера повернута дотично
        bx = cx + r * math.cos(ang)
        by = cy + r * math.sin(ang)
        rot = ang + math.pi / 2
        d, _ = glyph_path(ch, size, sx, bx, by, rot)
        out.append(d)
        ang += adv / r
    return " ".join(out)

TEAL = "#1F8C9E"
defs = f"""
<linearGradient id="fl2-hand-l" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3FE37A"/><stop offset="1" stop-color="#1E9E9A"/></linearGradient>
<linearGradient id="fl2-hand-r" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3FE37A"/><stop offset="1" stop-color="#1E9E9A"/></linearGradient>
<linearGradient id="fl2-green" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3FDB7E"/><stop offset="1" stop-color="#1FA392"/></linearGradient>
<linearGradient id="fl2-teal" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#1E8FA6"/><stop offset="1" stop-color="#2FB59A"/></linearGradient>
<radialGradient id="fl2-dot" cx=".4" cy=".35" r=".7"><stop offset="0" stop-color="#5BEA8F"/><stop offset="1" stop-color="#24B583"/></radialGradient>
"""

# ---- мережа молекул (ліве «крило», праве — дзеркально) ----
L = [(170, 228, 7), (140, 275, 8), (196, 268, 11), (232, 300, 8), (165, 325, 12), (120, 345, 6),
     (210, 345, 9), (248, 350, 6), (138, 392, 11), (196, 382, 9), (244, 400, 7), (175, 440, 6),
     (160, 458, 12), (226, 455, 9), (258, 485, 6), (210, 505, 11), (125, 430, 5), (100, 395, 5)]
E = [(0, 1), (0, 2), (1, 2), (2, 3), (1, 4), (2, 4), (4, 5), (4, 6), (3, 6), (6, 7), (4, 8), (5, 8),
     (8, 9), (6, 9), (9, 10), (7, 10), (8, 11), (11, 12), (9, 12), (12, 13), (10, 13), (13, 14),
     (12, 15), (13, 15), (8, 16), (16, 17), (5, 17), (3, 7), (14, 15)]
def mirror(p): return (640 - p[0], p[1], p[2])
nodes = L + [mirror(p) for p in L]
n = len(L)
edges = E + [(a + n, b + n) for a, b in E]
net = "".join(f'<line x1="{nodes[a][0]}" y1="{nodes[a][1]}" x2="{nodes[b][0]}" y2="{nodes[b][1]}"/>' for a, b in edges)
net = f'<g stroke="#C5D3D8" stroke-width="2.2" stroke-linecap="round">{net}</g>'
net += "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="url(#fl2-dot)"/>' for x, y, r in nodes)

# ---- ДНК-людина: дві стрічки-спіралі (руки догори), голова, листок ----
strand_l = ("M226,178 C232,214 262,256 300,290 C340,326 352,352 344,392 C336,432 300,456 300,486 "
            "C300,500 306,512 316,524 C304,514 290,500 288,484 C286,452 322,428 330,392 "
            "C338,356 324,332 290,300 C254,266 228,222 226,178 Z")
strand_r = ("M414,178 C408,214 378,256 340,290 C300,326 288,352 296,392 C304,432 340,456 340,486 "
            "C340,500 334,512 324,524 C336,514 350,500 352,484 C354,452 318,428 310,392 "
            "C302,356 316,332 350,300 C386,266 412,222 414,178 Z")
dna = (f'<path d="{strand_l}" fill="url(#fl2-green)"/>'
       f'<path d="{strand_r}" fill="url(#fl2-teal)" opacity=".95"/>'
       '<circle cx="320" cy="226" r="31" fill="url(#fl2-green)"/>'
       '<path d="M322,352 C306,372 300,398 306,420 C310,432 318,440 322,442 C334,428 342,404 336,380 '
       'C332,368 328,360 322,352 Z" fill="#2FCF86"/>'
       '<path d="M322,362 C320,390 320,414 322,438" stroke="#E9FFF2" stroke-width="2" fill="none" opacity=".7"/>')

# ---- долоні ----
hand_l = ("M188,604 C150,544 98,490 64,440 C50,420 38,406 30,396 C26,388 34,382 44,390 "
          "C62,408 82,426 102,442 C100,418 94,396 90,378 C88,366 100,362 106,372 "
          "C120,398 134,432 154,462 C188,500 226,530 252,560 L258,604 Z")
hands = (f'<path d="{hand_l}" fill="url(#fl2-hand-l)" fill-rule="nonzero"/>'
         f'<path d="{hand_l}" fill="url(#fl2-hand-r)" transform="translate(640,0) scale(-1,1)"/>')

# ---- тексти (контури) ----
arc = text_arc("ФАКУЛЬТЕТ ЗАХИСТУ РОСЛИН, БІОТЕХНОЛОГІЙ ТА ЕКОЛОГІЇ", 27, 0.78, 320, 352, 236, track=1.2)
nubip = text_line("НУБіП", 30, 0.82, 320, 566, track=1.0)
ukr = text_line("Україна", 30, 0.82, 320, 600, track=1.0)
texts = (f'<path d="{arc}" fill="{TEAL}"/>'
         f'<path d="{nubip}" fill="{TEAL}"/><path d="{ukr}" fill="{TEAL}"/>')

body = net + hands + dna + texts
VB = "20 96 600 520"
standalone = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VB}" width="600" height="520">'
              f'<defs>{defs}</defs>{body}</svg>')
(KIT / "faculty-logo2.svg").write_text(standalone, encoding="utf-8")

sym = f'<symbol id="faculty-logo2" viewBox="{VB}"><defs>{defs}</defs>{body}</symbol>'
disc = ('<symbol id="faculty-logo2-disc" viewBox="0 0 100 100"><circle cx="50" cy="50" r="50" fill="#fff"/>'
        '<use href="#faculty-logo2" x="5" y="11" width="90" height="78"/></symbol>')
old = (KIT / "faculty-logo-symbols.svg").read_text(encoding="utf-8")
old = old.split("<!--logo2-->")[0]
(KIT / "faculty-logo-symbols.svg").write_text(old + "<!--logo2-->" + sym + disc, encoding="utf-8")
print("faculty logo 2 ok")
