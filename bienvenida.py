"""La pantalla para elegir cómo conectarse a Claude. Sale la primera vez, y al pulsar «Conexión»."""
import codecs
import os
import pty
import re
import shutil
import signal
import subprocess
import tempfile
import termios
import threading

from PySide6.QtCore import QSocketNotifier, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

import conexion
from conexion import CLAVE, SESION

ESCAPES = re.compile(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b.|[\x00-\x08\x0b-\x1f]")


def en_hilo(padre, trabajo, al_acabar):
    """Hace algo lento sin congelar la ventana. Si padre se cierra antes, nadie recoge el resultado."""
    resultado = []

    def correr():
        try:
            resultado.append(trabajo())
        except Exception as e:
            resultado.append(e)
    threading.Thread(target=correr, daemon=True).start()
    reloj = QTimer(padre, interval=40)

    def mirar():
        if resultado:
            reloj.stop()
            reloj.deleteLater()
            al_acabar(resultado[0])
    reloj.timeout.connect(mirar)
    reloj.start()


def cerrar_grupo(p):
    """La orden y todo lo que haya abierto ella, que va en su propio grupo."""
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()


class TerminalDentro:
    """Una orden cuya salida se ve en esta misma pantalla, y a la que se le puede contestar."""

    def __init__(self, orden, al_escribir):
        self.fd, suyo = pty.openpty()
        modo = termios.tcgetattr(suyo)
        modo[3] &= ~termios.ECHO  # que no se vea el código
        termios.tcsetattr(suyo, termios.TCSANOW, modo)
        self.p = subprocess.Popen(orden, stdin=suyo, stdout=suyo, stderr=suyo, start_new_session=True,
                                  cwd=tempfile.gettempdir(), env={**os.environ, "TERM": "dumb"})
        os.close(suyo)
        self._letras, self._al_escribir = codecs.getincrementaldecoder("utf-8")("replace"), al_escribir
        self.aviso = QSocketNotifier(self.fd, QSocketNotifier.Read)
        self.aviso.activated.connect(self._leer)

    def _leer(self, *_):
        try:
            trozo = os.read(self.fd, 65536)
        except OSError:
            trozo = b""
        if not trozo:
            self.aviso.setEnabled(False)
            return
        self._al_escribir(ESCAPES.sub("", self._letras.decode(trozo)))

    def escribir(self, texto):
        os.write(self.fd, texto.encode() + b"\n")

    def abierta(self):
        return self.p.poll() is None

    def cerrar(self):
        self.aviso.setEnabled(False)
        cerrar_grupo(self.p)
        os.close(self.fd)


class TerminalFuera:
    def __init__(self, terminal, orden):
        self.p = subprocess.Popen([*terminal, *orden], start_new_session=True, cwd=tempfile.gettempdir(),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def abierta(self):
        return self.p.poll() is None

    def cerrar(self):
        cerrar_grupo(self.p)


class Bienvenida(QDialog):
    """Al aceptarse deja en `elegida` SESION o CLAVE y, si es la clave, en `clave` cuál."""

    def __init__(self, padre, colores, actual="", directo="", aviso=""):
        super().__init__(padre)
        self.elegida, self.clave, self.actual = "", "", actual
        self.quiere, self.terminal, self.instalador, self.temporal, self.paso = "", None, None, None, 0
        self.setWindowTitle("Conectar con Claude")
        self.setFixedWidth(560)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(22, 20, 22, 18)
        caja.setSpacing(12)
        self.titulo = QLabel()
        self.titulo.setStyleSheet("font-size: 18px; font-weight: bold;")
        self.texto, self.pega = QLabel(wordWrap=True), QLabel(wordWrap=True)
        self.pega.setStyleSheet(f"color: {colores['amarillo']};")
        for e in (self.titulo, self.texto, self.pega):
            e.setTextFormat(Qt.PlainText)
            caja.addWidget(e)
        self.b_sesion = QPushButton("Mi sesión de Claude Code\nUsa tu suscripción. Si falta algo, "
                                    "te ayudo a instalarlo y a entrar.")
        self.b_clave = QPushButton("Una clave API\nSe paga por uso a Anthropic, aparte de cualquier suscripción.")
        for b, f in ((self.b_sesion, self.con_sesion), (self.b_clave, self.con_clave)):
            b.setStyleSheet("text-align: left; padding: 14px;")
            b.clicked.connect(lambda _=False, f=f: f())
            caja.addWidget(b)
        self.salida = QPlainTextEdit(readOnly=True)
        self.salida.setFixedHeight(150)
        self.campo = QLineEdit(echoMode=QLineEdit.Password)
        self.campo.returnPressed.connect(lambda: self.b_seguir.isEnabled() and self.b_seguir.click())
        self.guardarla = QCheckBox("Guardarla en el llavero del sistema, para no pedirla cada vez")
        caja.addWidget(self.salida)
        caja.addWidget(self.campo)
        caja.addWidget(self.guardarla)
        fila = QHBoxLayout()
        self.b_borrar, self.b_volver = QPushButton("Borrar la guardada"), QPushButton("Volver")
        self.b_seguir, self.b_cerrar = QPushButton(objectName="principal"), QPushButton()
        self.b_borrar.clicked.connect(self._borrar)
        self.b_volver.clicked.connect(self.elegir)
        self.b_cerrar.clicked.connect(self.reject)
        self.b_seguir.clicked.connect(lambda: self.al_seguir())
        fila.addWidget(self.b_borrar)
        fila.addStretch()
        for b in (self.b_seguir, self.b_volver, self.b_cerrar):
            fila.addWidget(b)
        caja.addLayout(fila)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
        self.finished.connect(self._recoger)
        {SESION: self.con_sesion, CLAVE: self.con_clave}.get(directo, self.elegir)()
        if aviso:
            self._pega(aviso)

    # ---------- Lo que se ve ----------
    def _pantalla(self, titulo, texto, *ver, seguir="", al_seguir=None):
        """Cada pantalla es otro paso: lo que llegue tarde de una anterior ya no cuenta."""
        self.paso += 1
        self._recoger()
        self.titulo.setText(titulo)
        self.texto.setText(texto)
        self._pega("")
        self.salida.clear()
        self.campo.clear()
        self.campo.setEnabled(True)
        for w in (self.b_sesion, self.b_clave, self.salida, self.campo, self.guardarla, self.b_borrar, self.b_volver):
            w.setVisible(w in ver)
        self._seguir(seguir, al_seguir)
        self.b_cerrar.setText("Cancelar" if self.actual else "Ahora no")
        self._ajustar()

    def _seguir(self, texto, al_seguir):
        self.b_seguir.setVisible(bool(texto))
        self.b_seguir.setText(texto)
        self.b_seguir.setEnabled(True)
        self.al_seguir = al_seguir or (lambda: None)

    def _pega(self, texto):
        self.pega.setText(texto)
        self.pega.setVisible(bool(texto))
        self._ajustar()

    def _ajustar(self):
        ancho = self.width() - 44
        for e in (self.texto, self.pega):
            e.setMinimumHeight(e.heightForWidth(ancho) if e.text() else 0)
        QTimer.singleShot(0, self, self.adjustSize)

    def _luego(self, trabajo, al_acabar):
        paso = self.paso
        en_hilo(self, trabajo, lambda r: al_acabar(r) if paso == self.paso else None)

    def _escribir(self, texto):
        self.salida.moveCursor(self.salida.textCursor().MoveOperation.End)
        self.salida.insertPlainText(texto)
        self.salida.ensureCursorVisible()

    def elegir(self):
        actual = {SESION: "Ahora usas tu sesión de Claude Code.", CLAVE: "Ahora usas una clave API."}.get(self.actual, "")
        self._pantalla("¿Cómo quieres conectarte a Claude?", actual or "Puedes cambiarlo después, en «Conexión».",
                       self.b_sesion, self.b_clave)

    # ---------- Instalar Claude Code ----------
    def _con_programa(self, seguir):
        """Las dos formas lo necesitan: es quien hace el trabajo de los chats."""
        if conexion.programa():
            return seguir()
        self._pantalla("Falta Claude Code",
                       "KOLMENA trabaja con él y no lo encuentra. Si pulsas Instalar, descargará el instalador oficial "
                       f"de Anthropic ({conexion.INSTALADOR}) y lo ejecutará.\n\nSe instala solo para tu usuario, en "
                       "~/.local, sin sudo.", self.b_volver, seguir="Instalar", al_seguir=lambda: self._instalar(seguir))

    def _instalar(self, seguir):
        self._pantalla("Instalando Claude Code…", "Puede tardar unos minutos.", self.salida, self.b_volver)
        self.temporal = temporal = tempfile.mkdtemp(prefix="kolmena-instalar-")
        self._luego(lambda: conexion.descargar_instalador(temporal), lambda r: self._ejecutar(r, seguir))

    def _ejecutar(self, archivo, seguir):
        if isinstance(archivo, Exception):
            return self._no_instalado(conexion.pega_descarga(archivo), seguir)
        self.instalador = TerminalDentro(["bash", archivo], self._escribir)
        paso = self.paso

        def mirar():
            if paso != self.paso:
                return
            if self.instalador.abierta():
                QTimer.singleShot(250, self, mirar)
            else:
                self._instalado(self.instalador.p.returncode, seguir)
        mirar()
        return None

    def _instalado(self, codigo, seguir):
        if codigo == 0 and conexion.programa():
            return seguir()
        return self._no_instalado("El instalador no ha terminado bien. Abajo está lo que ha dicho."
                                  if codigo else "El instalador ha acabado, pero no encuentro el programa claude.", seguir)

    def _no_instalado(self, motivo, seguir):
        self.titulo.setText("No se ha instalado")
        self.texto.setText("Puedes volver a intentarlo.")
        self._pega(motivo)
        self._seguir("Reintentar", lambda: self._instalar(seguir))

    # ---------- La sesión ----------
    def con_sesion(self):
        self._con_programa(self._mirar_sesion)

    def _mirar_sesion(self):
        self._pantalla("Mirando si ya has iniciado sesión…", "Se lo pregunto a Claude Code. No gasta nada.", self.b_volver)
        self._luego(conexion.estado_sesion, self._visto)

    def _visto(self, estado):
        if estado == "si":
            self._listo(SESION)
        elif estado == "no":
            self._entrar()
        else:
            self._pantalla("No puedo usar esa sesión", "Claude Code entra con otra credencial que se paga por uso, no con "
                           "una suscripción. Puedes iniciar sesión con tu cuenta de Claude." if estado == "otra" else
                           "Claude Code no ha sabido decir si has iniciado sesión.", self.b_volver,
                           seguir="Iniciar sesión" if estado == "otra" else "Reintentar",
                           al_seguir=self._entrar if estado == "otra" else self._mirar_sesion)

    def _entrar(self):
        fuera, orden = conexion.terminal(), conexion.orden_entrar()
        if fuera:
            self._pantalla("Inicia sesión en la terminal", "Se ha abierto una terminal con Claude Code, que te llevará al "
                           "navegador. Cuando acabes se cerrará sola y seguiré yo.", self.b_volver)
        else:
            self._pantalla("Inicia sesión", "Claude Code te llevará al navegador. Si te da un código, pégalo abajo: "
                           "KOLMENA se lo pasa y no lo guarda.", self.salida, self.campo, self.b_volver,
                           seguir="Enviar código", al_seguir=self._mandar_codigo)
        try:
            self.terminal = TerminalFuera(fuera, orden) if fuera else TerminalDentro(orden, self._escribir)
        except OSError:
            return self._no_ha_entrado("No se ha podido abrir la terminal.")
        self._esperar_sesion()

    def _mandar_codigo(self):
        if self.campo.text().strip() and self.terminal and self.terminal.abierta():
            self.terminal.escribir(self.campo.text().strip())
            self.campo.clear()

    def _esperar_sesion(self):
        paso, seguia = self.paso, self.terminal.abierta()

        def visto(estado):
            if estado == "si":
                self._listo(SESION)
            elif not seguia:  # ya estaba cerrada antes de preguntar
                self._no_ha_entrado("La terminal se ha cerrado sin iniciar sesión.")
            else:
                QTimer.singleShot(1500 if self.terminal.abierta() else 0, self,
                                  lambda: self._esperar_sesion() if paso == self.paso else None)
        self._luego(conexion.estado_sesion, visto)

    def _no_ha_entrado(self, motivo):
        self._pantalla("No has iniciado sesión", "Puedes volver a intentarlo.", self.b_volver, seguir="Reintentar",
                       al_seguir=self._entrar)
        self._pega(motivo)

    # ---------- La clave ----------
    def con_clave(self):
        self._con_programa(self._pedir_clave)

    def _pedir_clave(self):
        llavero = conexion.hay_llavero()
        self._pantalla("Tu clave API", "Se crea en platform.claude.com. Lo que hagan los chats se paga por uso, aparte de "
                       "cualquier suscripción.\n\nNo la pegues en ningún chat: solo aquí."
                       + ("" if llavero else "\n\nNo encuentro el llavero del sistema (secret-tool), así que te la "
                          "pediré cada vez que abras KOLMENA."),
                       self.campo, self.b_volver, *([self.guardarla] if llavero else []),
                       seguir="Usar esta clave", al_seguir=lambda: self._probar_clave(self.campo.text().strip()))
        self.guardarla.setChecked(llavero)
        self.campo.setFocus()
        if llavero:
            self._luego(conexion.clave_guardada, self._hay_guardada)

    def _hay_guardada(self, guardada):
        if not isinstance(guardada, str) or not guardada or self.campo.text():
            return
        self.campo.setPlaceholderText("Vacío: usar la que hay guardada")
        self.b_borrar.show()
        self.al_seguir = lambda: self._probar_clave(self.campo.text().strip() or guardada)

    def _borrar(self):
        def borrada(bien):
            self._pedir_clave()
            self._pega("Clave borrada del llavero." if bien is True else "No se ha podido borrar del llavero.")
        self.campo.setPlaceholderText("")
        self._luego(conexion.borrar_clave, borrada)

    def _probar_clave(self, clave):
        if not clave:
            self.campo.setFocus()
            return
        guardarla = not self.guardarla.isHidden() and self.guardarla.isChecked()
        self.b_seguir.setEnabled(False)
        self.campo.setEnabled(False)
        self._pega("Comprobando…")

        def trabajo():
            pega = conexion.comprobar_clave(clave)
            return pega, not pega and guardarla and not conexion.guardar_clave(clave)

        def visto(r):
            pega, sin_guardar = r if isinstance(r, tuple) else ("No se ha podido comprobar.", False)
            self.campo.setEnabled(True)
            self.b_seguir.setEnabled(True)
            if pega:
                self._pega(pega)
                self.campo.setFocus()
                return
            self.clave = clave
            if not sin_guardar:
                return self._listo(CLAVE)
            self._pantalla("La clave vale, pero no se ha guardado", "El llavero no ha querido guardarla. Puedes usarla "
                           "ahora, y te la volveré a pedir la próxima vez que abras KOLMENA.", self.b_volver,
                           seguir="Usarla", al_seguir=lambda: self._listo(CLAVE))
        self._luego(trabajo, visto)

    # ---------- Fin ----------
    def _listo(self, elegida):
        self.elegida = elegida
        self.campo.clear()
        self.accept()

    def _recoger(self, *_):
        """Cierra solo lo que ha abierto esta pantalla. Lo que aún esté por contestar ya no cuenta."""
        self.paso += 1
        for abierto in (self.terminal, self.instalador):
            if abierto:
                abierto.cerrar()
        self.terminal = self.instalador = None
        if self.temporal:
            shutil.rmtree(self.temporal, ignore_errors=True)
            self.temporal = None
