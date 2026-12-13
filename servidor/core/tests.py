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
        per = Periodo.objects.get(orden=2)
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
        per = Periodo.objects.get(orden=1)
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

    def test_respaldo(self):
        with tempfile.TemporaryDirectory() as d:
            call_command("respaldar", carpeta=d, verbosity=0, stdout=__import__("io").StringIO())
            self.assertEqual(len(list(Path(d).glob("escuela_*.sqlite3"))), 1)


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
        return Calificacion.objects.get(alumno__matricula=mat, asignacion__materia__nombre=materia, periodo__orden=1)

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
        User.objects.create_user("coord", password="Coordinacion#2026", is_staff=True)
        otra = User.objects.create_user("secre", password="Secretaria#2026", is_staff=True)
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
        r = self.client.post(f"/api/calificaciones/{asig.id}/2",
                             json.dumps({"calificaciones": [{"alumno_id": alumno.id, "valor": "8", "faltas": 99999}]}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Token {t}")
        self.assertEqual(r.json()["guardadas"], 0)

    # --- 4. DEBUG apagado por defecto ---
    def test_debug_apagado_fuera_de_runserver(self):
        self.assertFalse(settings.DEBUG)
