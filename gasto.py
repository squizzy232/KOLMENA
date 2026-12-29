"""Lo gastado con la clave API, por días, y el tope diario. Solo cuenta lo que pasa por KOLMENA.

El dato es el coste que calcula Claude Code (total_cost_usd): una estimación, no la factura.
"""
import json
import math
import os
import threading
import time
from datetime import date

from PySide6.QtCore import QLocale, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

CONSOLA = "https://platform.claude.com"
CERCA = 0.8


def hoy():
    return date.today().isoformat()


def usd(x):
    if 0 < x < 0.01:
        return "<0,01 $"
    return f"{x:,.2f} $".translate(str.maketrans(",.", ".,"))


def abrir(enlace):
    QDesktopServices.openUrl(QUrl(enlace))


class Gasto(QObject):
    """Lo apunta el motor desde su hilo y lo lee la ventana."""
    cambiado = Signal()

    def __init__(self, datos):
        super().__init__()
        self.archivo, self._cerrojo = datos / "gasto.json", threading.RLock()
        self.dias, self.tope, self.aviso = {}, None, ""
        try:
            g = json.loads(self.archivo.read_text(encoding="utf-8"))
            for dia, d in g["dias"].items():
                date.fromisoformat(dia)
                if not (math.isfinite(d["usd"]) and d["usd"] >= 0):
                    raise ValueError(dia)
                self.dias[dia] = {"usd": float(d["usd"]), "faltan": int(d["faltan"])}
            if g["tope"] is not None:
                self.tope = float(g["tope"])
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError):
            aparte = self.archivo.with_name(f"gasto-roto-{time.strftime('%Y%m%d-%H%M%S')}.json")
            os.replace(self.archivo, aparte)
            self.dias, self.tope = {}, None
            self.aviso = (f"No entiendo el archivo del gasto. Lo he dejado aparte, en {aparte.name}, y empiezo de cero: "
                          "el tope diario está apagado.")

    def _guardar(self):
        nuevo = self.archivo.with_suffix(".nuevo")
        try:
            with open(os.open(nuevo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                json.dump({"dias": self.dias, "tope": self.tope}, f)
            os.replace(nuevo, self.archivo)
        except OSError:
            self.aviso = "No se ha podido guardar el gasto: si cierras KOLMENA, se perderá lo último."

    def apuntar(self, cuanto, falta=False):
        """falta: esa respuesta ha podido gastar algo que no se sabe."""
        if cuanto or falta:
            with self._cerrojo:
                d = self.dias.setdefault(hoy(), {"usd": 0.0, "faltan": 0})
                d["usd"] += cuanto
                d["faltan"] += falta
                self._guardar()
            self.cambiado.emit()

    def poner_tope(self, tope):
        with self._cerrojo:
            self.tope = tope
            self._guardar()
        self.cambiado.emit()

    def del_dia(self):
        return self.dias.get(hoy(), {}).get("usd", 0.0)

    def del_mes(self):
        with self._cerrojo:
            return sum(d["usd"] for dia, d in self.dias.items() if dia[:7] == hoy()[:7])

    def faltan(self):
        with self._cerrojo:
            return sum(d["faltan"] for dia, d in self.dias.items() if dia[:7] == hoy()[:7])

    def resto(self):
        """Lo que queda para hoy, o None si no hay tope."""
        with self._cerrojo:
            return None if self.tope is None else self.tope - self.del_dia()

    def lleno(self):
        r = self.resto()
        return r is not None and r <= 1e-9

    def cerca(self):
        return self.tope is not None and self.del_dia() >= self.tope * CERCA - 1e-9


class BarraGasto(QWidget):
    """Va donde las barras Sesión y Semana, cuando se usa una clave API."""

    def __init__(self, gasto, colores, al_tope):
        super().__init__()
        self.gasto, self.c = gasto, colores
        self.setMinimumWidth(330)
        self.setMaximumWidth(440)
        self.setFixedHeight(38)
        rejilla = QGridLayout(self)
        rejilla.setContentsMargins(0, 0, 0, 0)
        rejilla.setHorizontalSpacing(12)
        rejilla.setVerticalSpacing(0)
        self.cifras, self.nota = QLabel(), QLabel()
        self.b_tope, self.b_consola = QPushButton(), QPushButton("Consola ↗")
        self.b_tope.clicked.connect(lambda: al_tope())
        self.b_consola.clicked.connect(lambda: abrir(CONSOLA))
        self.b_consola.setToolTip("Abre platform.claude.com: ahí está el gasto de verdad")
        for b in (self.b_tope, self.b_consola):
            b.setStyleSheet(f"QPushButton {{ background: transparent; padding: 0; font-size: 12px; color: {colores['claro']};"
                            f" }} QPushButton:hover {{ color: {colores['texto']}; }}")
            b.setCursor(Qt.PointingHandCursor)
        for i, (e, b) in enumerate(((self.cifras, self.b_tope), (self.nota, self.b_consola))):
            e.setTextFormat(Qt.PlainText)
            rejilla.addWidget(e, i, 0)
            rejilla.addWidget(b, i, 1, Qt.AlignRight)
        rejilla.setColumnStretch(0, 1)
        gasto.cambiado.connect(self.refrescar)
        reloj = QTimer(self, interval=30000)  # para el cambio de día
        reloj.timeout.connect(self.refrescar)
        reloj.start()
        self.refrescar()

    def refrescar(self):
        g, c = self.gasto, self.c
        self.cifras.setText(f"Hoy ≈ {usd(g.del_dia())} · Este mes ≈ {usd(g.del_mes())}")
        color = c["rojo"] if g.lleno() else c["amarillo"] if g.cerca() else c["texto"]
        self.cifras.setStyleSheet(f"font-weight: bold; font-size: 12px; color: {color};")
        self.b_tope.setText("Poner tope" if g.tope is None else f"Tope: {usd(g.tope)}")
        faltan = g.faltan()
        self.nota.setText("Tope de hoy alcanzado: no se envía nada" if g.lleno() else
                          f"Cerca del tope: {g.del_dia() / g.tope * 100:.0f} %" if g.cerca() else
                          "Aproximado; falta algún dato" if faltan else "Aproximado, solo lo de KOLMENA")
        self.nota.setStyleSheet(f"font-size: 12px; color: {c['gris'] if color == c['texto'] and not faltan else c['amarillo'] if not g.lleno() else color};")
        ayuda = ["Lo calcula Claude Code: es aproximado, y la factura está en la consola de Anthropic.",
                 "Solo cuenta lo hecho en KOLMENA con clave API, también en chats que ya hayas borrado."]
        if faltan:
            ayuda.append(f"De {faltan} respuesta{'s' if faltan != 1 else ''} de este mes no ha llegado el coste entero: "
                         "habrás gastado algo más.")
        self.setToolTip("\n".join([*ayuda, *([g.aviso] if g.aviso else [])]))


class DialogoTope(QDialog):
    def __init__(self, padre, gasto, colores):
        super().__init__(padre)
        self.gasto = gasto
        self.setWindowTitle("Tope de gasto diario")
        self.setFixedWidth(500)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(22, 20, 22, 18)
        caja.setSpacing(12)
        self.titulo = QLabel(wordWrap=True)
        self.titulo.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {colores['amarillo']};")
        self.titulo.setText(f"Hoy ya has llegado a tu tope de {usd(gasto.tope)}: llevas {usd(gasto.del_dia())}.\nNo sale "
                            "ningún mensaje más, ni tuyo ni entre chats. Puedes subirlo, quitarlo o esperar a mañana."
                            if gasto.lleno() else "")
        self.titulo.setVisible(gasto.lleno())
        self.poner = QCheckBox("Poner un tope diario")
        self.cuanto = QDoubleSpinBox(minimum=0.01, maximum=9999, decimals=2, singleStep=1, suffix=" $")
        self.cuanto.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.cuanto.setFrame(False)
        self.cuanto.setFixedSize(110, 32)
        self.cuanto.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.cuanto.setValue(gasto.tope or 5)
        self.poner.setChecked(gasto.tope is not None)
        self.cuanto.setEnabled(gasto.tope is not None)
        self.poner.toggled.connect(self.cuanto.setEnabled)
        fila = QHBoxLayout()
        fila.addWidget(self.poner)
        fila.addWidget(self.cuanto)
        fila.addStretch()
        texto = QLabel("El coste se sabe al acabar cada respuesta, así que puede pasarse un poco, y más con varios chats a la "
                       "vez. Lo que esperaba en cola no se envía solo después: tendrás que escribirlo otra vez.\n\n"
                       "El límite seguro es el de la consola de Anthropic. Ponlo también allí.", wordWrap=True)
        texto.setTextFormat(Qt.PlainText)
        botones = QHBoxLayout()
        consola, guardar, cancelar = QPushButton("Consola ↗"), QPushButton("Guardar"), QPushButton("Cancelar")
        guardar.setObjectName("principal")
        consola.clicked.connect(lambda: abrir(CONSOLA))
        guardar.clicked.connect(self._guardar)
        cancelar.clicked.connect(self.reject)
        botones.addWidget(consola)
        botones.addStretch()
        for b in (guardar, cancelar):
            botones.addWidget(b)
        for b in (consola, guardar, cancelar):
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
        caja.addWidget(self.titulo)
        caja.addLayout(fila)
        caja.addWidget(texto)
        caja.addLayout(botones)
        for e in (self.titulo, texto):
            e.setMinimumHeight(e.heightForWidth(456) if e.text() else 0)
        self.setAttribute(Qt.WA_DeleteOnClose)

    def _guardar(self):
        self.cuanto.interpretText()
        self.gasto.poner_tope(round(self.cuanto.value(), 2) if self.poner.isChecked() else None)
        self.accept()
