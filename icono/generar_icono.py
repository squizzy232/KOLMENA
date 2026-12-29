"""Dibuja el icono de KOLMENA: un bichito de píxeles, morado y con antenas. Crea icono.svg y los PNG."""
from pathlib import Path
from PIL import Image

AQUI = Path(__file__).resolve().parent
COLORES = {"c": "#c79bff", "m": "#9b4dff", "s": "#6a25c9", "o": "#140a24", "b": "#ffffff", "r": "#ff4fd8", "a": "#8a3df0"}
DIBUJO = """
................
...rr......rr...
...rr......rr...
....a......a....
..cccccccccccc..
..mmmmmmmmmmmm..
..mmobmmmmobmm..
mmmmoommmmoommmm
mmmmoommmmoommmm
..mmmmmmmmmmmm..
..mmmmmmmmmmmm..
..ssssssssssss..
...s.s....s.s...
...s.s....s.s...
................
................
""".split()
assert len(DIBUJO) == 16 and all(len(f) == 16 for f in DIBUJO)
DIBUJO = ["." * 16] + DIBUJO[:-1]  # centrado

base = Image.new("RGBA", (16, 16))
svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" shape-rendering="crispEdges">']
for y, fila in enumerate(DIBUJO):
    for x, letra in enumerate(fila):
        if letra in COLORES:
            c = COLORES[letra]
            base.putpixel((x, y), tuple(bytes.fromhex(c[1:])) + (255,))
            svg.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="{c}"/>')
(AQUI / "icono.svg").write_text("\n".join(svg + ["</svg>"]) + "\n")
for lado in (16, 32, 48, 64, 128, 256, 512):
    base.resize((lado, lado), Image.Resampling.NEAREST).save(AQUI / f"icono-{lado}.png")
