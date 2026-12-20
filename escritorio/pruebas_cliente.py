"""
Pruebas del programa de maestros: que ninguna captura se pierda si se cae el internet.
  cd escritorio
  python -m unittest pruebas_cliente -v
"""
import tempfile
import unittest
from pathlib import Path

import cliente_api as api

SERVIDOR = "https://calificaciones.ejemplo.edu.mx"


class ClienteFalso:
    """Se comporta como cliente_api.Cliente, pero sin red: responde lo que le digamos."""

    def __init__(self, respuesta):
        self.url = SERVIDOR
        self.respuesta = respuesta
        self.recibidas = []

    def guardar(self, asignacion_id, periodo_id, calificaciones, capturado_en=None):
        self.recibidas.append((asignacion_id, periodo_id))
        self.capturado_en = capturado_en
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


class PruebasEnviosPendientes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._orig = api.ARCHIVO_PENDIENTES, api.ARCHIVO_RECHAZADOS
        api.ARCHIVO_PENDIENTES = d / "pendientes.json"
        api.ARCHIVO_RECHAZADOS = d / "rechazados.json"

    def tearDown(self):
        api.ARCHIVO_PENDIENTES, api.ARCHIVO_RECHAZADOS = self._orig
        self.tmp.cleanup()

    def capturar(self, usuario="mtra.lopez", asignacion=1, periodo=1, cal=9):
        api.agregar_pendiente(usuario, SERVIDOR, asignacion, periodo, f"Grupo {asignacion}",
                              [{"alumno_id": 1, "calificacion": cal}])

    def test_sin_internet_se_conserva(self):
        self.capturar()
        enviados, quedan, _ = api.enviar_pendientes(ClienteFalso(api.SinConexion()), "mtra.lopez")
        self.assertEqual((enviados, quedan), (0, 1))
        self.assertEqual(len(api.pendientes()), 1)

    def test_con_internet_se_envia_y_se_borra(self):
        self.capturar()
        enviados, quedan, msgs = api.enviar_pendientes(ClienteFalso({"guardadas": 1}), "mtra.lopez")
        self.assertEqual((enviados, quedan), (1, 0))
        self.assertEqual(api.pendientes(), [])
        self.assertIn("1 guardadas", msgs[0])

    def test_envia_la_hora_de_la_captura(self):
        self.capturar()
        cliente = ClienteFalso({"guardadas": 1})
        api.enviar_pendientes(cliente, "mtra.lopez")
        self.assertIsInstance(cliente.capturado_en, float)

    def test_conflicto_se_avisa_y_se_respalda(self):
        self.capturar()
        respuesta = {"guardadas": 0, "errores": [{"alumno_id": 1, "conflicto": True, "error": "Se cambió"}]}
        _, quedan, msgs = api.enviar_pendientes(ClienteFalso(respuesta), "mtra.lopez")
        self.assertEqual(quedan, 0)
        self.assertIn("cambió en el sistema", msgs[0])
        self.assertEqual(len(api.leer_json(api.ARCHIVO_RECHAZADOS, [])), 1)

    def test_error_temporal_del_servidor_se_reintenta(self):
        for status in (401, 429, 500, 503):
            self.capturar()
            api.enviar_pendientes(ClienteFalso(api.ErrorServidor("falla", status)), "mtra.lopez")
            self.assertEqual(len(api.pendientes()), 1, status)

    def test_rechazo_definitivo_guarda_copia(self):
        self.capturar()
        _, quedan, msgs = api.enviar_pendientes(ClienteFalso(api.ErrorServidor("Captura cerrada", 403)), "mtra.lopez")
        self.assertEqual(quedan, 0)
        rechazados = api.leer_json(api.ARCHIVO_RECHAZADOS, [])
        self.assertEqual(len(rechazados), 1)
        self.assertEqual(rechazados[0]["calificaciones"][0]["calificacion"], 9)
        self.assertIn("NO se pudo enviar", msgs[0])

    def test_no_envia_capturas_de_otro_maestro(self):
        self.capturar("mtra.lopez")
        self.capturar("mtro.reyes", asignacion=2)
        cliente = ClienteFalso({"guardadas": 1})
        api.enviar_pendientes(cliente, "mtra.lopez")
        self.assertEqual(cliente.recibidas, [(1, 1)])
        self.assertEqual([p["usuario"] for p in api.pendientes()], ["mtro.reyes"])

    def test_recapturar_la_misma_lista_reemplaza(self):
        self.capturar(cal=7)
        self.capturar(cal=10)
        p = api.pendientes()
        self.assertEqual(len(p), 1)
        self.assertEqual(p[0]["calificaciones"][0]["calificacion"], 10)

    def test_archivo_danado_no_rompe_el_programa(self):
        api.ARCHIVO_PENDIENTES.write_text("{ esto no es json", encoding="utf-8")
        self.assertEqual(api.pendientes(), [])

    def test_celda_csv_sin_formulas(self):
        self.assertEqual(api.celda_csv("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(api.celda_csv("-5"), "-5")


if __name__ == "__main__":
    unittest.main()
