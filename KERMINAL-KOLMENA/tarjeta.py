"""La tarjeta de KERMINAL en el tablón: la terminal, la lista de comandos y su fondo. El motor está en kerminal.py."""
import math
import random
import re
import shutil
import time

from PySide6.QtCore import QEvent, QLineF, QObject, QPointF, QRect, QRectF, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtGui import QClipboard, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from wcwidth import wcswidth

import kerminal as k

FLECHAS = {Qt.Key_Up: "A", Qt.Key_Down: "B", Qt.Key_Right: "C", Qt.Key_Left: "D", Qt.Key_Home: "H", Qt.Key_End: "F"}
TILDE = {Qt.Key_Insert: "2", Qt.Key_Delete: "3", Qt.Key_PageUp: "5", Qt.Key_PageDown: "6", Qt.Key_F5: "15", Qt.Key_F6: "17",
         Qt.Key_F7: "18", Qt.Key_F8: "19", Qt.Key_F9: "20", Qt.Key_F10: "21", Qt.Key_F11: "23", Qt.Key_F12: "24"}
TECLAS_F = {Qt.Key_F1: "P", Qt.Key_F2: "Q", Qt.Key_F3: "R", Qt.Key_F4: "S"}
NOTA = "nota"  # el estilo de lo que dice KERMINAL dentro de la terminal
RESULTADOS = {"": ("", k.GRIS), "bien": ("✓ 0", k.VERDE), "parado": ("parado", k.GRIS), "duda": ("?", k.GRIS)}


def boton(texto, funcion, nombre="", ayuda=""):
    b = QPushButton(texto)
    b.setObjectName(nombre)
    b.setToolTip(ayuda)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)  # el teclado se queda en la terminal
    b.setStyleSheet("padding: 5px 11px;")
    b.clicked.connect(lambda: funcion())
    return b


def vestir(b, texto, nombre):
    if (b.text(), b.objectName()) != (texto, nombre):
        b.setText(texto)
        b.setObjectName(nombre)
        b.style().unpolish(b)
        b.style().polish(b)


class Corto(QLabel):
    """Una línea que se recorta si no cabe."""

    def __init__(self, texto, estilo):
        super().__init__(texto)
        self.setTextFormat(Qt.PlainText)
        self.setMinimumWidth(20)
        self.setStyleSheet(f"background: transparent; {estilo}")

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setPen(self.palette().windowText().color())
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width()))


class Comandos(QObject):
    """La lista guardada. Es la misma para todos los KERMINAL abiertos."""
    cambiada = Signal()

    def __init__(self):
        super().__init__()
        self.base = k.Base(k.BASE)
        self.lista = self.base.lista()
        self.ajustes = k.cargar_ajustes()

    def nuevo(self, nombre, comando):
        self.lista.append(self.base.nuevo(nombre, comando))
        self.cambiada.emit()

    def cambiar(self, c, nombre, comando):
        c.update(nombre=nombre, comando=comando)
        self.base.cambiar(c)
        self.cambiada.emit()

    def borrar(self, c):
        self.base.borrar(c)
        self.lista.remove(c)
        self.cambiada.emit()

    def mover(self, c, paso):
        i = self.lista.index(c)
        self.lista[i], self.lista[i + paso] = self.lista[i + paso], self.lista[i]
        self.base.ordenar(self.lista)
        self.cambiada.emit()

    def ajustar(self, nombre, valor):
        self.ajustes[nombre] = valor
        k.guardar_ajustes(self.ajustes)


class Terminal(QAbstractScrollArea):
    """La pantalla de la shell, con su historial. Cada línea son trozos: (columna, texto, estilo)."""
    MARGEN_X, MARGEN_Y = 8, 6

    def __init__(self):
        super().__init__()
        self.setObjectName("terminal")
        self.setStyleSheet(f"#terminal {{ background: {k.FONDO_TERMINAL}; border: 1px solid {k.BORDE}; }}")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setFocusPolicy(Qt.StrongFocus)
        self.verticalScrollBar().setContextMenuPolicy(Qt.NoContextMenu)  # sobre la barra, el mismo menú
        self.setAttribute(Qt.WA_InputMethodEnabled)  # acentos y demás teclas muertas
        self.viewport().setCursor(Qt.IBeamCursor)
        self.fuentes = {}
        for negrita in (False, True):
            for cursiva in (False, True):
                f = QFont(k.MONO)
                f.setStyleHint(QFont.Monospace)
                f.setFixedPitch(True)
                f.setPixelSize(13)
                f.setBold(negrita)
                f.setItalic(cursiva)
                self.fuentes[negrita, cursiva] = f
        medidas = QFontMetricsF(self.fuentes[False, False])
        self.ancho, self.alto, self.sube = medidas.horizontalAdvance("M"), math.ceil(medidas.lineSpacing()), medidas.ascent()
        self.sesion, self.fallo = None, False
        self.historial = []
        self.desde = self.hasta = None  # lo marcado: (línea, columna)
        self.al_menu = lambda _menu: None
        self._estilos = {}
        self._lineas = {}  # las de la pantalla ya hechas trozos, hasta que cambien
        self._cursor_ant = self._firma = None
        self._tecleado = float("-inf")
        self._giro = 0
        self._avisos = []
        self._pintar_luego = QTimer(self, singleShot=True, interval=12)
        self._pintar_luego.timeout.connect(self._poner_al_dia)
        self._ajustar_luego = QTimer(self, singleShot=True, interval=60)
        self._ajustar_luego.timeout.connect(self.ajustar)

    # ---------- La shell ----------
    def _arrancar(self, filas, columnas):
        self.sesion = k.Sesion(filas, columnas, self._al_atascar)
        try:
            self.sesion.arrancar()
        except OSError as error:
            self.sesion, self.fallo = None, True
            self._nota(f"No se pudo iniciar la terminal. {error}")
            return
        self._avisos = [QSocketNotifier(self.sesion.maestro, tipo, self) for tipo in (QSocketNotifier.Read, QSocketNotifier.Write)]
        self._avisos[1].setEnabled(False)
        self._avisos[0].activated.connect(self._leer)
        self._avisos[1].activated.connect(lambda *_: self.sesion.vaciar())

    def _al_atascar(self, atascada):
        if self._avisos:
            self._avisos[1].setEnabled(atascada)

    def _soltar(self):
        for a in self._avisos:
            a.setEnabled(False)
            a.deleteLater()
        self._avisos = []
        self.sesion.cerrar()

    def _leer(self, *_):
        if not self.sesion.leer():
            self._terminada()
        elif not self._pintar_luego.isActive():
            if self.sesion.leido <= 512 and time.monotonic() - self._tecleado < 0.1:
                self._poner_al_dia()  # lo que se acaba de teclear, sin esperar
            else:
                self._pintar_luego.start()

    def _terminada(self):
        vieja = self.sesion
        self._soltar()
        p = vieja.pantalla
        p.subidas.extend(p.buffer[y] for y in range(p.cursor.y + 1))
        self._poner_al_dia()
        if time.monotonic() - vieja.empezo < 2:
            self.sesion, self.fallo = None, True
            self._nota(f"No se puede abrir la shell ({k.SHELL}).")
            return
        self._nota("— La shell se cerró: esta es una nueva —")
        self._arrancar(p.lines, p.columns)
        self._poner_al_dia()

    def cerrar(self):
        self._ajustar_luego.stop()
        self._pintar_luego.stop()
        if self.sesion:
            self._soltar()
            self.sesion = None
        self.fallo = True

    def ajustar(self):
        """Que la shell sepa cuánto cabe. La primera vez, la abre."""
        if self.fallo:
            return
        columnas = max(20, int((self.viewport().width() - 2 * self.MARGEN_X) / self.ancho))
        filas = max(4, (self.viewport().height() - 2 * self.MARGEN_Y) // self.alto)
        if self.sesion is None:
            self._arrancar(filas, columnas)
        else:
            self.sesion.redimensionar(filas, columnas)
        self._poner_al_dia()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._ajustar_luego.start()

    # ---------- Lo que se ve ----------
    def _nota(self, texto):
        self.historial.append(((0, texto, NOTA),))
        self._poner_al_dia()

    def _poner_al_dia(self):
        barra = self.verticalScrollBar()
        abajo = barra.value() >= barra.maximum()
        filas, todo, cambian = 0, False, set()
        if self.sesion:
            p = self.sesion.pantalla
            filas = p.lines
            if p.borrar_historial:
                p.borrar_historial = False
                todo = True
                self.historial.clear()
                self.desde = None
            self.historial += [self._trozos(linea) for linea in p.subidas]
            todo = todo or bool(p.subidas)
            p.subidas.clear()
            cambian.update(p.dirty)
            p.dirty.clear()
            cursor = p.cursor.y, p.cursor.x, p.cursor.hidden
            if cursor != self._cursor_ant:
                cambian.update(x[0] for x in (cursor, self._cursor_ant) if x)
                self._cursor_ant = cursor
        sobran = len(self.historial) - k.MAX_HISTORIAL
        if sobran > 0:
            del self.historial[:sobran]
            if self.desde:
                self.desde, self.hasta = ((max(0, n - sobran), x) for n, x in (self.desde, self.hasta))
            if not abajo:
                barra.setValue(barra.value() - sobran)
        barra.setPageStep(max(1, filas))
        barra.setRange(0, len(self.historial))
        if abajo:
            barra.setValue(barra.maximum())
        firma = self.sesion, filas, len(self.historial), barra.value()
        if todo or firma != self._firma:
            self._firma = firma
            self._lineas.clear()
            self.viewport().update()
            return
        for y in cambian:  # solo las que han cambiado
            self._lineas.pop(y, None)
            fila = len(self.historial) + y - barra.value()
            self.viewport().update(0, self.MARGEN_Y + fila * self.alto, self.viewport().width(), self.alto)

    @staticmethod
    def _trozos(linea):
        """Lo que no es ASCII va suelto: así cada letra cae en su columna, mida lo que mida."""
        trozos, junta = [], False
        for x in range(max(linea.keys(), default=-1) + 1):
            c = linea[x]
            if not c.data:  # la segunda mitad de una letra ancha
                junta = False
                continue
            estilo = c.fg, c.bg, c.bold, c.italics, c.underscore, c.strikethrough, c.reverse
            simple = c.data.isascii()
            if junta and simple and trozos[-1][2] == estilo:
                trozos[-1][1].append(c.data)
            else:
                trozos.append((x, [c.data], estilo))
            junta = simple
        while trozos and trozos[-1][2] == ("default", "default", False, False, False, False, False) and not "".join(trozos[-1][1]).strip():
            trozos.pop()
        return tuple((x, "".join(letras), estilo) for x, letras, estilo in trozos)

    def _linea(self, n):
        if n < len(self.historial):
            return self.historial[n]
        y = n - len(self.historial)
        if not self.sesion or y >= self.sesion.pantalla.lines:
            return ()
        if y not in self._lineas:
            self._lineas[y] = self._trozos(self.sesion.pantalla.buffer[y])
        return self._lineas[y]

    def _estilo(self, clave):
        """(fuente, letra, fondo o None, subrayado, tachado)"""
        if clave == NOTA:
            return self.fuentes[False, True], QColor(k.GRIS), None, False, False
        if clave not in self._estilos:
            def color(nombre, defecto):
                return k.COLORES_TERMINAL.get(nombre) or ("#" + nombre if re.fullmatch(r"[0-9a-fA-F]{6}", nombre) else defecto)
            letra, fondo = color(clave[0], k.TEXTO), color(clave[1], "")
            if clave[6]:
                letra, fondo = fondo or k.FONDO_TERMINAL, letra
            self._estilos[clave] = self.fuentes[clave[2], clave[3]], QColor(letra), QColor(fondo) if fondo else None, clave[4], clave[5]
        return self._estilos[clave]

    def paintEvent(self, ev):
        p = QPainter(self.viewport())
        p.fillRect(ev.rect(), QColor(k.FONDO_TERMINAL))
        primera, ancho, alto = self.verticalScrollBar().value(), self.ancho, self.alto
        marcado = sorted((self.desde, self.hasta)) if self.desde and self.desde != self.hasta else None
        # Una más por cada lado: hay letras que se salen un poco de su línea
        for i in range(max(0, (ev.rect().top() - self.MARGEN_Y) // alto - 1), (ev.rect().bottom() - self.MARGEN_Y) // alto + 2):
            n, y = primera + i, self.MARGEN_Y + i * alto
            trozos = self._linea(n)
            for x, texto, clave in trozos:
                fuente, letra, fondo, subrayado, tachado = self._estilo(clave)
                if fondo:
                    celdas = len(texto) if texto.isascii() else max(1, wcswidth(texto))
                    p.fillRect(QRectF(self.MARGEN_X + x * ancho, y, celdas * ancho, alto), fondo)
            if self.sesion:
                c = self.sesion.pantalla.cursor
                if not c.hidden and n == len(self.historial) + c.y:
                    p.fillRect(QRectF(self.MARGEN_X + min(c.x, self.sesion.pantalla.columns - 1) * ancho, y, ancho, alto),
                               QColor(k.ACENTO_HOVER if self.hasFocus() else k.BORDE))
            for x, texto, clave in trozos:
                fuente, letra, _fondo, subrayado, tachado = self._estilo(clave)
                p.setFont(fuente)
                p.setPen(letra)
                izquierda = self.MARGEN_X + x * ancho
                p.drawText(QPointF(izquierda, y + self.sube), texto)
                for si, donde in ((subrayado, self.sube + 2), (tachado, self.sube * 0.65)):
                    if si:
                        p.drawLine(QPointF(izquierda, y + donde), QPointF(izquierda + len(texto) * ancho, y + donde))
            if marcado and marcado[0][0] <= n <= marcado[1][0]:  # encima, todo en claro: con sus colores podría no leerse
                x1 = marcado[0][1] if n == marcado[0][0] else 0
                x2 = marcado[1][1] if n == marcado[1][0] else self.viewport().width() / ancho
                r = QRectF(self.MARGEN_X + x1 * ancho, y, (x2 - x1) * ancho, alto)
                p.save()
                p.setClipRect(r)
                p.fillRect(r, QColor(k.ACENTO))
                p.setPen(QColor(k.TEXTO))
                for x, texto, clave in trozos:
                    p.setFont(self._estilo(clave)[0])
                    p.drawText(QPointF(self.MARGEN_X + x * ancho, y + self.sube), texto)
                p.restore()

    # ---------- Marcar, copiar y pegar ----------
    def _celda(self, ev):
        """La línea y la columna más cercanas al ratón."""
        n = self.verticalScrollBar().value() + math.floor((ev.position().y() - self.MARGEN_Y) / self.alto)
        total = len(self.historial) + (self.sesion.pantalla.lines if self.sesion else 0)
        return max(0, min(n, total - 1)), max(0, round((ev.position().x() - self.MARGEN_X) / self.ancho))

    def _celdas(self, n):
        """{columna: lo que hay en ella}"""
        celdas = {}
        for x, texto, estilo in self._linea(n):
            if texto.isascii() or estilo == NOTA:
                celdas.update((x + i, letra) for i, letra in enumerate(texto))
            else:
                celdas[x] = texto
                if wcswidth(texto) > 1:
                    celdas[x + 1] = ""
        return celdas

    def marcado(self):
        if not self.desde or self.desde == self.hasta:
            return ""
        (a, xa), (b, xb) = sorted((self.desde, self.hasta))
        lineas = []
        for n in range(a, b + 1):
            celdas = self._celdas(n)
            fin = max(celdas, default=-1) + 1
            lineas.append("".join(celdas.get(x, " ") for x in range(xa if n == a else 0, min(fin, xb) if n == b else fin)).rstrip())
        return "\n".join(lineas)

    def mousePressEvent(self, ev):
        self.setFocus()
        if ev.button() == Qt.LeftButton:
            self.desde = self.hasta = self._celda(ev)
            self.viewport().update()

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.LeftButton and self.desde:
            self.hasta = self._celda(ev)
            barra, y = self.verticalScrollBar(), ev.position().y()
            barra.setValue(barra.value() + (y > self.viewport().height()) - (y < 0))
            self.viewport().update()

    def mouseReleaseEvent(self, ev):
        portapapeles = QApplication.clipboard()
        if ev.button() == Qt.MiddleButton and portapapeles.supportsSelection():
            self.pegar(portapapeles.text(QClipboard.Selection))
        elif ev.button() == Qt.LeftButton and self.marcado() and portapapeles.supportsSelection():
            portapapeles.setText(self.marcado(), QClipboard.Selection)

    def mouseDoubleClickEvent(self, ev):
        """La palabra."""
        n, _x = self._celda(ev)
        x = int((ev.position().x() - self.MARGEN_X) / self.ancho)
        celdas = self._celdas(n)
        if celdas.get(x, " ").isspace():
            return
        a = b = x
        while not celdas.get(a - 1, " ").isspace():
            a -= 1
        while not celdas.get(b + 1, " ").isspace():
            b += 1
        self.desde, self.hasta = (n, a), (n, b + 1)
        self.viewport().update()

    def copiar(self):
        if self.marcado():
            QApplication.clipboard().setText(self.marcado())

    def pegar(self, texto=None):
        texto = QApplication.clipboard().text() if texto is None else texto
        if self.sesion and texto:
            self.sesion.pegar(texto.replace("\r\n", "\n").replace("\n", "\r"))
            self._al_final()

    def limpiar(self):
        if not self.sesion:
            return
        self.sesion.pantalla.borrar_historial = True
        self.sesion.vigilar()
        if not self.sesion.ocupada:
            self.sesion.escribir("\x0c")
        self._poner_al_dia()

    def contextMenuEvent(self, ev):
        self.menu = QMenu(self.window().v)
        self.menu.addAction("Copiar   (Ctrl+Mayús+C)", self.copiar).setEnabled(bool(self.marcado()))
        self.menu.addAction("Pegar   (Ctrl+Mayús+V)", self.pegar)
        self.menu.addSeparator()
        self.menu.addAction("Limpiar", self.limpiar)
        self.al_menu(self.menu)
        self.window().v.abrir_menu(self.menu)
        ev.accept()

    def wheelEvent(self, ev):
        """Mueve el historial, o se la pasa al programa si la quiere. Con Mayús, siempre el historial."""
        pantalla = self.sesion.pantalla if self.sesion else None
        giro = ev.angleDelta().y()
        if not giro or not pantalla or ev.modifiers() & Qt.ShiftModifier or pantalla.rueda(giro < 0, 0, 0) is None:
            return super().wheelEvent(ev)
        ev.accept()
        self._giro += giro  # los paneles táctiles lo mandan a trocitos
        vueltas = int(self._giro / 120)
        self._giro -= vueltas * 120
        x, y = int((ev.position().x() - self.MARGEN_X) / self.ancho), int((ev.position().y() - self.MARGEN_Y) / self.alto)
        for _ in range(abs(vueltas)):
            self.sesion.escribir(pantalla.rueda(vueltas < 0, x, y))

    # ---------- Teclado ----------
    def focusNextPrevChild(self, _siguiente):
        return False  # el tabulador es para la shell

    def event(self, ev):
        if ev.type() == QEvent.ShortcutOverride:
            ev.accept()
            return True
        return super().event(ev)

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.viewport().update()

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.viewport().update()

    def _al_final(self):
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def inputMethodEvent(self, ev):
        if self.sesion and ev.commitString():
            self._tecleado = time.monotonic()
            self.sesion.escribir(ev.commitString())
            self._al_final()
        ev.accept()

    def inputMethodQuery(self, que):
        if que == Qt.ImCursorRectangle and self.sesion:
            c = self.sesion.pantalla.cursor
            y = len(self.historial) + c.y - self.verticalScrollBar().value()
            return QRectF(self.MARGEN_X + c.x * self.ancho, self.MARGEN_Y + y * self.alto, self.ancho, self.alto).toRect()
        return super().inputMethodQuery(que)

    def keyPressEvent(self, ev):
        ev.accept()
        if not self.sesion:
            return
        tecla, m, texto = ev.key(), ev.modifiers(), ev.text()
        mayus, ctrl, alt = (bool(m & x) for x in (Qt.ShiftModifier, Qt.ControlModifier, Qt.AltModifier))
        if ctrl and mayus and tecla == Qt.Key_C:
            return self.copiar()
        if (ctrl and mayus and tecla == Qt.Key_V) or (mayus and not ctrl and tecla == Qt.Key_Insert):
            return self.pegar()
        if ctrl and Qt.Key_A <= tecla <= Qt.Key_Z:
            texto = chr(tecla - 64)  # según el sistema, Qt da la letra o ya el código
        if mayus and not ctrl and not alt and tecla in (Qt.Key_PageUp, Qt.Key_PageDown):
            barra = self.verticalScrollBar()
            return barra.setValue(barra.value() + (1 if tecla == Qt.Key_PageDown else -1) * barra.pageStep())
        mod = 1 + mayus + 2 * alt + 4 * ctrl
        if tecla in FLECHAS:
            aplicacion = (1 << 5) in self.sesion.pantalla.mode
            datos = f"\x1b[1;{mod}{FLECHAS[tecla]}" if mod > 1 else ("\x1bO" if aplicacion else "\x1b[") + FLECHAS[tecla]
        elif tecla in TILDE:
            datos = f"\x1b[{TILDE[tecla]}" + (f";{mod}~" if mod > 1 else "~")
        elif tecla in TECLAS_F:
            datos = "\x1bO" + TECLAS_F[tecla]
        elif tecla == Qt.Key_Backspace:
            datos = ("\x1b" if alt else "") + ("\x08" if ctrl else "\x7f")
        elif tecla == Qt.Key_Backtab:
            datos = "\x1b[Z"
        elif ctrl and tecla == Qt.Key_Space:
            datos = "\x00"
        elif texto == "\x03" and not alt:
            self.sesion.parar()
            return self._al_final()
        elif texto:
            datos = ("\x1b" if alt else "") + texto
        else:
            return
        self._tecleado = time.monotonic()
        self.sesion.escribir(datos)
        self._al_final()


class Fuego:
    """Llamas siempre encendidas, con algún fogonazo blanco."""
    PAUSA, FOTOGRAMAS = 130, 32
    hojas = {}

    def __init__(self, archivo, ancho, alto, entre, cuantos):
        self.archivo, self.ancho, self.alto, self.entre, self.cuantos = archivo, ancho, alto, entre, cuantos
        self.quedan, self.blanca = 0, False
        self.toca = time.monotonic() + random.uniform(*entre)
        self.adelanto = random.randrange(self.FOTOGRAMAS)  # que no ardan todas a la vez igual

    @classmethod
    def hoja(cls, archivo):
        if archivo not in cls.hojas:
            cls.hojas[archivo] = QPixmap(str(k.AQUI / archivo))
        return cls.hojas[archivo]

    def pintar(self, p, x, y, largo, animado):
        """Encima de y, de x a x + largo."""
        ahora = time.monotonic()
        if animado and ahora >= self.toca:
            self.blanca = not self.blanca
            if self.blanca:
                self.quedan = (self.quedan or random.randint(*self.cuantos)) - 1
                espera = 0.04, 0.12
            else:
                espera = (0.05, 0.12) if self.quedan else self.entre
            self.toca = ahora + random.uniform(*espera)
        n = (int(ahora * 1000 / self.PAUSA) * animado + self.adelanto) % self.FOTOGRAMAS
        while largo > 0:
            trozo = min(largo, self.ancho)
            p.drawPixmap(QRect(x, y - self.alto, trozo, self.alto), self.hoja(self.archivo),
                         QRect((self.blanca and animado) * self.ancho, n * self.alto, trozo, self.alto))
            x, largo = x + trozo, largo - trozo


class Red:
    """Una red vaporwave en perspectiva, con una ola de luz que se aleja y vuelve."""
    CUADRO, TROZO, HORIZONTE, FRENO, OLA, VUELTA, TONOS = 100, 20, 0.42, 2.0, 1.6, 11, 8

    def __init__(self):
        self.franjas, self.lejos, self.tiempo = [], 1, 0
        self.colores = []  # (línea, resplandor), de lo más fuerte de la ola a sin luz
        for i in range(3 * self.TONOS + 1):
            d = i / self.TONOS
            color = k.mezclar(k.RED, k.RED_NEON, math.exp(-d * d / 2) if d < 3 else 0)
            color = k.mezclar(color, k.RED_CENTRO, 0.75 * math.exp(-d * d * 2.5))
            self.colores.append((QColor(color), QColor(k.mezclar(k.FONDO, color, 0.28))))

    def medir(self, ancho, alto, tapado):
        """Las líneas para ese tamaño: solo lo que no tapan los paneles."""
        def se_ve(linea):
            r = QRectF(linea.p1(), linea.p2()).normalized()
            return not any(t.left() <= r.left() and r.right() <= t.right() and t.top() <= r.top() and r.bottom() <= t.bottom() for t in tapado)
        horizonte = -self.HORIZONTE * alto  # por encima: arriba las líneas no se amontonan
        hondo = alto - horizonte
        cerca = max(2, hondo / self.CUADRO - 1)
        self.lejos = cerca * hondo / -horizonte - cerca
        medio, self.franjas = ancho / 2, []

        def altura(z):
            return horizonte + hondo * cerca / (cerca + z)
        lados = math.ceil(medio / self.CUADRO * hondo / -horizonte) + 1
        cortes = []
        for cuadro in range(math.ceil(self.lejos)):
            trozos = max(1, math.ceil((altura(cuadro) - altura(cuadro + 1)) / self.TROZO))
            cortes += [(cuadro + i / trozos, 1 / trozos) for i in range(trozos)]
        for n, (z, largo) in enumerate(cortes):
            y2, y1 = altura(z), altura(z + largo)
            lineas = [QLineF(0, y2, ancho, y2)] if z == int(z) and n else []
            for lado in range(-lados, lados + 1):
                xa, xb = (medio + lado * self.CUADRO * (y - horizonte) / hondo for y in (y1, y2))
                if max(xa, xb) >= 0 and min(xa, xb) <= ancho and se_ve(QLineF(xa, y1, xb, y2)):
                    lineas.append(QLineF(xa, y1, xb, y2))
            cerca_de = cerca / (cerca + z)
            grueso = max(1, round(3 * cerca_de ** 1.5))
            if lineas:
                self.franjas.append((z, lineas, grueso, grueso + max(2, round(6 * cerca_de ** 1.5))))

    def pintar(self, p):
        borde, ida = 3 * self.OLA, 1 - abs(2 * (self.tiempo / self.VUELTA % 1) - 1)
        avance = (1 - math.exp(-self.FRENO * ida)) / (1 - math.exp(-self.FRENO))
        frente = avance * (self.lejos + 1.45 * borde) - borde
        for luz in (1, 0):
            for z, lineas, grueso, ancha in self.franjas:
                tono = min(len(self.colores) - 1, round(abs(z - frente) / self.OLA * self.TONOS))
                p.setPen(QPen(self.colores[tono][luz], ancha if luz else grueso))
                p.drawLines(lineas)


class Tarjeta(QFrame):
    """v es la ventana de KOLMENA; datos, su sitio en el tablón (ver flujos.Kerminal)."""
    MARGEN, ARRIBA, BAJO_TITULO, ABAJO, BAJO_ROOT = 24, 28, 12, 52, 5
    MIN_TERMINAL, MIN_LISTA, MIN_ANCHO, MIN_ALTO, ESQUINA = 420, 396, 888, 460, 26
    CADA = 66  # milisegundos entre fotogramas

    def __init__(self, datos, v):
        super().__init__()
        self.setObjectName("kerminal")
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.setMouseTracking(True)
        self.setMinimumSize(self.MIN_ANCHO, self.MIN_ALTO)
        self.datos, self.v, self.comandos = datos, v, v.comandos
        self.en_marcha, self.probando, self._gracia = None, None, 0
        self.resultados, self.filas = {}, {}
        self._estado, self._agarre, self._antes = None, None, time.monotonic()
        self.titulos, self.hueco = {}, QRect()
        self.red = Red()
        self.fuegos = {t: Fuego("llamas.png", 396, 24, (6, 15), (1, 3)) for t in k.TITULOS}
        self.fuego_abajo = Fuego("llamas_abajo.png", 560, 68, (9, 20), (1, 2))

        self.terminal = Terminal()
        self.terminal.al_menu = self._opcion_animaciones
        self.caja_lista = QScrollArea(widgetResizable=True)
        self.caja_lista.setObjectName("klista")
        self.caja_lista.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.caja_lista.setFocusPolicy(Qt.NoFocus)
        self.caja_root = QFrame()
        self.caja_root.setObjectName("kroot")
        self.setStyleSheet(f"#klista, #kroot {{ background: {k.SUPERFICIE}; border: 1px solid {k.BORDE}; }} "
                           f"#kdentro, #kfila {{ background: {k.SUPERFICIE}; }} #kfila:hover {{ background: {k.SUPERFICIE2}; }}")
        dentro = QVBoxLayout(self.caja_root)
        dentro.setContentsMargins(6, 6, 6, 6)
        self.b_root = boton("Entrar como superusuario", self.superusuario, "principal")
        dentro.addWidget(self.b_root)
        self.b_limpiar = boton("Limpiar", self.terminal.limpiar)
        self.b_chats = boton("💬", self.abrir_chats, ayuda="Conversaciones anteriores de Claude Code")
        self.b_chats.hide()  # solo con Claude Code en marcha
        self._abriendo_chats = False
        self.b_nuevo = boton("+ Nuevo", lambda: self.dialogo(None), "principal", "Guardar un comando en la lista")
        self.b_ia = boton("IA", v.alternar_ia, ayuda="ChatGPT, Claude o Gemini, a la derecha")
        self.b_cerrar = boton("✕", lambda: v.cerrar_kerminal(datos.id), ayuda="Cerrar este KERMINAL")
        self.estado = Corto("", "font-size: 13px;")
        for w in (self.terminal, self.caja_lista, self.caja_root, self.b_limpiar, self.b_chats, self.b_nuevo, self.b_ia, self.b_cerrar, self.estado):
            w.setParent(self)
        self.comandos.cambiada.connect(self.pintar_lista)
        self.pintar_lista()
        self.resize(datos.ancho, datos.alto)
        self._vigila = QTimer(self, interval=400)
        self._vigila.timeout.connect(self.vigilar)
        self._vigila.start()
        self._anima = QTimer(self, interval=self.CADA)
        self._anima.timeout.connect(self._mover_fondo)
        self._anima.start()

    # ---------- Aspecto ----------
    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._colocar()

    def _colocar(self):
        m, ancho, alto = self.MARGEN, self.width(), self.height()
        lista = max(self.MIN_LISTA, min(self.datos.lista, ancho - 3 * m - self.MIN_TERMINAL))
        derecha, x_lista = ancho - m, ancho - m - lista
        alto_titulo, alto_root = k.TITULOS["TERMINAL"][2], self.caja_root.sizeHint().height()
        y, abajo = self.ARRIBA + alto_titulo + self.BAJO_TITULO, alto - self.ABAJO
        y_root = abajo - alto_root
        y_t_root = y_root - self.BAJO_ROOT - k.TITULOS["SUPERUSUARIO"][2]
        self.terminal.setGeometry(m, y, x_lista - 2 * m, abajo - y)
        self.caja_lista.setGeometry(x_lista, y, lista, y_t_root - m - y)
        self.caja_root.setGeometry(x_lista, y_root, lista, alto_root)
        self.titulos = {"TERMINAL": QPointF(m, self.ARRIBA).toPoint(), "COMANDOS": QPointF(x_lista, self.ARRIBA).toPoint(),
                        "SUPERUSUARIO": QPointF(x_lista, y_t_root).toPoint()}
        medio = self.ARRIBA + alto_titulo // 2

        def botones(x, *cuales):
            for b in cuales:
                t = b.sizeHint()
                b.setGeometry(x - t.width(), medio - t.height() // 2, t.width(), t.height())
                x -= t.width() + 6
            return x
        botones(derecha, self.b_cerrar, self.b_ia, self.b_nuevo)
        libre = botones(x_lista - m, self.b_limpiar)
        t = self.b_chats.sizeHint()
        self.b_chats.setGeometry(m, abajo + (self.ABAJO - t.height()) // 2, t.width(), t.height())
        x_estado = m + k.TITULOS["TERMINAL"][1] + 12
        self.estado.setGeometry(x_estado, medio - 12, max(0, libre - x_estado), 24)
        self.hueco = QRect(x_lista - m, y, m, abajo - y)
        tapado = [w.geometry() for w in (self.terminal, self.caja_lista, self.caja_root)]
        self.red.medir(ancho, alto, tapado)

    @property
    def animada(self):
        return self.comandos.ajustes.get("animaciones", True) is not False

    def _mover_fondo(self):
        """Solo si se ve: en otro tablón o con la ventana minimizada, no gasta nada."""
        ahora = time.monotonic()
        if self.animada and self.v.se_ve(self.datos.id):
            self.red.tiempo += min(ahora - self._antes, 0.15)
            # Lo que tapan los paneles no hace falta pintarlo
            arriba, abajo, m = self.terminal.y(), self.height() - self.ABAJO, self.MARGEN
            for r in (QRect(0, 0, self.width(), arriba), QRect(0, abajo, self.width(), self.ABAJO), QRect(0, arriba, m, abajo - arriba),
                      QRect(self.width() - m, arriba, m, abajo - arriba), self.hueco,
                      QRect(self.caja_lista.x(), self.caja_lista.geometry().bottom(), self.caja_lista.width(),
                            self.caja_root.y() - self.caja_lista.geometry().bottom())):
                self.update(r)
        self._antes = ahora

    def paintEvent(self, _ev):
        p, animada = QPainter(self), self.animada
        forma = QPainterPath()
        forma.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        p.setClipPath(forma)
        p.fillRect(self.rect(), QColor(k.FONDO))
        self.red.pintar(p)
        self.fuego_abajo.pintar(p, 0, self.height(), self.width(), animada)
        fase = int(time.monotonic() * 24) % 3 if animada else 0
        for texto, punto in self.titulos.items():
            y, ancho, alto = k.TITULOS[texto]
            self.fuegos[texto].pintar(p, punto.x(), punto.y(), ancho, animada)
            p.drawPixmap(QRect(punto.x(), punto.y(), ancho, alto), Fuego.hoja("titulos.png"), QRect(fase * ancho, y, ancho, alto))
        if self._estado and self._estado[2] == "si":
            punto = self.titulos["SUPERUSUARIO"]
            r = QRect(punto.x() + k.TITULOS["SUPERUSUARIO"][1] + 10, punto.y() + 9, 46, 18)
            p.fillRect(r, QColor(k.ROJO))
            p.setPen(QColor("#ffffff"))
            p.drawText(r, Qt.AlignCenter, "ROOT")
        p.setPen(QColor(k.TEXTO))
        p.drawText(self.rect().adjusted(0, 0, -6, -3), Qt.AlignRight | Qt.AlignBottom, "◢")
        p.setClipping(False)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(k.ACENTO if self.terminal.hasFocus() else k.BORDE), 2))
        p.drawPath(forma)

    def _opcion_animaciones(self, menu):
        def cambiar():
            try:
                self.comandos.ajustar("animaciones", not self.animada)
            except OSError as e:
                self.v.decir("KERMINAL", f"No se ha podido guardar: {e.strerror}")
        menu.addAction("Apagar animaciones" if self.animada else "Encender animaciones", cambiar)

    def contextMenuEvent(self, ev):
        self.menu = QMenu(self.v)
        self._opcion_animaciones(self.menu)
        self.menu.addAction("Cerrar este KERMINAL", lambda: self.v.cerrar_kerminal(self.datos.id))
        self.window().v.abrir_menu(self.menu)
        ev.accept()

    # ---------- Mover, estirar y repartir: tirando del fondo ----------
    def _donde(self, punto):
        if punto.x() > self.width() - self.ESQUINA and punto.y() > self.height() - self.ESQUINA:
            return "esquina"
        return "hueco" if self.hueco.contains(punto) else "mover"

    def mousePressEvent(self, ev):
        self.v.al_frente(self.datos.id)
        self.terminal.setFocus()
        if ev.button() == Qt.LeftButton:
            d = self.datos
            self._agarre = self._donde(ev.position().toPoint()), self.v.vista.raton, d.x, d.y, self.width(), self.height(), self.caja_lista.width()
        ev.accept()

    def mouseMoveEvent(self, ev):
        if not self._agarre:
            self.setCursor({"esquina": Qt.SizeFDiagCursor, "hueco": Qt.SplitHCursor}.get(self._donde(ev.position().toPoint()), Qt.SizeAllCursor))
            return
        que, antes, x, y, ancho, alto, lista = self._agarre
        mueve, d = (self.v.vista.raton - antes) / self.v.vista.zoom, self.datos
        if que == "mover":
            d.x, d.y = x + mueve.x(), y + mueve.y()
            self.v.colocar(d.id)
        elif que == "esquina":
            self.resize(max(self.MIN_ANCHO, int(ancho + mueve.x())), max(self.MIN_ALTO, int(alto + mueve.y())))
            d.ancho, d.alto = self.width(), self.height()
        else:
            d.lista = max(self.MIN_LISTA, min(int(lista - mueve.x()), self.width() - 3 * self.MARGEN - self.MIN_TERMINAL))
            self._colocar()
            self.update()

    def mouseReleaseEvent(self, _ev):
        self._agarre = None
        self.v.guardar_luego()

    # ---------- La lista de comandos ----------
    def pintar_lista(self):
        dentro = QWidget()
        dentro.setObjectName("kdentro")
        caja = QVBoxLayout(dentro)
        caja.setContentsMargins(4, 4, 4, 4)
        caja.setSpacing(2)
        self.filas = {}
        if self.en_marcha not in self.comandos.lista:
            self.en_marcha = None
        if not self.comandos.lista:
            vacia = QLabel("No hay comandos.\nPulsa «+ Nuevo» para añadir uno.", alignment=Qt.AlignCenter)
            vacia.setStyleSheet(f"background: transparent; color: {k.GRIS}; padding: 36px;")
            caja.addWidget(vacia)
        for c in self.comandos.lista:
            fila = QFrame()
            fila.setObjectName("kfila")
            linea = QHBoxLayout(fila)
            linea.setContentsMargins(6, 7, 6, 7)
            dar = boton("▶", lambda c=c: self.pulsar(c), "principal")
            dar.setFixedWidth(36)
            textos = QVBoxLayout()
            textos.setSpacing(1)
            textos.addWidget(Corto(c["nombre"], "font-size: 14px; font-weight: bold;"))
            textos.addWidget(Corto(" ⏎ ".join(c["comando"].strip().splitlines()), f'color: {k.GRIS}; font-family: "{k.MONO}"; font-size: 12px;'))
            marca = QLabel()
            mas = boton("⋯", lambda: None)
            mas.clicked.connect(lambda _=False, c=c: self.menu_de(c))
            linea.addWidget(dar)
            linea.addLayout(textos, 1)
            linea.addWidget(marca)
            linea.addWidget(mas)
            fila.setContextMenuPolicy(Qt.CustomContextMenu)
            fila.customContextMenuRequested.connect(lambda _p, c=c: self.menu_de(c))
            fila.mouseDoubleClickEvent = lambda _ev, c=c: QTimer.singleShot(0, self, lambda: self.dialogo(c))
            fila.mousePressEvent = lambda ev: ev.accept()  # que no mueva la tarjeta
            caja.addWidget(fila)
            self.filas[c["id"]] = dar, marca
            self._pintar_marca(c)
        caja.addStretch()
        self.caja_lista.setWidget(dentro)
        self._poner_botones()

    def _pintar_marca(self, c):
        if c["id"] in self.filas:
            como, codigo = self.resultados.get(c["id"], ("", None))
            texto, color = RESULTADOS.get(como) or ("✗" if codigo is None else f"✗ {codigo}", k.ROJO)
            marca = self.filas[c["id"]][1]
            marca.setText(texto)
            marca.setStyleSheet(f"background: transparent; color: {color}; font-size: 12px; font-weight: bold;")

    def _poner_resultado(self, c, resultado):
        self.resultados.pop(c["id"], None)
        if resultado:
            self.resultados[c["id"]] = resultado
        self._pintar_marca(c)

    def _suena(self, c):
        return c is self.en_marcha and bool(self.terminal.sesion) and self.terminal.sesion.ocupada

    def _poner_botones(self):
        for c in self.comandos.lista:
            vestir(self.filas[c["id"]][0], *(("■", "peligro") if self._suena(c) else ("▶", "principal")))

    def menu_de(self, c):
        i, lista = self.comandos.lista.index(c), self.comandos.lista
        self.menu = QMenu(self.v)
        self.menu.addAction("■  Parar" if self._suena(c) else "▶  Ejecutar", lambda: self.pulsar(c))
        self.menu.addAction("✎  Editar…", lambda: self.dialogo(c))
        self.menu.addAction("↑  Subir", lambda: self.comandos.mover(c, -1)).setEnabled(i > 0)
        self.menu.addAction("↓  Bajar", lambda: self.comandos.mover(c, 1)).setEnabled(i < len(lista) - 1)
        self.menu.addSeparator()
        self.menu.addAction("🗑  Borrar", lambda: self.borrar(c))
        self.v.abrir_menu(self.menu)

    def borrar(self, c):
        if self.v.preguntar("Borrar", f"¿Borrar «{c['nombre']}» de la lista?") and c in self.comandos.lista:
            self.comandos.borrar(c)

    def dialogo(self, c):
        d = QDialog(self.v)
        d.setWindowTitle("Editar comando" if c else "Nuevo comando")
        caja = QVBoxLayout(d)
        nombre, comando = QLineEdit(c["nombre"] if c else ""), QPlainTextEdit(c["comando"] if c else "")
        comando.setStyleSheet(f'font-family: "{k.MONO}";')
        comando.setMinimumSize(520, 120)
        aviso = QLabel("")
        aviso.setStyleSheet(f"color: {k.ROJO};")

        def aceptar():
            datos = nombre.text().strip(), comando.toPlainText().strip()
            if not all(datos):
                aviso.setText("Falta el nombre o el comando.")
                return
            if c is None:
                self.comandos.nuevo(*datos)
            elif c in self.comandos.lista:
                if c["comando"] != datos[1]:
                    self.resultados.pop(c["id"], None)
                self.comandos.cambiar(c, *datos)
            d.accept()
        for w in (QLabel("Nombre"), nombre, QLabel("Comando: lo que escribirías en la terminal (puede tener varias líneas)"), comando, aviso):
            caja.addWidget(w)
        fila = QHBoxLayout()
        fila.addStretch()
        fila.addWidget(boton("Cancelar", d.reject))
        fila.addWidget(boton("Guardar", aceptar, "principal"))
        caja.addLayout(fila)
        nombre.returnPressed.connect(comando.setFocus)
        comando.moveCursor(QTextCursor.End)
        d.finished.connect(d.deleteLater)
        d.open()
        nombre.setFocus()

    # ---------- Ejecutar ----------
    def pulsar(self, c):
        s = self.terminal.sesion
        if not s:
            return
        s.vigilar()
        self.terminal.setFocus()
        if self._suena(c):
            s.parar()
        elif s.ocupada:
            que = f"«{self.en_marcha['nombre']}»" if self.en_marcha else "otra cosa"
            self.v.decir("Terminal ocupada", f"En la terminal está en marcha {que}. Espera a que termine o páralo.")
        else:
            self._poner_resultado(c, None)
            self.probando = c, s
            s.ejecutar_y_mirar(c["comando"])
            self.en_marcha, self._gracia, s.ocupada = c, time.monotonic() + 1, True
            self._poner_botones()

    def _mirar_resultado(self, s):
        c, suya = self.probando
        resultado = suya.recoger() if suya is s else ("duda", None)  # si no, se ha cerrado la shell
        if resultado:
            self.probando = None
        elif not s.ocupada and time.monotonic() > self._gracia + 1:
            resultado = "duda", None  # no hay aviso; si llega más tarde, se corrige
            if s.prueba is None:
                self.probando = None
        if resultado and c in self.comandos.lista and self.resultados.get(c["id"]) != resultado:
            self._poner_resultado(c, resultado)

    def ocupada(self):
        s = self.terminal.sesion
        if s:
            s.vigilar()
        return bool(s and s.ocupada)

    def abrir_chats(self):
        """Las conversaciones anteriores de Claude Code (ver Sesion.abrir_conversaciones)."""
        s = self.terminal.sesion
        self.terminal.setFocus()
        if not s or self._abriendo_chats:
            return
        pasos = s.abrir_conversaciones()

        def seguir():
            self._abriendo_chats = s is self.terminal.sesion and next(pasos, self) is None
            if self._abriendo_chats:
                QTimer.singleShot(s.PASO_CHATS, self, seguir)
        seguir()

    def vigilar(self):
        s = self.terminal.sesion
        self.b_chats.setVisible(bool(s and s.en_claude()))
        if s:
            if not self.ocupada() and time.monotonic() > self._gracia:
                self.en_marcha = None
            if self.probando:
                self._mirar_resultado(s)
        root = s.estado_root() if s else "no"
        if not s:
            texto, color = ("no se pudo abrir la shell", k.ROJO) if self.terminal.fallo else ("abriendo…", k.GRIS)
        elif self.en_marcha and s.ocupada:
            texto, color = f"en marcha: {self.en_marcha['nombre']}", k.ACENTO_HOVER
        else:
            texto, color = ("algo en marcha" if s.ocupada and root != "si" else ""), k.ACENTO_HOVER
        if root == "si":
            texto, color = (texto + "  ·  " if texto else "") + "como superusuario (root)", k.ROJO
        estado = texto, color, root, id(self.en_marcha), bool(s and s.ocupada)
        if estado == self._estado:
            return
        self._estado = estado
        self.estado.setText(texto)
        self.estado.setStyleSheet(f"background: {k.FONDO if texto else 'transparent'}; color: {color};")
        vestir(self.b_root, *{"si": ("Salir de superusuario", "peligro"), "entrando": ("Entrando…", "")}.get(
            root, ("Entrar como superusuario", "principal")))
        self._poner_botones()
        self.update()

    def superusuario(self):
        s = self.terminal.sesion
        if not s:
            return
        s.vigilar()
        estado = s.estado_root()
        self.terminal.setFocus()
        if estado == "entrando":
            return
        if s.ocupada:
            self.v.decir("Superusuario", "Hay algo en marcha en la terminal. Espera a que acabe, o páralo.")
        elif estado == "si":
            s.salir_root()
        elif not shutil.which("sudo", path=k._entorno_terminal().get("PATH")):
            self.v.decir("Superusuario", "No se encontró sudo.")
        elif self.v.preguntar("Superusuario", "¿Abrir una sesión como root? Los comandos de esta terminal tendrán permisos de "
                              "administrador.\n\nSi sudo te pide la contraseña, escríbela en la terminal."):
            s.vigilar()
            if self.terminal.sesion is s and not s.ocupada and s.estado_root() == "no":
                s.entrar_root()
                self.vigilar()
            self.terminal.setFocus()

    def cerrar(self):
        self._vigila.stop()
        self._anima.stop()
        self.comandos.cambiada.disconnect(self.pintar_lista)
        self.terminal.cerrar()
