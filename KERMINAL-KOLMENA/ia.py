"""El panel de IA: la web oficial de ChatGPT, Claude o Gemini, con tu cuenta, a la derecha del tablón.

La página solo puede estar en su web o en las de iniciar sesión: los demás enlaces se abren en tu navegador.
La sesión de cada una se guarda en datos/kerminal/perfil-ia/<ia>/.
"""
from urllib.parse import urlsplit

from PySide6.QtCore import QLocale, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QMenu, QStackedWidget, QVBoxLayout

import kerminal as k
from tarjeta import boton, vestir

NOMBRES = {"chatgpt": "ChatGPT", "claude": "Claude", "gemini": "Gemini"}
# Donde puede estar la página de cada una, con sus subdominios. "sitio/ruta/": solo lo que empieza así
SITIOS = {
    "chatgpt": ("https://chatgpt.com/", ("chatgpt.com", "openai.com", "accounts.google.com",
                                         "appleid.apple.com", "login.microsoftonline.com",
                                         "login.live.com")),
    "claude": ("https://claude.ai/", ("claude.ai", "accounts.google.com", "appleid.apple.com")),
    "gemini": ("https://gemini.google.com/", ("gemini.google.com", "accounts.google.com",
                                              "consent.google.com", "accounts.youtube.com",
                                              "www.google.com/accounts/")),
}


def permitido(url, ia):
    partes = urlsplit(url or "")
    if partes.scheme != "https":
        return partes.scheme in ("about", "data", "blob")
    host = (partes.hostname or "").lower()
    for sitio in SITIOS[ia][1]:
        dominio, barra, ruta = sitio.partition("/")
        if barra:
            if host == dominio and partes.path.startswith("/" + ruta):
                return True
        elif host == dominio or host.endswith("." + dominio):
            return True
    return False


class Aviso(QObject):
    fuera = Signal(QUrl)


class Portero(QWebEngineUrlRequestInterceptor):
    """Para las páginas de fuera de esa web y las abre en tu navegador. Corre en otro hilo: por eso avisa."""

    def __init__(self, ia, padre):
        super().__init__(padre)
        self.ia, self.aviso = ia, Aviso()
        self.aviso.fuera.connect(QDesktopServices.openUrl, Qt.QueuedConnection)

    def interceptRequest(self, info):
        url = info.requestUrl()
        if info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame and not permitido(url.toString(), self.ia):
            info.block(True)
            if url.scheme() in ("http", "https"):
                self.aviso.fuera.emit(url)


class Pagina(QWebEnginePage):
    def __init__(self, ia, perfil, panel):
        super().__init__(perfil, panel)
        self.ia, self.panel = ia, panel
        self.setBackgroundColor(QColor(k.SUPERFICIE))

    def createWindow(self, _tipo):
        """Las ventanas de iniciar sesión, encima. Si lo que piden es de fuera, va a tu navegador y se cierran."""
        d = QDialog(self.panel.window())
        d.setWindowTitle(NOMBRES[self.ia])
        d.resize(520, 680)
        vista, pagina = QWebEngineView(d), Pagina(self.ia, self.profile(), d)
        pagina.panel = self.panel
        vista.setPage(pagina)
        caja = QVBoxLayout(d)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.addWidget(vista)
        pagina.urlChanged.connect(lambda url: d.show() if permitido(url.toString(), self.ia) and not url.isEmpty() else None)
        pagina.loadFinished.connect(lambda bien: None if bien or d.isVisible() else d.deleteLater())
        pagina.windowCloseRequested.connect(d.close)
        d.finished.connect(d.deleteLater)
        return pagina


class PanelIA(QFrame):
    cerrado = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("panelia")
        self.setStyleSheet(f"#panelia {{ background: {k.SUPERFICIE}; border-left: 1px solid {k.BORDE}; }}")
        self.setMinimumWidth(360)
        self.vistas, self.perfiles = {}, {}
        caja = QVBoxLayout(self)
        caja.setContentsMargins(8, 8, 8, 8)
        fila = QHBoxLayout()
        self.botones = {ia: boton(nombre, lambda ia=ia: self.elegir(ia)) for ia, nombre in NOMBRES.items()}
        for b in self.botones.values():
            fila.addWidget(b, 1)
        fila.addWidget(boton("✕", self.cerrado.emit, ayuda="Esconder el panel"))
        caja.addLayout(fila)
        self.pila = QStackedWidget()
        caja.addWidget(self.pila, 1)

    def elegir(self, ia):
        if ia not in self.vistas:
            self._abrir(ia)
        self.pila.setCurrentWidget(self.vistas[ia])
        for cual, b in self.botones.items():
            vestir(b, NOMBRES[cual], "principal" if cual == ia else "")

    def _abrir(self, ia):
        carpeta = k.PERFIL_IA / ia
        carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
        perfil = self.perfiles[ia] = QWebEngineProfile(f"kerminal-{ia}", self)
        perfil.setPersistentStoragePath(str(carpeta))
        perfil.setCachePath(str(carpeta / "cache"))
        perfil.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
        perfil.portero = Portero(ia, perfil)
        perfil.setUrlRequestInterceptor(perfil.portero)
        idioma = QLocale.system().name().replace("_", "-")
        if len(idioma) > 1:
            perfil.setHttpAcceptLanguage(f"{idioma},{idioma[:2]};q=0.9,en;q=0.5")
        vista = self.vistas[ia] = QWebEngineView()
        vista.setPage(Pagina(ia, perfil, self))
        vista.setContextMenuPolicy(Qt.CustomContextMenu)
        vista.customContextMenuRequested.connect(lambda punto: self._menu(vista, punto))
        self.pila.addWidget(vista)
        vista.setUrl(QUrl(SITIOS[ia][0]))

    def _menu(self, vista, punto):
        pulsado, pagina = vista.lastContextMenuRequest(), vista.page()
        self.menu = QMenu(self)
        if pagina.hasSelection():
            self.menu.addAction("Copiar", lambda: pagina.triggerAction(QWebEnginePage.WebAction.Copy))
        if pulsado is not None and pulsado.isContentEditable():
            self.menu.addAction("Pegar", lambda: pagina.triggerAction(QWebEnginePage.WebAction.Paste))
        self.menu.addAction("Recargar", vista.reload)
        self.menu.popup(vista.mapToGlobal(punto))

    def cerrar(self):
        """Las páginas, antes que su perfil: si no, Qt avisa y puede no guardar la sesión."""
        for vista in self.vistas.values():
            pagina = vista.page()
            vista.setPage(None)
            pagina.setParent(None)
            pagina.deleteLater()
        self.vistas = {}
