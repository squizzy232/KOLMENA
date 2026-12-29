"""Lo que cuesta cada modelo con clave API, solo para informar: el gasto no sale de aquí.

precios.json trae la tabla con su fecha. Una vez al día, como mucho, se mira la página oficial; si no se
entiende entera, se queda la que había.
"""
import json
import os
import re
import urllib.request
from datetime import date
from pathlib import Path

from conexion import AGENTE

ENLACE = "https://platform.claude.com/docs/en/about-claude/pricing"
PAGINA = ENLACE + ".md"
FIJOS = Path(__file__).resolve().parent / "precios.json"
CABECERA = ["Model", "Base input tokens", "5m cache writes", "1h cache writes", "Cache hits and refreshes",
            "Output tokens"]
NOMBRES = {"opus": "Opus 5.6", "sonnet": "Sonnet 5.6", "haiku": "Haiku 5.5"}


def _dinero(celda):
    m = re.fullmatch(r"\$(\d+(?:\.\d+)?) / MTok(?:<sup>\d+</sup>)?", celda)
    if not m or not 0 < float(m[1]) < 1000:
        raise ValueError(f"precio raro: {celda[:40]}")
    return float(m[1])


def entender(pagina):
    """Los precios de la página, o ValueError si falta algo o no es como se espera."""
    filas, dentro = {}, False
    for linea in pagina.splitlines():
        celdas = [c.strip() for c in linea.strip().strip("|").split("|")] if linea.strip().startswith("|") else None
        if celdas == CABECERA:
            if filas:
                raise ValueError("hay dos tablas iguales")
            dentro = True
        elif not celdas:
            dentro = False
        elif dentro and len(celdas) == len(CABECERA) and not set(celdas[0]) <= set("-: "):
            if celdas[0] in filas:
                raise ValueError("hay un modelo repetido")
            filas[celdas[0]] = celdas
    modelos = {}
    for alias, nombre in NOMBRES.items():
        tramos = []
        for fila, celdas in filas.items():
            m = re.fullmatch(re.escape(f"Claude {nombre}") + r"(?: \(for prompts (up to|over) ([\d,]+) tokens\))?", fila)
            if m:
                tramos.append((m[1], m[2], {"hasta": int(m[2].replace(",", "")) if m[1] == "up to" else None,
                                            "leer": _dinero(celdas[1]), "escribir": _dinero(celdas[5])}))
        tramos.sort(key=lambda t: t[2]["hasta"] is None)
        if [t[0] for t in tramos] not in ([None], ["up to", "over"]) or len({t[1] for t in tramos}) != 1:
            raise ValueError(f"no está claro el precio de {nombre}")
        modelos[alias] = {"nombre": nombre, "tramos": [t[2] for t in tramos]}
        if any(t["leer"] >= t["escribir"] for t in modelos[alias]["tramos"]):
            raise ValueError(f"precio raro de {nombre}")
    return modelos


def _guardados(datos):
    try:
        g = json.loads((datos / "precios.json").read_text(encoding="utf-8"))
        return g if isinstance(g, dict) else {}
    except (OSError, ValueError):
        return {}


def leer(datos):
    """La tabla más nueva de las dos: la que viene con KOLMENA o la última que se entendió."""
    fijos, nuevos = json.loads(FIJOS.read_text(encoding="utf-8")), _guardados(datos).get("tabla")
    try:
        if nuevos["fecha"] >= fijos["fecha"]:
            [texto(nuevos, a) for a in NOMBRES]  # que se pueda enseñar
            return nuevos
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return fijos


def toca(datos):
    return _guardados(datos).get("intento") != date.today().isoformat()


def revisar(datos):
    """Lento: va a internet. Apunta el intento aunque salga mal, para no insistir en todo el día."""
    hoy, g = date.today().isoformat(), _guardados(datos)
    g["intento"] = hoy
    try:
        with urllib.request.urlopen(urllib.request.Request(PAGINA, headers=AGENTE), timeout=20) as r:
            g["tabla"] = {"fecha": hoy, "modelos": entender(r.read(2_000_000).decode("utf-8"))}
    except (OSError, ValueError):
        pass
    nuevo = datos / "precios.nuevo"
    nuevo.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
    os.replace(nuevo, datos / "precios.json")


def _usd(x):
    return (f"{x:.0f}" if x == int(x) else f"{x:.3f}".rstrip("0").ljust(4, "0") if x * 100 % 1 > 1e-6 else f"{x:.2f}"
            ).replace(".", ",") + "\u00a0$"  # sin partir la cifra en dos líneas


def texto(tabla, alias):
    """Una o dos líneas para enseñar al elegir modelo."""
    if not alias:
        return "El precio depende del modelo que tengas puesto en Claude Code."
    if alias not in tabla["modelos"]:
        return "No tengo el precio de ese modelo."
    m, lineas = tabla["modelos"][alias], []
    for i, t in enumerate(m["tramos"]):
        hasta = f"{t['hasta'] or 0:,}".replace(",", ".")
        cuando = f", hasta {hasta} tokens por petición" if t["hasta"] else ", por encima" if i else ""
        lineas.append(f"leer {_usd(t['leer'])} y escribir {_usd(t['escribir'])}{cuando}")
    fecha = date.fromisoformat(tabla["fecha"])
    return f"{m['nombre']}, por millón de tokens: " + ";\n".join(lineas) + f".\nPrecios del {fecha:%d/%m/%Y}."
