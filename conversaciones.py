"""Elegir una conversación anterior de Claude Code para un chat, como /resume.

Se listan y se leen con las funciones del Agent SDK, sin tocarlas. El chat sigue siempre en una copia.
"""
import html
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from claude_agent_sdk import get_session_messages, list_sessions
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout)

from bienvenida import en_hilo

ULTIMOS, LARGO = 8, 3000     # mensajes que se enseñan en la tarjeta, y letras de cada uno
MUCHOS_TOKENS = 50_000
AUTOMATICO = "[Mensaje automático del chat «"


def limpio(texto):
    """Sin los avisos internos que Claude Code mete entre etiquetas."""
    texto = re.sub(r"<(system-reminder|local-command-[a-z]+|command-[a-z]+|ide_[a-z_]+)>.*?</\1>", "", texto, flags=re.S)
    return texto.strip()


def linea(texto):
    return " ".join(limpio(texto or "").split())


def cuando(ms):
    d = datetime.fromtimestamp(ms / 1000)
    dia = {date.today(): "hoy", date.today() - timedelta(1): "ayer"}.get(d.date(), f"{d:%d/%m/%Y}")
    return f"{dia}, {d:%H:%M}"


def listar(carpeta):
    """Las de esa carpeta, o todas si es None. Las más recientes primero."""
    return list_sessions(directory=carpeta, include_worktrees=False)


def leer(sesion):
    """(últimos mensajes como [quién, texto], tokens que ocupa). Solo lo dicho, sin herramientas."""
    dichos, tokens = [], 0
    for m in get_session_messages(sesion):
        contenido = m.message.get("content", "")
        partes = [contenido] if isinstance(contenido, str) else [
            b.get("text", "") for b in contenido if isinstance(b, dict) and b.get("type") == "text"]
        texto = limpio("\n".join(partes))
        if m.type == "assistant":
            u = m.message.get("usage") or {}
            tokens = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                                                 "output_tokens")) or tokens
        if texto:
            quien = "claude" if m.type == "assistant" else "chat" if texto.startswith(AUTOMATICO) else "tu"
            dichos.append([quien, texto if len(texto) <= LARGO else texto[:LARGO] + "…"])
    return dichos[-ULTIMOS:], tokens


class Conversaciones(QDialog):
    """Al aceptarse, `elegida` es (sesión, título, mensajes), o None para empezar de cero."""

    def __init__(self, padre, colores, chat, ocupado):
        super().__init__(padre)
        self.chat, self.ocupado, self.elegida, self.leida, self.vuelta = chat, ocupado, None, None, 0
        self.setWindowTitle("Conversaciones anteriores")
        self.resize(620, 560)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(18, 16, 18, 16)
        caja.setSpacing(10)
        self.texto = QLabel(f"«{chat.nombre}» seguirá en una copia de la que elijas: la original no cambia, aunque la "
                            "tengas abierta en otro sitio. Elegirla no envía nada.", wordWrap=True)
        self.buscar = QLineEdit(placeholderText="Buscar por título, texto o carpeta", clearButtonEnabled=True)
        self.buscar.textChanged.connect(self._filtrar)
        self.todas = QCheckBox("De todas las carpetas (este chat seguirá trabajando en la suya)")
        self.todas.toggled.connect(self._cargar)
        self.lista = QListWidget()
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lista.setTextElideMode(Qt.ElideRight)
        self.lista.setStyleSheet(f"QListWidget::item {{ padding: 7px; border-bottom: 1px solid {colores['borde']}; }}"
                                 f"QListWidget::item:selected {{ background: {colores['acento']}; color: {colores['texto']}; }}")
        self.lista.currentItemChanged.connect(self._elegida)
        self.lista.itemDoubleClicked.connect(lambda _i: self.b_seguir.isEnabled() and self._seguir())
        self.nota = QLabel(wordWrap=True)
        self.nota.setStyleSheet(f"color: {colores['amarillo']};")
        self.nota.setMinimumHeight(2 * self.nota.fontMetrics().lineSpacing() + 4)
        self.nota.setAlignment(Qt.AlignTop)
        for e in (self.texto, self.nota):
            e.setTextFormat(Qt.PlainText)
        for w in (self.texto, self.buscar, self.todas):
            caja.addWidget(w)
        caja.addWidget(self.lista, 1)
        caja.addWidget(self.nota)
        fila = QHBoxLayout()
        self.b_cero, self.b_seguir = QPushButton("Empezar de cero"), QPushButton("Seguir en una copia", objectName="principal")
        cancelar = QPushButton("Cancelar")
        self.b_cero.setToolTip("Este chat olvida su conversación. No se borra: seguirá en esta lista.")
        self.b_cero.clicked.connect(self._de_cero)
        self.b_seguir.clicked.connect(self._seguir)
        cancelar.clicked.connect(self.reject)
        fila.addWidget(self.b_cero)
        fila.addStretch()
        fila.addWidget(self.b_seguir)
        fila.addWidget(cancelar)
        caja.addLayout(fila)
        for b in (self.b_cero, self.b_seguir, cancelar):
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
        reloj = QTimer(self, interval=300)  # puede empezar a trabajar con esto abierto
        reloj.timeout.connect(self._mirar)
        reloj.start()
        self.finished.connect(reloj.stop)
        self._cargar()

    def _cargar(self, *_):
        self.vuelta += 1
        vuelta, carpeta = self.vuelta, None if self.todas.isChecked() else str(Path(self.chat.carpeta).resolve())
        self.lista.clear()
        self.leida = None
        self.aviso = "Buscando…"
        self._mirar()
        en_hilo(self, lambda: listar(carpeta), lambda r: self._poner(r) if vuelta == self.vuelta else None)

    def _poner(self, sesiones):
        if isinstance(sesiones, Exception):
            self.aviso = "No se han podido leer las conversaciones."
            return self._mirar()
        for s in sesiones:
            primero = linea(s.first_prompt)
            titulo = linea(s.custom_title or s.summary) or primero or "Sin título"
            suya = s.session_id == self.chat.sesion
            detalle = [cuando(s.last_modified)] + ([s.cwd or "carpeta desconocida"] if self.todas.isChecked() else [])
            lineas = [titulo[:200], " · ".join(detalle + (["la de este chat ahora"] if suya else []))]
            if primero and primero != titulo:
                lineas.append(f"Empieza: {primero[:200]}")
            i = QListWidgetItem("\n".join(lineas))
            i.setData(Qt.UserRole, (s.session_id, titulo))
            i.setData(Qt.UserRole + 1, f"{titulo} {primero} {s.cwd or ''}".casefold())
            i.setToolTip(html.escape(f"{titulo[:400]}\n{s.cwd or ''}").replace("\n", "<br>"))
            i.setSizeHint(QSize(100, len(lineas) * self.lista.fontMetrics().lineSpacing() + 18))
            if suya:
                i.setFlags(Qt.NoItemFlags)
            self.lista.addItem(i)
        self.aviso = "" if sesiones else ("No hay ninguna todavía." if self.todas.isChecked() else
                                          "No hay ninguna de esta carpeta. Prueba con todas las carpetas.")
        self._filtrar()
        return None

    def _filtrar(self, *_):
        palabras = self.buscar.text().casefold().split()
        for n in range(self.lista.count()):
            i = self.lista.item(n)
            i.setHidden(not all(p in i.data(Qt.UserRole + 1) for p in palabras))
        if self.lista.currentItem() and self.lista.currentItem().isHidden():
            self.lista.setCurrentItem(None)
        self._mirar()

    def _elegida(self, actual, _antes=None):
        self.leida = None
        if actual:
            sesion, titulo = actual.data(Qt.UserRole)
            self.aviso = "Leyéndola…"

            def leida(r):
                i = self.lista.currentItem()
                if not i or i.data(Qt.UserRole)[0] != sesion:
                    return
                if isinstance(r, Exception) or not r[0]:
                    self.aviso = "No se ha podido leer esa conversación, o está vacía."
                else:
                    self.leida = sesion, titulo, r[0]
                    miles = f"{r[1]:,}".replace(",", ".")
                    self.aviso = (f"Es larga: ocupa unos {miles} tokens. El primer mensaje que envíes gastará más de lo "
                                  "normal.") if r[1] >= MUCHOS_TOKENS else ""
                self._mirar()
            en_hilo(self, lambda: leer(sesion), leida)
        else:
            self.aviso = ""
        self._mirar()

    def _mirar(self):
        ocupado = self.ocupado()
        self.b_seguir.setEnabled(bool(self.leida) and not ocupado)
        self.b_cero.setEnabled(bool(self.chat.sesion or self.chat.mensajes) and not ocupado)
        self.nota.setText("Está trabajando o tiene mensajes en cola: podrás cambiarla cuando termine." if ocupado
                          else self.aviso)

    def _seguir(self):
        if self.leida and not self.ocupado():
            self.elegida = self.leida
            self.accept()

    def _de_cero(self):
        if not self.ocupado():
            self.elegida = None
            self.accept()
