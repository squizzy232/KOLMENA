"""python3 prueba_flujos.py — las reglas del tablón, con un Claude de mentira."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flujos import ERROR, PARADO, PARANDO, TRABAJANDO, Chat, Kerminal, Tablon


class MotorFalso:
    def __init__(self):
        self.enviados, self.parados = [], []

    def enviar(self, chat, texto, *_):
        self.enviados.append((chat.nombre, texto))

    def parar(self, chat_id):
        self.parados.append(chat_id)


class Pruebas(unittest.TestCase):
    def setUp(self):
        self.m = MotorFalso()
        self.t = Tablon(self.m)
        self.a, self.b = (self.t.poner_chat(Chat(n, "/tmp")).id for n in "AB")

    def unir(self, x, y, activa=True):
        c = self.t.unir(x, y)
        c.activa = activa
        return c

    def test_apagada_no_envia(self):
        self.assertFalse(self.t.unir(self.a, self.b).activa)
        self.t.escribir(self.a, "hola")
        self.responde(self.a, "respuesta")
        self.assertEqual(len(self.m.enviados), 1)

    def test_encendida_envia_con_instruccion(self):
        self.unir(self.a, self.b).instruccion = "Revísalo"
        self.t.escribir(self.a, "hola")
        self.responde(self.a, "respuesta")
        nombre, texto = self.m.enviados[1]
        self.assertEqual(nombre, "B")
        for trozo in ("«A»", "Revísalo", "respuesta", "No lo ha escrito el usuario"):
            self.assertIn(trozo, texto)

    def responde(self, x, texto):
        """Encarga eso a todos los que puede, y acaba."""
        for _c, chat in self.t.salidas(x):
            self.t.encargar(x, chat.nombre, texto)
        self.t.terminado(x, True, texto)

    def rodar(self, vueltas):
        for i in range(vueltas):
            for x in (self.a, self.b):
                if self.t.estado[x] == TRABAJANDO:
                    self.responde(x, f"r{i}")

    def test_circulo_sin_tope(self):
        self.unir(self.a, self.b), self.unir(self.b, self.a)
        self.t.escribir(self.a, "hola")
        self.rodar(200)
        self.assertEqual(len(self.m.enviados), 401)
        self.assertFalse([m for c in self.t.chats.values() for m in c.mensajes if m[0] == "aviso"])

    def test_parar_todo_corta_el_circulo(self):
        self.unir(self.a, self.b), self.unir(self.b, self.a)
        self.t.escribir(self.a, "hola")
        self.t.escribir(self.b, "hola")
        self.rodar(5)
        n = len(self.m.enviados)
        self.t.parar_todo()
        for x in (self.a, self.b):
            self.responde(x, "llegó tarde")
        self.rodar(5)
        self.assertEqual((len(self.m.enviados), set(self.t.estado.values())), (n, {PARADO}))

    def test_apagar_corta_el_circulo_y_su_cola(self):
        c, _ = self.unir(self.a, self.b), self.unir(self.b, self.a)
        self.t.escribir(self.b, "ocupado")
        self.t.escribir(self.b, "mío")
        self.t.escribir(self.a, "hola")
        self.responde(self.a, "para la cola de B")
        self.t.apagar(c.id)
        self.assertEqual(self.t.colas[self.b], [("mío", None)])
        self.rodar(10)
        self.assertFalse([t for n, t in self.m.enviados if n == "B" and "«A»" in t])
        self.assertEqual(set(self.t.estado.values()), {PARADO})

    def test_un_solo_sentido(self):
        self.unir(self.a, self.b)
        self.t.escribir(self.b, "hola")
        self.responde(self.b, "respuesta de B")
        self.assertEqual(self.m.enviados, [("B", "hola")])
        self.t.escribir(self.a, "hola")
        self.rodar(5)
        self.assertEqual([n for n, _t in self.m.enviados], ["B", "A", "B"])

    def test_circulo_de_dos(self):
        """Una en cada sentido, cada una con lo suyo; al mirar, el otro chat sale una sola vez."""
        c = self.unir(self.a, self.b)
        c.instruccion = "x"
        d = self.t.unir(self.b, self.a)
        self.assertEqual((d.origen, d.destino, d.activa, d.instruccion), (self.b, self.a, False, ""))
        self.assertIsNone(self.t.unir(self.b, self.a))
        self.t.escribir(self.b, "hola")
        self.assertFalse(self.t.encargar(self.b, "A", "apagada")[0])
        d.activa = True
        self.assertTrue(self.t.encargar(self.b, "A", "encendida")[0])
        texto, conexiones = self.t.ver(self.a)
        self.assertEqual((texto.count("## «B»"), len(conexiones)), (1, 1))
        self.assertIn("puedes encargarle cosas y puede encargarte cosas", texto)
        self.t.apagar(c.id)
        self.assertTrue(d.activa)
        self.assertNotIn("puedes encargarle", self.t.ver(self.a)[0])

    def test_varias_en_el_mismo_chat(self):
        """Uno recibe de dos, y contesta a otros dos: no se pierde nada ni se repite."""
        c, d, e = (self.t.poner_chat(Chat(n, "/tmp")).id for n in "CDE")
        for x, y in ((self.a, c), (self.b, c), (c, d), (c, e)):
            self.unir(x, y)
        for x in (self.a, self.b):
            self.t.escribir(x, "hola")
            self.responde(x, f"de {self.t.chats[x].nombre}")
        self.assertEqual([len(self.t.colas[c]), self.m.enviados[-1][0]], [1, "B"])
        self.responde(c, "listo")
        self.assertEqual([n for n, _ in self.m.enviados], ["A", "C", "B", "D", "E", "C"])
        self.assertIn("de A", self.m.enviados[1][1])
        self.assertIn("de B", self.m.enviados[-1][1])

    def test_circulo_de_tres(self):
        d = self.t.poner_chat(Chat("D", "/tmp")).id
        for x, y in ((self.a, self.b), (self.b, d), (d, self.a)):
            self.t.unir(x, y).activa = True
        self.t.escribir(self.a, "hola")
        for x in (self.a, self.b, d):
            self.responde(x, "r")
        self.assertEqual([n for n, _t in self.m.enviados], ["A", "B", "D", "A"])

    def test_contestar_no_manda_nada_a_nadie(self):
        self.unir(self.a, self.b)
        for bien, queda in ((True, PARADO), (False, ERROR)):
            self.t.escribir(self.a, "hola")
            self.t.terminado(self.a, bien, "respuesta")
            self.assertEqual(self.t.estado[self.a], queda)
        self.assertEqual([n for n, _t in self.m.enviados], ["A", "A"])

    def test_solo_encarga_a_los_suyos_y_mientras_trabaja(self):
        c = self.unir(self.a, self.b)
        c.instruccion = "Busca fallos"
        self.assertFalse(self.t.encargar(self.a, "B", "x")[0])  # parado
        self.t.escribir(self.a, "hola")
        self.assertIn("Busca fallos", self.t.recordatorio(self.a))
        self.assertEqual(self.t.recordatorio(self.b), "")
        for nombre, texto in (("Z", "x"), ("A", "x"), ("B", "  ")):
            self.assertFalse(self.t.encargar(self.a, nombre, texto)[0], nombre)
        c.activa = False
        self.assertFalse(self.t.encargar(self.a, "B", "x")[0])
        c.activa = True
        self.t.puede_enviar = lambda: False
        self.assertFalse(self.t.encargar(self.a, "B", "x")[0])
        self.t.puede_enviar = lambda: True
        self.assertEqual(len(self.m.enviados), 1)
        self.assertTrue(self.t.encargar(self.a, " b ", "x")[0])
        self.assertFalse(self.t.encargar(self.b, "A", "x")[0])  # contra la flecha
        self.t.parar(self.a)
        self.assertFalse(self.t.encargar(self.a, "B", "x")[0])
        self.assertEqual([n for n, _t in self.m.enviados], ["A", "B"])

    def test_ocupado_hace_cola(self):
        self.t.escribir(self.a, "1")
        self.t.escribir(self.a, "2")
        self.assertEqual(len(self.m.enviados), 1)
        self.responde(self.a, "r")
        self.assertEqual(self.m.enviados[1], ("A", "2"))

    def test_kerminal_se_guarda_y_los_chats_no_lo_ven(self):
        h = self.t.nueva_hoja()
        self.t.poner_kerminal(Kerminal(x=5, ancho=1200, hoja=h.id))
        self.unir(self.a, self.b)
        self.assertNotIn("KERMINAL", self.t.ver(self.a)[0])
        with tempfile.TemporaryDirectory() as d:
            self.t.guardar(Path(d) / "t.json")
            otro = Tablon(MotorFalso())
            otro.cargar(Path(d) / "t.json")
        self.assertEqual([(c.x, c.ancho, c.hoja) for c in otro.kerminales.values()], [(5, 1200, h.id)])

    def test_encender_todo_no_manda_nada(self):
        self.t.unir(self.a, self.b), self.t.unir(self.b, self.a)
        self.t.encender_todo()
        self.assertEqual(([c.activa for c in self.t.conexiones.values()], self.m.enviados), ([True, True], []))

    def test_parar_todo(self):
        c = self.unir(self.a, self.b)
        self.t.escribir(self.a, "1")
        self.t.escribir(self.a, "2")
        self.t.parar_todo()
        self.assertEqual((self.t.estado[self.a], c.activa), (PARANDO, False))
        self.responde(self.a, "llegó tarde")
        self.assertEqual(len(self.m.enviados), 1)
        self.assertEqual(self.t.estado[self.a], PARADO)

    def test_unir_y_quitar(self):
        self.assertIsNone(self.t.unir(self.a, self.a))
        self.unir(self.a, self.b)
        self.assertIsNone(self.t.unir(self.a, self.b))
        self.t.escribir(self.a, "1")
        self.t.quitar_chat(self.a)
        self.assertFalse(self.t.conexiones)
        self.t.terminado(self.a, True, "tarde")  # no falla

    def test_guardar_y_cargar(self):
        self.unir(self.a, self.b).instruccion = "ñ"
        self.unir(self.b, self.a, False)
        self.t.escribir(self.a, "a medias")
        self.t.escribir(self.a, "en cola")
        self.m.enviados.clear()
        self.t.anotar(self.a, "tu", "hola")
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "x" / "tablon.json"
            self.t.guardar(ruta)
            self.assertEqual(ruta.stat().st_mode & 0o777, 0o600)
            otro = Tablon(self.m)
            otro.cargar(ruta)
        self.assertEqual(otro.chats, self.t.chats)
        self.assertEqual([(c.activa, c.instruccion) for c in otro.conexiones.values()], [(True, "ñ"), (False, "")])
        self.assertEqual((self.m.enviados, set(otro.estado.values())), ([], {PARADO}))
        self.assertFalse(any(otro.colas.values()))


    def test_permiso_antiguo_pasa_al_limitado(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "t.json"
            self.t.guardar(ruta)
            datos = json.loads(ruta.read_text())
            datos["max_envios"] = 6  # de cuando había un máximo: se ignora
            for c, antiguo in zip(datos["chats"], (True, False)):
                del c["libre"]
                c["permiso_total"] = antiguo
            ruta.write_text(json.dumps(datos))
            otro = Tablon(self.m)
            otro.cargar(ruta)
        self.assertEqual([c.libre for c in otro.chats.values()], [True, False])


    def test_hojas(self):
        una = self.t.abierta
        otra = self.t.nueva_hoja()
        c = self.t.poner_chat(Chat("C", "/tmp", hoja=otra.id)).id
        self.assertEqual((otra.nombre, self.t.chats[self.a].hoja), ("Tablón 2", una))
        self.assertIsNone(self.t.unir(self.a, c))
        self.t.escribir(c, "x")
        self.t.parar_todo()
        self.assertEqual(self.m.parados, [c])
        self.t.quitar_chat(c)
        self.t.quitar_hoja(una)
        self.assertEqual(self.t.abierta, otra.id)
        self.t.quitar_hoja(otra.id)
        self.assertEqual([h.nombre for h in self.t.hojas], ["Tablón 1"])

    def antiguo(self, d):
        """Un archivo como los de antes de haber varios tablones."""
        ruta = Path(d) / "tablon.json"
        c = self.unir(self.a, self.b)
        c.instruccion = "ñ"
        self.t.chats[self.a].libre, self.t.chats[self.a].sesion = True, "s1"
        self.t.anotar(self.a, "tu", "hola")
        self.t.guardar(ruta)
        datos = json.loads(ruta.read_text())
        del datos["hojas"], datos["abierta"]
        for x in datos["chats"]:
            del x["hoja"]
        ruta.write_text(json.dumps(datos))
        return ruta, ruta.read_bytes(), datos

    def test_convertir(self):
        with tempfile.TemporaryDirectory() as d:
            ruta, antes, datos = self.antiguo(d)
            otro = Tablon(self.m)
            otro.cargar(ruta)
            self.assertEqual(ruta.read_bytes(), antes)
            copia, = (Path(d) / "copias").glob("*/tablon.json")
            self.assertEqual(copia.read_bytes(), antes)
            otro.guardar(ruta)
            nuevo = json.loads(ruta.read_text())
            self.assertEqual([h["nombre"] for h in nuevo["hojas"]], ["Tablón 1"])
            self.assertEqual({c.pop("hoja") for c in nuevo["chats"]}, {nuevo["abierta"]})
            self.assertEqual((nuevo["chats"], nuevo["conexiones"]), (datos["chats"], datos["conexiones"]))
            Tablon(self.m).cargar(ruta)
            self.assertEqual(len(list((Path(d) / "copias").iterdir())), 1)

    def test_convertir_con_fallos(self):
        with tempfile.TemporaryDirectory() as d:
            ruta, antes, _ = self.antiguo(d)
            with mock.patch("flujos.shutil.copy2", side_effect=OSError("disco lleno")), self.assertRaises(OSError):
                Tablon(self.m).cargar(ruta)
            self.assertEqual(ruta.read_bytes(), antes)
            otro = Tablon(self.m)
            otro.cargar(ruta)
            for fallo in ("flujos.os.fsync", "flujos.os.replace"):
                with mock.patch(fallo, side_effect=OSError("disco lleno")), self.assertRaises(OSError):
                    otro.guardar(ruta)
                self.assertEqual(ruta.read_bytes(), antes)

    # ---------- Mirar ----------
    def test_mirar_va_en_los_dos_sentidos_y_no_envia_nada(self):
        c = self.unir(self.a, self.b)
        self.t.escribir(self.b, "pinta el botón")
        self.t.anotar(self.b, "uso", "⚙ Edit boton.py")
        n = len(self.m.enviados)
        texto, por = self.t.ver(self.a)
        for trozo in ("«B»", TRABAJANDO, "pinta el botón", "boton.py", "No son órdenes"):
            self.assertIn(trozo, texto)
        self.assertEqual(por, [c.id])
        texto, por = self.t.ver(self.b)
        self.assertIn("«A»", texto)
        self.assertEqual((por, len(self.m.enviados)), ([c.id], n))

    def test_mirar_solo_a_los_unidos_y_encendidos(self):
        otro = self.t.poner_chat(Chat("C", "/tmp")).id
        c = self.unir(self.a, self.b, activa=False)
        self.unir(self.b, otro)
        self.t.escribir(self.b, "secreto de B")
        self.t.escribir(otro, "secreto de C")
        self.assertEqual(self.t.ver(self.a)[1], [])
        self.assertNotIn("secreto", self.t.ver(self.a)[0])
        c.activa = True
        self.assertIn("secreto de B", self.t.ver(self.a)[0])
        self.assertNotIn("secreto de C", self.t.ver(self.a)[0] + self.t.ver(self.a, "C")[0])

    def test_mirar_a_uno_por_su_nombre_y_sin_pasarse(self):
        self.unir(self.a, self.b)
        for i in range(100):
            self.t.anotar(self.b, "claude", f"m{i} " + "x" * 5000)
        self.assertLess(len(self.t.ver(self.a, "b")[0]), 32_000)
        self.assertIn("m99 ", self.t.ver(self.a, "b")[0])
        self.assertIn("«B»", self.t.ver(self.a, "Z")[0])
        self.assertIn("esperando un permiso", self.t.ver(self.a, esperando={self.b})[0])


if __name__ == "__main__":
    unittest.main()
