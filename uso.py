"""Las dos barras de /usage: cuánto se lleva gastado de la sesión de 5 horas y de la semana.

Los datos los da el propio programa claude al pedirle «/usage»: no pasa por ningún modelo ni gasta
tokens. El informe (usage_report) está documentado como experimental: si un día cambia, «sin datos».
"""
import json
import tempfile
import time
from datetime import datetime

from PySide6.QtCore import QObject, QProcess, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

import conexion

CADA = 5 * 60       # segundos entre consultas
SEPARACION = 60     # como mínimo entre dos, aunque acaben muchos chats
VIEJO = 11 * 60     # a partir de aquí se dice de cuándo son
VENTANAS = (("session", "Sesión"), ("weekly_all", "Semana"))


def leer_informe(salida):
    """{tipo: (porcentaje, cuándo se renueva o None)}, o None si no hay datos que valgan."""
    for linea in salida.splitlines():
        try:
            limites = json.loads(linea)["usage_report"]["rate_limits"]["limits"]
            datos = {}
            for x in limites:
                if x["kind"] in dict(VENTANAS) and isinstance(x["percent"], (int, float)):
                    fin = x.get("resets_at")
                    datos[x["kind"]] = (x["percent"], datetime.fromisoformat(fin).timestamp() if fin else None)
            return datos or None
        except (ValueError, KeyError, TypeError):
            continue
    return None


def falta(segundos):
    """«2 h 14 min», «3 d 5 h», «8 min»."""
    minutos = max(1, int(segundos // 60))
    dias, horas, minutos = minutos // 1440, minutos % 1440 // 60, minutos % 60
    if dias:
        return f"{dias} d {horas} h"
    return f"{horas} h {minutos:02} min" if horas else f"{minutos} min"


class LectorUso(QObject):
    leido = Signal(object)  # lo de leer_informe

    def __init__(self, padre=None):
        super().__init__(padre)
        self._proceso, self._ultima = None, float("-inf")

    def pedir(self):
        programa = conexion.programa()
        if self._proceso or time.monotonic() - self._ultima < SEPARACION or not programa:
            return
        self._ultima = time.monotonic()
        p = self._proceso = QProcess(self)
        p.setWorkingDirectory(tempfile.gettempdir())
        p.setStandardInputFile(QProcess.nullDevice())
        p.finished.connect(self._acabado)
        p.errorOccurred.connect(lambda e: self._acabado() if e == QProcess.FailedToStart else None)
        p.start(programa, ["-p", "/usage", "--output-format", "stream-json", "--verbose", "--tools", "",
                           "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config"])
        QTimer.singleShot(20000, p, p.kill)

    def _acabado(self, *_):
        p, self._proceso = self._proceso, None
        if p:
            self.leido.emit(leer_informe(bytes(p.readAllStandardOutput()).decode("utf-8", "replace")))
            p.deleteLater()

    def cerrar(self):
        if self._proceso:
            self._proceso.finished.disconnect()
            self._proceso.kill()
            self._proceso.waitForFinished(2000)


class BarrasUso(QWidget):
    """Dos filas: rótulo, lo que falta para que se renueve, barra y porcentaje."""
    caducado = Signal()  # una ventana se ha renovado: hacen falta datos nuevos

    def __init__(self, colores):
        super().__init__()
        self.c = colores
        self.datos, self.cuando = {}, None
        self.setMinimumWidth(265)
        self.setMaximumWidth(440)
        self.setFixedHeight(38)
        self._reloj = QTimer(self, interval=30000)  # la cuenta atrás va por minutos
        self._reloj.timeout.connect(self._avanzar)
        self._reloj.start()
        self._explicar()

    def poner(self, datos):
        """None: no se ha podido leer. Se dejan los de antes, que ya dirán de cuándo son."""
        if datos:
            self.datos, self.cuando = datos, time.time()
        self._avanzar()

    def _avanzar(self):
        if any(fin and fin <= time.time() for _p, fin in self.datos.values()):
            self.caducado.emit()
        self._explicar()
        self.update()

    def viejo(self):
        return self.cuando is not None and time.time() - self.cuando > VIEJO

    def fila(self, tipo):
        """(tiempo que falta, porcentaje o None)"""
        if tipo not in self.datos:
            return "sin datos", None
        porcentaje, fin = self.datos[tipo]
        if fin is None:
            return "sin empezar" if porcentaje == 0 else "", porcentaje
        if fin <= time.time():  # ese porcentaje ya no vale, y el nuevo no se inventa
            return "sin datos", None
        return falta(fin - time.time()), porcentaje

    def _explicar(self):
        lineas = []
        for tipo, nombre in VENTANAS:
            tiempo, p = self.fila(tipo)
            fin = self.datos.get(tipo, (0, None))[1]
            lineas.append(f"{nombre}: sin datos" if p is None else f"{nombre}: {p:.0f} % usado" + (
                f", se renueva en {tiempo} ({datetime.fromtimestamp(fin):%d/%m a las %H:%M})" if fin else ""))
        if self.cuando:
            lineas.append(f"Datos de las {datetime.fromtimestamp(self.cuando):%H:%M}"
                          + (" (no se han podido actualizar)" if self.viejo() else ""))
        self.setToolTip("\n".join(lineas))

    def paintEvent(self, _ev):
        c, p = self.c, QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        letra = QFont("Noto Sans")
        letra.setPixelSize(12)
        negrita = QFont(letra)
        negrita.setBold(True)
        viejo = self.viejo()
        if viejo:
            p.setOpacity(0.6)
        for i, (tipo, nombre) in enumerate(VENTANAS):
            y, (tiempo, usado) = i * 19, self.fila(tipo)
            p.setFont(negrita)
            p.setPen(QColor(c["texto"]))
            p.drawText(QRectF(0, y, 52, 19), Qt.AlignLeft | Qt.AlignVCenter, nombre)
            p.setFont(letra)
            p.setPen(QColor(c["gris"]))
            p.drawText(QRectF(52, y, 74, 19), Qt.AlignRight | Qt.AlignVCenter, tiempo)
            derecha = 88 if viejo else 42
            barra = QRectF(134, y + 5.5, max(10, self.width() - 134 - derecha), 8)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["borde"]))
            p.drawRoundedRect(barra, 4, 4)
            if usado:
                lleno = QRectF(barra)
                lleno.setWidth(max(8, barra.width() * min(usado, 100) / 100))
                tinta = QLinearGradient(barra.topLeft(), barra.topRight())
                a, b = ((c["rojo"], c["rojo"]) if usado >= 95 else (c["acento"], c["amarillo"]) if usado >= 80
                        else (c["acento"], c["claro"]))
                tinta.setColorAt(0, QColor(a))
                tinta.setColorAt(1, QColor(b))
                p.setBrush(tinta)
                p.drawRoundedRect(lleno, 4, 4)
            p.setPen(QColor(c["gris"] if usado is None else c["texto"]))
            p.setFont(negrita)
            texto = "—" if usado is None else f"{usado:.0f} %"
            if viejo and usado is not None:
                texto += f" ({datetime.fromtimestamp(self.cuando):%H:%M})"
            p.drawText(QRectF(self.width() - derecha, y, derecha, 19), Qt.AlignRight | Qt.AlignVCenter, texto)
