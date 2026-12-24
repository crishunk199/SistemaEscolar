import json

from django.core.management import call_command
from django.test import Client, TestCase

from .models import Asignacion, Calificacion, Periodo


class PruebasSistema(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=__import__("io").StringIO())

    def token(self, u="mtra.lopez", p="maestro123"):
        r = self.client.post("/api/login", json.dumps({"usuario": u, "contrasena": p}), content_type="application/json")
        return r.json().get("token")

    def test_alumno_no_entra_a_la_api(self):
        self.assertIsNone(self.token("26001", "alumno123"))

    def test_maestro_captura_y_valida_rango(self):
        t = self.token()
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez").first()
        per = Periodo.objects.get(ciclo__activo=True, orden=2)
        alumno = asig.grupo.alumnos.first()
        r = self.client.post(f"/api/calificaciones/{asig.id}/{per.id}",
                             json.dumps({"calificaciones": [{"alumno_id": alumno.id, "valor": "8.5"},
                                                            {"alumno_id": alumno.id, "valor": "12"}]}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.json()["guardadas"], 1)
        self.assertEqual(len(r.json()["errores"]), 1)

    def test_no_captura_materia_ajena(self):
        t = self.token()
        ajena = Asignacion.objects.exclude(maestro__usuario__username="mtra.lopez").first()
        r = self.client.get(f"/api/calificaciones/{ajena.id}/1", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.status_code, 404)

    def test_periodo_cerrado(self):
        t = self.token()
        per = Periodo.objects.get(ciclo__activo=True, orden=1)
        per.captura_abierta = False
        per.save()
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez").first()
        r = self.client.post(f"/api/calificaciones/{asig.id}/{per.id}",
                             json.dumps({"calificaciones": [{"alumno_id": asig.grupo.alumnos.first().id, "valor": "9"}]}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.status_code, 403)

    def test_alumno_solo_ve_periodos_publicados(self):
        c = Client()
        c.login(username="26001", password="alumno123")
        html = c.get("/alumno/").content.decode()
        self.assertIn("1er trimestre", html)
        self.assertNotIn("2do trimestre", html)


from datetime import datetime, timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402
from pathlib import Path  # noqa: E402
import tempfile  # noqa: E402

from django.core.cache import cache  # noqa: E402
from django.test import override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from .models import TokenAPI  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class PruebasRevision(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=__import__("io").StringIO())

    def setUp(self):
        cache.clear()

    def _login_api(self, u, p):
        return self.client.post("/api/login", json.dumps({"usuario": u, "contrasena": p}), content_type="application/json")

    def test_bloqueo_por_intentos_api(self):
        codigos = [self._login_api("mtra.lopez", "mala").status_code for _ in range(6)]
        self.assertEqual(codigos[-1], 429)
        self.assertEqual(self._login_api("mtra.lopez", "maestro123").status_code, 429)  # sigue bloqueado

    def test_bloqueo_por_intentos_web(self):
        for _ in range(5):
            self.client.post("/entrar/", {"username": "26001", "password": "mala"})
        r = self.client.post("/entrar/", {"username": "26001", "password": "alumno123"})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(r, "Demasiados intentos")

    def test_token_caduca(self):
        t = self._login_api("mtra.lopez", "maestro123").json()["token"]
        TokenAPI.objects.filter(llave=TokenAPI.huella(t)).update(ultimo_uso=timezone.now() - timedelta(days=40))
        r = self.client.get("/api/mis-clases", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.status_code, 401)

    def test_login_por_tunel_https(self):
        c = Client(enforce_csrf_checks=True)
        h = {"HTTP_HOST": "escuela.trycloudflare.com", "HTTP_X_FORWARDED_PROTO": "https"}
        c.get("/entrar/", **h)
        tok = c.cookies["csrftoken"].value
        r = c.post("/entrar/", {"username": "26001", "password": "alumno123", "csrfmiddlewaretoken": tok},
                   HTTP_ORIGIN="https://escuela.trycloudflare.com",
                   HTTP_REFERER="https://escuela.trycloudflare.com/entrar/", **h)
        self.assertEqual(r.status_code, 302)

    def test_restablecer_quita_bloqueo(self):
        for _ in range(5):
            self._login_api("mtra.lopez", "mala")
        admin = Client()
        admin.login(username="admin", password="admin123")
        r = admin.post("/panel/restablecer/", {"usuario": "mtra.lopez"})
        nueva = r.context["resultado"]["contrasena"]
        self.assertEqual(self._login_api("mtra.lopez", nueva).status_code, 200)

    def test_alumno_en_administracion_no_cicla(self):
        c = Client()
        c.login(username="26001", password="alumno123")
        r = c.get("/administracion/", follow=True)
        self.assertLess(len(r.redirect_chain), 4)
        self.assertEqual(r.status_code, 200)


# ====================================================================== respaldos
import unittest  # noqa: E402

from django.db import connection  # noqa: E402
from django.test import TransactionTestCase  # noqa: E402


@unittest.skipUnless(connection.vendor == "sqlite", "el comando respaldar es para SQLite; PostgreSQL usa pg_dump")
class PruebasRespaldo(TransactionTestCase):
    """Sin transacción alrededor, igual que en el servidor real (SQLite no copia una base a media transacción)."""

    def setUp(self):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=__import__("io").StringIO())

    def test_respaldo(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as externa:
            call_command("respaldar", carpeta=d, copiar_a=externa, verbosity=0, stdout=__import__("io").StringIO())
            respaldos = list(Path(d).glob("escuela_*.sqlite3"))
            self.assertEqual(len(respaldos), 1)
            # el respaldo trae los datos reales, no un archivo vacío
            con = sqlite3.connect(respaldos[0])
            total = con.execute("SELECT COUNT(*) FROM core_calificacion").fetchone()[0]
            con.close()
            self.assertEqual(total, Calificacion.objects.count())
            self.assertGreater(total, 0)
            self.assertEqual(len(list(Path(externa).glob("escuela_*.sqlite3"))), 1)

    def test_respaldo_danado_se_detecta(self):
        from django.core.management.base import CommandError
        from .management.commands.respaldar import comprobar
        with tempfile.TemporaryDirectory() as d:
            malo = Path(d) / "malo.sqlite3"
            malo.write_bytes(b"esto no es una base de datos" * 100)
            with self.assertRaises(CommandError):
                comprobar(malo)
            # restaurar un archivo dañado no toca la base actual
            antes = Calificacion.objects.count()
            with self.assertRaises(CommandError):
                call_command("restaurar", str(malo), si=True, carpeta=d, stdout=__import__("io").StringIO())
            self.assertEqual(Calificacion.objects.count(), antes)

    def test_restaurar_regresa_los_datos_y_guarda_la_base_anterior(self):
        from django.core.management.base import CommandError
        salida = __import__("io").StringIO()
        with tempfile.TemporaryDirectory() as d:
            call_command("respaldar", carpeta=d, stdout=salida)
            respaldo = next(Path(d).glob("escuela_*.sqlite3"))
            cambiadas = lambda: Calificacion.objects.filter(observaciones="ERROR A DESHACER").count()  # noqa: E731
            Calificacion.objects.update(observaciones="ERROR A DESHACER")
            self.assertGreater(cambiadas(), 0)
            with self.assertRaises(CommandError):  # sin --si no cambia nada
                call_command("restaurar", str(respaldo), carpeta=d, stdout=salida)
            self.assertGreater(cambiadas(), 0)
            call_command("restaurar", str(respaldo), si=True, carpeta=d, stdout=salida)
            self.assertEqual(cambiadas(), 0)
            self.assertEqual(len(list(Path(d).glob("antes_de_restaurar_*.sqlite3"))), 1)


# ====================================================================== flujo de enterado y revisión
import re  # noqa: E402
from datetime import date  # noqa: E402

from django.core import mail  # noqa: E402

from . import flujo  # noqa: E402
from .models import Acta, AcuseCalificacion, BitacoraEvento, Calificacion, DiaInhabil, SolicitudRevision  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PruebasEnterado(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=__import__("io").StringIO())

    def setUp(self):
        cache.clear()
        mail.outbox = []

    def alumno(self, mat="26001"):
        c = Client()
        c.login(username=mat, password="alumno123")
        return c

    def cal_de(self, mat="26001", materia="Español"):
        return Calificacion.objects.get(alumno__matricula=mat, asignacion__materia__nombre=materia, periodo__orden=1, periodo__ciclo__activo=True)

    def responder(self, c, cal, tipo, motivo="", contrasena="alumno123"):
        mail.outbox = []
        r = c.post(f"/alumno/calificacion/{cal.id}/", {"tipo": tipo, "motivo": motivo, "contrasena": contrasena})
        if not mail.outbox:
            return r, None
        codigo = re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)
        return r, codigo

    def confirmar(self, c, cal, codigo):
        with self.captureOnCommitCallbacks(execute=True):  # dispara los correos que salen al guardar
            return c.post(f"/alumno/calificacion/{cal.id}/confirmar/", {"codigo": codigo}, follow=True)

    # ------------------------------------------------------------------
    def test_enterado_con_codigo_deja_evidencia(self):
        c, cal = self.alumno(), self.cal_de()
        _, codigo = self.responder(c, cal, "enterado")
        self.assertIsNotNone(codigo)
        self.confirmar(c, cal, codigo)
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.ENTERADO)
        acuse = cal.acuses.get()
        self.assertEqual(acuse.tipo, AcuseCalificacion.EXPRESO)
        self.assertEqual(acuse.hash_contenido, flujo.hash_json(acuse.contenido))
        self.assertEqual(acuse.metodo_auth, "contraseña+código_correo")
        self.assertTrue(flujo.verificar_bitacora()[0])

    def test_contrasena_incorrecta_no_envia_codigo(self):
        c, cal = self.alumno(), self.cal_de()
        _, codigo = self.responder(c, cal, "enterado", contrasena="mala")
        self.assertIsNone(codigo)

    def test_codigo_incorrecto_se_bloquea(self):
        c, cal = self.alumno(), self.cal_de()
        self.responder(c, cal, "enterado")
        for _ in range(6):
            self.confirmar(c, cal, "000000")
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.PUBLICADA)

    def test_no_puede_responder_calificacion_ajena(self):
        ajena = self.cal_de("26002")
        r = self.alumno("26001").get(f"/alumno/calificacion/{ajena.id}/")
        self.assertEqual(r.status_code, 404)

    def test_docente_no_puede_cambiar_publicada(self):
        t = self.client.post("/api/login", json.dumps({"usuario": "mtra.lopez", "contrasena": "maestro123"}),
                             content_type="application/json").json()["token"]
        cal = self.cal_de()
        nuevo = "9" if cal.valor != 9 else "8"
        r = self.client.post(f"/api/calificaciones/{cal.asignacion_id}/{cal.periodo_id}",
                             json.dumps({"calificaciones": [{"alumno_id": cal.alumno_id, "valor": nuevo}]}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.json()["guardadas"], 0)
        self.assertIn("publicada", r.json()["errores"][0]["error"])
        valor_antes = cal.valor
        cal.refresh_from_db()
        self.assertEqual(cal.valor, valor_antes)

    def test_flujo_completo_revision_escalada_acta_y_rectificacion(self):
        c, cal = self.alumno(), self.cal_de()
        valor_original = cal.valor
        # 1. alumno pide revisión
        _, codigo = self.responder(c, cal, "revision", "Entregué el proyecto final y no aparece contado.")
        self.confirmar(c, cal, codigo)
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.EN_REVISION)
        sol = cal.revisiones.get()
        self.assertTrue(any("revisión" in m.subject.lower() for m in mail.outbox))  # aviso al docente
        # 2. otro docente no puede responder
        otro = Client(); otro.login(username="mtro.reyes", password="maestro123")
        self.assertEqual(otro.get(f"/maestro/revision/{sol.id}/").status_code, 404)
        # 3. docente modifica -> vuelve al alumno como versión 2
        m = Client(); m.login(username="mtra.lopez", password="maestro123")
        nuevo = "7.0" if valor_original != Decimal("7.0") else "8.0"
        m.post(f"/maestro/revision/{sol.id}/", {"accion": "modificar", "nuevo_valor": nuevo,
                                                "respuesta": "Sí faltaba el proyecto; se recalcula."})
        cal.refresh_from_db()
        self.assertEqual((cal.estado, cal.version, str(cal.valor)), (Calificacion.PUBLICADA, 2, nuevo))
        # 4. alumno sigue inconforme -> escala a coordinación
        _, codigo = self.responder(c, cal, "revision", "Aún no coincide con mis calificaciones parciales.")
        self.confirmar(c, cal, codigo)
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.ESCALADA)
        esc = cal.revisiones.get(estado=SolicitudRevision.ESCALADA)
        # 5. el acta no se puede cerrar con pendientes
        admin = Client(); admin.login(username="admin", password="admin123")
        admin.post(f"/panel/acta/cerrar/{cal.asignacion_id}/{cal.periodo_id}/")
        self.assertFalse(Acta.objects.exists())
        # 6. coordinación resuelve
        admin.post(f"/panel/escalada/{esc.id}/", {"respuesta": "Dictamen de academia: se ratifica.", "nuevo_valor": ""})
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.RESUELTA)
        # 7. los demás alumnos firmaron en papel (presencial)
        for otra in Calificacion.objects.filter(asignacion=cal.asignacion, periodo=cal.periodo).exclude(pk=cal.pk):
            admin.post(f"/panel/calificacion/{otra.id}/", {"accion": "presencial", "nota": "Firmó acta impresa hoja 1"})
        # 8. cerrar acta
        r = admin.post(f"/panel/acta/cerrar/{cal.asignacion_id}/{cal.periodo_id}/", follow=True)
        acta = Acta.objects.get()
        self.assertContains(r, str(acta.folio))
        self.assertEqual(set(Calificacion.objects.filter(asignacion=cal.asignacion, periodo=cal.periodo)
                             .values_list("estado", flat=True)), {Calificacion.DEFINITIVA})
        v = Client().get(f"/verificar/{acta.folio}/")
        self.assertContains(v, "auténtica e íntegra")
        self.assertNotContains(v, cal.alumno.matricula)  # la página pública no expone alumnos
        # 9. rectificación posterior
        admin.post(f"/panel/calificacion/{cal.id}/", {"accion": "rectificar", "nuevo_valor": "9.5",
                                                     "motivo": "Error de captura; oficio 12/2026 de dirección"})
        cal.refresh_from_db()
        self.assertEqual((cal.version, cal.valor), (3, Decimal("9.5")))
        self.assertContains(Client().get(f"/verificar/{acta.folio}/"), "rectificación posterior")
        # 10. todo quedó en la bitácora, íntegra
        ok, total, _ = flujo.verificar_bitacora()
        self.assertTrue(ok)
        self.assertGreaterEqual(total, 8)

    def test_enterado_tacito_solo_si_se_permite_y_hubo_aviso(self):
        cal = self.cal_de()
        Calificacion.objects.filter(pk=cal.pk).update(vence_en=timezone.now() - timedelta(days=1),
                                                      notificada_en=timezone.now() - timedelta(days=5))
        flujo.aplicar_plazos()
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.PUBLICADA)  # no permitido por defecto
        cal.periodo.permite_enterado_tacito = True
        cal.periodo.save()
        flujo.aplicar_plazos()
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.ENTERADO_TACITO)
        self.assertEqual(cal.acuses.get().tipo, AcuseCalificacion.TACITO)

    def test_tacito_no_aplica_sin_prueba_de_aviso(self):
        cal = self.cal_de()
        cal.periodo.permite_enterado_tacito = True
        cal.periodo.save()
        Calificacion.objects.filter(pk=cal.pk).update(vence_en=timezone.now() - timedelta(days=1),
                                                      notificada_en=None, vista_en=None)
        flujo.aplicar_plazos()
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.PUBLICADA)

    def test_bitacora_detecta_alteracion(self):
        e = BitacoraEvento.objects.first()
        BitacoraEvento.objects.filter(pk=e.pk).update(datos={"calificaciones": 999})
        self.assertFalse(flujo.verificar_bitacora()[0])

    def test_dias_habiles_saltan_fin_de_semana_e_inhabiles(self):
        viernes = timezone.make_aware(datetime(2026, 12, 11, 10, 0))
        DiaInhabil.objects.create(fecha=date(2026, 12, 15), motivo="Prueba")
        limite = flujo.sumar_dias_habiles(viernes, 2)  # lun 14, (mar 15 inhábil), mié 16
        self.assertEqual(timezone.localtime(limite).date(), date(2026, 12, 16))


# ====================================================================== seguridad (regresión de la auditoría)
from django.contrib.auth.password_validation import validate_password  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402

from django.conf import settings  # noqa: E402

from .models import Asignacion, CodigoVerificacion  # noqa: E402
from .servicios import celda_csv  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PruebasSeguridad(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=__import__("io").StringIO())

    def setUp(self):
        cache.clear()
        mail.outbox = []

    def _token(self, u="mtra.lopez", p="maestro123"):
        return self.client.post("/api/login", json.dumps({"usuario": u, "contrasena": p}),
                                content_type="application/json").json().get("token")

    # --- control de acceso (IDOR) ---
    def test_alumno_no_entra_a_paginas_de_personal(self):
        c = Client(); c.login(username="26001", password="alumno123")
        for url in ["/panel/", "/panel/seguimiento/1/", "/panel/restablecer/", "/panel/importar-alumnos/",
                    "/maestro/", "/panel/grupo/1/exportar/"]:
            r = c.get(url)
            self.assertIn(r.status_code, (302, 403, 404), url)
            self.assertNotEqual(r.status_code, 200, url)

    def test_maestro_no_ve_acta_ni_panel(self):
        c = Client(); c.login(username="mtro.reyes", password="maestro123")
        self.assertNotEqual(c.get("/panel/").status_code, 200)
        self.assertNotEqual(c.get("/panel/calificacion/1/").status_code, 200)

    def test_api_sin_token_o_con_token_falso(self):
        self.assertEqual(self.client.get("/api/mis-clases").status_code, 401)
        self.assertEqual(self.client.get("/api/mis-clases", HTTP_AUTHORIZATION="Token " + "a" * 64).status_code, 401)

    # --- 2. toma de cuentas del personal ---
    def test_personal_no_restablece_a_otro_personal(self):
        from .models import RolPersonal
        coord = User.objects.create_user("coord", password="Coordinacion#2026")
        RolPersonal.objects.create(usuario=coord, rol="control_escolar")
        otra = User.objects.create_user("secre", password="Secretaria#2026")
        RolPersonal.objects.create(usuario=otra, rol="direccion")
        c = Client(); c.login(username="coord", password="Coordinacion#2026")
        r = c.post("/panel/restablecer/", {"usuario": "secre"})
        self.assertIsNone(r.context["resultado"])
        otra.refresh_from_db()
        self.assertTrue(otra.check_password("Secretaria#2026"))
        # pero sí puede ayudar a un alumno
        r = c.post("/panel/restablecer/", {"usuario": "26001"})
        self.assertIsNotNone(r.context["resultado"])

    # --- 3 y 10. enterado: intentos y códigos limitados ---
    def test_enterado_bloquea_tras_intentos_fallidos(self):
        c = Client(); c.login(username="26002", password="alumno123")
        cal = Calificacion.objects.filter(alumno__matricula="26002", estado="PUBLICADA").first()
        for _ in range(6):
            c.post(f"/alumno/calificacion/{cal.id}/", {"tipo": "enterado", "contrasena": "mala"})
        c.post(f"/alumno/calificacion/{cal.id}/", {"tipo": "enterado", "contrasena": "alumno123"})
        self.assertEqual(len(mail.outbox), 0)

    def test_limite_de_codigos_por_correo(self):
        from datetime import timedelta as td
        c = Client(); c.login(username="26005", password="alumno123")
        cal = Calificacion.objects.filter(alumno__matricula="26005", estado="PUBLICADA").first()
        for _ in range(10):
            CodigoVerificacion.objects.update(creado=timezone.now() - td(seconds=40))  # sin la espera mínima
            c.post(f"/alumno/calificacion/{cal.id}/", {"tipo": "enterado", "contrasena": "alumno123"})
        self.assertLessEqual(len(mail.outbox), settings.CODIGOS_POR_HORA)

    # --- 5. CSV ---
    def test_csv_sin_formulas(self):
        self.assertEqual(celda_csv('=HYPERLINK("http://x")'), '\'=HYPERLINK("http://x")')
        self.assertEqual(celda_csv("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(celda_csv("-5"), "-5")       # los números negativos se quedan igual
        self.assertEqual(celda_csv("8.5"), "8.5")
        cal = Calificacion.objects.first()
        Calificacion.objects.filter(pk=cal.pk).update(observaciones="=cmd|' /C calc'!A0")
        c = Client(); c.login(username="admin", password="admin123")
        contenido = c.get(f"/panel/grupo/{cal.asignacion.grupo_id}/exportar/").content.decode("utf-8-sig")
        self.assertNotIn(",=cmd", contenido)
        self.assertIn("'=cmd", contenido)

    # --- 6. tokens con huella ---
    def test_token_se_guarda_como_huella(self):
        t = self._token()
        self.assertFalse(TokenAPI.objects.filter(llave=t).exists())
        self.assertTrue(TokenAPI.objects.filter(llave=TokenAPI.huella(t)).exists())
        self.assertEqual(self.client.get("/api/mis-clases", HTTP_AUTHORIZATION=f"Token {t}").status_code, 200)

    def test_maximo_de_sesiones_del_programa(self):
        for _ in range(settings.TOKENS_MAXIMOS_POR_USUARIO + 5):
            self._token()
        self.assertEqual(TokenAPI.objects.filter(usuario__username="mtra.lopez").count(),
                         settings.TOKENS_MAXIMOS_POR_USUARIO)

    # --- 7. IP de la evidencia ---
    @override_settings(PROXIES_CONFIABLES=["127.0.0.1"])
    def test_ip_no_falsificable_desde_fuera(self):
        from django.test import RequestFactory
        from .servicios import ip_real
        externo = RequestFactory().get("/", REMOTE_ADDR="203.0.113.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(ip_real(externo), "203.0.113.5")
        via_proxy = RequestFactory().get("/", REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP="198.51.100.7")
        self.assertEqual(ip_real(via_proxy), "198.51.100.7")

    @override_settings(PROXIES_CONFIABLES=["127.0.0.1", "172.16.0.0/12"])
    def test_ip_con_proxy_en_red_de_contenedores(self):
        from django.test import RequestFactory
        from .servicios import ip_real
        traefik = RequestFactory().get("/", REMOTE_ADDR="172.18.0.5", HTTP_CF_CONNECTING_IP="198.51.100.7")
        self.assertEqual(ip_real(traefik), "198.51.100.7")
        fuera_del_rango = RequestFactory().get("/", REMOTE_ADDR="192.168.1.50", HTTP_CF_CONNECTING_IP="1.2.3.4")
        self.assertEqual(ip_real(fuera_del_rango), "192.168.1.50")
        basura = RequestFactory().get("/", REMOTE_ADDR="no-es-ip", HTTP_CF_CONNECTING_IP="1.2.3.4")
        self.assertEqual(ip_real(basura), "no-es-ip")

    # --- 8. encabezados ---
    def test_encabezados_de_seguridad(self):
        r = self.client.get("/")
        csp = r["Content-Security-Policy"]
        self.assertIn("script-src 'self' 'nonce-", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertIn("camera=()", r["Permissions-Policy"])
        self.assertEqual(r["X-Frame-Options"], "DENY")
        nonce = csp.split("'nonce-")[1].split("'")[0]
        self.assertContains(r, f'nonce="{nonce}"')              # el script del menú lleva el nonce
        self.assertNotContains(r, "onclick=")
        c = Client(); c.login(username="26001", password="alumno123")
        self.assertEqual(c.get("/alumno/")["Cache-Control"], "no-store")

    # --- 9. contraseñas ---
    def test_contrasenas_debiles_rechazadas(self):
        for debil in ["123456", "password", "12345678", "qwertyui"]:
            with self.assertRaises(ValidationError):
                validate_password(debil)
        c = Client(); c.login(username="admin", password="admin123")
        c.post("/panel/maestros/", {"usuario": "nuevo", "nombre": "Ana", "contrasena": "12345678"})
        self.assertFalse(User.objects.filter(username="nuevo").exists())

    # --- 11. faltas ---
    def test_faltas_con_tope(self):
        t = self._token()
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez").first()
        alumno = asig.grupo.alumnos.first()
        periodo = Periodo.objects.get(ciclo=asig.grupo.ciclo, orden=2)
        r = self.client.post(f"/api/calificaciones/{asig.id}/{periodo.id}",
                             json.dumps({"calificaciones": [{"alumno_id": alumno.id, "valor": "8", "faltas": 99999}]}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.json()["guardadas"], 0)

    # --- 4. DEBUG apagado por defecto ---
    def test_debug_apagado_fuera_de_runserver(self):
        self.assertFalse(settings.DEBUG)


# ====================================================================== roles, Excel, citas, trámites, historial
import io as _io  # noqa: E402
from datetime import timedelta as _td  # noqa: E402

from .models import Alumno, Cita, HorarioAtencion, Maestro, RolPersonal, Tramite  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PruebasRolesYModulos(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=_io.StringIO())

    def setUp(self):
        cache.clear()
        mail.outbox = []

    def entrar(self, u, p=None):
        c = Client()
        claves = {"admin": "admin123", "mtra.lopez": "maestro123", "mtro.reyes": "maestro123"}
        self.assertTrue(c.login(username=u, password=p or claves.get(u, "alumno123" if u.isdigit() else "personal123")))
        return c

    # ---------------- roles
    def test_cada_rol_ve_solo_lo_suyo(self):
        casos = {
            "control": (["/panel/alumnos/", "/panel/tramites/", "/panel/periodos/", "/panel/restablecer/"],
                        ["/panel/asignaciones/", "/panel/personal/", "/panel/bitacora/", "/panel/revisiones/"]),
            "coordinacion": (["/panel/asignaciones/", "/panel/revisiones/", "/panel/maestros/"],
                             ["/panel/alumnos/", "/panel/tramites/", "/panel/personal/", "/panel/restablecer/"]),
            "direccion": (["/panel/", "/panel/bitacora/", "/panel/avisos/"],
                          ["/panel/alumnos/", "/panel/asignaciones/", "/panel/personal/", "/panel/tramites/"]),
        }
        for usuario, (si, no) in casos.items():
            c = self.entrar(usuario)
            for url in si:
                self.assertEqual(c.get(url).status_code, 200, f"{usuario} {url}")
            for url in no:
                self.assertEqual(c.get(url).status_code, 403, f"{usuario} {url}")

    def test_panel_tecnico_solo_para_admin_general(self):
        self.assertEqual(self.entrar("admin").get("/administracion/").status_code, 200)
        r = self.entrar("control").get("/administracion/core/alumno/")
        self.assertNotEqual(r.status_code, 200)

    def test_admin_general_asigna_roles(self):
        c = self.entrar("admin")
        c.post("/panel/personal/", {"accion": "crear", "usuario": "secretaria", "nombre": "Luz",
                                    "roles": ["control_escolar", "direccion"]})
        u = User.objects.get(username="secretaria")
        self.assertEqual(set(u.roles_personal.values_list("rol", flat=True)), {"control_escolar", "direccion"})
        c.post("/panel/personal/", {"accion": "roles", "usuario_id": u.id, "roles": ["direccion"]})
        self.assertEqual(list(u.roles_personal.values_list("rol", flat=True)), ["direccion"])
        # un docente también puede ser coordinador
        c.post("/panel/personal/", {"accion": "agregar_existente", "usuario": "mtro.reyes", "rol": "coordinacion"})
        self.assertTrue(RolPersonal.objects.filter(usuario__username="mtro.reyes", rol="coordinacion").exists())
        # una cuenta de alumno no
        c.post("/panel/personal/", {"accion": "agregar_existente", "usuario": "26001", "rol": "direccion"})
        self.assertFalse(RolPersonal.objects.filter(usuario__username="26001").exists())

    def test_control_escolar_no_resuelve_escaladas_ni_coordinacion_cierra_actas(self):
        from . import flujo
        cal = Calificacion.objects.filter(estado="PUBLICADA").first()
        with self.assertRaises(flujo.ErrorFlujo):
            flujo.cerrar_acta(cal.asignacion, cal.periodo, User.objects.get(username="coordinacion"))
        with self.assertRaises(flujo.ErrorFlujo):
            flujo.registrar_presencial(cal, User.objects.get(username="coordinacion"), "firmó en papel")

    def test_control_no_restablece_al_personal_pero_si_a_docentes(self):
        c = self.entrar("control")
        r = c.post("/panel/restablecer/", {"usuario": "direccion"})
        self.assertIsNone(r.context["resultado"])
        r = c.post("/panel/restablecer/", {"usuario": "mtra.lopez"})
        self.assertIsNotNone(r.context["resultado"])

    # ---------------- Excel
    def _plantilla_llena(self, c, periodo, valores, asignacion=None):
        import openpyxl
        url = f"/maestro/excel/plantilla/{periodo.id}/" + (f"?asignacion={asignacion.id}" if asignacion else "")
        r = c.get(url)
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.load_workbook(_io.BytesIO(r.content))
        ws = wb.worksheets[1]
        for fila, v in valores.items():
            ws.cell(row=fila, column=4, value=v)
        b = _io.BytesIO()
        wb.save(b)
        b.name = "calif.xlsx"
        b.seek(0)
        return b, ws.title

    def test_excel_vista_previa_y_guardado(self):
        c = self.entrar("mtra.lopez")
        p2 = Periodo.objects.get(ciclo__activo=True, orden=2)
        archivo, hoja = self._plantilla_llena(c, p2, {5: 8, 6: 9.5, 7: 15})
        r = c.post("/maestro/excel/", {"archivo": archivo})
        bloque = [b for b in r.context["bloques"] if b["hoja"] == hoja][0]
        self.assertEqual(bloque["resumen"]["nuevo"], 2)
        self.assertEqual(bloque["resumen"]["error"], 1)
        self.assertEqual(Calificacion.objects.filter(periodo=p2).count(), 0)  # la vista previa no guarda
        c.post("/maestro/excel/", {"accion": "aplicar"})
        self.assertEqual(Calificacion.objects.filter(periodo=p2).count(), 2)

    def test_excel_celda_vacia_no_borra_y_publicada_no_cambia(self):
        c = self.entrar("mtra.lopez")
        p1 = Periodo.objects.get(ciclo__activo=True, orden=1)
        antes = Calificacion.objects.filter(periodo=p1).count()
        archivo, hoja = self._plantilla_llena(c, p1, {5: None, 6: 10})
        r = c.post("/maestro/excel/", {"archivo": archivo})
        bloque = [b for b in r.context["bloques"] if b["hoja"] == hoja][0]
        self.assertEqual(bloque["por_guardar"], 0)
        self.assertGreaterEqual(bloque["resumen"]["bloqueada"] + bloque["resumen"]["igual"], 1)
        c.post("/maestro/excel/", {"accion": "aplicar"})
        self.assertEqual(Calificacion.objects.filter(periodo=p1).count(), antes)

    def test_excel_de_otro_docente_se_rechaza(self):
        p2 = Periodo.objects.get(ciclo__activo=True, orden=2)
        archivo, _ = self._plantilla_llena(self.entrar("mtra.lopez"), p2, {5: 8})
        r = self.entrar("mtro.reyes").post("/maestro/excel/", {"archivo": archivo})
        self.assertIsNone(r.context["bloques"])
        self.assertEqual(Calificacion.objects.filter(periodo=p2).count(), 0)

    def test_excel_hoja_propia_con_matricula(self):
        import openpyxl
        c = self.entrar("mtra.lopez")
        p2 = Periodo.objects.get(ciclo__activo=True, orden=2)
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez", grupo__ciclo__activo=True).first()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Matrícula", "Nombre", "Calificación", "Faltas"])
        al = asig.grupo.alumnos.first()
        ws.append([al.matricula, "x", 7.5, 1])
        b = _io.BytesIO()
        wb.save(b)
        b.name = "mia.xlsx"
        b.seek(0)
        c.post("/maestro/excel/", {"archivo": b, "asignacion": asig.id, "periodo": p2.id})
        c.post("/maestro/excel/", {"accion": "aplicar"})
        self.assertEqual(str(Calificacion.objects.get(alumno=al, asignacion=asig, periodo=p2).valor), "7.5")

    # ---------------- citas
    def test_alumno_agenda_y_docente_confirma(self):
        from .citas import espacios_libres
        maestra = Maestro.objects.get(usuario__username="mtra.lopez")
        c = self.entrar("26005")
        espacio = espacios_libres(maestra)[0]["espacios"][0]
        inicio = timezone.localtime(espacio["inicio"]).strftime("%Y-%m-%dT%H:%M")
        with self.captureOnCommitCallbacks(execute=True):  # dispara el correo al docente
            c.post(f"/alumno/citas/agendar/{maestra.id}/", {"inicio": inicio, "motivo": "Revisar mi examen parcial",
                                                             "tipo": "ACLARACION"})
        cita = Cita.objects.get(alumno__matricula="26005")
        self.assertEqual(cita.estado, Cita.SOLICITADA)
        self.assertTrue(any("cita" in m.subject.lower() for m in mail.outbox))
        # el mismo horario ya no se ofrece ni se puede tomar
        otro = self.entrar("26006")
        otro.post(f"/alumno/citas/agendar/{maestra.id}/", {"inicio": inicio, "motivo": "Yo también quiero esa hora"})
        self.assertFalse(Cita.objects.filter(alumno__matricula="26006").exists())
        # la docente confirma
        d = self.entrar("mtra.lopez")
        d.post("/maestro/aclaraciones/", {"cita": cita.id, "accion": "confirmar"})
        cita.refresh_from_db()
        self.assertEqual(cita.estado, Cita.CONFIRMADA)
        # otro docente no puede tocarla
        r = self.entrar("mtro.reyes").post("/maestro/aclaraciones/", {"cita": cita.id, "accion": "cancelar"})
        self.assertEqual(r.status_code, 404)

    def test_no_se_agenda_fuera_del_horario(self):
        maestra = Maestro.objects.get(usuario__username="mtra.lopez")
        c = self.entrar("26005")
        madrugada = (timezone.localtime() + _td(days=2)).replace(hour=3, minute=0).strftime("%Y-%m-%dT%H:%M")
        c.post(f"/alumno/citas/agendar/{maestra.id}/", {"inicio": madrugada, "motivo": "A las 3 de la mañana"})
        self.assertFalse(Cita.objects.filter(alumno__matricula="26005").exists())

    def test_docente_cita_desde_una_revision_y_horario(self):
        d = self.entrar("mtra.lopez")
        d.post("/maestro/horario/", {"dia": 0, "inicio": "08:00", "fin": "09:00", "minutos": 30, "lugar": "Sala 1"})
        self.assertTrue(HorarioAtencion.objects.filter(maestro__usuario__username="mtra.lopez", dia=0).exists())
        d.post("/maestro/horario/", {"dia": 0, "inicio": "08:30", "fin": "09:30", "minutos": 30})  # se empalma
        self.assertEqual(HorarioAtencion.objects.filter(maestro__usuario__username="mtra.lopez", dia=0).count(), 1)
        al = Alumno.objects.filter(grupo__asignaciones__maestro__usuario__username="mtra.lopez").first()
        cuando = (timezone.localtime() + _td(days=3)).replace(hour=10, minute=0).strftime("%Y-%m-%dT%H:%M")
        d.post("/maestro/aclaraciones/citar/", {"alumno": al.id, "inicio": cuando, "motivo": "Platiquemos de tu avance",
                                                "tipo": "ASESORIA", "minutos": 20})
        cita = Cita.objects.get(alumno=al, citada_por_docente=True)
        self.assertEqual(cita.estado, Cita.CONFIRMADA)

    # ---------------- trámites
    def test_tramite_completo(self):
        c = self.entrar("26003")
        c.post("/alumno/tramites/", {"tipo": "CONSTANCIA_ESTUDIOS", "detalle": "Para el IMSS"})
        c.post("/alumno/tramites/", {"tipo": "CONSTANCIA_ESTUDIOS"})  # repetido: no se duplica
        t = Tramite.objects.get(alumno__matricula="26003")
        ctrl = self.entrar("control")
        ctrl.post("/panel/tramites/", {"tramite": t.id, "estado": "LISTO", "respuesta": "Pasa a ventanilla 2"})
        t.refresh_from_db()
        self.assertEqual(t.estado, "LISTO")
        self.assertEqual(ctrl.get(f"/panel/tramites/{t.id}/documento/").status_code, 200)
        self.assertContains(c.get("/alumno/"), "Pasa por tu constancia")
        self.assertEqual(self.entrar("coordinacion").get("/panel/tramites/").status_code, 403)

    # ---------------- historial
    def test_historial_incluye_ciclo_anterior(self):
        r = self.entrar("26015").get("/alumno/historial/")  # alumno de 2°: cursó 1° en 2025-2026
        self.assertContains(r, "2025-2026")
        self.assertContains(r, "Acreditada")
        r = self.entrar("26001").get("/alumno/historial/")  # alumno de 1°: solo el ciclo actual
        self.assertNotContains(r, "2025-2026")

    def test_alumno_no_ve_tramites_ni_citas_ajenas(self):
        Tramite.objects.create(alumno=Alumno.objects.get(matricula="26004"), tipo="KARDEX", detalle="secreto de 26004")
        self.assertNotContains(self.entrar("26003").get("/alumno/tramites/"), "secreto de 26004")


# ====================================================================== evaluación docente anónima
from .models import EvaluacionDocente, ParticipacionEvaluacion, ResultadoEvaluacion  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class PruebasEvaluacionDocente(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=_io.StringIO())

    def setUp(self):
        cache.clear()
        self.abierta = EvaluacionDocente.objects.get(nombre__contains="fin de semestre")
        self.cerrada = EvaluacionDocente.objects.get(nombre__contains="cerrado")

    def entrar(self, u):
        c = Client()
        clave = "alumno123" if u.isdigit() else ("maestro123" if "." in u else ("admin123" if u == "admin" else "personal123"))
        self.assertTrue(c.login(username=u, password=clave))
        return c

    def respuestas(self, v=4):
        return {p["id"]: v for p in self.abierta.preguntas}

    def test_alumno_evalua_una_vez_y_no_queda_ligado(self):
        al = Alumno.objects.get(matricula="26003")
        asig = Asignacion.objects.filter(grupo=al.grupo).first()
        c = self.entrar("26003")
        r = c.post(f"/alumno/evaluacion/{self.abierta.id}/{asig.id}/", {**self.respuestas(2), "comentario": "Muy rápido"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(ParticipacionEvaluacion.objects.filter(evaluacion=self.abierta, alumno=al, asignacion=asig).exists())
        res = ResultadoEvaluacion.objects.get(evaluacion=self.abierta, asignacion=asig)
        self.assertEqual(res.respuestas, 1)
        self.assertEqual(res.conteos["general"], [0, 1, 0, 0, 0])
        # ningún campo del resultado guarda al alumno, su usuario o su matrícula
        campos = {f.name for f in ResultadoEvaluacion._meta.get_fields()}
        self.assertFalse(campos & {"alumno", "usuario", "creado", "fecha"})
        self.assertNotIn("26003", json.dumps([res.conteos, res.comentarios, res.huellas]))
        # ni la participación guarda respuestas
        self.assertFalse({f.name for f in ParticipacionEvaluacion._meta.get_fields()} & {"respuestas", "conteos", "comentario"})
        # segunda vez: no cuenta
        c.post(f"/alumno/evaluacion/{self.abierta.id}/{asig.id}/", self.respuestas(5))
        res.refresh_from_db()
        self.assertEqual(res.respuestas, 1)
        # el comprobante funciona y solo dice la materia
        clave = c.session["comprobantes_evaluacion"][-1]["clave"]
        from .evaluacion import verificar_comprobante
        self.assertEqual(verificar_comprobante(self.abierta, clave), asig)

    def test_respuesta_incompleta_o_fuera_de_escala(self):
        al = Alumno.objects.get(matricula="26004")
        asig = Asignacion.objects.filter(grupo=al.grupo).first()
        c = self.entrar("26004")
        incompletas = self.respuestas()
        incompletas.pop("general")
        c.post(f"/alumno/evaluacion/{self.abierta.id}/{asig.id}/", incompletas)
        c.post(f"/alumno/evaluacion/{self.abierta.id}/{asig.id}/", self.respuestas(9))
        self.assertFalse(ParticipacionEvaluacion.objects.filter(evaluacion=self.abierta, alumno=al).exists())

    def test_no_evalua_docentes_de_otro_grupo_ni_evaluacion_cerrada(self):
        al = Alumno.objects.get(matricula="26003")
        ajena = Asignacion.objects.filter(grupo__ciclo__activo=True).exclude(grupo=al.grupo).first()
        c = self.entrar("26003")
        self.assertEqual(c.post(f"/alumno/evaluacion/{self.abierta.id}/{ajena.id}/", self.respuestas()).status_code, 404)
        propia = Asignacion.objects.filter(grupo=al.grupo).last()
        self.assertEqual(c.post(f"/alumno/evaluacion/{self.cerrada.id}/{propia.id}/", self.respuestas()).status_code, 404)

    def test_docente_no_ve_resultados(self):
        c = self.entrar("mtra.lopez")
        for url in ["/panel/evaluacion-docente/", f"/panel/evaluacion-docente/{self.cerrada.id}/",
                    f"/panel/evaluacion-docente/{self.cerrada.id}/exportar/"]:
            self.assertEqual(c.get(url).status_code, 403, url)

    def test_quien_ve_y_quien_abre(self):
        r = self.entrar("direccion").get(f"/panel/evaluacion-docente/{self.cerrada.id}/")
        self.assertTrue(r.context["ver"])
        self.assertContains(r, "Rosa López Cruz")
        self.assertEqual(self.entrar("control").get("/panel/evaluacion-docente/").status_code, 403)
        # dirección consulta pero no abre evaluaciones
        r = self.entrar("direccion").post("/panel/evaluacion-docente/", {"nombre": "x", "ciclo": self.abierta.ciclo_id,
                                                                          "abre": "2026-01-01T08:00", "cierra": "2026-01-10T08:00"})
        self.assertEqual(r.status_code, 403)
        self.entrar("coordinacion").post("/panel/evaluacion-docente/", {
            "nombre": "Semestre 2027-1", "ciclo": self.abierta.ciclo_id, "abre": "2027-01-10T08:00", "cierra": "2027-01-24T23:59"})
        self.assertTrue(EvaluacionDocente.objects.filter(nombre="Semestre 2027-1").exists())

    def test_resultados_ocultos_mientras_esta_abierta_y_con_pocas_respuestas(self):
        r = self.entrar("direccion").get(f"/panel/evaluacion-docente/{self.abierta.id}/")
        self.assertFalse(r.context["ver"])
        self.cerrada.minimo_respuestas = 9  # la demo tiene 8 por materia
        self.cerrada.save()
        r = self.entrar("direccion").get(f"/panel/evaluacion-docente/{self.cerrada.id}/")
        self.assertTrue(all(not m["visible"] for d in r.context["d"]["docentes"] for m in d["materias"]))
        self.assertNotContains(r, "Excelente trato")

    def test_coordinador_que_tambien_es_docente_no_ve_lo_suyo(self):
        RolPersonal.objects.create(usuario=User.objects.get(username="mtra.lopez"), rol="coordinacion")
        r = self.entrar("mtra.lopez").get(f"/panel/evaluacion-docente/{self.cerrada.id}/")
        self.assertNotIn("Rosa López Cruz", [str(d["maestro"]) for d in r.context["d"]["docentes"]])
        self.assertIn("Pedro Reyes Santiago", [str(d["maestro"]) for d in r.context["d"]["docentes"]])


# ====================================================================== prórrogas, horario, inventario, tutorías
from datetime import time as _time  # noqa: E402

from .models import Aula, Bien, ClaseHorario, Prorroga, SesionTutoria, Tutoria  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PruebasGestionEscolar(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=_io.StringIO())

    def setUp(self):
        cache.clear()
        mail.outbox = []

    def entrar(self, u):
        c = Client()
        clave = ("alumno123" if u.isdigit() else "maestro123" if "." in u else "admin123" if u == "admin"
                 else "personal123")
        self.assertTrue(c.login(username=u, password=clave))
        return c

    def _contexto(self):
        p1 = Periodo.objects.get(ciclo__activo=True, orden=1)
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez", grupo__ciclo__activo=True).first()
        return p1, asig

    def _guardar(self, c, asig, p, alumno_id, valor, faltas=0):
        return c.post(f"/maestro/captura/{asig.id}/{p.id}/", {"alumno_id": [alumno_id], f"valor_{alumno_id}": valor,
                                                              f"faltas_{alumno_id}": faltas},
                      HTTP_X_REQUESTED_WITH="fetch")

    # ---------------- prórrogas
    def test_prorroga_completa(self):
        p1, asig = self._contexto()
        p1.captura_abierta = False
        p1.save()
        cal = Calificacion.objects.filter(asignacion=asig, periodo=p1).first()
        antes = cal.valor
        nuevo = "6" if antes != Decimal("6.0") else "7"
        d = self.entrar("mtra.lopez")
        self.assertEqual(self._guardar(d, asig, p1, cal.alumno_id, nuevo, cal.faltas).status_code, 403)
        with self.captureOnCommitCallbacks(execute=True):
            d.post("/maestro/prorrogas/", {"asignacion": asig.id, "periodo": p1.id,
                                           "motivo": "Error de captura en la calificación de un alumno"})
        pr = Prorroga.objects.get(asignacion=asig, periodo=p1)
        self.assertTrue(any("prórroga" in m.subject.lower() for m in mail.outbox))  # aviso a control escolar
        # coordinación no la puede aprobar; control escolar sí
        self.assertEqual(self.entrar("coordinacion").post("/panel/prorrogas/", {"prorroga": pr.id}).status_code, 403)
        vence = (timezone.localtime() + _td(days=3)).strftime("%Y-%m-%dT%H:%M")
        self.entrar("control").post("/panel/prorrogas/", {"prorroga": pr.id, "accion": "aprobar", "vence": vence})
        pr.refresh_from_db()
        self.assertTrue(pr.vigente)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            r = self._guardar(d, asig, p1, cal.alumno_id, nuevo, cal.faltas)
        self.assertEqual(r.json()["guardadas"], 1)
        cal.refresh_from_db()
        self.assertEqual(cal.valor, Decimal(nuevo))
        self.assertEqual(cal.version, 2)
        self.assertEqual(cal.estado, Calificacion.PUBLICADA)        # vuelve a pedir enterado
        self.assertEqual(cal.historial.count(), 2)                   # la versión anterior se conserva
        self.assertTrue(cal.historial.filter(valor=antes).exists())
        self.assertTrue(any("corregida" in m.subject.lower() for m in mail.outbox))
        # otro docente no aprovecha la prórroga ajena
        otra = Asignacion.objects.filter(maestro__usuario__username="mtro.reyes", grupo=asig.grupo).first()
        c2 = Calificacion.objects.filter(asignacion=otra, periodo=p1).first()
        self.assertEqual(self._guardar(self.entrar("mtro.reyes"), otra, p1, c2.alumno_id, "6").status_code, 403)

    def test_prorroga_no_toca_actas_cerradas_ni_revisiones(self):
        p1, asig = self._contexto()
        cals = list(Calificacion.objects.filter(asignacion=asig, periodo=p1)[:2])
        Calificacion.objects.filter(pk=cals[0].pk).update(estado=Calificacion.DEFINITIVA)
        Calificacion.objects.filter(pk=cals[1].pk).update(estado=Calificacion.EN_REVISION)
        Prorroga.objects.create(maestro=asig.maestro, asignacion=asig, periodo=p1, motivo="x" * 20,
                                estado=Prorroga.APROBADA, vence=timezone.now() + _td(days=1))
        d = self.entrar("mtra.lopez")
        for c in cals:
            r = self._guardar(d, asig, p1, c.alumno_id, "5", c.faltas)
            self.assertEqual(r.json()["guardadas"], 0)
            self.assertEqual(len(r.json()["errores"]), 1)

    def test_prorroga_vencida_no_sirve_y_tope_de_dias(self):
        p1, asig = self._contexto()
        p1.captura_abierta = False
        p1.save()
        Prorroga.objects.create(maestro=asig.maestro, asignacion=asig, periodo=p1, motivo="x" * 20,
                                estado=Prorroga.APROBADA, vence=timezone.now() - _td(minutes=1))
        cal = Calificacion.objects.filter(asignacion=asig, periodo=p1).first()
        self.assertEqual(self._guardar(self.entrar("mtra.lopez"), asig, p1, cal.alumno_id, "6").status_code, 403)
        pend = Prorroga.objects.filter(estado=Prorroga.SOLICITADA).first()  # la de la demo
        self.entrar("control").post("/panel/prorrogas/", {"prorroga": pend.id, "accion": "aprobar",
                                                          "vence": "2099-01-01T08:00"})
        pend.refresh_from_db()
        self.assertEqual(pend.estado, Prorroga.SOLICITADA)

    def test_prorroga_tambien_por_api_del_programa(self):
        p1, asig = self._contexto()
        p1.captura_abierta = False
        p1.save()
        Prorroga.objects.create(maestro=asig.maestro, asignacion=asig, periodo=p1, motivo="x" * 20,
                                estado=Prorroga.APROBADA, vence=timezone.now() + _td(days=1))
        t = self.client.post("/api/login", json.dumps({"usuario": "mtra.lopez", "contrasena": "maestro123"}),
                             content_type="application/json").json()["token"]
        datos = self.client.get(f"/api/calificaciones/{asig.id}/{p1.id}", HTTP_AUTHORIZATION=f"Token {t}").json()
        self.assertTrue(datos["captura_abierta"])
        self.assertFalse(any(a["bloqueada"] for a in datos["alumnos"] if a["estado"] == "PUBLICADA"))

    # ---------------- horario de clases
    def test_horario_detecta_empalmes(self):
        from . import horarios
        c = ClaseHorario.objects.filter(asignacion__grupo__ciclo__activo=True).select_related("asignacion").first()
        otra_del_grupo = Asignacion.objects.filter(grupo=c.asignacion.grupo).exclude(pk=c.asignacion_id).first()
        with self.assertRaises(horarios.ErrorHorario):  # mismo grupo a la misma hora
            horarios.agregar(otra_del_grupo, None, c.dia, c.inicio, c.fin)
        otro_grupo = Asignacion.objects.filter(grupo__ciclo__activo=True, maestro=c.asignacion.maestro) \
            .exclude(grupo=c.asignacion.grupo).first()
        with self.assertRaises(horarios.ErrorHorario):  # mismo docente en dos grupos
            horarios.agregar(otro_grupo, None, c.dia, c.inicio, c.fin)
        libre = horarios.agregar(otra_del_grupo, None, 5, _time(9, 0), _time(10, 0))  # sábado libre
        self.assertTrue(libre.pk)
        r = self.entrar("coordinacion").post("/panel/horario-clases/", {
            "asignacion": otra_del_grupo.id, "dia": [c.dia], "inicio": c.inicio.strftime("%H:%M"),
            "fin": c.fin.strftime("%H:%M")})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ClaseHorario.objects.filter(asignacion=otra_del_grupo, dia=c.dia, inicio=c.inicio).count(), 0)

    def test_alumno_y_docente_ven_su_horario(self):
        r = self.entrar("26001").get("/alumno/horario/")
        self.assertIsNotNone(r.context["tabla"])
        self.assertIsNotNone(r.context["tutor"])
        r = self.entrar("mtra.lopez").get("/maestro/horario/")
        self.assertIsNotNone(r.context["tabla"])
        clase = ClaseHorario.objects.first()
        self.assertEqual(self.entrar("direccion").post("/panel/horario-clases/", {"borrar": clase.pk}).status_code, 302)
        self.assertTrue(ClaseHorario.objects.filter(pk=clase.pk).exists())  # dirección solo consulta

    # ---------------- inventario
    def test_inventario_alta_traslado_y_baja(self):
        c = self.entrar("recursos")
        aula = Aula.objects.get(nombre="Biblioteca")
        c.post("/panel/inventario/nuevo/", {"numero_inventario": "inv-90001", "nombre": "Mesa de lectura",
                                            "categoria": "MOBILIARIO", "aula": aula.id, "costo": "$2,350.50"})
        b = Bien.objects.get(numero_inventario="INV-90001")
        self.assertEqual(b.costo, Decimal("2350.50"))
        c.post("/panel/inventario/nuevo/", {"numero_inventario": "INV-90001", "nombre": "Duplicado"})
        self.assertEqual(Bien.objects.filter(numero_inventario="INV-90001").count(), 1)
        otra = Aula.objects.get(nombre="Aula 3")
        c.post(f"/panel/inventario/{b.id}/", {"numero_inventario": b.numero_inventario, "nombre": b.nombre,
                                               "categoria": b.categoria, "aula": otra.id, "estado": "REGULAR"})
        tipos = list(b.movimientos.values_list("tipo", flat=True))
        self.assertIn("TRASLADO", tipos)
        self.assertIn("ESTADO", tipos)
        c.post(f"/panel/inventario/{b.id}/", {"accion": "baja", "motivo": "Se rompió una pata"})
        b.refresh_from_db()
        self.assertEqual(b.estado, Bien.BAJA)
        r = c.get("/panel/inventario/?exportar=1")
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        # dirección consulta pero no da de alta
        self.assertEqual(self.entrar("direccion").get("/panel/inventario/").status_code, 200)
        self.assertEqual(self.entrar("direccion").get("/panel/inventario/nuevo/").status_code, 403)

    # ---------------- tutorías
    def test_tutorias(self):
        coord = self.entrar("coordinacion")
        reyes = Maestro.objects.get(usuario__username="mtro.reyes")
        al = Alumno.objects.get(matricula="26001")
        coord.post("/panel/tutorias/", {"tutor": reyes.id, "alumnos": [al.id]})
        self.assertEqual(Tutoria.objects.get(alumno=al, ciclo__activo=True).tutor, reyes)
        d = self.entrar("mtro.reyes")
        d.post("/maestro/tutorias/", {"alumnos": [al.id], "fecha": timezone.localdate().isoformat(),
                                      "tema": "Hábitos de estudio", "acuerdos": "Leer 20 minutos diarios",
                                      "notas": "Comentó problemas en casa", "canalizacion": "PSICOPEDAGOGIA"})
        s = SesionTutoria.objects.get(tema="Hábitos de estudio")
        self.assertEqual(s.modalidad, SesionTutoria.INDIVIDUAL)
        # no puede registrar sesiones con alumnos que no son sus tutorados
        ajeno = Alumno.objects.exclude(tutorias__tutor=reyes).first()
        d.post("/maestro/tutorias/", {"alumnos": [ajeno.id], "fecha": timezone.localdate().isoformat(), "tema": "X"})
        self.assertFalse(SesionTutoria.objects.filter(tema="X").exists())
        # el alumno ve los acuerdos pero no las notas privadas; coordinación tampoco las ve
        r = self.entrar("26001").get("/alumno/horario/")
        self.assertContains(r, "Leer 20 minutos diarios")
        self.assertNotContains(r, "problemas en casa")
        self.assertNotContains(coord.get("/panel/tutorias/"), "problemas en casa")
        # y puede agendar cita con su tutor aunque no le dé clase
        from .citas import maestros_del_alumno
        self.assertTrue(maestros_del_alumno(al).filter(pk=reyes.id).exists())


# ====================================================================== matriz de acceso (todas las rutas × todos los roles)
from django.urls import URLPattern, URLResolver, get_resolver  # noqa: E402


def _rutas(resolver=None, prefijo=""):
    for p in (resolver or get_resolver()).url_patterns:
        if isinstance(p, URLResolver):
            yield from _rutas(p, prefijo + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefijo + str(p.pattern)


class PruebasMatrizAcceso(TestCase):
    """
    Entra con cada tipo de usuario a CADA página del sistema y comprueba que solo los roles
    autorizados la abren. Si alguien agrega una ruta nueva y no la registra aquí, esta prueba falla:
    así ninguna página nueva queda abierta por descuido.
    """
    USUARIOS = ["admin", "direccion", "control", "coordinacion", "recursos", "mtra.lopez", "26001", None]
    PERSONAL_TODO = {"admin", "direccion", "control", "coordinacion", "recursos"}
    TODOS = set(USUARIOS)
    CON_SESION = TODOS - {None}

    # ruta -> quién puede abrirla (los demás deben recibir 403, 404 o ir a iniciar sesión)
    PERMITIDOS = {
        "": TODOS, "entrar/": TODOS, "salud/": TODOS, "privacidad/": TODOS, "verificar/<uuid:folio>/": TODOS, "api/estado": TODOS,
        "cambiar-contrasena/": CON_SESION,
        "alumno/": {"26001"}, "alumno/calificaciones/": {"26001"}, "alumno/horario/": {"26001"},
        "alumno/historial/": {"26001"}, "alumno/tramites/": {"26001"}, "alumno/citas/": {"26001"},
        "alumno/citas/agendar/<int:maestro_id>/": {"26001"}, "alumno/evaluacion/": {"26001"},
        "alumno/boleta/": {"26001"}, "alumno/calificacion/<int:cal_id>/": {"26001"},
        "maestro/": {"admin", "mtra.lopez"},
        "maestro/captura/<int:asignacion_id>/<int:periodo_id>/": {"admin", "mtra.lopez"},
        "maestro/excel/": {"admin", "mtra.lopez"}, "maestro/excel/plantilla/<int:periodo_id>/": {"admin", "mtra.lopez"},
        "maestro/aclaraciones/": {"mtra.lopez"}, "maestro/aclaraciones/citar/": {"mtra.lopez"},
        "maestro/horario/": {"mtra.lopez"}, "maestro/prorrogas/": {"mtra.lopez"}, "maestro/tutorias/": {"mtra.lopez"},
        "panel/": PERSONAL_TODO,
        "panel/personal/": {"admin"},
        "panel/alumnos/": {"admin", "control"}, "panel/alumnos/<int:alumno_id>/": {"admin", "control"},
        "panel/importar-alumnos/": {"admin", "control"}, "panel/importar-alumnos/contrasenas/": {"admin", "control"},
        "panel/prorrogas/": {"admin", "control"}, "panel/tramites/": {"admin", "control"},
        "panel/tramites/<int:tramite_id>/documento/": {"admin", "control"},
        "panel/periodos/": {"admin", "control"}, "panel/dias-inhabiles/": {"admin", "control"},
        "panel/restablecer/": {"admin", "control"},
        "panel/maestros/": {"admin", "coordinacion"}, "panel/asignaciones/": {"admin", "coordinacion"},
        "panel/revisiones/": {"admin", "coordinacion"}, "panel/tutorias/": {"admin", "coordinacion"},
        "panel/evaluacion-docente/": {"admin", "direccion", "coordinacion"},
        "panel/evaluacion-docente/<int:evaluacion_id>/": {"admin", "direccion", "coordinacion"},
        "panel/evaluacion-docente/<int:evaluacion_id>/exportar/": {"admin", "direccion", "coordinacion"},
        "panel/horario-clases/": PERSONAL_TODO,
        "panel/aulas/": {"admin", "coordinacion", "recursos"},
        "panel/aulas/<int:aula_id>/resguardo/": {"admin", "direccion", "recursos"},
        "panel/inventario/": {"admin", "direccion", "recursos"},
        "panel/inventario/nuevo/": {"admin", "recursos"}, "panel/inventario/<int:bien_id>/": {"admin", "recursos"},
        "panel/avisos/": {"admin", "direccion", "control", "coordinacion"},
        "panel/bitacora/": {"admin", "direccion"},
        "panel/grupo/<int:grupo_id>/boletas/": {"admin", "direccion", "control"},
        "panel/grupo/<int:grupo_id>/exportar/": {"admin", "direccion", "control"},
        "panel/seguimiento/<int:periodo_id>/": {"admin", "direccion", "control", "coordinacion"},
        "panel/calificacion/<int:cal_id>/": {"admin", "direccion", "control", "coordinacion"},
        "panel/acta/cerrar/<int:asignacion_id>/<int:periodo_id>/": {"admin", "control"},
    }
    # Rutas que se prueban en otras clases porque necesitan un objeto creado por el flujo
    # (una revisión, un acta cerrada, una evaluación abierta) o solo aceptan POST / token del programa.
    PROBADAS_EN_OTRA_PARTE = {
        "salir/", "alumno/calificacion/<int:cal_id>/confirmar/",
        "alumno/evaluacion/<int:evaluacion_id>/<int:asignacion_id>/", "maestro/revision/<int:sol_id>/",
        "panel/escalada/<int:sol_id>/", "acta/<uuid:folio>/",
        "api/login", "api/logout", "api/mis-clases", "api/calificaciones/<int:asignacion_id>/<int:periodo_id>",
        "api/excel/plantilla/<int:periodo_id>", "api/excel/importar",
    }

    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=_io.StringIO())

    def _url(self, ruta):
        from .models import Aula, Bien, EvaluacionDocente
        al = Alumno.objects.get(matricula="26001")
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez", grupo__ciclo__activo=True).first()
        periodo = Periodo.objects.filter(ciclo=asig.grupo.ciclo).first()
        valores = {
            "<int:maestro_id>": asig.maestro_id, "<int:cal_id>": Calificacion.objects.filter(alumno=al).first().id,
            "<int:asignacion_id>": asig.id, "<int:periodo_id>": periodo.id, "<int:alumno_id>": al.id,
            "<int:tramite_id>": Tramite.objects.first().id, "<int:evaluacion_id>": EvaluacionDocente.objects.filter(cierra__lt=timezone.now()).first().id,
            "<int:aula_id>": Aula.objects.first().id, "<int:bien_id>": Bien.objects.first().id,
            "<int:grupo_id>": asig.grupo_id, "<uuid:folio>": "00000000-0000-0000-0000-000000000000",
        }
        url = "/" + ruta
        for k, v in valores.items():
            url = url.replace(k, str(v))
        return url

    def test_toda_ruta_tiene_permisos_definidos(self):
        sin_definir = [r for r in _rutas() if not r.startswith("administracion/")
                       and r not in self.PERMITIDOS and r not in self.PROBADAS_EN_OTRA_PARTE]
        self.assertEqual(sin_definir, [], "Rutas nuevas sin permisos en PruebasMatrizAcceso.PERMITIDOS")

    def test_cada_usuario_solo_abre_lo_suyo(self):
        from django.contrib.auth import get_user_model
        entrar = "/entrar/"
        fallas = []
        for u in self.USUARIOS:
            c = Client()
            if u:
                c.force_login(get_user_model().objects.get(username=u))
            for ruta, permitidos in self.PERMITIDOS.items():
                r = c.get(self._url(ruta))
                al_login = r.status_code == 302 and r["Location"].startswith(entrar)
                if u in permitidos:
                    if r.status_code not in (200, 302) or (al_login and ruta != "salir/"):
                        fallas.append(f"{u} debería abrir /{ruta} y recibió {r.status_code}")
                elif r.status_code == 200 or (r.status_code == 302 and not al_login and ruta != ""):
                    fallas.append(f"{u} NO debería abrir /{ruta} y recibió {r.status_code}")
        self.assertEqual(fallas, [])

    def test_administracion_tecnica_solo_admin_general(self):
        from django.contrib.auth import get_user_model
        for u in self.USUARIOS:
            c = Client()
            if u:
                c.force_login(get_user_model().objects.get(username=u))
            r = c.get("/administracion/core/calificacion/")
            self.assertEqual(r.status_code == 200, u == "admin", u)


# ====================================================================== correcciones de la revisión del 19-dic-2026
class PruebasCorrecciones(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=_io.StringIO())

    def setUp(self):
        cache.clear()

    def _token(self):
        r = self.client.post("/api/login", json.dumps({"usuario": "mtra.lopez", "contrasena": "maestro123"}),
                             content_type="application/json")
        return r.json()["token"]

    def _enviar(self, t, asig, per, alumno, valor, capturado_en=None):
        datos = {"calificaciones": [{"alumno_id": alumno.id, "valor": valor}]}
        if capturado_en is not None:
            datos["capturado_en"] = capturado_en
        return self.client.post(f"/api/calificaciones/{asig.id}/{per.id}", json.dumps(datos),
                                content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}").json()

    def test_captura_sin_internet_no_pisa_un_cambio_posterior(self):
        t = self._token()
        asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez", grupo__ciclo__activo=True).first()
        per = Periodo.objects.get(ciclo__activo=True, orden=2)
        alumno = asig.grupo.alumnos.first()
        hace_una_hora = (timezone.now() - timedelta(hours=1)).timestamp()
        # la PC guardó 7.0 sin internet hace una hora; mientras, desde la web se capturó 9.0
        self.assertEqual(self._enviar(t, asig, per, alumno, "9.0")["guardadas"], 1)
        r = self._enviar(t, asig, per, alumno, "7.0", capturado_en=hace_una_hora)
        self.assertEqual(r["guardadas"], 0)
        self.assertTrue(r["errores"][0]["conflicto"])
        self.assertEqual(Calificacion.objects.get(alumno=alumno, asignacion=asig, periodo=per).valor, Decimal("9.0"))
        # una captura sin internet MÁS NUEVA que el último cambio sí se guarda
        r = self._enviar(t, asig, per, alumno, "8.0", capturado_en=timezone.now().timestamp() + 5)
        self.assertEqual(r["guardadas"], 1)
        # y una fecha basura se rechaza con mensaje, no con error 500
        r = self.client.post(f"/api/calificaciones/{asig.id}/{per.id}",
                             json.dumps({"calificaciones": [], "capturado_en": "ayer"}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.status_code, 400)

    def test_boletas_del_grupo_iguales_a_las_individuales(self):
        from .servicios import boleta, boletas_de_grupo
        grupo = Asignacion.objects.filter(grupo__ciclo__activo=True).first().grupo
        alumnos = list(Alumno.objects.filter(grupo=grupo, activo=True))
        for solo in (True, False):
            for a, b in boletas_de_grupo(grupo, alumnos, solo_publicadas=solo):
                self.assertEqual(b, boleta(a, solo_publicadas=solo))

    def test_boletas_del_grupo_con_pocas_consultas(self):
        c = Client()
        c.force_login(User.objects.get(username="control"))
        grupo = Asignacion.objects.filter(grupo__ciclo__activo=True).first().grupo
        c.get(f"/panel/grupo/{grupo.id}/boletas/")
        with self.assertNumQueries(11):
            self.assertEqual(c.get(f"/panel/grupo/{grupo.id}/boletas/").status_code, 200)

    def test_excel_bomba_zip_se_rechaza(self):
        import zipfile
        from . import excel
        b = _io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/worksheets/sheet1.xml", b"0" * (60 * 1024 * 1024))  # 60 MB que comprimen a ~60 KB
        self.assertLess(len(b.getvalue()), excel.TAMANO_MAXIMO)
        with self.assertRaisesMessage(excel.ErrorExcel, "demasiado grande"):
            excel._abrir(b.getvalue())

    def test_parametros_basura_no_dan_error_500(self):
        c = Client(raise_request_exception=False)
        c.force_login(User.objects.get(username="mtra.lopez"))
        per = Periodo.objects.filter(ciclo__activo=True).first()
        for url in ("/maestro/excel/?asignacion=abc&periodo=xyz", f"/maestro/excel/plantilla/{per.id}/?asignacion=abc"):
            self.assertLess(c.get(url).status_code, 500, url)
        r = self.client.get(f"/api/excel/plantilla/{per.id}?asignacion=abc", HTTP_AUTHORIZATION=f"Token {self._token()}")
        self.assertEqual(r.status_code, 404)
        c.force_login(User.objects.get(username="recursos"))
        self.assertEqual(c.get("/panel/inventario/?aula=abc").status_code, 200)
        c.force_login(User.objects.get(username="26001"))
        maestro = Maestro.objects.filter(asignaciones__grupo__alumnos__matricula="26001").first()
        self.assertLess(c.get(f"/alumno/citas/agendar/{maestro.id}/?cal=abc").status_code, 500)

    def test_salud(self):
        r = Client().get("/salud/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"ok": True})

    def test_errores_quedan_en_el_registro(self):
        import logging
        from django.conf import settings as conf
        handlers = {h.__class__.__name__ for h in logging.getLogger("django.request").handlers}
        self.assertIn("RotatingFileHandler", handlers)
        self.assertTrue(Path(conf.LOGS_DIR).is_dir())


# ====================================================================== contraseñas
from unittest import mock  # noqa: E402

from django.urls import reverse  # noqa: E402

from . import servicios  # noqa: E402
from .models import Grupo  # noqa: E402


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class PruebasFallasAltas(TestCase):
    """Fallas de prioridad alta de la auditoría del 22 de diciembre de 2026."""

    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0, stdout=__import__("io").StringIO())

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache
        cache.clear()
        self.control = get_user_model().objects.get(username="control")
        self.client.force_login(self.control)
        self.asig = Asignacion.objects.filter(maestro__usuario__username="mtra.lopez",
                                              grupo__ciclo__activo=True).first()
        self.per = Periodo.objects.get(ciclo__activo=True, orden=1)
        self.cals = Calificacion.objects.filter(asignacion=self.asig, periodo=self.per)
        self.otro = Grupo.objects.filter(ciclo__activo=True).exclude(pk=self.asig.grupo_id).first()

    # ---------------------------------------------------------------- actas

    def fila_seguimiento(self):
        r = self.client.get(reverse("seguimiento", args=[self.per.id]))
        return next(f for f in r.context["filas"] if f["asig"].id == self.asig.id)

    def test_acta_no_se_cierra_si_falta_quien_cambio_de_grupo(self):
        self.cals.update(estado=Calificacion.ENTERADO)
        cal = self.cals.first()
        Calificacion.objects.filter(pk=cal.pk).update(estado=Calificacion.EN_REVISION)
        Alumno.objects.filter(pk=cal.alumno_id).update(grupo=self.otro)
        lista, pendientes = flujo.estado_acta(self.asig, self.per)
        self.assertFalse(lista)
        self.assertIn("ya no está en el grupo", pendientes[0])
        fila = self.fila_seguimiento()
        self.assertEqual((fila["lista"], fila["pendientes"]), (False, 1))
        with self.assertRaises(flujo.ErrorFlujo):
            flujo.cerrar_acta(self.asig, self.per, self.control)
        cal.refresh_from_db()
        self.assertEqual(cal.estado, Calificacion.EN_REVISION)
        Calificacion.objects.filter(pk=cal.pk).update(estado=Calificacion.ENTERADO)
        self.assertTrue(self.fila_seguimiento()["lista"])
        flujo.cerrar_acta(self.asig, self.per, self.control)
        self.assertEqual(self.cals.exclude(estado=Calificacion.DEFINITIVA).count(), 0)

    def test_acta_no_se_cierra_con_el_grupo_vacio(self):
        self.cals.update(estado=Calificacion.PUBLICADA)
        Alumno.objects.filter(grupo=self.asig.grupo).update(grupo=self.otro)
        self.assertEqual(len(flujo.estado_acta(self.asig, self.per)[1]), self.cals.count())
        self.assertFalse(self.fila_seguimiento()["lista"])
        self.cals.update(periodo=Periodo.objects.get(ciclo__activo=True, orden=3))
        self.assertFalse(flujo.estado_acta(self.asig, self.per)[0])
        self.assertFalse(self.fila_seguimiento()["lista"])

    # ---------------------------------------------------------------- boleta

    def test_boleta_y_kardex_conservan_calificaciones_al_cambiar_de_grupo(self):
        alumno = self.cals.first().alumno
        antes = servicios.boleta(alumno)
        alumno.grupo = self.otro
        alumno.save()
        despues = servicios.boleta(alumno)
        self.assertIsNotNone(antes["promedio_general"])
        self.assertEqual(despues["promedio_general"], antes["promedio_general"])
        nombres = [m["materia"] for m in despues["materias"]]
        self.assertEqual(len(nombres), len(set(nombres)))
        self.assertEqual(servicios.boletas_de_grupo(self.otro, [alumno])[0][1]["promedio_general"],
                         antes["promedio_general"])

        # misma materia calificada en los dos grupos: un renglón y manda el grupo actual
        nueva, _ = Asignacion.objects.get_or_create(grupo=self.otro, materia=self.asig.materia,
                                                    defaults={"maestro": self.asig.maestro})
        Calificacion.objects.update_or_create(alumno=alumno, asignacion=nueva, periodo=self.per,
                                              defaults={"valor": Decimal("5.5"), "estado": Calificacion.PUBLICADA})
        m = [m for m in servicios.boleta(alumno)["materias"] if m["materia"] == self.asig.materia.nombre]
        self.assertEqual(len(m), 1)
        self.assertEqual(m[0]["promedio"], Decimal("5.5"))
        from .views_alumno import kardex
        materias = [f for f in kardex(alumno)["ciclos"][0]["filas"] if f["materia"] == self.asig.materia]
        self.assertEqual(len(materias), 1)
        self.assertEqual(materias[0]["promedio"], Decimal("5.5"))

    # ---------------------------------------------------------------- correo

    def publicar(self):
        Calificacion.objects.filter(periodo=self.per).update(estado=Calificacion.CAPTURADA, notificada_en=None)
        with self.captureOnCommitCallbacks(execute=True):
            return flujo.publicar_periodo(self.per, None)

    def notificadas(self):
        return Calificacion.objects.filter(periodo=self.per, notificada_en__isnull=False).count()

    def test_correo_caido_queda_registrado_y_se_reintenta(self):
        with mock.patch("core.flujo.send_mail", side_effect=OSError("caído")) as envio, \
                self.assertLogs("core", "ERROR") as registro:
            publicadas = self.publicar()
        self.assertEqual(envio.call_count, flujo.FALLOS_SEGUIDOS_MAXIMOS)  # no insiste con cientos
        self.assertEqual(self.notificadas(), 0)
        self.assertNotIn("26001@", "".join(registro.output))
        url = reverse("seguimiento", args=[self.per.id])
        self.assertContains(self.client.get(url), "sin avisar")
        mail.outbox.clear()
        self.client.post(url, {"reenviar_avisos": "1"})
        self.assertEqual(self.notificadas(), publicadas)
        enviados = len(mail.outbox)
        self.assertGreater(enviados, 0)
        self.client.post(url, {"reenviar_avisos": "1"})
        self.assertEqual(len(mail.outbox), enviados)  # a nadie se le escribe dos veces
        self.assertNotContains(self.client.get(url), "sin avisar")

    def test_direccion_rechazada_no_detiene_a_los_demas(self):
        import smtplib
        real, vistos = flujo.send_mail, []

        def envio(asunto, cuerpo, de, para, **k):
            vistos.append(para[0])
            if len(vistos) <= 5:
                raise smtplib.SMTPRecipientsRefused({para[0]: (550, b"no existe")})
            return real(asunto, cuerpo, de, para, **k)
        with mock.patch("core.flujo.send_mail", side_effect=envio), self.assertLogs("core", "ERROR"):
            self.publicar()
        self.assertEqual(flujo.resumen_avisos(self.per)["sin_avisar"], 5)

    def test_aviso_tardio_conserva_el_plazo_completo(self):
        with mock.patch("core.flujo.send_mail", side_effect=OSError), self.assertLogs("core", "ERROR"):
            self.publicar()
        hace = timezone.now() - timedelta(days=30)
        Calificacion.objects.filter(periodo=self.per).update(publicada_en=hace, vence_en=hace + timedelta(days=5))
        flujo.enviar_avisos(self.per)
        self.assertFalse(Calificacion.objects.filter(periodo=self.per, notificada_en__isnull=False,
                                                     vence_en__lte=timezone.now()).exists())

    @override_settings(EMAIL_BACKEND="core.correo_consola.CorreoConsola")
    def test_sin_servidor_de_correo_nadie_queda_como_notificado(self):
        with mock.patch("sys.stdout", __import__("io").StringIO()):
            self.publicar()
        self.assertEqual(self.notificadas(), 0)
        self.assertContains(self.client.get(reverse("seguimiento", args=[self.per.id])), "no está configurado")

    def test_solo_control_escolar_reenvia_avisos(self):
        with mock.patch("core.flujo.send_mail", side_effect=OSError), self.assertLogs("core", "ERROR"):
            self.publicar()
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.get(username="direccion"))
        url = reverse("seguimiento", args=[self.per.id])
        self.assertNotContains(self.client.get(url), "Enviar los avisos que faltan")
        self.client.post(url, {"reenviar_avisos": "1"})
        self.assertEqual(self.notificadas(), 0)

    # ---------------------------------------------------------------- Excel

    def leer_excel(self, preparar):
        import io

        from openpyxl import Workbook

        from . import excel
        libro = Workbook()
        hoja = libro.active
        hoja.append(["Matrícula", "Calificación"])
        hoja.append([self.asig.grupo.alumnos.first().matricula, 9])
        preparar(libro, hoja)
        archivo = io.BytesIO()
        libro.save(archivo)
        return excel.leer(self.asig.maestro.usuario, archivo.getvalue(), asignacion=self.asig,
                          periodo=Periodo.objects.get(ciclo__activo=True, orden=2))

    def test_excel_con_celda_lejana_no_traba_el_servidor(self):
        import time

        def preparar(libro, hoja):
            hoja.cell(row=1048576, column=16384, value=" ")
        inicio = time.process_time()
        r = self.leer_excel(preparar)
        self.assertLess(time.process_time() - inicio, 5)  # antes: minutos
        self.assertEqual([str(x["valor"]) for x in r[0]["renglones"] if x["valor"] not in ("", None)][:1], ["9.0"])

    def test_excel_lee_una_vez_cada_materia_aunque_se_repita(self):
        per = Periodo.objects.get(ciclo__activo=True, orden=2)

        def preparar(libro, hoja):
            oculta = libro.create_sheet("_sistema")
            oculta.append(["hoja", "asignacion", "periodo"])
            for _ in range(1000):
                oculta.append([hoja.title, self.asig.id, per.id])
        self.assertEqual(len(self.leer_excel(preparar)), 1)

    # ---------------------------------------------------------------- cuentas de alumnos

    def test_cambio_de_datos_deja_antes_y_despues_y_avisa_al_correo_anterior(self):
        alumno = self.cals.first().alumno
        u = alumno.usuario
        u.email = "anterior@upn.mx"
        u.save()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("gestion_ficha_alumno", args=[alumno.id]), {
                "accion": "datos", "nombre": u.first_name, "apellidos": u.last_name, "correo": "nuevo@otro.mx",
                "curp": "CURPDEPRUEBA000000"})
        e = BitacoraEvento.objects.filter(accion="alumno_datos").latest("id")
        self.assertEqual(e.datos["correo"], {"antes": "anterior@upn.mx", "ahora": "nuevo@otro.mx"})
        self.assertEqual(e.datos["curp"], "modificado")
        self.assertNotIn("nombre", e.datos)
        self.assertEqual([m.to for m in mail.outbox], [["anterior@upn.mx"]])
        self.assertNotIn("nuevo@otro.mx", mail.outbox[0].body)
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.get(username="direccion"))
        self.assertContains(self.client.get(reverse("gestion_bitacora")), "anterior@upn.mx → nuevo@otro.mx")

    def test_importar_alumnos_tambien_registra_y_avisa(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        alumno = self.cals.first().alumno
        u, g = alumno.usuario, alumno.grupo
        u.email = "anterior@upn.mx"
        u.save()
        mail.outbox.clear()
        csv = (f"matricula,nombre,apellidos,grado,grupo,correo\n"
               f"{alumno.matricula},{u.first_name},{u.last_name},{g.grado},{g.letra},nuevo@otro.mx\n")
        for _ in range(2):  # la segunda vez no cambia nada: no hay evento ni aviso
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("importar_alumnos"), {"archivo": SimpleUploadedFile("a.csv", csv.encode())})
        eventos = BitacoraEvento.objects.filter(accion="alumno_datos", objeto=f"alumno:{alumno.matricula}")
        self.assertEqual([e.datos for e in eventos], [{"correo": {"antes": "anterior@upn.mx", "ahora": "nuevo@otro.mx"}}])
        self.assertEqual([m.to for m in mail.outbox], [["anterior@upn.mx"]])


class PruebasContrasenas(TestCase):
    def test_nuevas_con_argon2id_ligero(self):
        from django.contrib.auth.hashers import make_password
        cifrada = make_password("una-contraseña-larga")
        self.assertTrue(cifrada.startswith("argon2$argon2id$v=19$m=19456,t=2,p=1$"))

    def test_las_viejas_siguen_sirviendo_y_se_convierten(self):
        from django.contrib.auth import authenticate
        from django.contrib.auth.hashers import PBKDF2PasswordHasher
        from django.contrib.auth import get_user_model
        u = get_user_model().objects.create_user("antiguo")
        u.password = PBKDF2PasswordHasher().encode("clave-de-antes-123", "salbaseparaprueba")
        u.save()
        self.assertIsNotNone(authenticate(username="antiguo", password="clave-de-antes-123"))
        u.refresh_from_db()
        self.assertTrue(u.password.startswith("argon2$"))
        self.assertIsNotNone(authenticate(username="antiguo", password="clave-de-antes-123"))
        self.assertIsNone(authenticate(username="antiguo", password="otra"))


# ---------------------------------------------------------------------------
#  Archivos de la interfaz (paso 2, «más ligero»): que no falte nada al recortar
# ---------------------------------------------------------------------------
class PruebasArchivosInterfaz(TestCase):
    CORE = Path(__file__).resolve().parent

    def _textos(self, *patrones):
        for patron in patrones:
            for archivo in self.CORE.rglob(patron):
                if "static" in archivo.parts or "migrations" in archivo.parts:
                    continue
                yield archivo, archivo.read_text(encoding="utf-8")

    def test_iconos_usados_existen(self):
        """Cada «bi-nombre» de las plantillas o el Python está en el CSS recortado
        (si falla: cd frontend && python iconos.py && npm run css)."""
        css = (self.CORE / "static/core/css/app.css").read_text(encoding="utf-8")
        js = (self.CORE / "static/core/js/app.js").read_text(encoding="utf-8")
        faltan = set()
        textos = list(self._textos("*.html", "*.py")) + [(Path("app.js"), js)]
        for archivo, texto in textos:
            if archivo.name == "tests.py":
                continue
            for nombre in re.findall(r"\bbi-([a-z0-9]+(?:-[a-z0-9]+)*)", texto):
                if f".bi-{nombre}::before" not in css and f".bi-{nombre}:before" not in css:
                    faltan.add(f"bi-{nombre} ({archivo.name})")
        self.assertFalse(faltan, f"Íconos sin recortar: {sorted(faltan)}")

    def test_archivos_estaticos_existen(self):
        """Cada {% static '...' %} de las plantillas existe (si no, la página da error 500 en producción)."""
        from django.contrib.staticfiles import finders
        faltan = []
        for archivo, texto in self._textos("*.html"):
            for ruta in re.findall(r"\{%\s*static\s+['\"]([^'\"]+)['\"]", texto):
                if not finders.find(ruta):
                    faltan.append(f"{ruta} ({archivo.name})")
        self.assertFalse(faltan, f"Archivos estáticos que no existen: {faltan}")

    def test_aviso_de_privacidad_publico_y_enlazado(self):
        r = Client().get("/privacidad/")
        self.assertContains(r, "Aviso de privacidad integral")
        self.assertContains(r, "ARCO")
        self.assertContains(Client().get("/entrar/"), 'href="/privacidad/"')
