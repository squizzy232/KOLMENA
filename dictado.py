"""Dictar con el micrófono, con el dictado por voz de Claude Code (su orden /voice).

Ese dictado solo existe en su pantalla de terminal, así que aquí se abre una que no se ve, se le mantiene pulsado el
espacio mientras el usuario lo mantiene en KOLMENA y se recoge el texto con un gancho que, además, impide que se envíe: no gasta nada.
Se deja una abierta de antemano para empezar a oír al momento; hasta que se pulsa el espacio no abre el micrófono.
El sonido lo pasa a texto Anthropic, y hace falta la sesión de Claude: con clave API no hay dictado.
"""
import codecs
import fcntl
import json
import os
import pty
import re
import shlex
import struct
import subprocess
import termios
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal

import conexion
from bienvenida import ESCAPES, cerrar_grupo

QUIETO, ABRIENDO, OYENDO, ESCRIBIENDO = "quieto", "abriendo", "oyendo", "escribiendo"
MINUTOS = 5             # se corta solo, por si se queda encendido
MINUTOS_LISTA = 10      # lo que aguanta abierta la terminal si no se usa
SEGUNDOS_ABRIR = 20
SEGUNDOS_ESCRIBIR = 15
BARRAS = "▁▂▃▄▅▆▇█"      # con lo que Claude Code dibuja el volumen


class Dictado(QObject):
    """Uno para toda la ventana: solo se dicta en un chat cada vez."""
    cambiado = Signal(str)   # el chat: ha pasado a otro estado, o ha cambiado el volumen
    dicho = Signal(str, str)  # chat, texto
    pega = Signal(str, str)  # chat, qué ha ido mal

    def __init__(self, padre=None):
        super().__init__(padre)
        # Vacía, privada y en memoria: por aquí pasa el texto. Fuera de cualquier repositorio de Git, porque dentro de uno
        # Claude Code pregunta si se fía del repositorio entero
        privada = Path(f"/run/user/{os.getuid()}")
        self.carpeta = (privada if privada.is_dir() else Path.home() / ".cache").resolve() / "kolmena-dictado"
        self.estado, self.chat, self.nivel = QUIETO, "", 0
        self._p = self._fd = self._aviso = None
        self._lista = False
        self._pulso = QTimer(self, interval=40)
        self._pulso.timeout.connect(self._paso)
        self._sobra = QTimer(self, interval=MINUTOS_LISTA * 60_000, singleShot=True)
        self._sobra.timeout.connect(lambda: self.estado == QUIETO and self._cerrar())

    def _pasar(self, estado):
        chat, self.estado, self.nivel, self._desde = self.chat, estado, 0, time.monotonic()
        if estado == QUIETO:
            self.chat = ""
        self.cambiado.emit(chat)

    # ---------- Desde la ventana ----------
    def preparar(self, elegida):
        """Abre la terminal si no lo está. No oye nada todavía."""
        self._sobra.start()
        if elegida == conexion.SESION and self.estado == QUIETO and (not self._p or self._p.poll() is not None):
            self._cerrar()
            self._abrir()

    def empezar(self, chat, elegida):
        self.preparar(elegida)
        if elegida != conexion.SESION or not self._p:
            self.pega.emit(chat, "Para dictar hace falta tu sesión de Claude" if elegida != conexion.SESION else
                           "No se ha podido abrir Claude Code")
            return
        self.chat, self._intro = chat, 0
        self._pasar(ABRIENDO)
        self._pulso.start()

    def acabar(self):
        """El usuario ha soltado el espacio."""
        if self.estado == OYENDO:
            self._visto = ""
            self._pasar(ESCRIBIENDO)
        elif self.estado == ABRIENDO:  # antes de que oyera nada
            self.cancelar()

    def cancelar(self):
        """Tira lo dicho, sin decir nada, y deja otra terminal lista."""
        if self.estado != QUIETO:
            self._cerrar()
            self._pasar(QUIETO)
            self.preparar(conexion.SESION)

    def cerrar(self):
        """Del todo: se cierra el programa."""
        self._cerrar()
        self._sobra.stop()
        self.estado = QUIETO

    # ---------- La terminal ----------
    def _abrir(self):
        programa = conexion.programa()
        if not programa:
            return
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._sesion = str(uuid.uuid4())
        self._texto = self.carpeta / self._sesion
        nuevo, final = shlex.quote(f"{self._texto}.nuevo"), shlex.quote(str(self._texto))
        # Salir con 2 impide el envío, pase lo que pase antes
        gancho = f"umask 077; cat > {nuevo} && mv {nuevo} {final}; echo dictado >&2; exit 2"
        ajustes = {"voice": {"enabled": True, "mode": "hold", "autoSubmit": False}, "language": self._idioma(),
                   "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": gancho}]}]}}
        # Con setsid --ctty es dueño de su terminal: si KOLMENA se cae, se cierra él también
        self._fd, suyo = pty.openpty()
        fcntl.ioctl(suyo, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
        os.set_blocking(self._fd, False)
        try:
            self._p = subprocess.Popen(
                ["setsid", "--ctty", programa, "--session-id", self._sesion, "--settings", json.dumps(ajustes), "--setting-sources", "",
                 "--strict-mcp-config", "--model", "haiku", "--tools", ""],
                stdin=suyo, stdout=suyo, stderr=suyo, cwd=self.carpeta,
                env={**os.environ, "TERM": "xterm-256color", "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"})
        except OSError:
            os.close(self._fd)
            self._fd = None
            return
        finally:
            os.close(suyo)
        self._letras, self._visto = codecs.getincrementaldecoder("utf-8")("replace"), ""
        self._lista, self._confiar, self._ultimo = False, 0, time.monotonic()
        self._aviso = QSocketNotifier(self._fd, QSocketNotifier.Read, self)
        self._aviso.activated.connect(self._leer)
        self._pulso.start()  # hasta que esté lista

    def _cerrar(self):
        self._pulso.stop()
        self._lista = False
        if self._p:
            self._aviso.setEnabled(False)
            self._aviso.deleteLater()
            cerrar_grupo(self._p)
            os.close(self._fd)
            self._p = self._fd = self._aviso = None
            self._texto.unlink(missing_ok=True)
            Path(f"{self._texto}.nuevo").unlink(missing_ok=True)
            self._borrar_conversacion()

    # ---------- Por dentro ----------
    @staticmethod
    def _idioma():
        """El que el usuario tenga puesto en Claude Code, o español."""
        casa = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        try:
            puesto = json.loads((casa / "settings.json").read_text(encoding="utf-8")).get("language")
        except (OSError, ValueError, AttributeError):
            puesto = None
        return puesto if puesto and isinstance(puesto, str) else "spanish"

    def _borrar_conversacion(self):
        """Por si ha guardado algo de esta: que no salga luego entre las conversaciones anteriores."""
        casa = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        suya = casa / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(self.carpeta))
        (suya / f"{self._sesion}.jsonl").unlink(missing_ok=True)
        try:
            suya.rmdir()  # solo si ha quedado vacía
        except OSError:
            pass

    def _teclas(self, que):
        try:
            os.write(self._fd, que)
        except OSError:  # llena o cerrada: lo de cerrada se ve en _paso
            pass

    def _leer(self, *_):
        try:
            trozo = ESCAPES.sub("", self._letras.decode(os.read(self._fd, 65536)))
        except OSError:
            self._aviso.setEnabled(False)  # se ha cerrado
            return
        self._ultimo = time.monotonic()
        self._visto = (self._visto + re.sub(r"\s", "", trozo))[-4000:]  # sin espacios: a veces son saltos del cursor
        if not self._lista and "ClaudeCodev" in self._visto and "shift+tab" in self._visto:
            self._lista = True
        elif self.estado == ABRIENDO and "listening" in self._visto:
            self._pasar(OYENDO)
        elif self.estado == OYENDO:
            barras = [BARRAS.index(x) for x in trozo if x in BARRAS]
            if barras:
                self.nivel = (barras[-1] + 1) / len(BARRAS)
                self.cambiado.emit(self.chat)

    def _paso(self):
        ahora = time.monotonic()
        if self._p.poll() is not None:
            self._fallo("No se ha podido dictar. Abre Claude Code en una terminal y escribe /voice para ver qué pasa")
        elif not self._lista:
            self._confiar_en_la_suya(ahora)
        elif self.estado == QUIETO:
            self._pulso.stop()  # abierta y a la espera
            return
        elif self.estado == OYENDO and ahora - self._desde > MINUTOS * 60:
            self.acabar()
        elif self.estado in (ABRIENDO, OYENDO):
            self._teclas(b" ")
        elif self.estado == ESCRIBIENDO:
            self._recoger(ahora, ahora - self._desde)
        if self.estado == ABRIENDO and ahora - self._desde > SEGUNDOS_ABRIR:
            self._fallo("Claude Code no ha empezado a oír. Ábrelo en una terminal y escribe /voice para ver qué pasa")

    def _confiar_en_la_suya(self, ahora):
        """Pregunta si se fía de la carpeta. Solo se acepta la de aquí, que está vacía, y viendo el cursor en el sí."""
        if f"Trustthisfolder?{self.carpeta}" in self._visto and ahora - max(self._ultimo, self._confiar) > 0.25:
            self._confiar = ahora
            self._teclas(b"\r" if self._visto.rfind("❯Yes") > self._visto.rfind("❯No") else b"\x1b[B")

    def _recoger(self, ahora, lleva):
        if self._texto.exists():
            try:
                texto = json.loads(self._texto.read_text(encoding="utf-8"))["prompt"].strip()
            except (OSError, ValueError, KeyError):
                texto = ""
            chat = self.chat
            self.cancelar()
            self.dicho.emit(chat, texto) if texto else self.pega.emit(chat, "No he entendido nada")
        elif "Noaudio" in self._visto or "Nospeech" in self._visto or (self._intro and ahora - self._intro > 3):
            self._fallo("No he oído nada. ¿Está bien el micrófono?")
        elif lleva > SEGUNDOS_ESCRIBIR:
            self._fallo("Ha tardado demasiado en pasarlo a texto")
        elif not self._intro and lleva > 0.6 and ahora - self._ultimo > 0.4:  # mientras lo pasa a texto, no para de escribir
            self._intro = ahora
            self._teclas(b"\r")

    def _fallo(self, texto):
        chat, pedido = self.chat, self.estado != QUIETO
        self._cerrar()
        if pedido:
            self._pasar(QUIETO)
            self.pega.emit(chat, texto)
