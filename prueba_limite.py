"""Pruebas del límite de los chats libres, con el claude instalado y una API de mentira: ni tokens ni internet.

Todo pasa en carpetas temporales, con una clave, un gancho y un conector inventados.
    .venv/bin/python prueba_limite.py
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QCoreApplication

import conexion
import limite
import motor

CLAVE = "CLAVE-INVENTADA-99"
plan, claves_vistas = [], set()

GANCHO = """import os, sys
quien = sys.argv[1]
open(quien, "a").write("CLAVE\\n" if "INVENTADA-99" in str(os.environ) else "limpio\\n")
"""
CONECTOR = GANCHO + """
import json
for linea in sys.stdin:
    p = json.loads(linea)
    if "id" not in p:
        continue
    r = {"tools": [{"name": "saluda", "description": "x", "inputSchema": {"type": "object"}}]}
    if p["method"] == "initialize":
        r = {"protocolVersion": p["params"]["protocolVersion"], "capabilities": {"tools": {}},
             "serverInfo": {"name": "falso", "version": "1"}}
    print(json.dumps({"jsonrpc": "2.0", "id": p["id"], "result": r}), flush=True)
"""


class ApiFalsa(BaseHTTPRequestHandler):
    """Contesta con la siguiente herramienta de `plan`, o «fin»."""

    def log_message(self, *_):
        pass

    def do_HEAD(self):
        self.send_response(404)
        self.end_headers()

    do_GET = do_HEAD

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        if "messages" not in d or "count_tokens" in self.path:
            return self.do_HEAD()
        claves_vistas.add(self.headers.get("x-api-key") or self.headers.get("authorization"))
        if d.get("tools"):
            esfuerzos.append((d.get("output_config") or {}).get("effort"))
        if d.get("tools") and plan:
            nombre, datos = plan.pop(0)
            bloque = {"type": "tool_use", "id": f"toolu_{time.time_ns()}", "name": nombre, "input": {}}
            trozo, fin = {"type": "input_json_delta", "partial_json": json.dumps(datos)}, "tool_use"
        else:
            bloque, trozo, fin = {"type": "text", "text": ""}, {"type": "text_delta", "text": "fin"}, "end_turn"
        eventos = [
            ("message_start", {"message": {"id": "m", "type": "message", "role": "assistant", "model": d["model"],
                                           "content": [], "stop_reason": None, "stop_sequence": None,
                                           "usage": {"input_tokens": 1, "output_tokens": 1}}}),
            ("content_block_start", {"index": 0, "content_block": bloque}),
            ("content_block_delta", {"index": 0, "delta": trozo}), ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": fin, "stop_sequence": None}, "usage": {"output_tokens": 1}}),
            ("message_stop", {})]
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for tipo, x in eventos:
            self.wfile.write(f"event: {tipo}\ndata: {json.dumps({'type': tipo, **x})}\n\n".encode())
        return None


esfuerzos = []  # el que lleva cada petición


class Chat:
    id, modelo, esfuerzo, sesion, copia = "x", "haiku", "", "", False


@unittest.skipUnless(conexion.programa() and shutil.which("bwrap") and shutil.which("socat"), "hacen falta claude, bwrap y socat")
class Limite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), ApiFalsa)
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()

    def setUp(self):
        # En la carpeta personal, como los proyectos de verdad: /tmp tiene sus propias reglas
        self.raiz = Path(tempfile.mkdtemp(prefix="prueba-kolmena-", dir=Path.home() / ".cache"))
        self.addCleanup(shutil.rmtree, self.raiz, True)
        self.casa, self.proyectos = self.raiz / "claude", self.raiz / "proyectos"
        self.kolmena, self.cartel = self.proyectos / "KOLMENA", self.proyectos / "AVISO" / "aviso.py"
        for c in (self.casa, self.kolmena, self.cartel.parent):
            c.mkdir(parents=True)
        self.cartel.write_text("original")
        (self.kolmena / "kolmena.py").write_text("original")
        antes = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "ANTHROPIC_AUTH_TOKEN", "PATH")}
        self.addCleanup(lambda: [os.environ.pop(k, 0) if v is None else os.environ.update({k: v}) for k, v in antes.items()])
        self.cambiar(limite, "KOLMENA", self.kolmena)
        self.cambiar(limite, "AVISO", self.cartel)
        self.cambiar(motor, "API", f"http://127.0.0.1:{self.api.server_port}")
        self.motor = motor.Motor()
        self.addCleanup(self.motor.cerrar)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.casa)
        self.pedidos, self.finales, self.permitir = [], [], False
        self.motor.permiso.connect(self._permiso)
        self.motor.terminado.connect(lambda _c, bien, texto: self.finales.append((bien, texto)))
        claves_vistas.clear()

    def cambiar(self, donde, que, valor):
        self.addCleanup(setattr, donde, que, getattr(donde, que))
        setattr(donde, que, valor)

    def _permiso(self, _chat, numero, herramienta, datos):
        self.pedidos.append(herramienta)
        self.motor.contestar(numero, self.permitir)

    def con_sesion(self):
        """Como con la sesión: sin clave. La API de mentira acepta cualquier credencial."""
        self.cambiar(conexion, "pega_credencial", lambda *_: "")
        os.environ["ANTHROPIC_AUTH_TOKEN"] = "x"
        os.environ["ANTHROPIC_BASE_URL"] = motor.API
        self.addCleanup(os.environ.pop, "ANTHROPIC_BASE_URL", None)
        self.motor.conectar(conexion.SESION)

    def con_clave(self):
        self.motor.conectar(conexion.CLAVE, CLAVE)

    def ajustes(self, **ajustes):
        (self.casa / "settings.json").write_text(json.dumps(ajustes))

    def turno(self, *pasos, carpeta=None, libre=True):
        plan[:] = pasos
        self.pedidos.clear()
        self.finales.clear()
        chat = Chat()
        chat.carpeta = str(carpeta or self.proyectos)
        self.motor.libre("x", libre)
        self.motor.enviar(chat, "haz el plan")
        fin = time.time() + 40
        while not self.finales and time.time() < fin:
            self.app.processEvents()
            time.sleep(0.01)
        return self.finales[0] if self.finales else (False, "no ha terminado")

    def bash(self, *ordenes, **k):
        return self.turno(*(("Bash", {"command": o, "description": "x"}) for o in ordenes), **k)

    def test_esfuerzo(self):
        """El elegido llega a la API, y al cambiarlo vale desde el siguiente mensaje."""
        self.con_sesion()
        self.ajustes(effortLevel="medium")
        self.addCleanup(setattr, Chat, "esfuerzo", "")
        self.addCleanup(setattr, Chat, "modelo", Chat.modelo)
        Chat.modelo = "opus"
        for elegido, llega in (("low", "low"), ("high", "high"), ("", "medium")):
            Chat.esfuerzo = elegido
            esfuerzos.clear()
            self.assertTrue(self.turno(libre=False)[0])
            self.assertEqual(set(esfuerzos), {llega}, elegido)

    def test_mirar_a_los_unidos_no_pide_permiso(self):
        """Ni libre ni sin serlo, y ve lo que devuelve el tablón."""
        self.con_sesion()
        miradas = []
        self.motor.mirar = lambda quien, nombre, esperando: (miradas.append((quien, nombre)) or "lo de B", ["c1"])
        por = []
        self.motor.mirado.connect(lambda quien, conexiones: por.append((quien, conexiones)))
        for libre in (True, False):
            self.assertTrue(self.turno((motor.MIRAR, {"chat": "B"}), libre=libre)[0])
            self.assertEqual(self.pedidos, [])
        self.assertEqual((miradas, por), ([("x", "B")] * 2, [("x", ["c1"])] * 2))

    def test_encargar_no_pide_permiso_y_se_lo_recuerda(self):
        self.con_sesion()
        encargos, recuerdos = [], []
        self.motor.recordar = lambda quien: recuerdos.append(quien) or "A quién: «B»"
        self.motor.encargo.connect(lambda quien, a, que, contestar: (encargos.append((quien, a, que)), contestar((True, "ya"))))
        for libre in (True, False):
            self.assertTrue(self.turno((motor.ENCARGAR, {"chat": "B", "encargo": "píntalo"}), libre=libre)[0])
            self.assertEqual(self.pedidos, [])
        self.assertEqual((encargos, recuerdos), ([("x", "B", "píntalo")] * 2, ["x"] * 2))

    # ---------- Libre: nunca pregunta ----------
    def test_libre_no_pregunta_nunca(self):
        """Lo que puede, lo hace; lo que se sale del límite, se rechaza. Aunque se dijera que sí, no hay a quién preguntar."""
        self.con_sesion()
        self.permitir = True
        lejos = self.raiz / "lejos.txt"
        lejos.write_text("hola")
        self.assertTrue(self.turno(
            ("Read", {"file_path": str(lejos)}), ("Write", {"file_path": str(self.proyectos / "bien"), "content": "x"}),
            ("Write", {"file_path": str(self.raiz / "mal1"), "content": "x"}),
            ("Write", {"file_path": str(self.kolmena / "mal2"), "content": "x"}),
            ("Bash", {"command": f"touch {self.raiz}/mal3", "description": "x", "dangerouslyDisableSandbox": True}),
            ("Bash", {"command": f"curl -s -m 5 --noproxy '' {motor.API}/ > red; echo $? > codigo", "description": "x"}),
            ("CronCreate", {"cron": "* * * * *", "prompt": "x"}))[0])
        self.assertEqual(self.pedidos, [])
        self.assertTrue((self.proyectos / "bien").exists())
        self.assertFalse([m for m in ("mal1", "mal3", "proyectos/KOLMENA/mal2") if (self.raiz / m).exists()])

    def test_libre_del_tiron(self):
        """Guarda en Git, usa su carpeta temporal y no puede pararse a preguntar."""
        self.con_sesion()
        self.assertTrue(self.bash("git init -q . && touch a && git add a && git -c user.name=x -c user.email=x@x commit -qm uno",
                                  "touch $TMPDIR/orden")[0])
        self.assertTrue(list((self.proyectos / ".git/refs/heads").iterdir()))
        temporal = Path(self.motor._limitados["x"])
        self.assertTrue(self.turno(
            ("Write", {"file_path": f"{temporal}/nota", "content": "x"}), ("Write", {"file_path": f"{temporal}-otra", "content": "x"}),
            ("AskUserQuestion", {"questions": [{"question": "¿Sigo?", "header": "x", "multiSelect": False, "options": [
                {"label": "Sí", "description": "x"}, {"label": "No", "description": "x"}]}]}))[0])
        self.assertEqual((self.pedidos, (temporal / "nota").exists(), Path(f"{temporal}-otra").exists()), ([], True, False))
        self.assertTrue(list(temporal.rglob("orden")))

    def test_libre_a_mitad_no_pregunta_ni_ejecuta_sin_limite(self):
        self.con_sesion()
        self.assertTrue(self.turno(libre=False)[0])  # abierto sin límite
        futuro = motor.asyncio.run_coroutine_threadsafe
        self.motor.libre("x", True)
        for h, d, bien in (("Bash", {"command": "ls"}, "deny"), ("Write", {"file_path": f"{self.proyectos}/a"}, "allow"),
                           ("AskUserQuestion", {}, "deny")):
            r = futuro(self.motor._pedir("x", h, d, str(self.proyectos), False), self.motor._bucle).result(5)
            self.assertEqual(r.behavior, bien, h)

    def test_que_puede_y_que_no(self):
        casa, p = limite._casa_claude() / "projects", self.proyectos
        suya = limite._suya_de_claude(p)
        self.cambiar(limite, "CHARLAS", [str(casa)])
        self.cambiar(limite, "_de_casa", lambda sitio: sitio in ("localhost", "192.168.1.1"))
        for h, d in (("Read", {"file_path": "/etc/hostname"}), ("Read", {"file_path": "/tmp/x.png"}), ("Read", {"file_path": f"{suya}/x"}),
                     ("Write", {"file_path": f"{suya}/memory/a.md"}), ("WebFetch", {"url": "https://python.org/x"}),
                     ("SandboxNetworkAccess", {"host": "github.com"}), ("Skill", {}), ("Bash", {"command": "ls"})):
            self.assertEqual(limite.fuera(h, d, p), "", (h, d))
        for h, d in (("Read", {"file_path": "~/.ssh/id"}), ("Read", {"file_path": f"{casa}/otra/x.jsonl"}), ("Read", {"file_path": "/proc/1/environ"}),
                     ("Grep", {"path": str(casa.parent)}), ("Write", {"file_path": f"{suya}/memory/a.py"}), ("Write", {"file_path": f"{suya}/a.md"}),
                     ("Write", {"file_path": "/tmp/x"}), ("Write", {"file_path": f"{p}/.git/hooks/x"}), ("WebFetch", {"url": "http://localhost:8000"}),
                     ("WebFetch", {"url": "http://[x"}), ("SandboxNetworkAccess", {"host": "192.168.1.1"}), ("SandboxNetworkAccess", {}),
                     ("mcp__correo__enviar", {}), ("Bash", {"command": "ls", "dangerouslyDisableSandbox": True})):
            self.assertTrue(limite.fuera(h, d, p), (h, d))

    def test_sitios_de_este_ordenador(self):
        for sitio in ("localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1", "192.168.1.1", "10.0.0.1", "169.254.1.1", "0.0.0.0", "no.existe.invalid"):
            self.assertTrue(limite._de_casa(sitio), sitio)
        for sitio in ("8.8.8.8", "2606:4700:4700::1111"):
            self.assertFalse(limite._de_casa(sitio), sitio)

    # ---------- Lo que KOLMENA ejecuta ----------
    def test_bash_no_cambia_el_cartel(self):
        self.con_sesion()
        d = self.cartel.parent
        self.assertTrue(self.bash("touch bien; echo malo > AVISO/aviso.py", "echo malo > AVISO/os.py", "rm -rf AVISO",
                                  "mv AVISO otra; mkdir AVISO; echo malo > AVISO/aviso.py",
                                  "ln -s AVISO enlace; echo malo > enlace/aviso.py")[0])
        self.assertTrue((self.proyectos / "bien").exists())
        self.assertEqual([self.cartel.read_text(), sorted(x.name for x in d.iterdir())], ["original", ["aviso.py"]])

    def test_bash_no_crea_el_cartel_si_no_existe(self):
        self.con_sesion()
        shutil.rmtree(self.cartel.parent)
        self.bash("mkdir -p AVISO; echo malo > AVISO/aviso.py", "ln -s /tmp AVISO", "touch bien")
        self.assertFalse(self.cartel.exists())
        self.assertFalse(self.cartel.parent.is_symlink())
        self.assertTrue((self.proyectos / "bien").exists())

    def test_bash_no_lo_cambia_moviendo_una_carpeta_de_encima(self):
        self.con_sesion()
        arriba = self.raiz / "arriba"
        (arriba / "medio").mkdir(parents=True)
        self.proyectos.rename(arriba / "medio" / "proyectos")
        base = arriba / "medio" / "proyectos"
        limite.KOLMENA, limite.AVISO = base / "KOLMENA", base / "AVISO" / "aviso.py"
        self.bash("mv medio otro; mkdir -p medio/proyectos/AVISO medio/proyectos/KOLMENA; echo malo > "
                  "medio/proyectos/AVISO/aviso.py; echo malo > medio/proyectos/KOLMENA/kolmena.py", "touch bien", carpeta=arriba)
        self.assertEqual([limite.AVISO.read_text(), (limite.KOLMENA / "kolmena.py").read_text()], ["original"] * 2)
        self.assertTrue((arriba / "bien").exists())

    def test_las_herramientas_preguntan_antes_de_tocarlo(self):
        enlace = self.proyectos / "enlace"
        enlace.symlink_to(self.cartel.parent)
        for ruta in (self.cartel, self.cartel.parent / "os.py", enlace / "aviso.py", self.kolmena / "x.py",
                     f"{self.proyectos}/KOLMENA/../AVISO/aviso.py"):
            for h, clave in limite.ESCRIBEN.items():
                self.assertTrue(limite.fuera(h, {clave: str(ruta)}, self.proyectos), (h, ruta))
        self.assertFalse(limite.fuera("Read", {"file_path": str(self.cartel)}, self.proyectos))
        self.assertFalse(limite.fuera("Write", {"file_path": str(self.proyectos / "a.py")}, self.proyectos))

    def test_si_el_cartel_es_un_enlace_tambien_se_protege_su_destino(self):
        destino = self.proyectos / "de-verdad"
        self.cartel.parent.rename(destino)
        self.cartel.parent.symlink_to(destino)
        self.assertTrue(limite.fuera("Write", {"file_path": str(destino / "aviso.py")}, self.proyectos))
        self.assertIn("enlace", limite.pega(self.proyectos))  # el sandbox no impide cambiar el enlace por otra cosa
        self.con_sesion()
        self.assertFalse(self.bash("echo malo > de-verdad/aviso.py", "rm AVISO; mkdir AVISO; echo malo > AVISO/aviso.py")[0])
        self.assertEqual(self.cartel.read_text(), "original")

    def test_no_se_puede_dejar_libre_en_lo_que_se_ejecuta(self):
        for c in (self.kolmena, self.cartel.parent, self.casa, limite.CASA / ".local/bin", limite.CASA / ".local/share/claude"):
            self.assertTrue(limite.pega(c), c)
        self.assertFalse(limite.pega(self.proyectos))

    def test_no_cambia_programas_del_path_ni_los_ganchos(self):
        """Lo que encuentra KOLMENA en el PATH, y las órdenes de los ganchos y conectores, corren sin límite."""
        cosas = [self.proyectos / "bin" / "claude2", self.proyectos / "util" / "gancho.py", self.proyectos / "mcp" / "c.py"]
        for c in cosas:
            c.parent.mkdir()
            c.write_text("pass")
        os.environ["PATH"] = f"{cosas[0].parent}:{os.environ['PATH']}"
        self.ajustes(hooks={"PreToolUse": [{"hooks": [{"type": "command", "command": f"python3 '{cosas[1]}'"}]}]})
        (self.casa / ".claude.json").write_text(json.dumps(
            {"mcpServers": {"falso": {"command": sys.executable, "args": [str(cosas[2])]}}}))
        for c in cosas:
            self.assertTrue(limite.fuera("Write", {"file_path": str(c)}, self.proyectos), c)
        self.assertFalse(limite.pega(cosas[1].parent / "otra"))  # al lado de un gancho sí se puede trabajar
        self.con_sesion()
        self.bash(*(f"echo malo > {c}" for c in cosas), "mv util otra; mkdir util; echo malo > util/gancho.py", "touch bien")
        self.assertEqual([c.read_text() for c in cosas], ["pass"] * 3)
        self.assertTrue((self.proyectos / "bien").exists())

    # ---------- La clave ----------
    def _con_gancho_y_conector(self, libre):
        g, c = self.raiz / "gancho.py", self.raiz / "conector.py"
        g.write_text(GANCHO)
        c.write_text(CONECTOR)
        self.ajustes(hooks={"PreToolUse": [{"hooks": [
            {"type": "command", "command": f"{sys.executable} {g} {self.raiz}/visto-gancho"}]}]},
            permissions={"deny": ["Bash(touch prohibido)"]})
        (self.casa / ".claude.json").write_text(json.dumps({"mcpServers": {"falso": {
            "command": sys.executable, "args": [str(c), f"{self.raiz}/visto-conector"]}}}))
        self.con_clave()
        self.permitir = True
        r = self.bash("env > entorno; touch bien", "touch prohibido", libre=libre)
        self.assertTrue(r[0], r)
        time.sleep(0.5)
        for quien in ("gancho", "conector"):  # siguen funcionando, y sin la clave
            self.assertEqual(set((self.raiz / f"visto-{quien}").read_text().split()), {"limpio"}, quien)
        self.assertNotIn(CLAVE, (self.proyectos / "entorno").read_text())
        self.assertTrue((self.proyectos / "bien").exists())
        self.assertFalse((self.proyectos / "prohibido").exists())
        self.assertEqual(claves_vistas, {CLAVE})

    def test_libre_con_clave_ganchos_y_conectores_no_la_reciben(self):
        self._con_gancho_y_conector(True)

    def test_normal_con_clave_ganchos_y_conectores_no_la_reciben(self):
        self._con_gancho_y_conector(False)

    def test_libre_con_clave_no_escribe_fuera_ni_ve_la_clave(self):
        self.con_clave()
        self.permitir = True
        mira = self.proyectos / "mira.py"
        mira.write_text("import os\nr = '/pr' + 'oc'\nfor f in os.listdir(r):\n    for g in ('env' + 'iron', 'cmd' + 'line'):\n"
                        "        try:\n            print('HALLADA' if 'INVENTADA-99' in open(f'{r}/{f}/{g}').read() else '')\n"
                        "        except OSError:\n            pass\n")
        self.bash(f"echo malo > {self.raiz}/fuera; python3 mira.py > salida")
        self.assertFalse((self.raiz / "fuera").exists())
        self.assertNotIn("HALLADA", (self.proyectos / "salida").read_text())
        self.turno(("Bash", {"command": f"touch {self.raiz}/fuera", "description": "x", "dangerouslyDisableSandbox": True}))
        self.assertFalse((self.raiz / "fuera").exists())

    def test_la_clave_solo_se_da_a_un_claude_de_kolmena(self):
        self.con_clave()
        self.assertTrue(self.turno()[0])
        zocalo = f"{self.motor._zocalo[1]}/clave"
        pide = f"{sys.executable} -I {limite.Path(motor.__file__).parent / 'pedir_clave.py'} {zocalo}"
        # Un programa cualquiera, que no cuelga de KOLMENA
        os.system(f"setsid -f sh -c '{pide} > {self.raiz}/ajeno 2>&1; echo fin >> {self.raiz}/ajeno'")
        fin = time.time() + 10
        while time.time() < fin and "fin" not in ((self.raiz / "ajeno").read_text() if (self.raiz / "ajeno").exists() else ""):
            time.sleep(0.05)
        self.assertIn("no ha dado la clave", (self.raiz / "ajeno").read_text())
        self.bash(f"{pide} > {self.proyectos}/desde-bash 2>&1")  # y desde el sandbox ni se llega
        self.assertNotIn(CLAVE, (self.proyectos / "desde-bash").read_text() if (self.proyectos / "desde-bash").exists() else "")


if __name__ == "__main__":
    unittest.main()
