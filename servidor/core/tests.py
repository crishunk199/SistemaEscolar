import json

from django.core.management import call_command
from django.test import Client, TestCase

from .models import Asignacion, Calificacion, Periodo


class PruebasSistema(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("datos_demo", forzar=True, verbosity=0)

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


from datetime import timedelta  # noqa: E402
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
        call_command("datos_demo", forzar=True, verbosity=0)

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
        TokenAPI.objects.filter(llave=t).update(ultimo_uso=timezone.now() - timedelta(days=40))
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
