"""KOLMENA: un tablón de chats de Claude que se arrastran, se escriben y se unen entre sí."""
import html
import json
import math
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QLockFile, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QMouseEvent, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap, QPolygonF, QRadialGradient,
                           QTextCursor)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QFrame, QGraphicsItem, QGraphicsPathItem,
                               QGraphicsProxyWidget, QGraphicsScene, QGraphicsView, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QRadioButton, QScrollArea, QTabBar, QTextBrowser, QToolButton, QVBoxLayout, QWidget, QSplitter)

import conexion
import limite
import precios
from bienvenida import Bienvenida, en_hilo
from conversaciones import Conversaciones
from dictado import ABRIENDO, ESCRIBIENDO, OYENDO, QUIETO, Dictado
from flujos import ERROR, PARADO, PARANDO, TRABAJANDO, Chat, Kerminal, Tablon
from gasto import BarraGasto, DialogoTope, Gasto, abrir, hoy
from motor import ENCARGAR, MIRAR, Motor
from uso import CADA, BarrasUso, LectorUso

sys.path.append(str(Path(__file__).resolve().parent / "KERMINAL-KOLMENA"))
import tarjeta  # noqa: E402

DATOS = Path(os.environ.get("KOLMENA_DATOS", Path(__file__).resolve().parent / "datos"))
# La misma paleta que el tablón de IBERUS
FONDO, SUPERFICIE, SUPERFICIE2, BORDE, PUNTOS = "#0c0a14", "#15111f", "#1d1729", "#2d2440", "#2a2140"
TEXTO, GRIS, ACENTO, ACENTO_CLARO = "#f1edff", "#8f87a8", "#8b3dff", "#a160ff"
ROJO, AMARILLO, VERDE, AZUL = "#ff4d6d", "#ffd166", "#06d6a0", "#4cc9f0"
NECESITA = "necesita"
AVISO_CLAVE = ("Ojo: esta orden no tiene límite de carpeta y podría pedir tu clave API al llavero. Permítela solo si "
               "entiendes lo que hace.")
ESTADOS = {PARADO: ("Parado", GRIS), TRABAJANDO: ("Trabajando", ACENTO_CLARO), PARANDO: ("Parando", AMARILLO),
           ERROR: ("Error", ROJO), NECESITA: ("Te necesita", AMARILLO)}
MODELOS = [("El de siempre", ""), ("Haiku (gasta menos)", "haiku"), ("Sonnet", "sonnet"), ("Opus", "opus")]
ESFUERZOS = [("El de siempre", ""), ("Bajo (más rápido, gasta menos)", "low"), ("Medio", "medium"), ("Alto", "high"),
             ("Muy alto", "xhigh"), ("Máximo (más lento, gasta más)", "max")]
QUIEN = {"tu": ("Tú", ACENTO_CLARO), "claude": ("Claude", VERDE), "chat": ("Otro chat", AZUL),
         "uso": ("", GRIS), "aviso": ("Aviso", AMARILLO)}
ESTILO = f"""
* {{ font-family: "Noto Sans"; font-size: 13px; color: {TEXTO}; }}
QMainWindow, QDialog, QMessageBox {{ background: {FONDO}; }}
#barra {{ background: {SUPERFICIE}; border-bottom: 1px solid {BORDE}; }}
#tarjeta {{ background: {SUPERFICIE}; border: 2px solid {BORDE}; border-radius: 10px; }}
#tarjeta[espera="true"] {{ border-color: {AMARILLO}; }}
#permiso {{ background: {SUPERFICIE2}; border: 1px solid {AMARILLO}; border-radius: 6px; }}
#cabecera, #permiso QWidget, #tarjeta QLabel {{ background: transparent; }}
#nombre {{ font-weight: bold; font-size: 15px; }}
QPushButton {{ background: {SUPERFICIE2}; border: none; border-radius: 6px; padding: 7px 13px; }}
QPushButton:hover {{ background: {BORDE}; }}
QPushButton:disabled {{ color: {GRIS}; }}
QPushButton#principal {{ background: {ACENTO}; font-weight: bold; }}
QPushButton#principal:hover {{ background: {ACENTO_CLARO}; }}
QPushButton#peligro {{ background: {ROJO}; color: {FONDO}; font-weight: bold; }}
QPushButton#libre {{ background: transparent; border: 1px solid {ACENTO_CLARO}; color: {ACENTO_CLARO}; font-weight: bold; }}
QPushButton#libre:hover {{ background: {BORDE}; }}
QPushButton#discreto {{ color: {GRIS}; }}
QPushButton#libre, QPushButton#discreto {{ padding: 4px 10px; }}
QTextBrowser, QPlainTextEdit, QLineEdit, QComboBox, QListWidget {{ background: {SUPERFICIE2}; border: 1px solid {BORDE};
    border-radius: 6px; padding: 5px; selection-background-color: {ACENTO}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {GRIS}; background: {SUPERFICIE}; }}
QPlainTextEdit:focus, QLineEdit:focus {{ border-color: {ACENTO}; }}
QComboBox QAbstractItemView, QMenu {{ background: {SUPERFICIE2}; border: 1px solid {BORDE}; }}
QMenu::item {{ padding: 6px 18px; }} QMenu::item:selected {{ background: {ACENTO}; }}
QRadioButton::indicator, QCheckBox::indicator {{ width: 12px; height: 12px; border: 2px solid {GRIS}; background: {FONDO}; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QRadioButton::indicator:checked, QCheckBox::indicator:checked {{ background: {ACENTO}; border-color: {TEXTO}; }}
#linea {{ background: {FONDO}; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: {SUPERFICIE}; color: {GRIS}; border: 1px solid {BORDE}; border-bottom: none; padding: 6px 14px;
    margin: 5px 3px 0 0; border-top-left-radius: 8px; border-top-right-radius: 8px; }}
QTabBar::tab:hover {{ background: {SUPERFICIE2}; }}
QTabBar::tab:selected {{ background: {SUPERFICIE2}; color: {TEXTO}; border-color: {ACENTO}; }}
QTabBar QToolButton {{ background: {SUPERFICIE2}; border: 1px solid {BORDE}; }}
QScrollArea {{ border: none; }}
QScrollBar {{ background: transparent; width: 8px; height: 8px; }}
QScrollBar::handle {{ background: {BORDE}; border-radius: 4px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
"""


def boton(texto, funcion, nombre="", ayuda=""):
    b = QPushButton(texto)
    b.setObjectName(nombre)
    b.setToolTip(ayuda)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    b.clicked.connect(lambda: funcion())
    return b


def plano(texto):
    """Etiqueta que nunca interpreta el texto como HTML."""
    e = QLabel(texto)
    e.setTextFormat(Qt.PlainText)
    e.setWordWrap(True)
    return e


def mensaje(padre, icono_, titulo, texto, botones=QMessageBox.Ok, defecto=QMessageBox.NoButton):
    """Un mensaje para enseñar con exec(). Su texto se puede seleccionar, pero no tiene enlaces: así Qt
    no añade «Copiar la ubicación del enlace» al clic derecho."""
    d = QMessageBox(icono_, titulo, "", botones, padre)
    d.setTextFormat(Qt.PlainText)
    d.setText(texto)
    d.setTextInteractionFlags(Qt.TextSelectableByMouse)
    d.setDefaultButton(defecto)
    d.finished.connect(d.deleteLater)
    return d


class Asa(QLabel):
    """Zona de la tarjeta que se arrastra. Dónde está el ratón lo sabe la vista: aquí, con zoom, Qt lo da mal."""
    empieza, mueve, suelta = Signal(), Signal(), Signal()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            ev.accept()
            self.empieza.emit()

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.LeftButton:
            self.mueve.emit()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.suelta.emit()


class Ruta(QLabel):
    """Una ruta en una línea: si no cabe, se recorta por delante y se sigue viendo el final."""

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setPen(QColor(GRIS))
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.ElideLeft, self.width()))


class Resumen(QLabel):
    """Si no cabe, se recorta en vez de ensanchar la ventana; entero, al pasar el ratón."""

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setPen(QColor(GRIS))
        p.drawText(self.rect(), Qt.AlignRight | Qt.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width()))


class BarraArriba(QFrame):
    """El uso va centrado en la ventana, digan lo que digan los lados. Solo se aparta del centro si,
    con la ventana estrecha, se montaría encima de ellos."""
    MARGEN, HUECO, SEPARA = 9, 6, 16
    RESUMEN = 110  # lo que se le guarda al resumen antes de encoger las barras

    def __init__(self, izquierda, uso, resumen, parar):
        super().__init__(objectName="barra")
        self.izquierda, self.uso, self.resumen, self.parar = izquierda, uso, resumen, parar
        for w in (*izquierda, uso, resumen, parar):
            w.setParent(self)

    def poner_centro(self, w):
        """Las barras de uso o el gasto: solo se ve uno."""
        if w is not self.uso:
            self.uso.hide()
            w.setParent(self)
            self.uso = w
        w.show()
        self.setMinimumWidth(self.minimumSizeHint().width())
        self.resizeEvent(None)

    def _lados(self):
        izquierda = self.MARGEN + sum(b.sizeHint().width() + self.HUECO for b in self.izquierda) + self.SEPARA
        return izquierda, self.SEPARA + self.HUECO + self.parar.sizeHint().width() + self.MARGEN

    def minimumSizeHint(self):
        return QSize(sum(self._lados()) + self.uso.minimumWidth(), self.sizeHint().height())

    def sizeHint(self):
        return QSize(1000, max(self.parar.sizeHint().height(), self.uso.height()) + 18)

    def resizeEvent(self, _ev):
        def poner(w, x, ancho, alto):
            w.setGeometry(round(x), (self.height() - alto) // 2, round(ancho), alto)
        total, x = self.width(), self.MARGEN
        for b in self.izquierda:
            poner(b, x, b.sizeHint().width(), b.sizeHint().height())
            x += b.sizeHint().width() + self.HUECO
        izquierda, derecha = self._lados()
        cabe = total - 2 * max(izquierda, derecha + self.RESUMEN)
        ancho = max(self.uso.minimumWidth(), min(self.uso.maximumWidth(), cabe))
        x = max(izquierda, min((total - ancho) / 2, total - derecha - ancho))
        poner(self.uso, x, ancho, self.uso.height())
        fin = total - self.MARGEN - self.parar.sizeHint().width()
        poner(self.parar, fin, self.parar.sizeHint().width(), self.parar.sizeHint().height())
        inicio = x + ancho + self.SEPARA
        poner(self.resumen, inicio, max(0, fin - self.HUECO - inicio), self.uso.height())


class Pestanas(QTabBar):
    """La línea de los tablones. Si no caben, se desplaza con la rueda o con las flechas."""

    def __init__(self):
        super().__init__(movable=True, expanding=False, usesScrollButtons=True, drawBase=False)
        self.setElideMode(Qt.ElideNone)  # antes desplazarse que dejar los nombres en «Tabl…»
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setFocusPolicy(Qt.NoFocus)
        self.setIconSize(QSize(16, 16))

    def minimumSizeHint(self):
        """Qt reserva sitio para las flechas aunque no hagan falta, y separaría el «+» de las pestañas."""
        m = super().minimumSizeHint()
        return QSize(min(m.width(), self.sizeHint().width()), m.height())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        QTimer.singleShot(0, self, self.acomodar)

    def tabLayoutChange(self):
        super().tabLayoutChange()
        QTimer.singleShot(0, self, self.acomodar)

    def acomodar(self):
        """Si se ha quedado desplazada de más, con un hueco tras la última, vuelve a su sitio."""
        if not self.count() or QApplication.mouseButtons():
            return
        flecha = self.findChild(QToolButton, "ScrollLeftButton")
        fin = flecha.x() if flecha and flecha.isVisible() else self.width()
        if self.tabRect(0).x() < 0 and self.tabRect(self.count() - 1).right() < fin - 8:
            actual, antes = self.currentIndex(), self.blockSignals(True)
            self.setCurrentIndex(0)
            self.setCurrentIndex(self.count() - 1)  # el final, pegado a la derecha
            self.setCurrentIndex(actual)
            self.blockSignals(antes)

    def wheelEvent(self, ev):  # la de serie cambia de tablón, y es fácil hacerlo sin querer
        d = ev.angleDelta().y() or ev.angleDelta().x()
        flecha = self.findChild(QToolButton, "ScrollLeftButton" if d > 0 else "ScrollRightButton")
        if d and flecha and flecha.isVisible() and flecha.isEnabled():
            flecha.click()
        ev.accept()


def rotulo(nombre):
    """El nombre para una pestaña: corto, y con los «&» tal cual."""
    return (nombre if len(nombre) <= 26 else nombre[:25] + "…").replace("&", "&&")


def icono_aviso():
    """La misma exclamación amarilla que «Te necesita»."""
    mapa = QPixmap(32, 32)
    mapa.fill(Qt.transparent)
    p = QPainter(mapa)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(AMARILLO))
    p.drawEllipse(1, 1, 30, 30)
    p.setPen(QPen(QColor(FONDO), 4.5, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(16, 8, 16, 17)
    p.drawPoint(16, 24)
    p.end()
    return QIcon(mapa)


class Pastilla(QWidget):
    """El estado de un chat: icono y texto. Solo se mueve (y solo gasta) mientras trabaja."""

    def __init__(self):
        super().__init__()
        self.estado, self.cola, self.giro = PARADO, 0, 0
        self.letra = QFont("Noto Sans")
        self.letra.setPixelSize(12)
        self.letra.setBold(True)
        self.setFixedHeight(26)
        self._reloj = QTimer(self, interval=50)
        self._reloj.timeout.connect(self._girar)

    def _girar(self):
        self.giro = (self.giro + 15) % 360
        self.update(0, 0, 26, 26)  # solo el icono

    def poner(self, estado, cola):
        self.estado, self.cola = estado, cola
        if estado == TRABAJANDO and not self._reloj.isActive():
            self._reloj.start()
        elif estado != TRABAJANDO:
            self._reloj.stop()
        self.setFixedWidth(QFontMetrics(self.letra).horizontalAdvance(self.texto()) + 38)
        self.setToolTip(f"{ESTADOS[estado][0]}" + (f", con {cola} mensajes en cola" if cola else ""))
        self.update()

    def texto(self):
        return ESTADOS[self.estado][0] + (f"  +{self.cola}" if self.cola else "")

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color, macizo = QColor(ESTADOS[self.estado][1]), self.estado == NECESITA
        fondo, borde = QColor(color), QColor(color)
        if not macizo:  # solo «Te necesita» va relleno: es el que tiene que saltar a la vista
            fondo.setAlphaF(0.13)
            borde.setAlphaF(0.45)
        p.setPen(QPen(borde, 1))
        p.setBrush(fondo)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12.5, 12.5)
        tinta = QColor(FONDO) if macizo else color
        centro = QPointF(16, 13)
        p.setFont(self.letra)
        if self.estado == TRABAJANDO:
            aro = QRectF(10.5, 7.5, 11, 11)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(borde, 2))
            p.drawEllipse(aro)
            p.setPen(QPen(QColor(TEXTO), 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(aro, -self.giro * 16, 110 * 16)
        elif self.estado == PARADO:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(tinta, 2))
            p.drawEllipse(centro, 4, 4)
        elif self.estado == PARANDO:
            p.setPen(Qt.NoPen)
            p.setBrush(tinta)
            p.drawRoundedRect(QRectF(12, 9, 8, 8), 2, 2)
        else:  # error y te necesita: una exclamación en un círculo
            p.setPen(Qt.NoPen)
            p.setBrush(tinta)
            p.drawEllipse(centro, 7, 7)
            p.setPen(QPen(color if macizo else QColor(FONDO), 2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(16, 9.3), QPointF(16, 13.3))
            p.drawPoint(QPointF(16, 16.7))
        p.setPen(QColor(FONDO) if macizo else QColor(TEXTO) if self.estado == TRABAJANDO else color)
        p.drawText(self.rect().adjusted(28, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.texto())


def animar(ms, cada_paso, al_acabar, curva_=QEasingCurve.InOutSine):
    """De 0 a 1 en ms. Al acabar no queda nada en marcha."""
    a = QVariantAnimation(startValue=0.0, endValue=1.0, duration=ms, easingCurve=curva_)
    a.valueChanged.connect(cada_paso)
    a.finished.connect(al_acabar)
    a.start()
    return a


class ConEditar:
    """El menú de siempre del texto (copiar, pegar…) y, al final, editar el chat."""

    def contextMenuEvent(self, ev):
        self.menu = QMenu(self.window().v)  # el de Qt saldría dentro de la tarjeta, con su zoom
        normal = self.createStandardContextMenu()
        normal.setParent(self.menu)
        self.menu.addActions(normal.actions())
        self.menu.addSeparator()
        self.menu.addAction("Editar chat…", self.editar.emit)
        self.window().v.abrir_menu(self.menu)
        ev.accept()


class Charla(ConEditar, QTextBrowser):
    editar, teclea = Signal(), Signal(object)

    def keyPressEvent(self, ev):
        if ev.text().isprintable() and ev.text() and not ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            self.teclea.emit(ev)
        else:
            super().keyPressEvent(ev)


class Entrada(ConEditar, QPlainTextEdit):
    """Mantener el espacio dicta, como en Claude Code; pulsarlo una vez escribe un espacio."""
    enviar, editar = Signal(), Signal()
    dictar, soltar, dejar = Signal(), Signal(), Signal()  # empieza a mantenerlo, lo suelta, Esc
    dentro = Signal()  # se va a escribir aquí

    def __init__(self, **k):
        super().__init__(**k)
        self.pulsado = False  # el espacio, dictando
        self.rotulo = QLabel(self)
        self.rotulo.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.rotulo.hide()
        self._quitar = QTimer(self, singleShot=True, interval=5000)
        self._quitar.timeout.connect(lambda: self.rotular(""))

    def rotular(self, texto, color=AMARILLO, un_rato=False):
        """Una línea abajo, encima de lo que haya escrito."""
        self._quitar.stop()
        self.rotulo.setText(texto)
        self.rotulo.setStyleSheet(f"background: {SUPERFICIE2}; color: {color}; font-weight: bold; padding: 2px 9px;")
        self.rotulo.setVisible(bool(texto))
        self._colocar()
        if un_rato:
            self._quitar.start()

    def _colocar(self):
        alto = self.rotulo.sizeHint().height()
        self.rotulo.setGeometry(2, self.height() - alto - 2, self.width() - 4, alto)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._colocar()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Space and not ev.modifiers():
            if self.pulsado:
                return
            if ev.isAutoRepeat():
                self.pulsado = True
                self.textCursor().deletePreviousChar()  # el que ha escrito al empezar a pulsar
                self.dictar.emit()
                return
        if ev.key() == Qt.Key_Escape:
            self.dejar.emit()
        elif ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not ev.modifiers() & Qt.ShiftModifier:
            self.enviar.emit()
        else:
            super().keyPressEvent(ev)

    def _suelta(self):
        if self.pulsado:
            self.pulsado = False
            self.soltar.emit()

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self._suelta()
        super().keyReleaseEvent(ev)

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.dentro.emit()

    def focusOutEvent(self, ev):  # si se va a otra ventana, no llegaría a saberse que lo ha soltado
        self._suelta()
        super().focusOutEvent(ev)


class Permiso(QFrame):
    """Un permiso, o unas preguntas de Claude. Siempre contesta el usuario."""

    def __init__(self, herramienta, datos, contestar, aviso=""):
        super().__init__()
        self.setObjectName("permiso")
        self.contestar = contestar
        caja = QVBoxLayout(self)
        caja.setContentsMargins(8, 6, 8, 8)
        self.preguntas = datos.get("questions") if herramienta == "AskUserQuestion" else None
        pie = QHBoxLayout()
        if self.preguntas:
            caja.addWidget(plano("Claude te pregunta:"))
            dentro, self.grupos = QWidget(), []
            lista = QVBoxLayout(dentro)
            lista.setContentsMargins(0, 0, 0, 0)
            for p in self.preguntas:
                lista.addWidget(plano(p["question"]))
                grupo = QButtonGroup(self)
                grupo.setExclusive(not p.get("multiSelect"))
                for o in p.get("options", []):
                    b = (QCheckBox if p.get("multiSelect") else QRadioButton)(o["label"].replace("&", "&&"))
                    b.setProperty("opcion", o["label"])
                    b.setToolTip(html.escape(o.get("description", "")))
                    grupo.addButton(b)
                    lista.addWidget(b)
                otra = QLineEdit(placeholderText="Otra respuesta…")
                lista.addWidget(otra)
                self.grupos.append((p["question"], grupo, otra))
            zona = QScrollArea(widgetResizable=True)
            zona.setWidget(dentro)
            zona.setMinimumHeight(170)
            caja.addWidget(zona)
            pie.addWidget(boton("Responder", self._responder, "principal"))
            pie.addWidget(boton("No responder", lambda: contestar(False)))
        else:
            caja.addWidget(plano("Pide permiso para " + (
                "conectarse a internet:" if herramienta.startswith("SandboxNetworkAccess") else f"usar {herramienta}:")))
            # Entero, para que se vea exactamente lo que se aprueba
            detalle = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1)}"
                                for k, v in datos.items())
            self.detalle = QPlainTextEdit(detalle, readOnly=True)
            self.detalle.setFixedHeight(90)
            caja.addWidget(self.detalle)
            if aviso:
                self.aviso = plano(aviso)
                self.aviso.setStyleSheet(f"color: {AMARILLO};")
                caja.addWidget(self.aviso)
            pie.addWidget(boton("Permitir esta vez", lambda: contestar(True), "principal"))
            pie.addWidget(boton("Denegar", lambda: contestar(False)))
        pie.addStretch()
        caja.addLayout(pie)

    def _responder(self):
        respuestas = {}
        for pregunta, grupo, otra in self.grupos:
            elegidas = [b.property("opcion") for b in grupo.buttons() if b.isChecked()]
            if otra.text().strip():
                elegidas = (elegidas if not grupo.exclusive() else []) + [otra.text().strip()]
            if not elegidas:
                otra.setFocus()
                return
            respuestas[pregunta] = ", ".join(elegidas)
        self.contestar(respuestas)


class Tarjeta(QFrame):
    def __init__(self, chat, ventana):
        super().__init__()
        self.setObjectName("tarjeta")
        self.chat, self.v = chat, ventana
        self.permisos = {}
        caja = QVBoxLayout(self)
        caja.setContentsMargins(10, 8, 10, 6)
        caja.setSpacing(6)
        arriba = QHBoxLayout()
        self.nombre = Asa()
        self.nombre.setObjectName("nombre")
        self.nombre.setTextFormat(Qt.PlainText)
        self.nombre.setCursor(Qt.SizeAllCursor)
        self.nombre.setMinimumWidth(60)
        self.nombre.empieza.connect(self._coger)
        self.nombre.mueve.connect(self._mover)
        self.nombre.suelta.connect(self.v.guardar_luego)
        arriba.addWidget(self.nombre, 1)
        self.b_antes = boton("↺", lambda: self.v.elegir_conversacion(chat.id), "discreto",
                             "Seguir una conversación anterior, o empezar de cero")
        self.b_antes.setAccessibleName("Conversaciones anteriores")
        arriba.addWidget(self.b_antes)
        self.b_avisar = boton("", lambda: self.v.cambiar_avisar(chat.id))
        self.b_avisar.setAccessibleName("Avisar al terminar")
        self.b_avisar.setVisible(limite.AVISO.is_file())
        arriba.addWidget(self.b_avisar)
        self.b_parar = boton("Parar", lambda: self.v.tablon.parar(chat.id), ayuda="Corta la respuesta y vacía su cola")
        arriba.addWidget(self.b_parar)
        arriba.addWidget(boton("✕", lambda: self.v.borrar_chat(chat.id), ayuda="Quitar del tablón"))
        self.puerto = Asa("⬤➜")
        self.puerto.setStyleSheet(f"color: {ACENTO_CLARO}; font-size: 17px;")
        self.puerto.setCursor(Qt.CrossCursor)
        self.puerto.setToolTip("Arrastra hasta otro chat para unirlos")
        self.puerto.empieza.connect(lambda: self.v.hilo(chat.id))
        self.puerto.mueve.connect(lambda: self.v.hilo(chat.id))
        self.puerto.suelta.connect(lambda: self.v.soltar_hilo(chat.id))
        arriba.addWidget(self.puerto)
        caja.addLayout(arriba)
        self.estado = Pastilla()
        fila = QHBoxLayout()
        fila.addWidget(self.estado)
        fila.addStretch()
        self.b_libre = boton("", lambda: self.v.cambiar_libre(chat.id))
        fila.addWidget(self.b_libre)
        caja.addLayout(fila)
        self.charla = Charla(openLinks=False)
        self.charla.editar.connect(lambda: self.v.editar_chat(chat.id))
        # Solo seleccionar: sin enlaces, Qt no añade «Copiar la ubicación del enlace» al clic derecho
        self.charla.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.charla.document().setMaximumBlockCount(4000)
        caja.addWidget(self.charla, 1)
        self.zona = QVBoxLayout()
        caja.addLayout(self.zona)
        abajo = QHBoxLayout()
        self.entrada = Entrada(placeholderText="Escribe, o mantén espacio para dictar\nMayús+Intro: otra línea")
        self.entrada.setFixedHeight(58)
        self.entrada.enviar.connect(self.enviar)
        self.entrada.dictar.connect(lambda: self.v.dictado.empezar(chat.id, self.v.elegida))
        self.entrada.soltar.connect(lambda: self.v.dictado.chat == chat.id and self.v.dictado.acabar())
        self.entrada.dejar.connect(lambda: self.v.dictado.chat == chat.id and self.v.dictado.cancelar())
        self.entrada.dentro.connect(lambda: self.v.dictado.preparar(self.v.elegida))
        self.charla.teclea.connect(self._a_la_entrada)
        self.entrada.editar.connect(lambda: self.v.editar_chat(chat.id))
        abajo.addWidget(self.entrada, 1)
        abajo.addWidget(boton("Enviar", self.enviar, "principal"))
        caja.addLayout(abajo)
        pie = QHBoxLayout()
        self.carpeta = Ruta()
        self.carpeta.setTextFormat(Qt.PlainText)
        self.carpeta.setMinimumWidth(40)
        self.carpeta.setStyleSheet("font-size: 12px;")
        pie.addWidget(self.carpeta, 1)
        self.esquina = Asa("◢")
        self.esquina.setStyleSheet(f"color: {GRIS};")
        self.esquina.setCursor(Qt.SizeFDiagCursor)
        self.esquina.empieza.connect(self._coger)
        self.esquina.mueve.connect(self._estirar)
        self.esquina.suelta.connect(self.v.guardar_luego)
        pie.addWidget(self.esquina)
        caja.addLayout(pie)
        self.setMinimumSize(320, 300)
        self.resize(chat.ancho, chat.alto)
        for quien, texto in chat.mensajes:
            self.poner(quien, texto)
        self.refrescar()
        self.refrescar_dictado()

    def enviar(self):
        texto = self.entrada.toPlainText().strip()
        if texto and not self.v.puede_enviar():
            self.v.avisar_tope()  # y lo escrito se queda donde está
        elif texto:
            self.entrada.clear()
            self.v.tablon.escribir(self.chat.id, texto)

    def _a_la_entrada(self, ev):
        """Con el chat pulsado se puede escribir o dictar, aunque el clic haya sido en la conversación."""
        self.entrada.setFocus()
        QApplication.sendEvent(self.entrada, ev)

    def mousePressEvent(self, ev):
        self.entrada.setFocus()
        super().mousePressEvent(ev)

    def refrescar_dictado(self):
        d = self.v.dictado
        estado = d.estado if d.chat == self.chat.id else QUIETO
        barras = round(d.nivel * 8)
        self.entrada.rotular({QUIETO: "", ABRIENDO: "Sigue pulsando…", ESCRIBIENDO: "Pasándolo a texto…",
                              OYENDO: f"Te escucho {'▮' * barras}{'▯' * (8 - barras)}  Suelta al acabar"}[estado],
                             ROJO if estado == OYENDO else ACENTO_CLARO)

    def dictado(self, texto):
        """Donde esté el cursor, sin enviarlo: así se puede corregir antes."""
        cursor = self.entrada.textCursor()
        antes = self.entrada.toPlainText()[:cursor.selectionStart()]
        cursor.insertText((" " if antes and not antes[-1].isspace() else "") + texto)
        self.entrada.setTextCursor(cursor)
        self.entrada.setFocus()

    def poner(self, quien, texto):
        nombre, color = QUIEN[quien]
        barra = self.charla.verticalScrollBar()
        abajo = barra.value() >= barra.maximum() - 30
        cursor = QTextCursor(self.charla.document())
        cursor.movePosition(QTextCursor.End)
        cuerpo = html.escape(texto).replace("\n", "<br>")
        titulo = f'<b style="color:{color}">{nombre}</b><br>' if nombre else ""
        tono = GRIS if quien == "uso" else TEXTO
        if not self.charla.document().isEmpty():
            cursor.insertBlock()
        cursor.insertHtml(f'{titulo}<span style="color:{tono}; white-space:pre-wrap">{cuerpo}</span><br>')
        if abajo:
            barra.setValue(barra.maximum())

    def refrescar(self):
        t, c = self.v.tablon, self.chat
        self.nombre.setText(c.nombre)
        modelo = next((n for n, m in MODELOS if m == c.modelo), c.modelo)
        esfuerzo = next((n for n, e in ESFUERZOS if e == c.esfuerzo), c.esfuerzo)
        self.carpeta.setText(c.carpeta)
        self.carpeta.setToolTip(f"{html.escape(c.carpeta)}<br>Modelo: {html.escape(modelo)}<br>"
                                f"Esfuerzo: {html.escape(esfuerzo)}")
        self.estado.poner(NECESITA if self.permisos else t.estado[c.id], len(t.colas[c.id]))
        self.b_avisar.setText("🔔" if c.avisar else "🔕")
        self.b_avisar.setObjectName("libre" if c.avisar else "discreto")
        self.b_avisar.setToolTip("Sale el cartel cuando termine. Clic para apagarlo." if c.avisar else
                                 "Que salga el cartel cuando este chat termine")
        self.b_avisar.style().unpolish(self.b_avisar)
        self.b_avisar.style().polish(self.b_avisar)
        self.b_libre.setText("LIBRE EN SU CARPETA" if c.libre else "Dejar libre en su carpeta")
        self.b_libre.setObjectName("libre" if c.libre else "discreto")
        self.b_libre.setToolTip("No pide permisos, y no puede cambiar nada fuera de su carpeta. Clic para que te pregunte." if c.libre else
                                "Te pide permiso. Clic para que trabaje sin preguntarte, sin salir de su carpeta")
        self.b_libre.style().unpolish(self.b_libre)
        self.b_libre.style().polish(self.b_libre)
        self.b_parar.setEnabled(t.estado[c.id] == TRABAJANDO)
        # Apagado se tragaría el clic derecho: así le llega a la tarjeta
        self.b_parar.setAttribute(Qt.WA_TransparentForMouseEvents, t.estado[c.id] != TRABAJANDO)
        self.setProperty("espera", bool(self.permisos))
        self.style().unpolish(self)
        self.style().polish(self)

    def contextMenuEvent(self, ev):  # en la tarjeta, menos en sus textos, que tienen el suyo
        self.menu = QMenu(self.v)
        self.menu.addAction("Editar…", lambda: self.v.editar_chat(self.chat.id))
        self.menu.addAction("Eliminar…", lambda: self.v.borrar_chat(self.chat.id))
        self.v.abrir_menu(self.menu)
        ev.accept()

    # ---------- Permisos: de uno en uno ----------
    def pedir(self, numero, herramienta, datos):
        ojo = self.v.elegida == conexion.CLAVE and not self.chat.libre and limite.ejecuta(herramienta, datos)
        p = Permiso(herramienta, datos, lambda r: self.v.motor.contestar(numero, r), AVISO_CLAVE if ojo else "")
        self.permisos[numero] = p
        self.zona.addWidget(p)
        self._primero()

    def quitar_permiso(self, numero):
        p = self.permisos.pop(numero, None)
        if p:
            p.hide()
            p.deleteLater()
        self._primero()

    def _primero(self):
        for i, p in enumerate(self.permisos.values()):
            p.setVisible(i == 0)
        self.refrescar()

    # ---------- Arrastrar ----------
    def _coger(self):
        self.entrada.setFocus()
        self.v.al_frente(self.chat.id)
        self._desde = (self.v.vista.raton, self.chat.x, self.chat.y, self.width(), self.height())

    def _mover(self):
        p0, x, y, _a, _b = self._desde
        d = (self.v.vista.raton - p0) / self.v.vista.zoom
        self.chat.x, self.chat.y = x + d.x(), y + d.y()
        self.v.colocar(self.chat.id)

    def _estirar(self):
        p0, _x, _y, ancho, alto = self._desde
        d = (self.v.vista.raton - p0) / self.v.vista.zoom
        self.resize(max(320, int(ancho + d.x())), max(300, int(alto + d.y())))
        self.chat.ancho, self.chat.alto = self.width(), self.height()
        self.v.mover_hilos()


class Hilo(QGraphicsPathItem):
    """Una conexión: gris y a rayas, apagada; roja, encendida. Un clic la enciende o la apaga. La punta grande es por
    donde van los encargos; la azul del otro lado, lo que el primero ve del segundo."""

    def __init__(self, conexion, ventana):
        super().__init__()
        self.c, self.v = conexion, ventana
        self.luces = []  # envíos que se están viendo pasar
        self.inicio, self.medio, self.pildora = QPointF(), QPointF(), QRectF()
        self.punta, self.vuelta = QPolygonF(), QPolygonF()
        self.setCursor(Qt.PointingHandCursor)
        self.setZValue(-1)  # por detrás de las tarjetas: que no les tape los botones
        self.recolocar()

    def lanzar_luz(self, atras=False):
        """Un envío, o uno que mira al otro: la luz va hacia el que se entera. Solo es dibujo, ya ha pasado."""
        def acabar():
            self.luces.remove(luz)
            self.update()
            if self.scene():  # por si la han borrado mientras tanto
                self.v.destello(self.c.origen if atras else self.c.destino)
        luz = animar(850, lambda _t: self.update(), acabar)
        luz.atras = atras
        self.luces.append(luz)

    def _pintar_luz(self, p, t, atras):
        claro, fuerte = (AZUL, AZUL) if atras else (ACENTO_CLARO, ACENTO)
        p.setPen(Qt.NoPen)
        for i in range(14, -1, -1):  # la estela, de atrás hacia delante
            lugar = t - i * 0.012
            if lugar < 0:
                continue
            punto, radio = self.path().pointAtPercent(1 - lugar if atras else lugar), 17 - i * 0.9
            brillo = QRadialGradient(punto, radio)
            fuerza = 1 - i / 15
            for donde, color, alfa in ((0, "#ffffff" if i == 0 else claro, 1), (0.35, claro, 0.8), (1, fuerte, 0)):
                tono = QColor(color)
                tono.setAlphaF(alfa * fuerza)
                brillo.setColorAt(donde, tono)
            p.setBrush(brillo)
            p.drawEllipse(punto, radio, radio)

    def letrero(self):
        texto = "ENCENDIDA" if self.c.activa else "APAGADA"
        i = self.c.instruccion
        return texto + (f" · {i[:30]}{'…' if len(i) > 30 else ''}" if i else "")

    def recolocar(self):
        self.prepareGeometryChange()
        origen, destino = (html.escape(self.v.tablon.chats[i].nombre) for i in (self.c.origen, self.c.destino))
        self.setToolTip(f"<b>«{origen}» puede encargar cosas a «{destino}»</b>, solo en ese sentido.<br>"
                        "Los dos pueden ver lo que hace el otro.<br>"
                        "Clic: encender o apagar. Clic derecho: instrucción o borrar.")
        a, b = self.v.caja(self.c.origen), self.v.caja(self.c.destino)
        self.inicio = QPointF(a.right(), a.top() + self.v.enchufe(self.c, "origen"))
        fin = QPointF(b.left(), b.top() + self.v.enchufe(self.c, "destino"))
        contraria = self.v.tablon.entre(self.c.destino, self.c.origen)
        aparte = 40 if contraria and contraria.id < self.c.id else 0  # si las dos van por debajo, que no se tapen
        self.setPath(curva(self.inicio, fin, max(a.bottom(), b.bottom()) + 45 + aparte + fin.y() - b.top() - 28))
        self.punta = QPolygonF([fin, fin + QPointF(-22, -10), fin + QPointF(-22, 10)])
        self.vuelta = QPolygonF([self.inicio, self.inicio + QPointF(18, -8), self.inicio + QPointF(18, 8)])
        self.medio = self.path().pointAtPercent(0.5)
        ancho = 7.6 * len(self.letrero()) + 26
        self.pildora = QRectF(self.medio.x() - ancho / 2, self.medio.y() - 13, ancho, 26)
        self.update()

    def boundingRect(self):
        return self.path().boundingRect().united(self.pildora).adjusted(-18, -18, 18, 18)

    def shape(self):
        lapiz = QPainterPathStroker()
        lapiz.setWidth(16)
        s = lapiz.createStroke(self.path())
        s.addRect(self.pildora)
        return s

    def paint(self, p, _opcion, _widget=None):
        color = QColor(ROJO if self.c.activa else GRIS)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(color, 3, Qt.SolidLine if self.c.activa else Qt.DashLine, Qt.RoundCap))
        p.drawPath(self.path())
        p.setPen(QPen(color, 1.5))
        p.setBrush(color)
        p.drawPolygon(self.punta)
        azul = QColor(AZUL if self.c.activa else GRIS)
        p.setPen(QPen(azul, 1.5))
        p.setBrush(azul)
        p.drawPolygon(self.vuelta)
        p.setPen(QPen(color, 1.5))
        p.setBrush(QColor(FONDO))
        p.drawRoundedRect(self.pildora, 13, 13)
        p.setPen(QColor(TEXTO if self.c.activa else GRIS))
        letra = QFont("Noto Sans")
        letra.setPixelSize(12)
        letra.setBold(True)
        p.setFont(letra)
        p.drawText(self.pildora, Qt.AlignCenter, self.letrero())
        for luz in self.luces:
            self._pintar_luz(p, luz.currentValue(), luz.atras)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            ev.accept()
            self.v.alternar(self.c.id)

    def contextMenuEvent(self, ev):
        menu = QMenu(self.v)
        menu.addAction("Apagar" if self.c.activa else "Encender", lambda: self.v.alternar(self.c.id))
        menu.addAction("Instrucción…", lambda: self.v.editar_instruccion(self.c.id))
        menu.addAction("Borrar conexión", lambda: self.v.borrar_conexion(self.c.id))
        menu.popup(ev.screenPos())


def quitar_pieza(pieza):
    pieza.scene().removeItem(pieza)


def curva(a, b, fondo=None):
    """fondo: por dónde pasa el centro cuando va hacia atrás, para no quedar tapado."""
    lado = max(70, abs(b.x() - a.x()) / 2)
    c = QPainterPath(a)
    if fondo is not None and b.x() < a.x():
        baja = QPointF(0, (fondo - (a.y() + b.y()) / 2) / 0.75)
        c.cubicTo(a + QPointF(lado, 0) + baja, b - QPointF(lado, 0) + baja, b)
    else:
        c.cubicTo(a + QPointF(lado, 0), b - QPointF(lado, 0), b)
    return c


class Vista(QGraphicsView):
    def __init__(self, escena):
        super().__init__(escena)
        self.zoom = 1.0
        self.raton = QPointF()  # dónde está, dentro de la vista
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setFrameShape(QFrame.NoFrame)

    def focusNextPrevChild(self, siguiente):
        """El tabulador, en una terminal, es para la shell."""
        caja = self.scene().focusItem()
        if isinstance(caja, QGraphicsProxyWidget) and isinstance(caja.widget().focusWidget(), tarjeta.Terminal):
            return False
        return super().focusNextPrevChild(siguiente)

    def viewportEvent(self, ev):
        if isinstance(ev, QMouseEvent):
            self.raton = ev.position()
        return super().viewportEvent(ev)

    def acercar(self, cuanto):
        self.poner_zoom(self.zoom * cuanto)

    def poner_zoom(self, zoom):
        nuevo = min(1.6, max(0.3, zoom))
        self.scale(nuevo / self.zoom, nuevo / self.zoom)
        self.zoom = nuevo

    def wheelEvent(self, ev):
        encima = self.itemAt(ev.position().toPoint())
        if isinstance(encima, QGraphicsProxyWidget) and not ev.modifiers() & Qt.ControlModifier:
            super().wheelEvent(ev)
        else:
            self.acercar(1.0015 ** ev.angleDelta().y())
        ev.accept()

    def drawBackground(self, p, r):
        p.fillRect(r, QColor(FONDO))
        paso = 32
        while paso * self.zoom < 28:
            paso *= 2
        p.setPen(QPen(QColor(PUNTOS), 2 / self.zoom))
        x0, y0 = math.floor(r.left() / paso), math.floor(r.top() / paso)
        p.drawPoints([QPointF(x * paso, y * paso) for x in range(x0, math.ceil(r.right() / paso) + 1)
                      for y in range(y0, math.ceil(r.bottom() / paso) + 1)])


class DatosChat(QDialog):
    """Para crear un chat o, si se le da uno, para editarlo. ocupado() dice si ahora está trabajando."""

    def __init__(self, padre, carpeta, chat=None, ocupado=lambda: False, tabla=None):
        super().__init__(padre)
        self.chat, self.ocupado = chat, ocupado
        self.setWindowTitle("Editar chat" if chat else "Nuevo chat")
        f = QFormLayout(self)
        self.nombre = QLineEdit(chat.nombre if chat else "", placeholderText="Por ejemplo: Revisor")
        self.carpeta = QLineEdit(chat.carpeta if chat else carpeta)
        fila = QHBoxLayout()
        fila.addWidget(self.carpeta)
        self.elegir = boton("Elegir…", self._elegir)
        fila.addWidget(self.elegir)
        self.modelo = QComboBox()
        for nombre, valor in MODELOS:
            self.modelo.addItem(nombre, valor)
        if chat:
            if self.modelo.findData(chat.modelo) < 0:
                self.modelo.addItem(chat.modelo, chat.modelo)
            self.modelo.setCurrentIndex(self.modelo.findData(chat.modelo))
        self.esfuerzo = QComboBox()
        self.esfuerzo.setToolTip("Cuánto piensa antes de contestar. Si el modelo no admite ese nivel, Claude Code usa otro.")
        for nombre, valor in ESFUERZOS:
            self.esfuerzo.addItem(nombre, valor)
        if chat:
            self.esfuerzo.setCurrentIndex(max(0, self.esfuerzo.findData(chat.esfuerzo)))
        f.addRow("Nombre", self.nombre)
        f.addRow("Carpeta donde trabaja", fila)
        f.addRow("Modelo", self.modelo)
        if tabla:  # con clave API: lo que cuesta cada uno
            self.precio = plano("")
            self.precio.setStyleSheet(f"color: {GRIS};")
            self.precio.setMinimumHeight(4 * self.precio.fontMetrics().lineSpacing() + 6)
            self.precio.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            f.addRow("", self.precio)
            f.addRow("", boton("Página de precios ↗", lambda: abrir(precios.ENLACE), "discreto"))
            self.modelo.currentIndexChanged.connect(lambda: self.precio.setText(precios.texto(tabla, self.modelo.currentData())))
            self.precio.setText(precios.texto(tabla, self.modelo.currentData()))
        f.addRow("Esfuerzo", self.esfuerzo)
        self.nota = plano("")
        self.nota.setStyleSheet(f"color: {AMARILLO};")
        f.addRow(self.nota)
        botones = QDialogButtonBox()
        botones.addButton(boton("Guardar" if chat else "Crear", self._crear, "principal"), QDialogButtonBox.ActionRole)
        botones.addButton(boton("Cancelar", self.reject), QDialogButtonBox.ActionRole)
        f.addRow(botones)
        self.nombre.returnPressed.connect(self._crear)
        self.setMinimumWidth(520)
        self.finished.connect(self.deleteLater)  # que no siga por ahí, con su reloj, después de cerrarse
        self.carpeta.textChanged.connect(self._mirar)
        if chat:  # puede empezar o acabar de trabajar con esto abierto
            reloj = QTimer(self, interval=300)
            reloj.timeout.connect(self._mirar)
            reloj.start()
            self.finished.connect(reloj.stop)
        self._mirar()

    def otra_carpeta(self):
        return bool(self.chat) and Path(self.carpeta.text()).resolve() != Path(self.chat.carpeta).resolve()

    def _que_podra(self):
        """Lo que conlleva esa carpeta, si es nueva para el chat."""
        c = self.carpeta.text()
        if (self.chat and not (self.chat.libre and self.otra_carpeta())) or not (Path(c).is_absolute() and Path(c).is_dir()):
            return ""
        if limite.pega(c):
            return f"Te pedirá permiso para cada cosa. {limite.pega(c)}"
        return ("Trabajará sin pedirte permiso. Podrá cambiar y borrar todo lo que hay en esta carpeta, pero nada de fuera. "
                "Se quita con el botón «Libre en su carpeta».")

    def _mirar(self):
        ocupado = self.ocupado()
        for w in (self.carpeta, self.elegir, self.modelo, self.esfuerzo):
            w.setEnabled(not ocupado)
        antes = self.nota.text()
        self.nota.setText(
            "Está trabajando o tiene mensajes en cola: la carpeta, el modelo y el esfuerzo se podrán cambiar cuando termine."
            if ocupado else self._que_podra())
        self.nota.setVisible(bool(self.nota.text()))
        if self.nota.text() != antes:  # que la ventana crezca lo justo para que se lea entera
            self.nota.setMinimumHeight(self.nota.heightForWidth(self.minimumWidth() - 40) if self.nota.text() else 0)
            self.adjustSize()

    def _elegir(self):
        c = QFileDialog.getExistingDirectory(self, "Carpeta donde trabaja", self.carpeta.text())
        if c:
            self.carpeta.setText(c)

    def _crear(self):
        cambia = self.chat and (self.carpeta.text(), self.modelo.currentData(), self.esfuerzo.currentData()) != (
            self.chat.carpeta, self.chat.modelo, self.chat.esfuerzo)
        if not self.nombre.text().strip():
            self.nombre.setFocus()
        elif cambia and self.ocupado():
            mensaje(self, QMessageBox.Information, self.windowTitle(), "Ha empezado a trabajar: la carpeta, el modelo "
                    "y el esfuerzo se podrán cambiar cuando termine. Puedes esperar con esta ventana abierta.").exec()
        elif (cambia or not self.chat) and not (Path(self.carpeta.text()).is_absolute()
                                                and Path(self.carpeta.text()).is_dir()):
            mensaje(self, QMessageBox.Warning, self.windowTitle(), "Esa carpeta no existe.").exec()
        else:
            self.accept()


class Ventana(QMainWindow):
    def __init__(self, motor=None, lector=None):
        super().__init__()
        self.setWindowTitle("KOLMENA")
        self.resize(1500, 900)
        self.archivo = DATOS / "tablon.json"
        self.motor = motor or Motor()
        self.elegida = conexion.leer(DATOS)  # antes de guardar: así se sabe si ya había tablones
        self.gasto = self.motor.gasto = Gasto(DATOS)
        self.cartel, self.en_cartel = None, []  # el cartel abierto y los chats que nombra
        self.dictado = Dictado(self)
        self.dictado.cambiado.connect(lambda i: i in self.tarjetas and self.tarjetas[i].refrescar_dictado())
        self.dictado.dicho.connect(lambda i, texto: i in self.tarjetas and self.tarjetas[i].dictado(texto))
        self.dictado.pega.connect(lambda i, texto: i in self.tarjetas and self.tarjetas[i].entrada.rotular(texto, un_rato=True))
        self.tope_avisado = None  # (día, tope) del último aviso
        self.tablon = Tablon(self.motor, self._cambiado, self._mensaje, self._enviado, self.puede_enviar)
        self.motor.mirar, self.motor.recordar = self.tablon.ver, self.tablon.recordatorio
        self.tarjetas, self.cajas, self.hilos = {}, {}, {}
        self.kerminales, self.comandos, self.panel_ia = {}, None, None
        self.destellos = {}  # chat: (animación, marco)
        self.capa, self.hilo_suelto = 1, None

        centro = QWidget()
        caja = QVBoxLayout(centro)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(0)
        self.colores = {"texto": TEXTO, "gris": GRIS, "borde": BORDE, "acento": ACENTO, "claro": ACENTO_CLARO,
                              "amarillo": AMARILLO, "rojo": ROJO}
        self.uso = BarrasUso(self.colores)
        self.barra_gasto = BarraGasto(self.gasto, self.colores, self.cambiar_tope)
        self.gasto.cambiado.connect(self._gastado)
        self.resumen = Resumen("")
        linea = QFrame(objectName="linea")
        fila = QHBoxLayout(linea)
        fila.setContentsMargins(9, 0, 9, 0)
        fila.setSpacing(4)
        self.pestanas = Pestanas()
        self.pestanas.currentChanged.connect(self._pestana_elegida)
        self.pestanas.tabMoved.connect(self._pestana_movida)
        self.pestanas.customContextMenuRequested.connect(self._menu_pestana)
        fila.addWidget(self.pestanas)
        fila.addWidget(boton("+", self.nueva_hoja, "discreto", "Añadir un tablón"))
        fila.addStretch()
        caja.addWidget(linea)
        self.icono_aviso = icono_aviso()
        self.b_conexion = boton("", self.cambiar_conexion, "discreto", "Cómo se conecta KOLMENA a Claude: ver o cambiar")
        todo = QWidget()
        juntos = QHBoxLayout(todo)
        juntos.setContentsMargins(0, 0, 0, 0)
        juntos.setSpacing(BarraArriba.HUECO)
        juntos.addWidget(boton("LIMPIAR", self.limpiar, ayuda="Quita todos los chats y terminales del tablón abierto"))
        juntos.addWidget(boton("▶ ENCENDER TODO", self.encender_todo, "principal", "Enciende las conexiones, en todos los tablones"))
        juntos.addWidget(boton("■ PARAR TODO", self.parar_todo, "peligro", "Para los chats y apaga las conexiones, en todos los tablones"))
        self.barra = barra = BarraArriba([boton("+ Nuevo chat", self.pedir_chat, "principal"),
                             boton("+ KERMINAL", self.nuevo_kerminal, ayuda="Pone una terminal en el tablón, con tu lista de comandos"),
                             self.b_conexion],
                            self.uso, self.resumen, todo)
        caja.addWidget(barra)
        self.escenas = {}  # una por tablón; la vista enseña la del abierto
        self.vista = Vista(QGraphicsScene(self))
        self.vista_puesta = False
        self.reparto = QSplitter(Qt.Horizontal)  # a la derecha, el panel de IA de KERMINAL
        self.reparto.setChildrenCollapsible(False)
        self.reparto.addWidget(self.vista)
        caja.addWidget(self.reparto, 1)
        self.setCentralWidget(centro)

        self.lector = lector or LectorUso(self)
        self.lector.leido.connect(self.uso.poner)
        self.uso.caducado.connect(self._pedir_uso)
        reloj_uso = QTimer(self, interval=CADA * 1000)
        reloj_uso.timeout.connect(self._pedir_uso)
        reloj_uso.start()
        QTimer.singleShot(300, self, self._pedir_uso)
        self._reloj = QTimer(self, singleShot=True, interval=600)
        self._reloj.timeout.connect(self.guardar)
        self.motor.sesion.connect(self._sesion)
        self.motor.texto.connect(lambda i, t: self.tablon.anotar(i, "claude", t))
        self.motor.uso.connect(self._uso)
        self.motor.permiso.connect(self._permiso)
        self.motor.permiso_fuera.connect(self._permiso_fuera)
        self.motor.mirado.connect(self._mirado)
        self.motor.encargo.connect(self._encargo)
        self.motor.terminado.connect(self._terminado)
        self.motor.terminado.connect(lambda *_: self._pedir_uso())
        self.conectar(self.elegida)
        self.tablon.cargar(self.archivo)
        for h in self.tablon.hojas:
            self._poner_escena(h)
        for c in self.tablon.chats.values():
            self._poner_tarjeta(c)
            if c.libre:
                self.motor.libre(c.id, True)
        for c in self.tablon.conexiones.values():
            self._poner_hilo(c)
        for c in self.tablon.kerminales.values():
            self._poner_kerminal(c)
        self._poner_pestanas()
        self._resumir()
        self.vista.setScene(self.escenas[self.tablon.abierta])
        self.guardar()
        QTimer.singleShot(0, self, self._poner_vista)
        if self.gasto.aviso:
            QTimer.singleShot(0, self, lambda: mensaje(self, QMessageBox.Warning, "Gasto", self.gasto.aviso).open())

    # ---------- Conexión con Claude ----------
    def conectar(self, elegida, clave=""):
        self.elegida = elegida
        self.motor.conectar(elegida, clave)
        self.b_conexion.setText({conexion.SESION: "Conexión: sesión", conexion.CLAVE: "Conexión: clave API"}.get(
            elegida, "Conectar"))
        self.barra.poner_centro(self.barra_gasto if elegida == conexion.CLAVE else self.uso)
        if clave:
            self._revisar_precios()

    # ---------- Gasto con clave API ----------
    def puede_enviar(self):
        return self.elegida != conexion.CLAVE or not self.gasto.lleno()

    def cambiar_tope(self):
        for d in self.findChildren(DialogoTope):
            d.close()
        DialogoTope(self, self.gasto, self.colores).show()

    def avisar_tope(self):
        self.cambiar_tope()

    def _gastado(self):
        """Avisa una vez por día y por tope: al acercarse, en la barra de tareas; al llegar, con su ventana."""
        if self.elegida != conexion.CLAVE or not self.gasto.cerca():
            return
        aviso = hoy(), self.gasto.tope, self.gasto.lleno()
        if aviso != self.tope_avisado:
            self.tope_avisado = aviso
            if self.gasto.lleno():
                self.avisar_tope()
            QApplication.alert(self)

    def _revisar_precios(self):
        if precios.toca(DATOS):
            en_hilo(self, lambda: precios.revisar(DATOS), lambda _r: None)

    def _tabla_precios(self):
        if self.elegida != conexion.CLAVE:
            return None
        self._revisar_precios()
        return precios.leer(DATOS)

    def empezar(self):
        """Al abrir: si falta algo para conectarse, lo pide. Si no, no molesta."""
        def con_clave(clave):
            if isinstance(clave, str) and clave:
                self.conectar(conexion.CLAVE, clave)
            else:
                self.pedir_conexion(conexion.CLAVE)

        def con_sesion(estado):
            if self.elegida == conexion.SESION and estado == "no":
                self.pedir_conexion(aviso="Claude Code no tiene la sesión iniciada.")
        if not self.elegida:
            self.pedir_conexion()
        elif not conexion.programa():
            self.pedir_conexion(self.elegida)
        elif self.elegida == conexion.CLAVE:
            en_hilo(self, conexion.clave_guardada, con_clave)
        else:
            en_hilo(self, conexion.estado_sesion, con_sesion)

    def cambiar_conexion(self):
        if any(e in (TRABAJANDO, PARANDO) for e in self.tablon.estado.values()):
            mensaje(self, QMessageBox.Information, "Conexión", "Hay chats trabajando. La conexión se puede cambiar "
                    "cuando terminen o los pares.").exec()
        else:
            self.pedir_conexion()

    def pedir_conexion(self, directo="", aviso=""):
        d = Bienvenida(self, {"amarillo": AMARILLO}, self.elegida, directo, aviso)
        if d.exec():
            conexion.guardar(DATOS, d.elegida)
            self.conectar(d.elegida, d.clave)
            self._pedir_uso()
        d.deleteLater()

    # ---------- Tablones ----------
    def _poner_escena(self, hoja):
        self.escenas[hoja.id] = QGraphicsScene(-20000, -20000, 40000, 40000, self)

    def hoja(self, hoja_id=None):
        return next(h for h in self.tablon.hojas if h.id == (hoja_id or self.tablon.abierta))

    def _poner_pestanas(self):
        p = self.pestanas
        p.blockSignals(True)
        while p.count():
            p.removeTab(0)
        for h in self.tablon.hojas:
            i = p.addTab(rotulo(h.nombre))
            p.setTabData(i, h.id)
            if h.id == self.tablon.abierta:
                p.setCurrentIndex(i)
        p.blockSignals(False)
        self._avisar_pestanas()

    def _avisar_pestanas(self):
        """La exclamación, en los tablones con algún chat que necesita al usuario."""
        for i in range(self.pestanas.count()):
            h = self.hoja(self.pestanas.tabData(i))
            chats = self.tablon.de_hoja(h.id)
            esperan = sum(bool(self.tarjetas[c.id].permisos) for c in chats if c.id in self.tarjetas)
            trabajan = sum(self.tablon.estado[c.id] in (TRABAJANDO, PARANDO) for c in chats)
            texto = rotulo(h.nombre) + (f"  ({esperan})" if esperan else "")
            if self.pestanas.tabText(i) != texto:
                self.pestanas.setTabText(i, texto)
                self.pestanas.setTabIcon(i, self.icono_aviso if esperan else QIcon())
            self.pestanas.setTabToolTip(i, f"{html.escape(h.nombre)}<br>{len(chats)} chats · {trabajan} trabajando · "
                                           f"{esperan} te necesitan")

    def _pestana_elegida(self, i):
        if i >= 0:
            self.abrir_hoja(self.pestanas.tabData(i))

    def _pestana_movida(self, *_):
        orden = [self.pestanas.tabData(i) for i in range(self.pestanas.count())]
        self.tablon.hojas.sort(key=lambda h: orden.index(h.id))
        self.guardar_luego()

    def _menu_pestana(self, punto):
        i = self.pestanas.tabAt(punto)
        if i < 0:
            return
        hoja_id = self.pestanas.tabData(i)
        self.menu = QMenu(self)
        self.menu.addAction("Editar…", lambda: self.editar_hoja(hoja_id))
        self.menu.addAction("Eliminar…", lambda: self.eliminar_hoja(hoja_id))
        self.menu.popup(self.pestanas.mapToGlobal(punto))

    def _recordar_vista(self):
        if self.vista_puesta:
            h, p = self.hoja(), self.vista.mapToScene(self.vista.viewport().rect().center())
            h.x, h.y, h.zoom = p.x(), p.y(), self.vista.zoom

    def _poner_vista(self):
        h = self.hoja()
        self.vista_puesta = True
        self.vista.poner_zoom(h.zoom)
        if h.x is None:
            self.vista.centerOn(0, 0)
            self.ver_todo()
        else:
            self.vista.centerOn(h.x, h.y)

    def abrir_hoja(self, hoja_id):
        """Solo cambia lo que se ve: los chats de los demás tablones siguen a lo suyo."""
        if hoja_id == self.tablon.abierta:
            return
        self._recordar_vista()
        self.tablon.abierta = hoja_id
        self.vista.setScene(self.escenas[hoja_id])
        self._poner_vista()
        for i in range(self.pestanas.count()):  # sin rehacerlas: se puede estar arrastrando una
            if self.pestanas.tabData(i) == hoja_id:
                self.pestanas.setCurrentIndex(i)
        self.guardar_luego()

    def nueva_hoja(self):
        h = self.tablon.nueva_hoja()
        self._poner_escena(h)
        self._poner_pestanas()
        self.abrir_hoja(h.id)
        self.guardar()

    def editar_hoja(self, hoja_id):
        h = self.hoja(hoja_id)
        nombre, bien = QInputDialog.getText(self, "Editar tablón", "Nombre:", QLineEdit.Normal, h.nombre)
        if bien and nombre.strip():
            h.nombre = nombre.strip()
            self._poner_pestanas()
            self.guardar()

    def eliminar_hoja(self, hoja_id):
        h, chats = self.hoja(hoja_id), self.tablon.de_hoja(hoja_id)
        trabajan = sum(self.tablon.estado[c.id] in (TRABAJANDO, PARANDO) for c in chats)
        n = len(chats)
        terminales = [c.id for c in self.tablon.kerminales.values() if c.hoja == hoja_id]
        que = "Está vacío." if not n else ("Se quitará 1 chat, con su conversación." if n == 1 else
                                          f"Se quitarán {n} chats, con sus conversaciones y conexiones.")
        if terminales:
            que = (que if n else "") + f"\nSe cerrarán sus terminales KERMINAL ({len(terminales)}), con lo que tengan en marcha."
        if trabajan:
            que += f"\n{trabajan} {'está trabajando y se parará' if trabajan == 1 else 'están trabajando y se pararán'}."
        texto = (f"¿Eliminar «{h.nombre}»?\n\n{que}" + ("\n\nLos archivos de sus carpetas no se tocan." if n else ""))
        d = mensaje(self, QMessageBox.Warning, "Eliminar tablón", texto, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if d.exec() != QMessageBox.Yes:
            return
        self._vaciar(hoja_id)
        abierta = self.tablon.abierta
        self.tablon.quitar_hoja(hoja_id)
        for x in self.tablon.hojas:
            if x.id not in self.escenas:
                self._poner_escena(x)
        if self.tablon.abierta != abierta:
            self.vista.setScene(self.escenas[self.tablon.abierta])
            self._poner_vista()
        self.escenas.pop(hoja_id).deleteLater()
        self._poner_pestanas()
        self.guardar()

    def _vaciar(self, hoja_id):
        chats = self.tablon.de_hoja(hoja_id)
        for c in chats:  # antes todos parados: que ninguno le pase nada a otro mientras se quitan
            self.tablon.parar(c.id)
        for c in chats:
            self.quitar_chat(c.id)
        for i in [c.id for c in self.tablon.kerminales.values() if c.hoja == hoja_id]:
            self.quitar_kerminal(i)

    def limpiar(self):
        """Quita todo lo del tablón abierto. Las conversaciones siguen guardadas en Claude Code."""
        h = self.hoja(self.tablon.abierta)
        chats = self.tablon.de_hoja(h.id)
        terminales = [self.kerminales[c.id] for c in self.tablon.kerminales.values() if c.hoja == h.id]
        if not chats and not terminales:
            self.decir("Limpiar", f"«{h.nombre}» ya está vacío.")
            return
        texto = (f"¿Seguro que quieres quitar todo lo de «{h.nombre}»?\n\nChats: {len(chats)}, con sus conexiones\n"
                 f"Terminales KERMINAL: {len(terminales)}")
        trabajan = sum(self.tablon.estado[c.id] in (TRABAJANDO, PARANDO) for c in chats) + sum(t.ocupada() for t in terminales)
        if trabajan:
            texto += f"\n\nHay {trabajan} con algo en marcha, y se parará."
        texto += ("\n\nNo se borran las conversaciones con Claude (las recuperas con ↺ en un chat de la misma carpeta), "
                  "ni tus archivos, ni tu lista de comandos.")
        if self.preguntar("Limpiar", texto):
            self._vaciar(h.id)
            self.guardar()

    # ---------- Lo que llega del motor y de las reglas ----------
    def _sesion(self, chat_id, sesion):
        if chat_id in self.tablon.chats:
            self.tablon.chats[chat_id].sesion = sesion
            self.tablon.chats[chat_id].copia = False  # si lo era, ya es la suya
            self.guardar_luego()

    def _uso(self, chat_id, herramienta, datos):
        if herramienta == ENCARGAR:  # se anota al salir, en _encargo
            return
        if herramienta == MIRAR:
            self.tablon.anotar(chat_id, "uso", f"👁 Mira a «{datos['chat']}»" if datos.get("chat") else "👁 Mira a los chats unidos")
            return
        detalle = next((str(datos[k]) for k in ("command", "file_path", "pattern", "url", "description") if k in datos), "")
        self.tablon.anotar(chat_id, "uso", f"⚙ {herramienta} {detalle[:200]}")

    def _terminado(self, chat_id, bien, texto):
        t = self.tablon
        cortado = t.estado.get(chat_id) == PARANDO  # lo ha parado el usuario: ya lo sabe
        t.terminado(chat_id, bien, texto)
        if not cortado and chat_id in t.chats and t.chats[chat_id].avisar and t.estado[chat_id] in (PARADO, ERROR):
            self._sacar_cartel(chat_id)

    def _sacar_cartel(self, chat_id):
        """Uno solo cada vez: si aún hay uno puesto, se cambia por otro que nombre también a este chat."""
        abierto = self.cartel is not None and self.cartel.poll() is None
        self.en_cartel = [i for i in self.en_cartel if i in self.tablon.chats] if abierto else []
        if chat_id in self.en_cartel:
            return
        self.en_cartel.append(chat_id)
        if abierto:
            self.cartel.terminate()
            self.cartel.wait()
        nombres = [self.tablon.chats[i].nombre for i in self.en_cartel]
        fallo = self.tablon.estado[chat_id] == ERROR
        if len(nombres) > 1:
            orden = [f"{len(nombres)} CHATS HAN TERMINADO", ", ".join(nombres)]
        else:
            orden = ["UN CHAT SE HA PARADO POR UN ERROR" if fallo else "UN CHAT HA TERMINADO", nombres[0]]
        try:
            self.cartel = subprocess.Popen([sys.executable, str(limite.AVISO), *orden], start_new_session=True,
                                           env={**os.environ, "AVISO_IMAGENES": "/dev/null"}, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.tablon.anotar(chat_id, "aviso", "No se ha podido sacar el cartel.")

    def cambiar_avisar(self, chat_id):
        c = self.tablon.chats[chat_id]
        c.avisar = not c.avisar
        self.tarjetas[chat_id].refrescar()
        self.guardar()

    def _permiso(self, chat_id, numero, herramienta, datos):
        if chat_id in self.tarjetas:
            self.tarjetas[chat_id].pedir(numero, herramienta, datos)
            self._resumir()
        else:
            self.motor.contestar(numero, False)

    def _permiso_fuera(self, chat_id, numero):
        if chat_id in self.tarjetas:
            self.tarjetas[chat_id].quitar_permiso(numero)
            self._resumir()

    def _mensaje(self, chat_id, quien, texto):
        if chat_id in self.tarjetas:
            self.tarjetas[chat_id].poner(quien, texto)
        self.guardar_luego()

    def _cambiado(self, chat_id):
        if chat_id in self.tarjetas:
            self.tarjetas[chat_id].refrescar()
        self._resumir()

    def _enviado(self, conexion_id):
        self.hilos[conexion_id].lanzar_luz()

    def _encargo(self, chat_id, nombre, texto, contestar):
        bien, respuesta = self.tablon.encargar(chat_id, nombre, texto)
        self.tablon.anotar(chat_id, "uso", f"➜ Encargo para «{nombre}»:\n{texto}" if bien else f"➜ {respuesta}")
        contestar((bien, respuesta))

    def _mirado(self, chat_id, conexiones):
        for i in conexiones:
            if i in self.hilos:  # del que se mira al que mira
                self.hilos[i].lanzar_luz(self.hilos[i].c.origen == chat_id)

    def destello(self, chat_id):
        """El borde de la tarjeta se enciende y se apaga: le acaba de llegar algo."""
        if chat_id not in self.cajas or chat_id in self.destellos:
            return
        caja = self.cajas[chat_id]
        forma = QPainterPath()
        forma.addRoundedRect(QRectF(QPointF(), caja.size()).adjusted(-2, -2, 2, 2), 12, 12)
        marco = QGraphicsPathItem(forma, caja)  # hija de la tarjeta: se mueve con ella
        marco.setPen(QPen(QColor(ACENTO_CLARO), 7))
        marco.setAcceptedMouseButtons(Qt.NoButton)

        def paso(t):
            if chat_id in self.cajas:
                marco.setOpacity(1 - t)

        def acabar():
            del self.destellos[chat_id]
            if chat_id in self.cajas:
                quitar_pieza(marco)
        self.destellos[chat_id] = animar(450, paso, acabar, QEasingCurve.OutQuad), marco

    def _pedir_uso(self):
        if self.elegida == conexion.SESION and self.isVisible() and not self.isMinimized():
            self.lector.pedir()

    def _resumir(self):
        trabajan = sum(e in (TRABAJANDO, PARANDO) for e in self.tablon.estado.values())
        esperan = sum(bool(t.permisos) for t in self.tarjetas.values())
        libres = sum(c.libre for c in self.tablon.chats.values())
        necesitan = f"{esperan} te necesita{'n' if esperan > 1 else ''} · " if esperan else ""
        self.resumen.setText(f"{necesitan}{len(self.tablon.chats)} chat{'s' if len(self.tablon.chats) != 1 else ''} · {trabajan} trabajando"
                             + (f" · {libres} libres en su carpeta" if libres else ""))
        self.resumen.setToolTip("En todos los tablones: " + self.resumen.text())
        self._avisar_pestanas()

    # ---------- KERMINAL ----------
    def nuevo_kerminal(self):
        p = self.vista.mapToScene(self.vista.viewport().rect().center())
        c = Kerminal(hoja=self.tablon.abierta)
        n = sum(x.hoja == c.hoja for x in self.tablon.kerminales.values()) % 6 * 40
        c.x, c.y = p.x() - c.ancho / 2 + n, p.y() - c.alto / 2 + n
        self._poner_kerminal(self.tablon.poner_kerminal(c))
        self.al_frente(c.id)
        self.cajas[c.id].setFocus()
        self.kerminales[c.id].terminal.setFocus()
        self.guardar_luego()

    def _poner_kerminal(self, c):
        if not self.comandos:
            self.comandos = tarjeta.Comandos()
        t = tarjeta.Tarjeta(c, self)
        caja = self.escenas[c.hoja].addWidget(t)
        caja.setPos(c.x, c.y)
        self.kerminales[c.id], self.cajas[c.id] = t, caja

    def cerrar_kerminal(self, kerminal_id):
        t = self.kerminales[kerminal_id]
        if not t.ocupada() or self.preguntar("Cerrar KERMINAL", "Hay algo en marcha en la terminal, y se parará. ¿Cerrarla?"):
            self.quitar_kerminal(kerminal_id)

    def quitar_kerminal(self, kerminal_id):
        self.kerminales.pop(kerminal_id).cerrar()
        del self.tablon.kerminales[kerminal_id]
        caja = self.cajas.pop(kerminal_id)
        quitar_pieza(caja)
        caja.deleteLater()
        self.guardar_luego()

    def se_ve(self, kerminal_id):
        caja = self.cajas.get(kerminal_id)
        return bool(caja and self.isVisible() and not self.isMinimized() and caja.scene() is self.vista.scene()
                    and caja.sceneBoundingRect().intersects(self.vista.mapToScene(self.vista.viewport().rect()).boundingRect()))

    def alternar_ia(self):
        """El panel de IA, a la derecha. Su navegador no se carga hasta que se pide."""
        if not self.panel_ia:
            import ia
            self.panel_ia = ia.PanelIA()
            self.panel_ia.cerrado.connect(self.panel_ia.hide)
            self.reparto.addWidget(self.panel_ia)
            self.reparto.setSizes([max(300, self.width() - 460), 460])
            self.panel_ia.elegir("chatgpt")
        else:
            self.panel_ia.setVisible(self.panel_ia.isHidden())

    def abrir_menu(self, menu):
        """Junto al ratón. Con zoom, la posición que da Qt dentro de una tarjeta no vale."""
        agarra = self.vista.scene().mouseGrabberItem()
        if agarra:
            agarra.ungrabMouse()  # el menú se queda con el soltar del ratón, y se perdería el clic siguiente
        menu.popup(self.vista.viewport().mapToGlobal(self.vista.raton.toPoint()))

    def decir(self, titulo, texto):
        mensaje(self, QMessageBox.Information, titulo, texto).open()

    def preguntar(self, titulo, texto):
        return mensaje(self, QMessageBox.Question, titulo, texto, QMessageBox.Yes | QMessageBox.No, QMessageBox.No).exec() == QMessageBox.Yes

    # ---------- Chats ----------
    def pedir_chat(self):
        d = DatosChat(self, str(Path(__file__).resolve().parent.parent), tabla=self._tabla_precios())
        if d.exec():
            self.nuevo_chat(d.nombre.text().strip(), d.carpeta.text(), d.modelo.currentData(), d.esfuerzo.currentData())

    def nuevo_chat(self, nombre, carpeta, modelo="", esfuerzo=""):
        p = self.vista.mapToScene(self.vista.viewport().rect().center())
        n = len(self.tablon.de_hoja(self.tablon.abierta))
        chat = Chat(nombre, carpeta, modelo, esfuerzo, hoja=self.tablon.abierta, x=p.x() - 190 + n % 6 * 40,
                    y=p.y() - 220 + n % 6 * 40, libre=not limite.pega(carpeta))
        self.motor.libre(chat.id, chat.libre)
        self.tablon.poner_chat(chat)
        self._poner_tarjeta(chat)
        self.al_frente(chat.id)
        self.tarjetas[chat.id].entrada.setFocus()
        self._resumir()
        self.guardar_luego()
        return chat

    def editar_chat(self, chat_id):
        """Nombre, carpeta, modelo y esfuerzo. La conversación sigue: Claude la retoma también desde otra carpeta."""
        c, t = self.tablon.chats[chat_id], self.tablon
        d = DatosChat(self, "", c, lambda: t.estado[chat_id] in (TRABAJANDO, PARANDO) or bool(t.colas[chat_id]),
                      self._tabla_precios())
        if not d.exec():
            return
        c.nombre = d.nombre.text().strip()
        if d.otra_carpeta() and c.libre and limite.pega(d.carpeta.text()):
            c.libre = False
            self.motor.libre(chat_id, False)
        c.carpeta, c.modelo, c.esfuerzo = d.carpeta.text(), d.modelo.currentData(), d.esfuerzo.currentData()
        self.tarjetas[chat_id].refrescar()
        self.mover_hilos()
        self._resumir()
        self.guardar()

    def elegir_conversacion(self, chat_id):
        c, t = self.tablon.chats[chat_id], self.tablon
        d = Conversaciones(self, self.colores, c, lambda: chat_id not in t.chats or bool(t.colas[chat_id])
                           or t.estado[chat_id] in (TRABAJANDO, PARANDO))
        bien, elegida = d.exec(), d.elegida
        d.deleteLater()
        if not bien or ((c.sesion or c.mensajes) and mensaje(
                self, QMessageBox.Question, "Cambiar de conversación", f"«{c.nombre}» dejará la conversación que tiene ahora"
                f"{' y empezará de cero' if not elegida else ''}.\n" + (
                    "No se borra: podrás volver a ella desde esta misma lista." if c.sesion else
                    "Claude no llegó a guardarla, así que no podrás volver a ella."),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No).exec() != QMessageBox.Yes):
            return
        sesion, titulo, ultimos = elegida or ("", "", [])
        if chat_id in t.chats and t.retomar(chat_id, sesion):
            self.tarjetas[chat_id].charla.clear()
            for quien, texto in ultimos:
                t.anotar(chat_id, quien, texto)
            t.anotar(chat_id, "aviso", f"Sigue una copia de «{titulo[:120]}». Arriba están sus últimos mensajes; Claude la "
                     "recuerda entera." if sesion else "Conversación nueva.")
        elif chat_id in t.chats:
            mensaje(self, QMessageBox.Information, "Cambiar de conversación", "Ha empezado a trabajar, así que no se ha "
                    "cambiado. Prueba cuando termine.").exec()
        self.guardar()

    def _poner_tarjeta(self, chat):
        t = Tarjeta(chat, self)
        caja = self.escenas[chat.hoja].addWidget(t)
        caja.setPos(chat.x, chat.y)
        caja.setFlag(QGraphicsItem.ItemIsPanel, False)
        self.tarjetas[chat.id], self.cajas[chat.id] = t, caja

    def cambiar_libre(self, chat_id):
        c = self.tablon.chats[chat_id]
        if not c.libre and limite.pega(c.carpeta):
            mensaje(self, QMessageBox.Information, "Libre en su carpeta", limite.pega(c.carpeta)).exec()
            return
        c.libre = not c.libre
        self.motor.libre(chat_id, c.libre)
        self.tarjetas[chat_id].refrescar()
        self._resumir()
        self.guardar_luego()

    def borrar_chat(self, chat_id):
        nombre = self.tablon.chats[chat_id].nombre
        if mensaje(self, QMessageBox.Question, "Quitar chat", f"¿Quitar «{nombre}» del tablón, con sus conexiones?\n"
                   "Los archivos de su carpeta no se tocan.", QMessageBox.Yes | QMessageBox.No).exec() != QMessageBox.Yes:
            return
        self.quitar_chat(chat_id)

    def quitar_chat(self, chat_id):
        if self.dictado.chat == chat_id:
            self.dictado.cancelar()
        self.motor.cerrar_chat(chat_id)
        self.tablon.quitar_chat(chat_id)
        for i in [i for i in self.hilos if i not in self.tablon.conexiones]:
            quitar_pieza(self.hilos.pop(i))
        del self.tarjetas[chat_id]
        caja = self.cajas.pop(chat_id)
        quitar_pieza(caja)
        caja.deleteLater()
        self.mover_hilos()
        self._resumir()
        self.guardar_luego()

    def al_frente(self, chat_id):
        self.capa += 1
        self.cajas[chat_id].setZValue(self.capa)

    def colocar(self, chat_id):
        c = self.tablon.chats.get(chat_id) or self.tablon.kerminales[chat_id]
        self.cajas[chat_id].setPos(c.x, c.y)
        self.mover_hilos()

    def caja(self, chat_id):
        c = self.cajas[chat_id]
        return QRectF(c.pos(), c.size())

    def ver_todo(self):
        cosas = [c for c in (*self.tablon.chats.values(), *self.tablon.kerminales.values()) if c.hoja == self.tablon.abierta]
        if not cosas:
            return
        r = QRectF()
        for c in cosas:
            r = r.united(self.caja(c.id))
        r.adjust(-60, -60, 60, 60)
        v = self.vista.viewport().rect()
        self.vista.acercar(min(1.0, v.width() / r.width(), v.height() / r.height()) / self.vista.zoom)
        self.vista.centerOn(r.center())

    # ---------- Conexiones ----------
    def _punto(self):
        return self.vista.mapToScene(self.vista.raton.toPoint())

    def hilo(self, origen):
        if not self.hilo_suelto:
            self.hilo_suelto = self.vista.scene().addPath(QPainterPath(), QPen(QColor(ACENTO_CLARO), 3, Qt.DashLine))
            self.hilo_suelto.setZValue(1e9)
        a = self.caja(origen)
        self.hilo_suelto.setPath(curva(QPointF(a.right(), a.top() + 28), self._punto()))

    def soltar_hilo(self, origen):
        if self.hilo_suelto:
            quitar_pieza(self.hilo_suelto)
            self.hilo_suelto = None
        p = self._punto()
        debajo = [c.id for c in self.tablon.de_hoja(self.tablon.abierta) if self.caja(c.id).contains(p)]
        if debajo:
            self.unir(origen, max(debajo, key=lambda i: self.cajas[i].zValue()))

    def unir(self, origen, destino):
        c = self.tablon.unir(origen, destino)
        if c:
            self._poner_hilo(c)
            self.mover_hilos()
            self.guardar()
        return c

    def enchufe(self, conexion, lado):
        """A qué altura de la tarjeta va: las que comparten lado se reparten hacia abajo, sin pisarse. Las ordena la
        altura del otro chat, para que se crucen lo menos posible."""
        chat_id, otro = getattr(conexion, lado), "destino" if lado == "origen" else "origen"
        suyas = sorted((c for c in self.tablon.conexiones.values() if getattr(c, lado) == chat_id),
                       key=lambda c: (self.caja(getattr(c, otro)).top(), c.id))
        paso = min(30, (self.caja(chat_id).height() - 56) / max(1, len(suyas) - 1))
        return 28 + suyas.index(conexion) * paso

    def _poner_hilo(self, c):
        self.hilos[c.id] = Hilo(c, self)
        self.escenas[self.tablon.chats[c.origen].hoja].addItem(self.hilos[c.id])

    def mover_hilos(self):
        for h in self.hilos.values():
            h.recolocar()

    def alternar(self, conexion_id):
        c = self.tablon.conexiones[conexion_id]
        if c.activa:
            self.tablon.apagar(conexion_id)
        else:
            c.activa = True
        self.hilos[conexion_id].recolocar()
        self.guardar()  # ya: por si el programa se cierra de golpe

    def editar_instruccion(self, conexion_id):
        c = self.tablon.conexiones[conexion_id]
        texto, bien = QInputDialog.getMultiLineText(self, "Instrucción", "Para qué es esta conexión. Por ejemplo: "
                                                    "«Cuando acabes algo, que busque fallos». Puede quedar vacío:", c.instruccion)
        if bien:
            c.instruccion = texto.strip()
            self.hilos[conexion_id].recolocar()
            self.guardar()

    def borrar_conexion(self, conexion_id):
        self.tablon.apagar(conexion_id)
        del self.tablon.conexiones[conexion_id]
        quitar_pieza(self.hilos.pop(conexion_id))
        self.mover_hilos()
        self.guardar()

    def encender_todo(self):
        self.tablon.encender_todo()
        self.mover_hilos()
        self.guardar()

    def parar_todo(self):
        self.tablon.parar_todo()
        self.mover_hilos()
        self.guardar()

    # ---------- Guardar y cerrar ----------
    def guardar_luego(self):
        if not self._reloj.isActive():
            self._reloj.start()

    def guardar(self):
        self._recordar_vista()
        try:
            self.tablon.guardar(self.archivo)
        except OSError as e:
            self.resumen.setText(f"No se ha podido guardar: {e.strerror}  ")

    def closeEvent(self, ev):
        if any(e == TRABAJANDO for e in self.tablon.estado.values()) and mensaje(
                self, QMessageBox.Question, "Cerrar", "Hay chats trabajando. ¿Pararlos y cerrar?",
                QMessageBox.Yes | QMessageBox.No).exec() != QMessageBox.Yes:
            ev.ignore()
            return
        if any(t.ocupada() for t in self.kerminales.values()) and not self.preguntar(
                "Cerrar", "Hay algo en marcha en una terminal KERMINAL, y se parará. ¿Cerrar?"):
            ev.ignore()
            return
        for t in self.kerminales.values():
            t.cerrar()
        if self.panel_ia:
            self.panel_ia.cerrar()
        self.dictado.cerrar()
        self.tablon.parar_chats()
        self._reloj.stop()
        self.guardar()
        self.lector.cerrar()
        self.motor.cerrar()
        ev.accept()


def icono():
    """El de la ventana y sus diálogos. En Wayland, KWin lo recibe del propio programa: no hace falta .desktop."""
    i = QIcon()
    for archivo in sorted((Path(__file__).resolve().parent / "icono").glob("icono-*.png")):
        i.addFile(str(archivo))
    return i


def main():
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)  # lo pide el navegador del panel de IA
    app = QApplication(sys.argv)
    app.setApplicationName("KOLMENA")
    app.setDesktopFileName("kolmena")  # con este nombre conoce KDE sus ventanas
    app.setWindowIcon(icono())
    app.setStyle("Fusion")
    app.setStyleSheet(ESTILO)
    DATOS.mkdir(parents=True, exist_ok=True, mode=0o700)
    cerrojo = QLockFile(str(DATOS / "abierto.lock"))
    cerrojo.setStaleLockTime(0)
    if not cerrojo.tryLock(100):
        mensaje(None, QMessageBox.Information, "KOLMENA", "KOLMENA ya está abierto.").exec()
        return 1
    try:
        v = Ventana()
    except (ValueError, KeyError, TypeError, OSError) as e:
        mensaje(None, QMessageBox.Critical, "KOLMENA",
                f"No puedo leer {DATOS / 'tablon.json'}: {e}\nNo lo he tocado.").exec()
        return 1
    v.show()
    QTimer.singleShot(0, v, v.empezar)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
