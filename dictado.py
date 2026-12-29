"""Dictar con el micrófono, con el dictado por voz de Claude Code (su orden /voice).

Ese dictado solo existe en su pantalla de terminal, así que aquí se abre una que no se ve, se mantiene pulsado el
espacio mientras el usuario habla y se recoge el texto con un gancho que, además, impide que se envíe: no gasta nada.
El sonido lo pasa a texto Anthropic, y hace falta la sesión de Claude: con clave API no hay dictado.
"""
import codecs
import fcntl
import json
import os
import pty
import re
import shlex
import shutil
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
SEGUNDOS_ABRIR = 20
SEGUNDOS_ESCRIBIR = 15
BARRAS = "▁▂▃▄▅▆▇█"      # con lo que Claude Code dibuja el volumen


class Dictado(QObject):
    """Uno para toda la ventana: solo se dicta en un chat cada vez."""
    cambiado = Signal(str)   # el chat: ha pasado a otro estado, o ha cambiado el volumen
    dicho = Signal(str, str)  # chat, texto
    pega = Signal(str)       # qué ha ido mal, para el usuario

    def __init__(self, datos, padre=None):
        super().__init__(padre)
        self.carpeta = (datos / "dictado").resolve()  # vacía y privada: por aquí pasa el texto
        self.estado, self.chat, self.nivel = QUIETO, "", 0
        self._p = self._fd = self._aviso = None
        self._pulso = QTimer(self, interval=40)
        self._pulso.timeout.connect(self._paso)

    def _pasar(self, estado):
        chat, self.estado, self.nivel, self._desde = self.chat, estado, 0, time.monotonic()
        if estado == QUIETO:
            self.chat = ""
        self.cambiado.emit(chat)

    # ---------- Desde la ventana ----------
    def empezar(self, chat, elegida):
        programa = conexion.programa()
        if elegida != conexion.SESION or not programa:
            self.pega.emit("El dictado es el de Claude Code, y solo funciona con tu sesión de Claude. Puedes cambiarlo en "
                           "«Conexión», arriba.")
            return
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._texto = self.carpeta / "texto"
        self._texto.unlink(missing_ok=True)
        self._sesion = str(uuid.uuid4())
        nuevo, final = shlex.quote(f"{self._texto}.nuevo"), shlex.quote(str(self._texto))
        # Salir con 2 impide el envío, pase lo que pase antes
        gancho = f"umask 077; cat > {nuevo} && mv {nuevo} {final}; echo dictado >&2; exit 2"
        ajustes = {"voice": {"enabled": True, "mode": "hold", "autoSubmit": False}, "language": self._idioma(),
                   "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": gancho}]}]}}
        # Con setsid --ctty es dueño de su terminal: si KOLMENA se cae, se cierra él también
        self._fd, suyo = pty.openpty()
        fcntl.ioctl(suyo, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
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
            self.pega.emit("No se ha podido abrir Claude Code para dictar.")
            return
        finally:
            os.close(suyo)
        self._letras, self._visto = codecs.getincrementaldecoder("utf-8")("replace"), ""
        self._aviso = QSocketNotifier(self._fd, QSocketNotifier.Read, self)
        self._aviso.activated.connect(self._leer)
        self.chat, self._confiar, self._lista, self._intro = chat, 0, False, 0
        self._pasar(ABRIENDO)
        self._pulso.start()

    def acabar(self):
        """Suelta el espacio: Claude Code termina de pasarlo a texto."""
        if self.estado == OYENDO:
            self._visto = ""
            self._pasar(ESCRIBIENDO)

    def cancelar(self):
        """Sin decir nada. También es como se cierra siempre."""
        self._pulso.stop()
        if self._p:
            self._aviso.setEnabled(False)
            self._aviso.deleteLater()
            cerrar_grupo(self._p)
            os.close(self._fd)
            self._p = self._fd = self._aviso = None
            shutil.rmtree(self.carpeta, ignore_errors=True)
            self._borrar_conversacion()
        if self.estado != QUIETO:
            self._pasar(QUIETO)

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
            return
        self._ultimo = time.monotonic()
        self._visto = (self._visto + re.sub(r"\s", "", trozo))[-4000:]  # sin espacios: a veces son saltos del cursor
        if self.estado == ABRIENDO:
            if "listening" in self._visto:
                self._pasar(OYENDO)
            elif "ClaudeCodev" in self._visto and "shift+tab" in self._visto:
                self._lista = True
        elif self.estado == OYENDO:
            barras = [BARRAS.index(x) for x in trozo if x in BARRAS]
            if barras:
                self.nivel = (barras[-1] + 1) / len(BARRAS)
                self.cambiado.emit(self.chat)

    def _paso(self):
        ahora, lleva = time.monotonic(), time.monotonic() - self._desde
        if self._p.poll() is not None or (self.estado == ABRIENDO and lleva > SEGUNDOS_ABRIR):
            self._fallo("No se ha podido empezar a dictar. Para ver qué pasa, abre Claude Code en una terminal y escribe /voice.")
        elif self.estado == OYENDO and lleva > MINUTOS * 60:
            self.acabar()
        elif self.estado == OYENDO or (self.estado == ABRIENDO and self._lista):
            self._teclas(b" ")
        elif self.estado == ABRIENDO and "Trustthisfolder" in self._visto and ahora - max(self._ultimo, self._confiar) > 0.25:
            # Pregunta si se fía de la carpeta: es la de aquí, que está vacía. Se acepta solo viendo el cursor en el sí
            self._confiar = ahora
            self._teclas(b"\r" if self._visto.rfind("❯Yes") > self._visto.rfind("❯No") else b"\x1b[B")
        elif self.estado == ESCRIBIENDO:
            self._recoger(ahora, lleva)

    def _recoger(self, ahora, lleva):
        if self._texto.exists():
            try:
                texto = json.loads(self._texto.read_text(encoding="utf-8"))["prompt"].strip()
            except (OSError, ValueError, KeyError):
                texto = ""
            chat = self.chat
            self.cancelar()
            self.dicho.emit(chat, texto) if texto else self.pega.emit("No he entendido nada. Prueba otra vez.")
        elif "Noaudio" in self._visto or "Nospeech" in self._visto or (self._intro and ahora - self._intro > 3):
            self._fallo("No he oído nada que pueda escribir. Mira que el micrófono no esté apagado y que sea el elegido en el "
                        "sonido del sistema, y prueba otra vez.")
        elif lleva > SEGUNDOS_ESCRIBIR:
            self._fallo("Está tardando demasiado en pasarlo a texto. Prueba otra vez.")
        elif not self._intro and lleva > 0.6 and ahora - self._ultimo > 0.4:  # mientras lo pasa a texto, no para de escribir
            self._intro = ahora
            self._teclas(b"\r")

    def _fallo(self, texto):
        self.cancelar()
        self.pega.emit(texto)
