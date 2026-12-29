"""Habla con el programa claude instalado, mediante el Agent SDK oficial.

Usa lo que haya elegido el usuario, su sesión de Claude Code o su clave API, y nunca lo otro. Va en un hilo aparte; todo vuelve a la ventana por señales de Qt.
"""
import asyncio
import itertools
import json
import os
import shlex
import shutil
import socket
import struct
import sys
import tempfile
import threading
from pathlib import Path

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, HookMatcher,
                              PermissionResultAllow, PermissionResultDeny, ResultMessage, TextBlock, ToolUseBlock)
from PySide6.QtCore import QObject, Signal

import conexion
import limite

API = "https://api.anthropic.com"
MAX_PASOS = 40  # vueltas internas de Claude en una sola respuesta
SEGUNDOS_PARAR = 6
VIGILADAS = {"WebFetch", *limite.EJECUTAN, *limite.ESCRIBEN, *limite.LEEN}


def limpiar_entorno():
    """Con una clave API en el entorno, claude la usaría sin que nadie la haya elegido: se quita. También
    los restos de otra sesión, por si KOLMENA se abre desde un Claude Code."""
    for k in list(os.environ):
        if k == "CLAUDECODE" or k.startswith(("CLAUDE_CODE_", "ANTHROPIC_")):
            del os.environ[k]


def modelo_de_siempre(carpeta, solo_usuario):
    """El que el usuario tenga puesto en los ajustes de Claude Code, o "default" (el de su plan)."""
    casa = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    suyos = [] if solo_usuario else [Path(carpeta) / ".claude" / f for f in ("settings.local.json", "settings.json")]
    for archivo in (*suyos, casa / "settings.json"):
        try:
            modelo = json.loads(archivo.read_text(encoding="utf-8")).get("model")
        except (OSError, ValueError, AttributeError):
            continue
        if modelo and isinstance(modelo, str):
            return modelo
    return "default"


class CredencialRara(RuntimeError):
    """claude iba a usar una credencial que no es la elegida."""


class Motor(QObject):
    sesion = Signal(str, str)            # chat, id de sesión
    texto = Signal(str, str)             # chat, lo que va diciendo
    uso = Signal(str, str, object)       # chat, herramienta, datos
    permiso = Signal(str, int, str, object)  # chat, número, herramienta, datos
    permiso_fuera = Signal(str, int)     # ya no hace falta contestarlo
    terminado = Signal(str, bool, str)   # chat, si ha ido bien, respuesta final o error

    def __init__(self):
        super().__init__()
        limpiar_entorno()
        self._conexion = ("", "")  # (conexion.SESION o CLAVE, la clave): sin elegir, no se envía nada
        self.gasto = None      # lo pone la ventana: dónde se apunta lo gastado con la clave
        self._totales = {}     # sesión: su coste acumulado, o None si no se ha podido saber
        self._presupuesto = {} # chat: lo que claude cree que le queda del tope de hoy, o None
        self._clientes, self._tareas, self._permisos = {}, {}, {}
        self._libres = set()   # chats a los que el usuario ha dejado libres en su carpeta
        self._abiertos = {}    # cómo se abrió cada uno: (con límite, carpeta, modelo, esfuerzo, conexión)
        self._limitados = {}   # chats abiertos con el límite puesto: su carpeta temporal
        self._zocalo = None    # (servidor, carpeta): por donde se le da la clave a los chats libres
        self._parando = set()  # a estos no se les aprueba nada más hasta el próximo mensaje
        self._numeros = itertools.count(1)
        self._bucle = asyncio.new_event_loop()
        self._hilo = threading.Thread(target=self._bucle.run_forever, daemon=True)
        self._hilo.start()

    # ---------- Desde la ventana ----------
    def enviar(self, chat, texto, de_otro_chat=False):
        """de_otro_chat: va tal cual, para que un «@archivo» escrito por otro chat no abra ese archivo."""
        self._parando.discard(chat.id)
        datos = (chat.id, chat.carpeta, chat.modelo, chat.esfuerzo, chat.sesion, chat.copia, texto, de_otro_chat)
        self._bucle.call_soon_threadsafe(self._lanzar, datos)

    def conectar(self, elegida, clave=""):
        """Vale desde el siguiente mensaje de cada chat; los que están abiertos y quietos se cierran ya."""
        async def soltar():
            for i in [i for i in self._clientes if i not in self._tareas]:
                await self._soltar(i)
        if (elegida, clave) != self._conexion:
            self._conexion = elegida, clave
            asyncio.run_coroutine_threadsafe(soltar(), self._bucle)

    def parar(self, chat_id):
        self._parando.add(chat_id)  # ya, sin esperar al otro hilo
        asyncio.run_coroutine_threadsafe(self._parar(chat_id), self._bucle)

    def olvidar(self, chat_id):
        """Cierra su claude: el próximo mensaje lo abre con la conversación que tenga entonces."""
        asyncio.run_coroutine_threadsafe(self._soltar(chat_id), self._bucle)

    def contestar(self, numero, respuesta):
        """respuesta: True, False, o un diccionario con las respuestas a sus preguntas."""
        self._bucle.call_soon_threadsafe(self._contestar, numero, respuesta)

    def libre(self, chat_id, dado):
        """Libre en su carpeta: lo que no salga de ella no pregunta. Vale desde su próximo mensaje,
        que es cuando se abre con el límite puesto; quitarlo vale al momento."""
        (self._libres.add if dado else self._libres.discard)(chat_id)

    def cerrar_chat(self, chat_id):
        self._parando.add(chat_id)
        self._libres.discard(chat_id)
        asyncio.run_coroutine_threadsafe(self._cerrar(chat_id), self._bucle)

    def cerrar(self):
        async def todos():
            ids = set(self._clientes) | set(self._tareas)
            await asyncio.gather(*(self._cerrar(i) for i in ids), return_exceptions=True)
            if self._zocalo:
                self._zocalo[0].close()
                shutil.rmtree(self._zocalo[1], ignore_errors=True)
        try:
            asyncio.run_coroutine_threadsafe(todos(), self._bucle).result(15)
        except Exception:  # se cierra igualmente
            pass
        self._bucle.call_soon_threadsafe(self._bucle.stop)
        self._hilo.join(3)

    # ---------- En el hilo ----------
    def _lanzar(self, datos):
        self._tareas[datos[0]] = self._bucle.create_task(self._turno(*datos))

    def _contestar(self, numero, respuesta):
        futuro = self._permisos.get(numero, (None, None))[1]
        if futuro and not futuro.done():
            futuro.set_result(respuesta)

    async def _cliente(self, chat_id, carpeta, modelo, esfuerzo, sesion, copia):
        limitado, con = chat_id in self._libres, self._conexion
        if not con[0] or (con[0] == conexion.CLAVE and not con[1]):
            raise RuntimeError("Falta elegir cómo conectarse a Claude. Pulsa «Conexión», arriba.")
        resto = self.gasto.resto() if self.gasto and con[0] == conexion.CLAVE else None
        if resto is not None and self.gasto.lleno():
            raise RuntimeError("Has llegado al tope de gasto de hoy: no se ha enviado.")
        if chat_id in self._clientes:
            if self._abiertos.get(chat_id) == (limitado, carpeta, modelo, esfuerzo, con) and self._vale_presupuesto(chat_id, resto):
                return self._clientes[chat_id]
            await self._soltar(chat_id)  # ha cambiado: se abre otra vez, y sigue la conversación
        programa = conexion.programa()
        if con[0] == conexion.CLAVE and not shutil.which("bwrap"):
            raise RuntimeError("Con clave API hace falta el programa bubblewrap (bwrap): sin él, los chats podrían "
                               "ver la clave. Instálalo con el gestor de paquetes de tu sistema.")
        if not programa:
            raise RuntimeError("No encuentro el programa claude. Pulsa «Conexión», arriba, para instalarlo.")
        if not os.path.isdir(carpeta):
            raise RuntimeError(f"No existe la carpeta {carpeta}")

        async def permiso(herramienta, datos, _contexto):
            return await self._pedir(chat_id, herramienta, datos, carpeta if limitado else None)

        pedido = modelo
        if sesion and not modelo:  # al seguir una conversación, claude se queda con el último modelo que usó
            pedido = modelo_de_siempre(carpeta, limitado)
        opciones = self._opciones(programa, carpeta, pedido, sesion, permiso)
        opciones.fork_session = copia
        opciones.effort = esfuerzo or None
        if con[0] == conexion.CLAVE:
            if limitado:
                self._con_ayudante(opciones, await self._abrir_zocalo())
            else:
                self._con_clave(opciones, con[1])
            opciones.max_budget_usd = resto  # claude se para al llegar; lo de antes de reanudar no le cuenta
        if limitado:
            if limite.pega(carpeta):
                raise RuntimeError(limite.pega(carpeta))
            self._limitados[chat_id] = temporal = tempfile.mkdtemp(prefix="kolmena-")
            self._limitar(opciones, carpeta, temporal)
        cliente = ClaudeSDKClient(opciones)
        try:
            await cliente.connect()
            pega = conexion.pega_credencial((await cliente.get_server_info() or {}).get("account") or {}, con[0], limitado)
            if pega:
                raise CredencialRara(pega)
            if sesion and con[0] == conexion.CLAVE and (copia or sesion not in self._totales):
                suya, coste = await self._coste_de_antes(cliente)  # una copia ya tiene aquí su propio número
                self._totales[suya or sesion] = coste
        except BaseException as e:
            await self._desconectar(cliente)
            self._tirar_temporal(chat_id)
            if limitado and isinstance(e, Exception) and not isinstance(e, CredencialRara):
                raise RuntimeError("No se ha podido abrir con el límite de su carpeta, así que no ha hecho nada. "
                                   f"Puedes quitárselo para que te pregunte cada cosa. ({e})") from e
            raise
        self._clientes[chat_id] = cliente
        self._abiertos[chat_id] = (limitado, carpeta, modelo, esfuerzo, con)
        self._presupuesto[chat_id] = resto
        return cliente

    def _vale_presupuesto(self, chat_id, resto):
        """Si han gastado otros chats, ha cambiado el tope o es otro día, se abre otra vez con lo que quede."""
        tenia = self._presupuesto.get(chat_id)
        if resto is None or tenia is None:
            return resto is tenia
        return tenia - self.gasto.tope / 100 <= resto <= tenia + 1e-6

    @staticmethod
    async def _coste_de_antes(cliente):
        """Lo que ya llevaba una conversación que se retoma. /cost lo contesta claude solo, sin pedir nada a la API."""
        async def preguntar():
            await cliente.query("/cost")
            async for m in cliente.receive_response():
                if isinstance(m, ResultMessage) and not m.is_error:
                    return m.session_id, m.total_cost_usd
            return None, None
        try:
            return await asyncio.wait_for(preguntar(), 20)
        except TimeoutError:  # su respuesta podría llegar luego y confundirse con la del chat: se abre otro
            raise RuntimeError("Claude no responde. Prueba otra vez.") from None

    def _apuntar(self, chat_id, m, con_clave):
        """total_cost_usd va acumulado en toda la conversación, también lo de antes de reanudarla: cuenta lo nuevo."""
        total, antes = m.total_cost_usd, self._totales.get(m.session_id, 0)
        nuevo, falta = 0, False
        if total is None or (m.is_error and total < (antes or 0)) or (m.subtype == "error_during_execution" and not total):
            falta = True
        else:
            if antes is None:
                falta = True
            else:
                nuevo = total - antes if total >= antes else total  # menos que antes: /clear, empieza de cero
            self._totales[m.session_id] = total
        if con_clave and self.gasto:
            self.gasto.apuntar(nuevo, falta)
            if self._presupuesto.get(chat_id) is not None:
                self._presupuesto[chat_id] -= nuevo

    def _opciones(self, programa, carpeta, modelo, sesion, permiso):
        return ClaudeAgentOptions(
            cli_path=programa, cwd=carpeta, model=modelo or None, resume=sesion or None,
            permission_mode="default", can_use_tool=permiso, max_turns=MAX_PASOS,
            setting_sources=["user", "project", "local"],
            system_prompt={"type": "preset", "preset": "claude_code"},
            # Los chats solo se hablan por las conexiones del tablón, no por su cuenta
            disallowed_tools=["SendMessage", "ListAgents"], settings='{"crossSessionInbound": "refuse"}',
            env={"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"})

    @staticmethod
    def _con_clave(o, clave):
        """La clave, solo para el proceso de claude: la quita a lo que ejecuta (Bash, ganchos, conectores), y ni
        él puede leer /proc, donde se vería. Va siempre a Anthropic, digan lo que digan los ajustes de la carpeta."""
        o.env = {**o.env, "ANTHROPIC_API_KEY": clave, "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1"}
        o.settings = json.dumps({**json.loads(o.settings), "permissions": {"deny": ["Read(//proc/**)"]},
                                 "env": {"ANTHROPIC_BASE_URL": API}})

    @staticmethod
    def _con_ayudante(o, zocalo):
        """En los chats libres la clave no está en ningún entorno: claude se la pide a KOLMENA cuando la necesita. Así no
        la reciben los ganchos ni los conectores del usuario, y no hace falta la limpieza de _con_clave, que con el
        sandbox deja escribir fuera (visto en claude 2.1.358)."""
        orden = shlex.join([sys.executable, "-I", str(Path(__file__).resolve().parent / "pedir_clave.py"), zocalo])
        o.settings = json.dumps({**json.loads(o.settings), "apiKeyHelper": orden, "permissions": {"deny": ["Read(//proc/**)"]},
                                 "env": {"ANTHROPIC_BASE_URL": API}})

    async def _abrir_zocalo(self):
        """En /run/user, que es solo del usuario y el sandbox no deja ver. Se comprueba quién la pide."""
        if not self._zocalo:
            async def dar(_lee, escribe):
                pid = struct.unpack("3i", escribe.get_extra_info("socket").getsockopt(
                    socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
                if self._conexion[0] == conexion.CLAVE and conexion.es_de_claude(pid, os.getpid()):
                    escribe.write(self._conexion[1].encode())
                escribe.close()
            privada = f"/run/user/{os.getuid()}"
            if not os.path.isdir(privada):
                raise RuntimeError("Falta la carpeta privada de tu sesión (/run/user), y sin ella no puedo darle la clave "
                                   "a un chat libre sin que la vean otros programas. Quítale «Libre en su carpeta».")
            carpeta = tempfile.mkdtemp(prefix="kolmena-", dir=privada)
            self._zocalo = await asyncio.start_unix_server(dar, f"{carpeta}/clave"), carpeta
        return f"{self._zocalo[1]}/clave"

    @staticmethod
    def _limitar(o, carpeta, temporal):
        async def vigilar(entrada, _id, _contexto):
            """Antes de cada herramienta: una regla que ya permita algo no se salta el límite."""
            motivo = limite.fuera(entrada["tool_name"], entrada["tool_input"], carpeta)
            if motivo and con_clave and limite.ejecuta(entrada["tool_name"], entrada["tool_input"]):
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                               "permissionDecisionReason": f"{limite.SIN_SALIR} (Motivo: {motivo}.)"}}
            if not motivo or not (entrada["tool_name"].startswith("mcp__") or entrada["tool_name"] in VIGILADAS):
                return {}
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                           "permissionDecisionReason": motivo}}
        # Sin los ajustes de la carpeta: el chat puede escribir en ella y traerían reglas u órdenes suyas
        o.setting_sources = ["user"]
        ajustes = json.loads(o.settings)
        con_clave = "apiKeyHelper" in ajustes
        prohibido = {"deny": [*ajustes.get("permissions", {}).get("deny", []), *limite.prohibido()["deny"]]}
        caja = limite.ajustes(carpeta, temporal)
        caja["allowUnsandboxedCommands"] = not con_clave  # fuera del sandbox, una orden podría dar con la clave
        o.settings = json.dumps({**ajustes, "sandbox": caja,
                                 "permissions": prohibido})
        o.disallowed_tools = [*o.disallowed_tools, "EnterWorktree"]
        o.env = {**o.env, **limite.entorno(temporal)}
        o.system_prompt = {**o.system_prompt, "append": limite.INSTRUCCIONES.format(carpeta=carpeta)}
        o.hooks = {"PreToolUse": [HookMatcher(hooks=[vigilar], on_failure="block")]}

    @staticmethod
    async def _literal(texto):
        yield {"type": "user", "message": {"role": "user", "content": texto}, "parent_tool_use_id": None,
               "client_composed": True}

    async def _turno(self, chat_id, carpeta, modelo, esfuerzo, sesion, copia, texto, de_otro_chat):
        bien, final, sin_coste = False, "", False
        try:
            cliente = await self._cliente(chat_id, carpeta, modelo, esfuerzo, sesion, copia)
            sin_coste = con_clave = self._abiertos[chat_id][-1][0] == conexion.CLAVE  # hasta que llegue el dato
            await cliente.query(self._literal(texto) if de_otro_chat else texto)
            final = "Claude se ha cerrado antes de terminar."
            async for m in cliente.receive_response():
                if isinstance(m, AssistantMessage) and not m.parent_tool_use_id:
                    for b in m.content:
                        if isinstance(b, TextBlock) and b.text.strip():
                            self.texto.emit(chat_id, b.text)
                        elif isinstance(b, ToolUseBlock):
                            self.uso.emit(chat_id, b.name, b.input)
                elif isinstance(m, ResultMessage):
                    self.sesion.emit(chat_id, m.session_id)
                    self._apuntar(chat_id, m, con_clave)
                    sin_coste = False
                    bien = not m.is_error and m.subtype == "success"
                    final = m.result or ""
                    if m.subtype == "error_max_turns":
                        final = f"Ha llegado a {MAX_PASOS} pasos en una respuesta y se ha parado."
                    elif m.subtype == "error_max_budget_usd":
                        final = "Ha llegado al tope de gasto de hoy y se ha parado."
                    elif not bien:
                        final = final or "; ".join(m.errors or []) or m.subtype
        except asyncio.CancelledError:
            bien, final = False, "Parado."
            await self._soltar(chat_id)
        except Exception as e:
            bien, final = False, str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            await self._soltar(chat_id)  # el siguiente mensaje abre otro y sigue la conversación
        finally:
            if sin_coste and self.gasto:
                self.gasto.apuntar(0, True)
            self._negar_pendientes(chat_id)
            if self._tareas.get(chat_id) is asyncio.current_task():
                del self._tareas[chat_id]
            self.terminado.emit(chat_id, bien, final)

    async def _pedir(self, chat_id, herramienta, datos, limitado_a=None):
        if chat_id in self._parando:
            return PermissionResultDeny(message="El usuario ha parado este chat.")
        if limitado_a and chat_id in self._libres and herramienta != "AskUserQuestion":
            motivo = limite.fuera(herramienta, datos, limitado_a)
            if not motivo:
                return PermissionResultAllow(updated_input=datos)
            if self._conexion[0] == conexion.CLAVE and limite.ejecuta(herramienta, datos):
                return PermissionResultDeny(message=f"{limite.SIN_SALIR} (Motivo: {motivo}.)")
            herramienta = f"{herramienta} ({motivo})"
        numero, futuro = next(self._numeros), self._bucle.create_future()
        self._permisos[numero] = (chat_id, futuro)
        self.permiso.emit(chat_id, numero, herramienta, datos)
        try:
            respuesta = await futuro  # sin límite de tiempo: decide el usuario
        finally:
            del self._permisos[numero]
            self.permiso_fuera.emit(chat_id, numero)
        if isinstance(respuesta, dict):
            return PermissionResultAllow(updated_input={**datos, "answers": respuesta})
        if respuesta is True:
            return PermissionResultAllow(updated_input=datos)
        return PermissionResultDeny(message="El usuario no ha dado permiso.")

    def _negar_pendientes(self, chat_id):
        for numero, (de, _f) in list(self._permisos.items()):
            if de == chat_id:
                self._contestar(numero, False)


    async def _parar(self, chat_id):
        tarea, cliente = self._tareas.get(chat_id), self._clientes.get(chat_id)
        if not tarea:
            return
        if cliente:
            try:
                await asyncio.wait_for(cliente.interrupt(), SEGUNDOS_PARAR)
                await asyncio.wait({tarea}, timeout=SEGUNDOS_PARAR)
            except Exception:
                pass
        if not tarea.done():  # aún abriéndose, o no hace caso
            tarea.cancel()
            await asyncio.wait({tarea}, timeout=SEGUNDOS_PARAR)

    async def _cerrar(self, chat_id):
        tarea = self._tareas.get(chat_id)
        if tarea:
            tarea.cancel()
            await asyncio.wait({tarea}, timeout=SEGUNDOS_PARAR)
        await self._soltar(chat_id)

    async def _soltar(self, chat_id):
        cliente = self._clientes.pop(chat_id, None)
        if cliente:
            temporal = self._limitados.pop(chat_id, None)  # ya: mientras se cierra puede abrirse otro
            await self._desconectar(cliente)
            if temporal:
                self._tirar_temporal(chat_id, temporal)

    def _tirar_temporal(self, chat_id, temporal=None):
        temporal = temporal or self._limitados.pop(chat_id, None)
        if temporal:
            shutil.rmtree(temporal, ignore_errors=True)

    @staticmethod
    async def _desconectar(cliente):
        try:
            await asyncio.wait_for(cliente.disconnect(), SEGUNDOS_PARAR)
        except Exception:
            pass
