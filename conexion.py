"""Cómo se conecta KOLMENA a Claude: con la sesión de Claude Code o con una clave API.

De la sesión solo se pregunta al programa claude si la hay (`claude auth status`, sin gastar tokens); la inicia
él mismo en su terminal. La clave API va al llavero del sistema, con secret-tool, y nunca a un archivo.
"""
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

SESION, CLAVE = "sesion", "clave"
INSTALADOR = "https://claude.ai/install.sh"
AGENTE = {"User-Agent": "KOLMENA"}  # el que pone Python lo rechazan claude.ai y platform.claude.com
MODELOS_API = "https://api.anthropic.com/v1/models?limit=1"
EN_LLAVERO = ["servicio", "kolmena", "cuenta", "clave-api"]
TERMINALES = (("konsole", "--separate", "--hide-menubar", "--hide-tabbar", "-e"), ("gnome-terminal", "--wait", "--"),
              ("ptyxis", "--standalone", "--"), ("kitty",), ("alacritty", "-e"), ("foot",),
              ("wezterm", "start", "--always-new-process", "--"), ("xfce4-terminal", "--disable-server", "-x"),
              ("xterm", "-e"))


def programa():
    """El claude instalado. Recién instalado puede no estar aún en el PATH."""
    suyo = Path.home() / ".local/bin/claude"
    return shutil.which("claude") or (str(suyo) if os.access(suyo, os.X_OK) else None)


# ---------- Lo elegido ----------
def leer(datos):
    """SESION, CLAVE o "" si falta elegir. Quien ya tenía tablones usaba su sesión: no se le pregunta."""
    try:
        elegida = json.loads((datos / "ajustes.json").read_text(encoding="utf-8")).get("conexion")
        return elegida if elegida in (SESION, CLAVE) else ""
    except FileNotFoundError:
        elegida = SESION if (datos / "tablon.json").exists() else ""
        guardar(datos, elegida)
        return elegida
    except (ValueError, AttributeError):
        return ""


def guardar(datos, elegida):
    nuevo = datos / "ajustes.nuevo"
    datos.mkdir(parents=True, exist_ok=True, mode=0o700)
    nuevo.write_text(json.dumps({"conexion": elegida}), encoding="utf-8")
    os.replace(nuevo, datos / "ajustes.json")


# ---------- La sesión ----------
def estado_sesion():
    """"si", "no", "otra" (entra con algo que se paga por uso) o "duda" si no se ha podido saber."""
    try:
        r = subprocess.run([programa() or "claude", "auth", "status"], capture_output=True, text=True, timeout=25,
                           stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir())
        d = json.loads(r.stdout)
        if d["loggedIn"] is not True:
            return "no"
        return "si" if d.get("authMethod") == "claude.ai" and not d.get("apiKeySource") else "otra"
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return "duda"


def orden_entrar():
    return [programa() or "claude", "auth", "login"]


def terminal():
    """Cómo abrir una orden en la terminal que haya, o None."""
    for t in TERMINALES:
        if shutil.which(t[0]):
            return [shutil.which(t[0]), *t[1:]]
    return None


def descargar_instalador(carpeta):
    """Entero antes de ejecutarlo: nada de medio instalador si se corta."""
    with urllib.request.urlopen(urllib.request.Request(INSTALADOR, headers=AGENTE), timeout=30) as r:
        texto = r.read(2_000_000)
    if not texto.startswith(b"#!"):
        raise ValueError("lo descargado no es el instalador")
    archivo = Path(carpeta) / "install.sh"
    archivo.write_bytes(texto)
    return str(archivo)


def pega_descarga(e):
    """Qué ha fallado al descargar el instalador, sin echarle la culpa a internet si no la tiene."""
    if isinstance(e, urllib.error.HTTPError):
        return f"claude.ai ha contestado, pero no ha dejado descargar el instalador (error {e.code})."
    if isinstance(e, urllib.error.URLError) and isinstance(e.reason, ssl.SSLError):
        return "No se ha descargado: la conexión con claude.ai no es segura. Mira la fecha y la hora del equipo."
    if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
        return "claude.ai tarda demasiado en responder."
    if isinstance(e, urllib.error.URLError):
        return "No se ha podido llegar a claude.ai. Mira si tienes internet."
    if isinstance(e, ValueError):
        return "Lo que ha enviado claude.ai no es el instalador, así que no lo he ejecutado."
    return f"No se ha podido descargar el instalador: {e}"


# ---------- La clave ----------
class _SinDesvios(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):  # la clave no sigue a otra dirección
        return None


def comprobar_clave(clave):
    """"" si vale, o qué pasa. Pide la lista de modelos: no pasa por ninguno."""
    if clave.startswith("sk-ant-oat"):
        return "Eso es un token de sesión, no una clave API. Las claves se crean en platform.claude.com."
    if not clave.isascii() or not clave.isprintable() or " " in clave:
        return "Eso no parece una clave API: tiene espacios o caracteres raros."
    peticion = urllib.request.Request(MODELOS_API, headers={**AGENTE, "x-api-key": clave, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.build_opener(_SinDesvios).open(peticion, timeout=20):
            return ""
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return "Anthropic no reconoce esa clave. Mira que esté entera y que no esté borrada."
        if e.code == 403:
            return "Esa clave no tiene permiso para usar la API."
        return f"Anthropic ha contestado con un error ({e.code}). Prueba dentro de un rato."
    except (OSError, ValueError):
        return "No se ha podido comprobar: no hay internet o Anthropic no responde."


def _llavero(orden, entrada=None):
    # Sin límite corto: el llavero puede pedirle al usuario que lo desbloquee
    return subprocess.run(["secret-tool", *orden], input=entrada, capture_output=True, text=True, timeout=180)


def hay_llavero():
    return bool(shutil.which("secret-tool"))


def clave_guardada():
    try:
        r = _llavero(["lookup", *EN_LLAVERO])
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def guardar_clave(clave):
    """Va por la entrada, no a la vista en la línea de órdenes. Dice si de verdad ha quedado guardada."""
    try:
        return _llavero(["store", "--label=KOLMENA: clave API de Claude", *EN_LLAVERO], clave).returncode == 0 \
            and clave_guardada() == clave
    except (OSError, subprocess.SubprocessError):
        return False


def borrar_clave():
    try:
        _llavero(["clear", *EN_LLAVERO])
    except (OSError, subprocess.SubprocessError):
        pass
    return not clave_guardada()


def es_de_claude(pid, yo):
    """Si ese proceso lo ha abierto directamente un claude de KOLMENA (como mucho, con una shell en medio)."""
    for _ in range(3):
        try:
            datos = Path(f"/proc/{pid}/stat").read_text()
            nombre, resto = datos[datos.index("(") + 1:datos.rindex(")")], datos[datos.rindex(")") + 2:].split()
        except (OSError, ValueError):
            return False
        if nombre == "bwrap":  # viene del sandbox
            return False
        pid = int(resto[1])
        if pid == yo:
            return True
    return False


def pega_credencial(cuenta, elegida, por_ayudante=False):
    """Lo que claude dice que va a usar, antes de enviarle nada: "" si es lo elegido."""
    clave, token = cuenta.get("apiKeySource"), cuenta.get("tokenSource")
    if elegida == CLAVE:
        return "" if clave == ("apiKeyHelper" if por_ayudante else "ANTHROPIC_API_KEY") and token != "ANTHROPIC_AUTH_TOKEN" else \
            "Claude no iba a usar tu clave API, así que no se ha enviado nada."
    if token == "none":
        return "Claude Code no tiene la sesión iniciada. Pulsa «Conexión», arriba, para iniciarla."
    if clave or token not in (None, "claude.ai"):
        return ("Claude iba a usar otra credencial, que puede cobrarse aparte, en vez de tu sesión "
                f"({clave or token}). No se ha enviado nada. Mira los ajustes de Claude Code o los de esa carpeta.")
    return ""
