"""El límite de los chats «libres en su carpeta»: qué pueden hacer sin preguntar.

Bash lo encierra el sandbox de Claude Code (lo impone el sistema, con bwrap). Las demás herramientas
no pasan por él: aquí se decide, ruta a ruta, cuáles van solas. Lo que no está claro, se pregunta.
"""
import json
import os
import re
import shlex
import site
import sys
from pathlib import Path

KOLMENA = Path(__file__).resolve().parent
AVISO = KOLMENA.parent / "AVISO" / "aviso.py"  # el cartel que saca KOLMENA, si está
CASA = Path.home().resolve()
# Para instalar cosas sin preguntar. Cualquier otro sitio de internet pide permiso.
REPOSITORIOS = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com",
                "crates.io", "index.crates.io", "static.crates.io"]
# Ni leer: claves, credenciales y navegadores
SECRETOS = [str(CASA / r) for r in (
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".netrc", ".npmrc", ".pypirc", ".git-credentials",
    ".claude.json", ".claude/.credentials.json", ".codex", ".copilot", ".pki", ".pulse-cookie", ".mozilla",
    ".zen", ".librewolf", ".config/gh", ".config/gcloud", ".config/google-chrome", ".config/chromium",
    ".config/BraveSoftware", ".config/vivaldi", ".config/opera", ".config/microsoft-edge", ".config/mozilla",
    ".config/zen", ".config/librewolf",
    ".config/Signal", ".config/discord", ".config/vesktop", ".config/Slack", ".config/rclone", ".config/filezilla",
    ".config/opencode", ".opencode", ".local/share/opencode", ".local/share/TelegramDesktop", ".thunderbird",
    ".password-store", ".config/kwalletrc", ".local/share/kwalletd", ".local/share/keyrings", ".var/app", ".bash_history",
    ".python_history", ".local/share/fish/fish_history", ".zsh_history")] + [str(KOLMENA / "datos")]
# Las conversaciones de Claude Code: Bash no las lee. (Claude sí guarda ahí su memoria y sus resultados largos.)
CHARLAS = [str(CASA / ".claude" / r) for r in ("projects", "history.jsonl", "file-history", "paste-cache")]
# Archivos que otros programas ejecutan u obedecen después, ya sin límite: escribirlos se pregunta
DELICADOS = {".git", ".claude", ".mcp.json", ".vscode", ".idea", ".husky", ".envrc", ".devcontainer",
             ".gitmodules", ".gitconfig", ".npmrc", ".yarnrc", ".cargo", ".bashrc", ".zshrc", ".profile"}
ESCRIBEN = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
LEEN = {"Read": "file_path", "Glob": "path", "Grep": "path"}
EJECUTAN = {"Bash", "Monitor", "PowerShell"}
INOCENTES = {"TodoWrite", "TaskCreate", "TaskGet", "TaskList", "TaskUpdate", "Agent", "Task", "WebSearch",
             "ToolSearch"}


def dentro(ruta, carpeta):
    return ruta == carpeta or carpeta in ruta.parents


def secretos():
    """Cada sitio privado, y a dónde lleva si es un enlace simbólico."""
    return sorted({r for s in SECRETOS for r in (s, str(Path(s).resolve()))})


def _casa_claude():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or CASA / ".claude")


_leidos = {}  # archivo: (su fecha, lo que dice)


def _json(archivo):
    try:
        fecha = archivo.stat().st_mtime_ns
        if _leidos.get(archivo, (None,))[0] != fecha:
            _leidos[archivo] = fecha, json.loads(archivo.read_text(encoding="utf-8"))
        return _leidos[archivo][1]
    except (OSError, ValueError):
        return {}


def _textos(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for y in x.values() if isinstance(x, dict) else x:
            yield from _textos(y)


def guiones():
    """Los archivos que nombran las órdenes de los ganchos y conectores del usuario: claude los ejecuta sin límite."""
    casa = _casa_claude()
    ajustes = _json(casa / "settings.json")
    ajustes = ajustes if isinstance(ajustes, dict) else {}
    ordenes = [ajustes.get(k) for k in ("hooks", "statusLine", "subagentStatusLine", "fileSuggestion", "apiKeyHelper",
                                        "otelHeadersHelper", "awsAuthRefresh", "awsCredentialExport")]
    for archivo in (casa / ".claude.json", CASA / ".claude.json"):
        d = _json(archivo)
        if isinstance(d, dict):
            proyectos = d.get("projects")
            ordenes += [d.get("mcpServers"), *(p.get("mcpServers") for p in (
                proyectos.values() if isinstance(proyectos, dict) else ()) if isinstance(p, dict))]
    salen = set()
    for texto in _textos(ordenes):
        try:
            trozos = shlex.split(texto, comments=False)
        except ValueError:
            trozos = texto.split()
        for t in trozos:
            t = os.path.expanduser(t.replace("${HOME}", str(CASA)).replace("$HOME", str(CASA)).strip(";&|()"))
            try:
                if t.startswith("/") and os.path.isfile(t):
                    salen.add(Path(os.path.normpath(t)))
            except ValueError:
                pass
    return salen


def intocables(carpeta):
    """Lo que KOLMENA o claude ejecutan u obedecen sin límite: si un chat libre lo cambiara, se saltaría el suyo.
    Existan o no, y también a donde lleven si son enlaces."""
    rutas = {KOLMENA, AVISO.parent, AVISO, _casa_claude(), CASA / ".claude.json", CASA / ".local/bin",
             CASA / ".local/share/claude", Path(site.getusersitepackages())}
    sueltas = {Path(p) for p in (*os.environ.get("PATH", "").split(os.pathsep), *sys.path) if p.startswith("/")}
    for g in guiones():
        rutas.add(g)
        sueltas |= {g.parent, g.resolve().parent}  # de ahí carga sus módulos
    # Estas importan por lo que tienen dentro, no por sus subcarpetas: se puede trabajar en una
    rutas |= {r for r in sueltas if not {r, r.resolve()} & set(Path(carpeta).resolve().parents)}
    rutas |= {r.resolve() for r in rutas}
    return {r for r in rutas if not dentro(CASA, r)}


def por_enlace(carpeta):
    """Algo intocable al que se llega por un enlace de esa carpeta: el sandbox no impide cambiar el enlace."""
    real = Path(carpeta).resolve()
    dentro_ = [r for r in intocables(carpeta) if dentro(r, real)]
    reales = [r for r in dentro_ if r.resolve() == r]
    return next((r for r in dentro_ if r.resolve() != r and not any(r != x and dentro(r, x) for x in reales)), None)


def excluidas():
    """Órdenes que los ajustes de Claude Code del usuario sacan del sandbox: correrían sin límite y sin preguntar."""
    for archivo in (_casa_claude() / "settings.json", Path("/etc/claude-code/managed-settings.json")):
        try:
            if json.loads(archivo.read_text(encoding="utf-8"))["sandbox"]["excludedCommands"]:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def pega(carpeta):
    """Por qué no se puede limitar un chat a esa carpeta, o "" si se puede."""
    real = Path(carpeta).resolve()
    if dentro(real, KOLMENA):
        return "Es la carpeta de KOLMENA: podría cambiar sus permisos."
    if any(dentro(real, r) for r in intocables(carpeta)):
        return "Ahí hay programas que KOLMENA o Claude Code ejecutan sin límite: si los cambiara, se saltaría el suyo."
    if por_enlace(carpeta):
        return (f"{por_enlace(carpeta)} es un enlace, o pasa por uno, a algo que se ejecuta sin límite. Desde ahí se podría "
                "cambiar por otro. Pon lo de verdad en vez del enlace, o elige otra carpeta.")
    if dentro(CASA, real):
        return "Es tu carpeta personal entera (o más): ahí el límite no protegería nada. Elige una más concreta."
    if any(dentro(real, Path(s)) for s in secretos()):
        return "Es una carpeta de claves o datos privados."
    return ""


def fuera(herramienta, datos, carpeta):
    """Por qué hay que preguntar al usuario, o "" si puede ir sola."""
    carpeta = Path(carpeta).resolve()
    if herramienta == "Bash":
        if datos.get("dangerouslyDisableSandbox"):
            return "orden sin el límite de su carpeta"
        return "tus ajustes de Claude Code tienen excludedCommands: puede ir sin límite" if excluidas() else ""
    clave = ESCRIBEN.get(herramienta) or LEEN.get(herramienta)
    if clave:
        valor = datos.get(clave) or ("" if herramienta in ESCRIBEN else str(carpeta))
        if not isinstance(valor, str) or not valor or "\0" in valor:
            return "ruta rara"
        # resolve() sigue los enlaces simbólicos y los «..»
        ruta = (carpeta / Path(valor).expanduser()).resolve()
        if not dentro(ruta, carpeta):
            return "fuera de su carpeta"
        if any(dentro(ruta, Path(s)) for s in secretos()):
            return "datos privados"
        if herramienta in ESCRIBEN:
            if dentro(ruta, KOLMENA):
                return "archivos de KOLMENA"
            if any(dentro(ruta, r) for r in intocables(carpeta)):
                return "KOLMENA o Claude Code lo ejecutan sin límite"
            if DELICADOS & set(ruta.relative_to(carpeta).parts):
                return "archivo delicado"
        elif herramienta == "Glob" and re.search(r"\.\.|~|\\|(^|[{,(|])\s*/", str(datos.get("pattern"))):
            return "fuera de su carpeta"
        return ""
    if herramienta == "SandboxNetworkAccess":
        return "sitio de internet que no es un repositorio de paquetes"
    return "" if herramienta in INOCENTES else "no se queda en su carpeta"


def prohibido():
    """Reglas para claude: lo privado no existe para Read, Grep, Glob ni las menciones @, tampoco en los
    subagentes. Así se puede buscar en una carpeta que lo contenga, y el resto de la búsqueda sigue."""
    return {"deny": [f"Read(/{s}{fin})" for s in secretos() for fin in ("", "/**")]}


SIN_SALIR = ("Con clave API, un chat libre no puede ejecutar nada fuera del límite de su carpeta: vería la clave. Hazlo "
             "dentro o, si no se puede, dile al usuario que te quite «Libre en su carpeta» y lo vuelves a pedir.")


def ejecuta(herramienta, datos):
    return herramienta in EJECUTAN or "command" in datos


def ajustes(carpeta, temporal):
    """El sandbox de Claude Code. Sin aprobar Bash solo: así lo decide KOLMENA y se corta al momento."""
    casa_run = f"/run/user/{os.getuid()}"
    return {
        "enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": False,
        "allowUnsandboxedCommands": True, "excludedCommands": [],
        "filesystem": {
            "allowWrite": [str(Path(carpeta).resolve()), temporal],
            "denyWrite": sorted({str(KOLMENA), *(str(r) for r in intocables(carpeta)
                                                 if dentro(r, Path(carpeta).resolve()) or dentro(r, Path(carpeta)))}),
            # Los zócalos de la sesión (D-Bus, systemd, Wayland) permitirían lanzar cosas fuera
            "denyRead": [s for s in [*secretos(), *CHARLAS, casa_run, "/tmp/.X11-unix"] if os.path.exists(s)],
        },
        "network": {"allowedDomains": REPOSITORIOS, "allowAllUnixSockets": False},
    }


def entorno(temporal):
    """Las cachés, a una carpeta temporal; pip, solo dentro de un entorno virtual."""
    return {"CLAUDE_CODE_TMPDIR": temporal, "XDG_CACHE_HOME": f"{temporal}/cache",
            "PIP_CACHE_DIR": f"{temporal}/cache/pip", "npm_config_cache": f"{temporal}/cache/npm",
            "UV_CACHE_DIR": f"{temporal}/cache/uv", "YARN_CACHE_FOLDER": f"{temporal}/cache/yarn",
            "PIP_REQUIRE_VIRTUALENV": "1", "DBUS_SESSION_BUS_ADDRESS": ""}


INSTRUCCIONES = """Trabajas dentro de un límite puesto por el usuario: tu carpeta es {carpeta}. Dentro puedes
trabajar sin preguntar; no escribas fuera. Instala todo dentro (python3 -m venv .venv y su pip, npm sin -g);
nada global, ni sudo, ni pacman. Si algo no se puede hacer dentro, explica por qué antes de pedir permiso."""
