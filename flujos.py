"""Las reglas del tablón, sin ventanas ni Claude: quién habla con quién y en qué orden.

No hay tope de envíos: dos chats unidos en círculo siguen hasta que el usuario los para o apaga
una conexión.
"""
import json
import os
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

PARADO, TRABAJANDO, PARANDO, ERROR = "parado", "trabajando", "parando", "error"
MAX_MENSAJES = 300  # los que se guardan de cada chat para enseñarlos


def nuevo_id():
    return uuid.uuid4().hex[:12]


def copia_de_seguridad(carpeta):
    """Copia todo lo de la carpeta de datos en copias/FECHA, dentro de ella (es igual de privada)."""
    destino = carpeta / "copias" / f"{datetime.now():%Y-%m-%d_%H-%M-%S-%f}"
    destino.mkdir(parents=True, mode=0o700)
    for archivo in carpeta.iterdir():
        if archivo.is_file() and archivo.suffix not in (".lock", ".nuevo"):
            shutil.copy2(archivo, destino)
            if (destino / archivo.name).read_bytes() != archivo.read_bytes():
                raise OSError(f"La copia de seguridad de {archivo} no ha salido igual")
    return destino


@dataclass
class Hoja:
    """Un tablón de los de la línea de arriba. La vista, None hasta que se mira por primera vez."""
    nombre: str
    x: float | None = None  # centro de lo que se ve
    y: float | None = None
    zoom: float = 1.0
    id: str = field(default_factory=nuevo_id)


@dataclass
class Chat:
    nombre: str
    carpeta: str
    modelo: str = ""        # "" = el que use Claude Code
    esfuerzo: str = ""      # lo que piensa antes de contestar; "" = el que use Claude Code
    x: float = 0
    y: float = 0
    ancho: int = 380
    alto: int = 440
    sesion: str = ""        # la de Claude, para seguir la conversación otro día
    copia: bool = False     # `sesion` es de otro: el próximo mensaje sigue en una copia, y ya será la suya
    mensajes: list = field(default_factory=list)  # [quién, texto]; quién: tu, claude, chat, uso, aviso
    libre: bool = False     # sin preguntar dentro de su carpeta; solo lo cambia el botón de su tarjeta
    avisar: bool = False    # saca el cartel de AVISO cuando termina
    hoja: str = ""          # el tablón en el que está
    sin_aviso: str = ""     # carpeta para la que el usuario ha pedido no ver más la advertencia
    id: str = field(default_factory=nuevo_id)


@dataclass
class Conexion:
    origen: str
    destino: str
    instruccion: str = ""
    activa: bool = False    # nunca envía nada hasta que el usuario la enciende
    id: str = field(default_factory=nuevo_id)


class Tablon:
    """motor necesita enviar(chat, texto, de_otro_chat) y parar(chat_id). al_cambiar(chat_id) avisa a la
    ventana; al_mensaje(chat_id, quien, texto) le da cada mensaje nuevo;
    al_enviar(conexion_id), cada envío real de un chat a otro. puede_enviar() es False con el tope de gasto lleno:
    entonces no sale nada, y lo que esperaba en cola se quita para que no salga solo más tarde."""

    def __init__(self, motor, al_cambiar=lambda _id: None, al_mensaje=lambda _id, _q, _t: None,
                 al_enviar=lambda _id: None, puede_enviar=lambda: True):
        self.motor, self.al_cambiar, self.al_mensaje = motor, al_cambiar, al_mensaje
        self.al_enviar, self.puede_enviar = al_enviar, puede_enviar
        self.chats, self.conexiones = {}, {}  # los de todas las hojas
        self.hojas = [Hoja("Tablón 1")]
        self.abierta = self.hojas[0].id
        self.estado, self.colas = {}, {}  # cola: (texto, conexión por la que llegó o None)

    # ---------- Chats y conexiones ----------
    def nueva_hoja(self):
        nombres = {h.nombre for h in self.hojas}
        n = next(n for n in range(1, len(nombres) + 2) if f"Tablón {n}" not in nombres)
        self.hojas.append(Hoja(f"Tablón {n}"))
        return self.hojas[-1]

    def quitar_hoja(self, hoja_id):
        """Ya sin chats. Siempre queda alguna."""
        i = next(i for i, h in enumerate(self.hojas) if h.id == hoja_id)
        del self.hojas[i]
        if not self.hojas:
            self.nueva_hoja()
        if self.abierta == hoja_id:
            self.abierta = self.hojas[min(i, len(self.hojas) - 1)].id

    def de_hoja(self, hoja_id):
        return [c for c in self.chats.values() if c.hoja == hoja_id]

    def poner_chat(self, chat):
        if chat.hoja not in {h.id for h in self.hojas}:
            chat.hoja = self.abierta
        self.chats[chat.id] = chat
        self.estado[chat.id], self.colas[chat.id] = PARADO, []
        return chat

    def quitar_chat(self, chat_id):
        for c in [c for c in self.conexiones.values() if chat_id in (c.origen, c.destino)]:
            del self.conexiones[c.id]
        for d in (self.chats, self.estado, self.colas):
            d.pop(chat_id, None)

    def unir(self, origen, destino):
        """La conexión nueva, apagada. None si no se puede o si esos dos chats ya están unidos, en
        cualquier sentido: entre dos chats va una sola, y solo de origen a destino."""
        if origen == destino or origen not in self.chats or destino not in self.chats:
            return None
        if self.chats[origen].hoja != self.chats[destino].hoja:
            return None
        if self.entre(origen, destino) or self.entre(destino, origen):
            return None
        c = Conexion(origen, destino)
        self.conexiones[c.id] = c
        return c

    def entre(self, origen, destino):
        """La conexión que va en ese sentido, o None."""
        return next((c for c in self.conexiones.values() if (c.origen, c.destino) == (origen, destino)), None)

    def dar_la_vuelta(self, conexion_id):
        """Cambia el sentido. Queda apagada: el usuario la enciende cuando quiera."""
        self.apagar(conexion_id)
        c = self.conexiones[conexion_id]
        c.origen, c.destino = c.destino, c.origen

    # ---------- Mensajes ----------
    def anotar(self, chat_id, quien, texto):
        chat = self.chats.get(chat_id)
        if chat:
            chat.mensajes.append([quien, texto])
            del chat.mensajes[:-MAX_MENSAJES]
            self.al_mensaje(chat_id, quien, texto)

    def retomar(self, chat_id, sesion):
        """Pasa a seguir una copia de esa conversación, o empieza de cero si es "". No envía nada a nadie."""
        if self.estado[chat_id] in (TRABAJANDO, PARANDO) or self.colas[chat_id]:
            return False
        chat = self.chats[chat_id]
        self.motor.olvidar(chat_id)
        chat.sesion, chat.copia, chat.mensajes = sesion, bool(sesion), []
        self.estado[chat_id] = PARADO
        self.al_cambiar(chat_id)
        return True

    def escribir(self, chat_id, texto):
        self._encolar(chat_id, "tu", texto, texto, None)

    def _encolar(self, chat_id, quien, visible, texto, conexion_id):
        self.anotar(chat_id, quien, visible)
        self.colas[chat_id].append((texto, conexion_id))
        self._siguiente(chat_id)

    def _siguiente(self, chat_id):
        if self.colas[chat_id] and not self.puede_enviar():
            self.colas[chat_id].clear()
            self.anotar(chat_id, "aviso", "Tope de gasto de hoy: lo que esperaba en cola no se ha enviado.")
        if self.estado[chat_id] in (PARADO, ERROR) and self.colas[chat_id]:
            texto, conexion = self.colas[chat_id].pop(0)
            self.estado[chat_id] = TRABAJANDO
            self.motor.enviar(self.chats[chat_id], texto, conexion is not None)
        self.al_cambiar(chat_id)

    def terminado(self, chat_id, bien, texto):
        """Claude ha acabado de responder. Solo una respuesta buena pasa a los demás."""
        if chat_id not in self.chats:
            return
        cortado = self.estado[chat_id] == PARANDO
        self.estado[chat_id] = PARADO if bien or cortado else ERROR
        if cortado:
            self.anotar(chat_id, "aviso", "Parado.")
        elif not bien:
            self.anotar(chat_id, "aviso", texto or "Claude ha fallado sin decir por qué.")
        elif texto.strip():
            self._repartir(chat_id, texto)
        self._siguiente(chat_id)

    def _repartir(self, chat_id, texto):
        nombre = self.chats[chat_id].nombre
        for c in [c for c in self.conexiones.values() if c.activa and c.origen == chat_id]:
            if not self.puede_enviar():
                self.anotar(c.destino, "aviso", f"Tope de gasto de hoy: la respuesta de «{nombre}» no se ha enviado aquí.")
                continue
            partes = [f"[Mensaje automático del chat «{nombre}», conectado a este en el tablón. "
                      "No lo ha escrito el usuario.]"]
            if c.instruccion:
                partes.append(f"[Qué quiere el usuario que hagas con él: {c.instruccion}]")
            partes.append(texto)
            self._encolar(c.destino, "chat", f"De «{nombre}»:\n{texto}", "\n\n".join(partes), c.id)
            self.al_enviar(c.id)

    # ---------- Parar ----------
    def apagar(self, conexion_id):
        """Corta ya: lo que llegó por ella y aún esperaba turno tampoco sale."""
        c = self.conexiones[conexion_id]
        c.activa = False
        cola = self.colas[c.destino]
        quedan = [x for x in cola if x[1] != conexion_id]
        if len(quedan) < len(cola):
            cola[:] = quedan
            self.anotar(c.destino, "aviso", "Conexión apagada: lo que esperaba en cola por ella no se ha enviado.")
            self.al_cambiar(c.destino)

    def parar(self, chat_id):
        self.colas[chat_id].clear()
        if self.estado[chat_id] == TRABAJANDO:
            self.estado[chat_id] = PARANDO
            self.motor.parar(chat_id)
        self.al_cambiar(chat_id)

    def parar_todo(self):
        """Apaga las conexiones antes que los chats: nada puede volver a arrancar."""
        for c in self.conexiones.values():
            c.activa = False
        self.parar_chats()

    def parar_chats(self):
        """Sin tocar las conexiones: para cerrar el programa."""
        for chat_id in list(self.chats):
            self.parar(chat_id)

    # ---------- Guardar ----------
    def guardar(self, ruta):
        datos = {"hojas": [asdict(h) for h in self.hojas], "abierta": self.abierta,
                 "chats": [asdict(c) for c in self.chats.values()],
                 "conexiones": [asdict(c) for c in self.conexiones.values()]}
        ruta = Path(ruta)
        ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        nuevo = ruta.with_suffix(".nuevo")
        with open(os.open(nuevo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(nuevo, ruta)

    def cargar(self, ruta):
        """Cada conexión vuelve como estaba. Las colas y los flujos no se guardan: abrir no envía nada."""
        if not Path(ruta).exists():
            return
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
        if "hojas" in datos:
            self.hojas = [Hoja(**h) for h in datos["hojas"]] or self.hojas
            ids = [h.id for h in self.hojas]
            self.abierta = datos["abierta"] if datos["abierta"] in ids else ids[0]
        else:  # de cuando había un solo tablón: todo va al primero. Si la copia falla, no se sigue
            copia_de_seguridad(Path(ruta).parent)
        for c in datos["chats"]:
            if "permiso_total" in c:  # el permiso sin límites de antes: ahora, solo en su carpeta
                c["libre"] = c.pop("permiso_total")
            self.poner_chat(Chat(**c))
        for c in datos["conexiones"]:
            self.conexiones[c["id"]] = Conexion(**c)
