"""Un bichito morado dando brinquitos y un texto grande, flotando en todas las pantallas, para avisar
a quien no está mirando.

python3 aviso.py -p TIENDA "¿De qué color quieres el botón?"   -> EL DE TIENDA TE NECESITA
python3 aviso.py "DUDA" "¿De qué color quieres el botón?"      -> con el título que quieras
Si hay imágenes en CARPETA, sale una al azar, a pantalla completa, con el texto debajo. Los GIF se mueven.
Se quita con un clic (o solo, a los 10 minutos). No roba el teclado.
"""
import os
import random
import subprocess
import sys
import time
from pathlib import Path

args = sys.argv[1:]
if args[:1] == ["-p"]:  # -p PROYECTO [detalle]
    if len(args) < 2 or not args[1].strip():
        sys.exit('Falta el proyecto: aviso.py -p PROYECTO "pregunta"')
    args[:2] = [f"EL DE {args[1].strip().upper()} TE NECESITA"]
titulo = args[0] if args else "CLAUDE TE NECESITA"
detalle = args[1] if len(args) > 1 else ""

# Por X11: en Wayland una ventana no puede colocarse sola ni quedarse encima de todo
os.environ.update(QT_QPA_PLATFORM="xcb", QT_ENABLE_HIGHDPI_SCALING="0")
try:
    from PySide6.QtCore import QRect, QRectF, Qt, QTimer
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QMovie, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QApplication, QWidget
except ImportError:  # sin PySide6, al menos una notificación
    sys.exit(subprocess.run(["notify-send", "-u", "critical", titulo, detalle]).returncode)

CARPETA = Path(os.environ.get("AVISO_IMAGENES", Path.home() / "Imágenes" / "avisos"))
# El bichito, en píxeles (el del icono de KOLMENA). Las patas van aparte: en el aire las encoge
COLORES = {"c": "#c79bff", "m": "#9b4dff", "s": "#6a25c9", "o": "#140a24", "b": "#ffffff", "r": "#ff4fd8", "a": "#8a3df0"}
CUERPO = """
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
..ssssssssssss..""".split()
PATAS = (3, 5, 10, 12)     # sus columnas
BRINCO, PAUSA = 0.5, 0.16  # segundos en el aire y en el suelo
SALTO = 6                  # lo que sube, en píxeles del dibujo
ALTO_BICHO = SALTO + len(CUERPO) + 4  # con las patas, la sombra y algo de aire


def elegir_imagen():
    """Una al azar de las que se puedan abrir (QMovie vale también para las quietas), o None."""
    try:
        rutas = [r for r in CARPETA.iterdir() if r.is_file()]
    except OSError:
        return None
    random.shuffle(rutas)
    for ruta in rutas:
        pelicula = QMovie(str(ruta))
        if pelicula.isValid() and pelicula.jumpToFrame(0):
            return pelicula
    return None


def partir(texto, medidas, cabe):
    """El texto, en líneas que no pasen de ese ancho."""
    lineas = [""]
    for palabra in texto.split():
        junta = f"{lineas[-1]} {palabra}".strip()
        if lineas[-1] and medidas.horizontalAdvance(junta) > cabe:
            lineas.append(palabra)
        else:
            lineas[-1] = junta
    return lineas


class Cartel(QWidget):
    def __init__(self, pantalla, imagen):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.X11BypassWindowManagerHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.imagen = imagen
        ancho, alto = pantalla.width(), pantalla.height()
        self.p = max(2, alto // (125 if imagen else 74))  # lo que mide cada píxel del bichito
        grande, normal = QFont("Tektur"), QFont("Noto Sans")
        grande.setBold(True)
        normal.setBold(True)
        grande.setPixelSize(100)
        cabe = ancho * 0.76
        letra = min(alto / (11 if imagen else 5.5), 100 * cabe / max(1, QFontMetricsF(grande).horizontalAdvance(titulo)))
        grande.setPixelSize(max(12, round(letra)))
        normal.setPixelSize(max(12, alto // (32 if imagen else 22)))
        self.lineas, y = [], ALTO_BICHO * self.p  # (texto, letra, y de su base)
        aire = self.aire = max(4, round(letra * 0.12))
        for fuente, textos in ((grande, [titulo]), (normal, partir(detalle, QFontMetricsF(normal), cabe) if detalle else [])):
            m = QFontMetricsF(fuente)
            for texto in textos:
                self.lineas.append((texto, fuente, y + m.ascent()))
                y += m.height()
        self.alto_texto = round(y + aire)
        largo = max([16 * self.p, *(QFontMetricsF(f).horizontalAdvance(t) for t, f, _y in self.lineas)]) + 4 * aire
        if imagen:
            self.setGeometry(pantalla)
        else:  # justo lo que ocupa: lo de alrededor se puede seguir usando
            largo = round(min(ancho, largo))
            self.setGeometry(pantalla.x() + (ancho - largo) // 2, pantalla.y() + (alto - self.alto_texto) // 2,
                             largo, self.alto_texto)
        self.trazos = self._trazos()

    def _trazos(self):
        trazos = []
        for texto, fuente, y in self.lineas:
            t = QPainterPath()
            t.addText((self.width() - QFontMetricsF(fuente).horizontalAdvance(texto)) / 2, y, fuente, texto)
            trazos.append((t, max(3, fuente.pixelSize() * 0.13)))
        return trazos

    def mousePressEvent(self, _ev):
        QApplication.quit()

    def paintEvent(self, _ev):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        if self.imagen:
            q.fillRect(self.rect(), Qt.black)
            foto, hueco = self.imagen.currentPixmap(), QRect(0, 0, self.width(), self.height() - self.alto_texto)
            medida = foto.size().scaled(hueco.size(), Qt.KeepAspectRatio)
            sitio = QRect(0, 0, medida.width(), medida.height())
            sitio.moveCenter(hueco.center())
            q.setRenderHint(QPainter.SmoothPixmapTransform)
            q.drawPixmap(sitio, foto)
            q.translate(0, self.height() - self.alto_texto)
        for trazo, borde in self.trazos:  # con contorno oscuro: se lee sobre cualquier fondo
            q.strokePath(trazo, QPen(QColor("#140a24"), borde, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            q.fillPath(trazo, QColor("white"))
        self._bichito(q)

    def _bichito(self, q):
        t, p = time.monotonic() % (BRINCO + PAUSA), self.p
        if t < BRINCO:
            sube, agacha = 4 * (t / BRINCO) * (1 - t / BRINCO), 0
        else:  # en el suelo: se agacha y se estira
            sube, agacha = 0, 1 - abs(2 * (t - BRINCO) / PAUSA - 1)
        q.translate((self.width() - 16 * p) // 2, 0)
        suelo, medio = (ALTO_BICHO - 1) * p, (6 - 3 * sube) * p
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(0, 0, 0, 110))
        q.drawEllipse(QRectF(8 * p - medio, suelo - p * 0.7, 2 * medio, p * 1.4))
        q.setRenderHint(QPainter.Antialiasing, False)  # cuadros limpios
        patas = p if sube > 0.15 else round((2 - agacha) * p)
        bajo = suelo - round((sube * SALTO - agacha + 2) * p)  # donde acaba el cuerpo
        for x in PATAS:
            q.fillRect(x * p, bajo, p, patas, QColor(COLORES["s"]))
        for y, fila in enumerate(CUERPO):
            for x, tinta in enumerate(fila):
                if tinta in COLORES:
                    q.fillRect(x * p, bajo - (len(CUERPO) - y) * p, p, p, QColor(COLORES[tinta]))


app = QApplication(sys.argv[:1])
imagen = elegir_imagen()
if imagen:
    imagen.start()
carteles = [Cartel(pantalla.geometry(), imagen) for pantalla in app.screens()]
reloj = QTimer(interval=25)
reloj.timeout.connect(lambda: [c.update() for c in carteles])
reloj.start()
QTimer.singleShot(600_000, app.quit)
for cartel in carteles:
    cartel.show()
sys.exit(app.exec())
