"""Версія з запасом на обрізку (bleed) 3 мм з кожного боку для готових макетів у out/.

Запас заповнюється дзеркальним продовженням 3-мм смуги біля краю (класичний прийом для фону),
тож фон іде «в край» без білих смуг. Текст і QR стоять щонайменше за 5 мм від краю й у запас не потрапляють.

Запуск з папки print/flyer:  python3 make_bleed.py dl6-energy-1-front dl6-energy-2-back-a [...]
Результат: out/<назва>-bleed.svg і .pdf (105×216 мм), а також out/FLYER-kafedra-DL-druk-bleed.pdf (усі сторінки разом).
"""
import json, pathlib, re, subprocess, sys, tempfile
from pypdf import PdfWriter

HERE = pathlib.Path(__file__).parent
OUT = HERE / "out"
B = 30  # 3 мм у одиницях макета (1 мм = 10)

def bleed_svg(name):
    s = (OUT / f"{name}.svg").read_text(encoding="utf-8")
    s = re.sub(r"<\?xml[^>]*\?>", "", s)
    m = re.search(r"<svg\b[^>]*>", s)
    root = m.group(0)
    w = float(re.search(r'width="([\d.]+)mm"', root).group(1)) * 10
    h = float(re.search(r'height="([\d.]+)mm"', root).group(1)) * 10
    inner = s[m.end():s.rindex("</svg>")]
    page = f'<svg id="page" x="0" y="0" width="{w:g}" height="{h:g}" viewBox="0 0 {w:g} {h:g}" overflow="hidden">{inner}</svg>'
    clips = (f'<clipPath id="bl-l"><rect x="{-B}" y="{-B}" width="{B}" height="{h + 2*B:g}"/></clipPath>'
             f'<clipPath id="bl-r"><rect x="{w:g}" y="{-B}" width="{B}" height="{h + 2*B:g}"/></clipPath>'
             f'<clipPath id="bl-t"><rect x="0" y="{-B}" width="{w:g}" height="{B}"/></clipPath>'
             f'<clipPath id="bl-b"><rect x="0" y="{h:g}" width="{w:g}" height="{B}"/></clipPath>')
    # дзеркальні копії: ліва/права (разом з кутами — віддзеркалення по обох осях через окремі use)
    uses = []
    for cid, tr in (("bl-l", "scale(-1,1)"), ("bl-r", f"translate({2*w:g},0) scale(-1,1)"),
                    ("bl-t", "scale(1,-1)"), ("bl-b", f"translate(0,{2*h:g}) scale(1,-1)")):
        uses.append(f'<g clip-path="url(#{cid})"><use href="#page" transform="{tr}"/></g>')
    # кути
    for x0, y0, tr in ((-B, -B, "scale(-1,-1)"), (w, -B, f"translate({2*w:g},0) scale(-1,-1)"),
                       (-B, h, f"translate(0,{2*h:g}) scale(-1,-1)"), (w, h, f"translate({2*w:g},{2*h:g}) scale(-1,-1)")):
        uses.append(f'<svg x="{x0:g}" y="{y0:g}" width="{B}" height="{B}" viewBox="{x0:g} {y0:g} {B} {B}" overflow="hidden">'
                    f'<use href="#page" transform="{tr}"/></svg>')
    out = (f'<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="{(w + 2*B)/10:g}mm" height="{(h + 2*B)/10:g}mm" viewBox="{-B} {-B} {w + 2*B:g} {h + 2*B:g}">'
           f'<title>{name}: {w/10:g}×{h/10:g} мм + запас {B/10:g} мм з кожного боку</title>'
           f'<defs>{clips}</defs>{page}{"".join(uses)}</svg>')
    path = OUT / f"{name}-bleed.svg"
    path.write_text(out, encoding="utf-8")
    return path, w + 2*B, h + 2*B

def main(names):
    jobs = []
    for n in names:
        p, pw, ph = bleed_svg(n)
        jobs.append(dict(svg=str(p), png=str(OUT / f"{n}-bleed.png"), pdf=str(OUT / f"{n}-bleed.pdf"),
                         pw=int(pw), ph=int(ph), wmm=pw/10, hmm=ph/10))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(jobs, f)
    subprocess.run(["node", str(HERE / "kit" / "render.js"), f.name], check=True)
    wr = PdfWriter()
    for j in jobs:
        wr.append(j["pdf"])
    wr.write(OUT / "FLYER-kafedra-DL-druk-bleed.pdf")
    for j in jobs:
        print(pathlib.Path(j["pdf"]).name, f'{j["wmm"]:g}×{j["hmm"]:g} мм')

if __name__ == "__main__":
    main(sys.argv[1:] or ["dl6-energy-1-front", "dl6-energy-2-back-a"])
