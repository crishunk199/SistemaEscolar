import secrets
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .roles import ROLES


class CicloEscolar(models.Model):
    nombre = models.CharField(max_length=20, unique=True, help_text="Ej. 2026-2027")
    activo = models.BooleanField(default=False, help_text="Solo un ciclo debe estar activo")

    class Meta:
        verbose_name = "ciclo escolar"
        verbose_name_plural = "ciclos escolares"
        ordering = ["-nombre"]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.activo:
            CicloEscolar.objects.exclude(pk=self.pk).update(activo=False)

    @classmethod
    def actual(cls):
        return cls.objects.filter(activo=True).first()


class Periodo(models.Model):
    ciclo = models.ForeignKey(CicloEscolar, on_delete=models.CASCADE, related_name="periodos")
    nombre = models.CharField(max_length=40, help_text="Ej. Primer trimestre")
    orden = models.PositiveSmallIntegerField(default=1)
    captura_abierta = models.BooleanField(
        default=True, help_text="Si está cerrado, los maestros ya no pueden modificar calificaciones"
    )
    publicado = models.BooleanField(
        default=False, help_text="Si está publicado, los alumnos pueden ver estas calificaciones"
    )
    # --- Enterado del alumno y revisión
    dias_enterado = models.PositiveSmallIntegerField(
        "días hábiles para enterado o revisión", default=3,
        help_text="Plazo que tiene el alumno, desde la publicación, para dar su enterado o pedir revisión")
    dias_respuesta_docente = models.PositiveSmallIntegerField(
        "días hábiles para que el docente responda", default=3)
    permite_enterado_tacito = models.BooleanField(
        "permitir enterado tácito", default=False,
        help_text="Actívalo solo si el reglamento lo prevé: al vencer el plazo sin respuesta, y habiendo "
                  "notificado al alumno, la calificación queda como «enterado tácito»")

    class Meta:
        ordering = ["ciclo", "orden"]
        unique_together = [("ciclo", "orden")]

    def __str__(self):
        return f"{self.nombre} ({self.ciclo})"

    def save(self, *args, **kwargs):
        antes = Periodo.objects.filter(pk=self.pk).values_list("publicado", flat=True).first() if self.pk else False
        super().save(*args, **kwargs)
        if self.publicado and not antes:
            from .flujo import publicar_periodo  # al publicar arranca el plazo de enterado
            publicar_periodo(self, actor=None)


class Grupo(models.Model):
    ciclo = models.ForeignKey(CicloEscolar, on_delete=models.CASCADE, related_name="grupos")
    grado = models.PositiveSmallIntegerField()
    letra = models.CharField(max_length=3, default="A")
    turno = models.CharField(max_length=15, default="Matutino")

    class Meta:
        ordering = ["ciclo", "grado", "letra"]
        unique_together = [("ciclo", "grado", "letra", "turno")]

    def __str__(self):
        return f"{self.grado}° {self.letra}"


class Materia(models.Model):
    nombre = models.CharField(max_length=80)
    clave = models.CharField(max_length=15, blank=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Maestro(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="maestro")
    telefono = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["usuario__last_name", "usuario__first_name"]

    def __str__(self):
        return self.usuario.get_full_name() or self.usuario.username


class Alumno(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="alumno")
    matricula = models.CharField(max_length=20, unique=True)
    curp = models.CharField(max_length=18, blank=True)
    grupo = models.ForeignKey(Grupo, on_delete=models.SET_NULL, null=True, blank=True, related_name="alumnos")
    tutor = models.CharField("padre, madre o tutor", max_length=120, blank=True)
    telefono_tutor = models.CharField(max_length=20, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["usuario__last_name", "usuario__first_name"]

    def __str__(self):
        return self.nombre_completo

    @property
    def nombre_completo(self):
        u = self.usuario
        return f"{u.last_name} {u.first_name}".strip() or u.username


class Asignacion(models.Model):
    """Qué maestro imparte qué materia a qué grupo."""
    maestro = models.ForeignKey(Maestro, on_delete=models.CASCADE, related_name="asignaciones")
    materia = models.ForeignKey(Materia, on_delete=models.CASCADE, related_name="asignaciones")
    grupo = models.ForeignKey(Grupo, on_delete=models.CASCADE, related_name="asignaciones")

    class Meta:
        verbose_name = "asignación"
        verbose_name_plural = "asignaciones"
        unique_together = [("materia", "grupo")]
        ordering = ["grupo", "materia"]

    def __str__(self):
        return f"{self.materia} – {self.grupo} ({self.maestro})"


class Calificacion(models.Model):
    CAPTURADA = "CAPTURADA"
    PUBLICADA = "PUBLICADA"
    ENTERADO = "ENTERADO"
    ENTERADO_TACITO = "ENTERADO_TACITO"
    EN_REVISION = "EN_REVISION"
    ESCALADA = "ESCALADA"
    RESUELTA = "RESUELTA"
    DEFINITIVA = "DEFINITIVA"
    ESTADOS = [
        (CAPTURADA, "Capturada (no visible al alumno)"),
        (PUBLICADA, "Publicada, esperando enterado"),
        (ENTERADO, "Enterado del alumno"),
        (ENTERADO_TACITO, "Enterado tácito (venció el plazo)"),
        (EN_REVISION, "En revisión con el docente"),
        (ESCALADA, "Escalada a coordinación"),
        (RESUELTA, "Resuelta por coordinación"),
        (DEFINITIVA, "Definitiva (acta cerrada)"),
    ]
    # Estados que el docente ya no puede editar desde la captura normal
    BLOQUEADAS = {PUBLICADA, ENTERADO, ENTERADO_TACITO, EN_REVISION, ESCALADA, RESUELTA, DEFINITIVA}
    # Estados con los que se puede cerrar el acta
    LISTAS_PARA_CIERRE = {ENTERADO, ENTERADO_TACITO, RESUELTA, DEFINITIVA}

    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE, related_name="calificaciones")
    asignacion = models.ForeignKey(Asignacion, on_delete=models.CASCADE, related_name="calificaciones")
    periodo = models.ForeignKey(Periodo, on_delete=models.CASCADE, related_name="calificaciones")
    valor = models.DecimalField(
        max_digits=4, decimal_places=1,
        validators=[MinValueValidator(Decimal("5")), MaxValueValidator(Decimal("10"))],
    )
    faltas = models.PositiveSmallIntegerField(default=0)
    observaciones = models.CharField(max_length=250, blank=True)
    capturada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    actualizada = models.DateTimeField(auto_now=True)
    estado = models.CharField(max_length=20, choices=ESTADOS, default=CAPTURADA, db_index=True)
    version = models.PositiveSmallIntegerField(default=1)
    publicada_en = models.DateTimeField(null=True, blank=True)
    vence_en = models.DateTimeField("plazo del alumno vence", null=True, blank=True)
    vista_en = models.DateTimeField("el alumno la vio por primera vez", null=True, blank=True)
    notificada_en = models.DateTimeField("aviso por correo enviado", null=True, blank=True)

    class Meta:
        verbose_name = "calificación"
        verbose_name_plural = "calificaciones"
        unique_together = [("alumno", "asignacion", "periodo")]

    def __str__(self):
        return f"{self.alumno} · {self.asignacion.materia} · {self.periodo.nombre}: {self.valor}"


class HistorialCalificacion(models.Model):
    """Copia de cada versión de una calificación. Solo se agregan renglones; nunca se editan."""
    calificacion = models.ForeignKey(Calificacion, on_delete=models.PROTECT, related_name="historial")
    version = models.PositiveSmallIntegerField()
    valor = models.DecimalField(max_digits=4, decimal_places=1)
    faltas = models.PositiveSmallIntegerField(default=0)
    estado = models.CharField(max_length=20)
    motivo = models.CharField(max_length=250, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "historial de calificación"
        verbose_name_plural = "historial de calificaciones"
        ordering = ["calificacion", "-creado"]


class AcuseCalificacion(models.Model):
    """Evidencia de que el alumno vio su calificación y dio su enterado o pidió revisión."""
    EXPRESO, TACITO, REVISION, PRESENCIAL = "EXPRESO", "TACITO", "REVISION", "PRESENCIAL"
    TIPOS = [
        (EXPRESO, "Enterado expreso (portal + código al correo)"),
        (REVISION, "Solicitó revisión"),
        (TACITO, "Enterado tácito (venció el plazo)"),
        (PRESENCIAL, "Enterado presencial registrado por control escolar"),
    ]
    calificacion = models.ForeignKey(Calificacion, on_delete=models.PROTECT, related_name="acuses")
    version = models.PositiveSmallIntegerField()
    tipo = models.CharField(max_length=12, choices=TIPOS)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    texto_declaracion = models.TextField()
    contenido = models.JSONField(help_text="Exactamente lo que se le mostró al alumno")
    hash_contenido = models.CharField(max_length=64)
    metodo_auth = models.CharField(max_length=60)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "acuse de calificación"
        verbose_name_plural = "acuses de calificaciones"
        ordering = ["-creado"]


class SolicitudRevision(models.Model):
    ABIERTA, RATIFICADA, MODIFICADA, ESCALADA, RESUELTA = "ABIERTA", "RATIFICADA", "MODIFICADA", "ESCALADA", "RESUELTA"
    ESTADOS = [
        (ABIERTA, "Esperando respuesta del docente"),
        (RATIFICADA, "El docente ratificó la calificación"),
        (MODIFICADA, "El docente modificó la calificación"),
        (ESCALADA, "Escalada a coordinación / control escolar"),
        (RESUELTA, "Resuelta por coordinación"),
    ]
    calificacion = models.ForeignKey(Calificacion, on_delete=models.PROTECT, related_name="revisiones")
    version = models.PositiveSmallIntegerField()
    motivo = models.TextField()
    estado = models.CharField(max_length=12, choices=ESTADOS, default=ABIERTA)
    creada = models.DateTimeField(auto_now_add=True)
    vence_respuesta = models.DateTimeField(null=True, blank=True)
    respuesta = models.TextField(blank=True)
    respondida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="+")
    respondida_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "solicitud de revisión"
        verbose_name_plural = "solicitudes de revisión"
        ordering = ["-creada"]


class CodigoVerificacion(models.Model):
    """Código de 6 dígitos enviado al correo para confirmar un enterado o una solicitud."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    proposito = models.CharField(max_length=60)
    codigo_hash = models.CharField(max_length=64)
    creado = models.DateTimeField(auto_now_add=True)
    vence = models.DateTimeField()
    intentos = models.PositiveSmallIntegerField(default=0)
    usado = models.BooleanField(default=False)


class BitacoraEvento(models.Model):
    """Bitácora encadenada: cada evento guarda el hash del anterior; si alguien altera uno, la cadena se rompe."""
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    accion = models.CharField(max_length=60)
    objeto = models.CharField(max_length=120)
    datos = models.JSONField(default=dict)
    creado = models.DateTimeField()
    hash_prev = models.CharField(max_length=64)
    hash_actual = models.CharField(max_length=64, unique=True)

    class Meta:
        verbose_name = "evento de bitácora"
        verbose_name_plural = "bitácora"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.creado:%Y-%m-%d %H:%M} {self.accion} {self.objeto}"


class DiaInhabil(models.Model):
    fecha = models.DateField(unique=True)
    motivo = models.CharField(max_length=120)

    class Meta:
        verbose_name = "día inhábil"
        verbose_name_plural = "días inhábiles"
        ordering = ["fecha"]

    def __str__(self):
        return f"{self.fecha} – {self.motivo}"


class Acta(models.Model):
    """Acta de calificaciones de una materia-grupo en un periodo, cerrada con hash y folio verificable."""
    asignacion = models.ForeignKey(Asignacion, on_delete=models.PROTECT, related_name="actas")
    periodo = models.ForeignKey(Periodo, on_delete=models.PROTECT, related_name="actas")
    folio = models.UUIDField(unique=True, editable=False)
    contenido = models.JSONField()
    hash_contenido = models.CharField(max_length=64)
    cerrada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cerrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("asignacion", "periodo")]
        ordering = ["-cerrada_en"]

    def __str__(self):
        return f"Acta {self.asignacion.materia} {self.asignacion.grupo} · {self.periodo.nombre}"


class Aviso(models.Model):
    titulo = models.CharField(max_length=120)
    texto = models.TextField()
    publicado = models.DateTimeField(auto_now_add=True)
    visible = models.BooleanField(default=True)
    grupo = models.ForeignKey(
        Grupo, on_delete=models.CASCADE, null=True, blank=True,
        help_text="Déjalo vacío para que lo vea toda la escuela",
    )

    class Meta:
        ordering = ["-publicado"]

    def __str__(self):
        return self.titulo


class TokenAPI(models.Model):
    """Llave de acceso que usa el programa de escritorio de los maestros.
    En la base solo se guarda la huella SHA-256: si la base se filtra, las llaves no sirven."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tokens")
    llave = models.CharField("huella de la llave", max_length=64, unique=True, db_index=True)
    equipo = models.CharField(max_length=80, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    ultimo_uso = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "token del programa"
        verbose_name_plural = "tokens del programa"

    @staticmethod
    def huella(llave):
        import hashlib
        return hashlib.sha256(llave.encode("utf-8")).hexdigest()

    @classmethod
    def emitir(cls, usuario, equipo=""):
        """Crea un token y devuelve (token, llave_en_claro). La llave en claro solo existe en esta respuesta."""
        llave = secrets.token_hex(32)
        token = cls.objects.create(usuario=usuario, equipo=equipo, llave=cls.huella(llave))
        # máximo de sesiones abiertas por usuario: se cierran las más viejas
        from django.conf import settings as conf
        viejos = cls.objects.filter(usuario=usuario).order_by("-creado")[conf.TOKENS_MAXIMOS_POR_USUARIO:]
        cls.objects.filter(pk__in=[t.pk for t in viejos]).delete()
        return token, llave

    @classmethod
    def buscar(cls, llave):
        return cls.objects.select_related("usuario").filter(llave=cls.huella(llave)).first()

    def __str__(self):
        return f"{self.usuario} – {self.equipo or 'equipo'}"


# ====================================================================== roles del personal

class RolPersonal(models.Model):
    """Rol administrativo de una persona. Se pueden tener varios. El superusuario no necesita ninguno."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="roles_personal")
    rol = models.CharField(max_length=20, choices=ROLES)
    asignado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "rol del personal"
        verbose_name_plural = "roles del personal"
        unique_together = [("usuario", "rol")]

    def __str__(self):
        return f"{self.usuario} · {self.get_rol_display()}"


# ====================================================================== horario de atención y citas

class HorarioAtencion(models.Model):
    """Bloque semanal en el que el docente atiende aclaraciones y asesorías."""
    DIAS = [(0, "Lunes"), (1, "Martes"), (2, "Miércoles"), (3, "Jueves"), (4, "Viernes"), (5, "Sábado")]
    maestro = models.ForeignKey(Maestro, on_delete=models.CASCADE, related_name="horarios")
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    inicio = models.TimeField()
    fin = models.TimeField()
    minutos = models.PositiveSmallIntegerField("duración de cada cita (min)", default=20,
                                               validators=[MinValueValidator(10), MaxValueValidator(120)])
    lugar = models.CharField(max_length=120, default="Cubículo de docentes")
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "horario de atención"
        verbose_name_plural = "horarios de atención"
        ordering = ["maestro", "dia", "inicio"]

    def __str__(self):
        return f"{self.get_dia_display()} {self.inicio:%H:%M}-{self.fin:%H:%M} · {self.lugar}"


class Cita(models.Model):
    SOLICITADA, CONFIRMADA, ATENDIDA, NO_ASISTIO, CANCELADA = (
        "SOLICITADA", "CONFIRMADA", "ATENDIDA", "NO_ASISTIO", "CANCELADA")
    ESTADOS = [
        (SOLICITADA, "Solicitada, espera confirmación"),
        (CONFIRMADA, "Confirmada"),
        (ATENDIDA, "Atendida"),
        (NO_ASISTIO, "El alumno no asistió"),
        (CANCELADA, "Cancelada"),
    ]
    ACTIVAS = (SOLICITADA, CONFIRMADA)
    ACLARACION, ASESORIA, OTRO = "ACLARACION", "ASESORIA", "OTRO"
    TIPOS = [(ACLARACION, "Aclaración de calificación"), (ASESORIA, "Asesoría académica"), (OTRO, "Otro asunto")]

    maestro = models.ForeignKey(Maestro, on_delete=models.CASCADE, related_name="citas")
    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE, related_name="citas")
    tipo = models.CharField(max_length=12, choices=TIPOS, default=ACLARACION)
    inicio = models.DateTimeField(db_index=True)
    fin = models.DateTimeField()
    lugar = models.CharField(max_length=120)
    motivo = models.TextField()
    calificacion = models.ForeignKey(Calificacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="citas")
    revision = models.ForeignKey(SolicitudRevision, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="citas")
    estado = models.CharField(max_length=12, choices=ESTADOS, default=SOLICITADA, db_index=True)
    citada_por_docente = models.BooleanField(default=False)
    nota = models.TextField("nota del docente", blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["inicio"]
        constraints = [
            # dos citas activas no pueden ocupar el mismo horario del mismo docente
            models.UniqueConstraint(fields=["maestro", "inicio"], condition=models.Q(estado__in=["SOLICITADA", "CONFIRMADA"]),
                                    name="cita_unica_por_horario"),
        ]

    def __str__(self):
        return f"Cita {self.alumno} con {self.maestro} · {self.inicio:%d/%m %H:%M}"

    @property
    def activa(self):
        return self.estado in self.ACTIVAS


# ====================================================================== trámites escolares

class Tramite(models.Model):
    TIPOS = [
        ("CONSTANCIA_ESTUDIOS", "Constancia de estudios"),
        ("CONSTANCIA_CALIFICACIONES", "Constancia con calificaciones"),
        ("KARDEX", "Historial académico (kárdex) sellado"),
        ("CREDENCIAL", "Reposición de credencial"),
        ("CORRECCION_DATOS", "Corrección de datos personales"),
        ("BAJA_TEMPORAL", "Baja temporal"),
        ("OTRO", "Otro trámite"),
    ]
    # tipos que el sistema puede imprimir ya llenos
    IMPRIMIBLES = {"CONSTANCIA_ESTUDIOS", "CONSTANCIA_CALIFICACIONES", "KARDEX"}
    RECIBIDO, EN_PROCESO, LISTO, ENTREGADO, RECHAZADO = "RECIBIDO", "EN_PROCESO", "LISTO", "ENTREGADO", "RECHAZADO"
    ESTADOS = [
        (RECIBIDO, "Recibido"),
        (EN_PROCESO, "En proceso"),
        (LISTO, "Listo para recoger"),
        (ENTREGADO, "Entregado"),
        (RECHAZADO, "No procede"),
    ]
    ABIERTOS = (RECIBIDO, EN_PROCESO, LISTO)

    folio = models.CharField(max_length=20, unique=True, editable=False)
    alumno = models.ForeignKey(Alumno, on_delete=models.PROTECT, related_name="tramites")
    tipo = models.CharField(max_length=30, choices=TIPOS)
    detalle = models.TextField("para qué lo necesita / detalles", blank=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default=RECIBIDO, db_index=True)
    respuesta = models.TextField("indicaciones para el alumno", blank=True)
    atendido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "trámite"
        verbose_name_plural = "trámites"
        ordering = ["-creado"]

    def __str__(self):
        return f"{self.folio} · {self.get_tipo_display()} · {self.alumno}"

    def save(self, *args, **kwargs):
        if not self.folio:
            from django.utils import timezone
            self.folio = f"T{timezone.now():%y}-{secrets.token_hex(3).upper()}"
        super().save(*args, **kwargs)


# ====================================================================== evaluación docente (anónima)

class EvaluacionDocente(models.Model):
    """Periodo de evaluación (normalmente al final de cada semestre) en el que los alumnos evalúan a sus docentes."""
    nombre = models.CharField(max_length=120, help_text="Ej. Evaluación docente · semestre 2026-2")
    ciclo = models.ForeignKey(CicloEscolar, on_delete=models.PROTECT, related_name="evaluaciones")
    abre = models.DateTimeField()
    cierra = models.DateTimeField()
    preguntas = models.JSONField(help_text="Copia del cuestionario con el que se abrió (no cambia después)")
    minimo_respuestas = models.PositiveSmallIntegerField(
        "mínimo de respuestas para mostrar resultados", default=5,
        help_text="Con menos respuestas no se muestran resultados de esa materia: protege el anonimato en grupos chicos")
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "evaluación docente"
        verbose_name_plural = "evaluaciones docentes"
        ordering = ["-abre"]

    def __str__(self):
        return self.nombre

    @property
    def estado(self):
        from django.utils import timezone
        ahora = timezone.now()
        if ahora < self.abre:
            return "programada"
        return "abierta" if ahora <= self.cierra else "cerrada"


class ParticipacionEvaluacion(models.Model):
    """QUIÉN ya evaluó QUÉ materia. No guarda ninguna respuesta ni nada que permita ligarla con ella."""
    evaluacion = models.ForeignKey(EvaluacionDocente, on_delete=models.CASCADE, related_name="participaciones")
    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE, related_name="evaluaciones_hechas")
    asignacion = models.ForeignKey(Asignacion, on_delete=models.CASCADE, related_name="+")
    fecha = models.DateField(auto_now_add=True)  # solo el día: la hora exacta podría ayudar a adivinar

    class Meta:
        verbose_name = "participación en evaluación"
        verbose_name_plural = "participaciones en evaluación"
        unique_together = [("evaluacion", "alumno", "asignacion")]


class ResultadoEvaluacion(models.Model):
    """Respuestas ACUMULADAS de una materia-docente: solo contadores por pregunta, nunca una respuesta individual.
    Los comentarios y las huellas de los comprobantes se insertan en posición al azar."""
    evaluacion = models.ForeignKey(EvaluacionDocente, on_delete=models.CASCADE, related_name="resultados")
    asignacion = models.ForeignKey(Asignacion, on_delete=models.CASCADE, related_name="+")
    respuestas = models.PositiveIntegerField(default=0)
    conteos = models.JSONField(default=dict, help_text="{id_pregunta: [cuántos 1, 2, 3, 4, 5]}")
    comentarios = models.JSONField(default=list)
    huellas = models.JSONField(default=list, help_text="SHA-256 de los comprobantes entregados a los alumnos")

    class Meta:
        verbose_name = "resultado de evaluación"
        verbose_name_plural = "resultados de evaluación"
        unique_together = [("evaluacion", "asignacion")]


# ====================================================================== prórrogas para capturar o corregir

class Prorroga(models.Model):
    """El docente la pide para una materia-periodo; control escolar la aprueba hasta una fecha. Mientras está
    vigente puede capturar aunque la captura esté cerrada y corregir calificaciones ya publicadas
    (nueva versión, aviso al alumno y nuevo plazo de enterado). Nunca toca actas cerradas."""
    SOLICITADA, APROBADA, RECHAZADA, CANCELADA = "SOLICITADA", "APROBADA", "RECHAZADA", "CANCELADA"
    ESTADOS = [(SOLICITADA, "Solicitada"), (APROBADA, "Aprobada"), (RECHAZADA, "Rechazada"), (CANCELADA, "Cancelada")]
    maestro = models.ForeignKey(Maestro, on_delete=models.CASCADE, related_name="prorrogas")
    asignacion = models.ForeignKey(Asignacion, on_delete=models.CASCADE, related_name="prorrogas")
    periodo = models.ForeignKey(Periodo, on_delete=models.CASCADE, related_name="prorrogas")
    motivo = models.TextField()
    estado = models.CharField(max_length=12, choices=ESTADOS, default=SOLICITADA, db_index=True)
    vence = models.DateTimeField("vigente hasta", null=True, blank=True)
    respuesta = models.TextField(blank=True)
    resuelta_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")
    resuelta_en = models.DateTimeField(null=True, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "prórroga"
        verbose_name_plural = "prórrogas"
        ordering = ["-creada"]

    def __str__(self):
        return f"Prórroga {self.asignacion} · {self.periodo.nombre} ({self.get_estado_display()})"

    @property
    def vigente(self):
        from django.utils import timezone
        return self.estado == self.APROBADA and self.vence is not None and self.vence > timezone.now()


# ====================================================================== aulas y horario de clases

class Aula(models.Model):
    TIPOS = [("AULA", "Aula"), ("LABORATORIO", "Laboratorio"), ("COMPUTO", "Centro de cómputo"),
             ("AUDITORIO", "Auditorio / sala"), ("BIBLIOTECA", "Biblioteca"), ("OFICINA", "Oficina / cubículo"),
             ("BODEGA", "Bodega"), ("OTRO", "Otro espacio")]
    nombre = models.CharField(max_length=60, unique=True, help_text="Ej. Aula 3, Centro de cómputo")
    edificio = models.CharField(max_length=60, blank=True)
    tipo = models.CharField(max_length=12, choices=TIPOS, default="AULA")
    capacidad = models.PositiveSmallIntegerField(null=True, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "aula o espacio"
        verbose_name_plural = "aulas y espacios"
        ordering = ["edificio", "nombre"]

    def __str__(self):
        return f"{self.nombre}" + (f" ({self.edificio})" if self.edificio else "")


class ClaseHorario(models.Model):
    """Una sesión semanal de una materia de un grupo: día, hora y aula."""
    DIAS = [(0, "Lunes"), (1, "Martes"), (2, "Miércoles"), (3, "Jueves"), (4, "Viernes"), (5, "Sábado")]
    asignacion = models.ForeignKey(Asignacion, on_delete=models.CASCADE, related_name="clases_horario")
    aula = models.ForeignKey(Aula, on_delete=models.SET_NULL, null=True, blank=True, related_name="clases")
    dia = models.PositiveSmallIntegerField(choices=DIAS)
    inicio = models.TimeField()
    fin = models.TimeField()

    class Meta:
        verbose_name = "clase del horario"
        verbose_name_plural = "horario de clases"
        ordering = ["dia", "inicio"]

    def __str__(self):
        return f"{self.get_dia_display()} {self.inicio:%H:%M}-{self.fin:%H:%M} · {self.asignacion}"


# ====================================================================== mobiliario e inventario

class Bien(models.Model):
    CATEGORIAS = [("MOBILIARIO", "Mobiliario"), ("COMPUTO", "Equipo de cómputo"), ("AUDIOVISUAL", "Audiovisual"),
                  ("LABORATORIO", "Laboratorio"), ("DEPORTIVO", "Deportivo"), ("OFICINA", "Equipo de oficina"),
                  ("OTRO", "Otro")]
    BUENO, REGULAR, MALO, BAJA = "BUENO", "REGULAR", "MALO", "BAJA"
    ESTADOS = [(BUENO, "Bueno"), (REGULAR, "Regular"), (MALO, "Malo / requiere reparación"), (BAJA, "Dado de baja")]
    numero_inventario = models.CharField("número de inventario", max_length=40, unique=True)
    nombre = models.CharField(max_length=120, help_text="Ej. Silla con paleta, Proyector")
    categoria = models.CharField(max_length=12, choices=CATEGORIAS, default="MOBILIARIO")
    marca = models.CharField(max_length=60, blank=True)
    modelo = models.CharField(max_length=60, blank=True)
    serie = models.CharField("número de serie", max_length=80, blank=True)
    aula = models.ForeignKey(Aula, on_delete=models.SET_NULL, null=True, blank=True, related_name="bienes",
                             verbose_name="ubicación")
    responsable = models.CharField("resguardo a cargo de", max_length=120, blank=True)
    estado = models.CharField(max_length=8, choices=ESTADOS, default=BUENO, db_index=True)
    fecha_adquisicion = models.DateField(null=True, blank=True)
    costo = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notas = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "bien (mobiliario o equipo)"
        verbose_name_plural = "inventario"
        ordering = ["numero_inventario"]

    def __str__(self):
        return f"{self.numero_inventario} · {self.nombre}"


class MovimientoBien(models.Model):
    """Historial del bien: alta, traslado, cambio de estado, baja. Solo se agregan renglones."""
    bien = models.ForeignKey(Bien, on_delete=models.CASCADE, related_name="movimientos")
    tipo = models.CharField(max_length=12)
    detalle = models.CharField(max_length=250)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]


# ====================================================================== tutorías

class Tutoria(models.Model):
    """Qué docente es tutor de qué alumno en un ciclo."""
    tutor = models.ForeignKey(Maestro, on_delete=models.CASCADE, related_name="tutorados")
    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE, related_name="tutorias")
    ciclo = models.ForeignKey(CicloEscolar, on_delete=models.CASCADE, related_name="tutorias")
    asignada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "tutor asignado"
        verbose_name_plural = "tutores asignados"
        unique_together = [("alumno", "ciclo")]


class SesionTutoria(models.Model):
    INDIVIDUAL, GRUPAL = "INDIVIDUAL", "GRUPAL"
    MODALIDADES = [(INDIVIDUAL, "Individual"), (GRUPAL, "Grupal")]
    CANALIZACIONES = [("", "Sin canalización"), ("ASESORIA", "Asesoría académica"),
                      ("PSICOPEDAGOGIA", "Atención psicopedagógica"), ("SALUD", "Servicios de salud"),
                      ("BECAS", "Becas y apoyos"), ("SERVICIOS_ESCOLARES", "Servicios escolares"), ("OTRA", "Otra")]
    tutor = models.ForeignKey(Maestro, on_delete=models.CASCADE, related_name="sesiones_tutoria")
    ciclo = models.ForeignKey(CicloEscolar, on_delete=models.CASCADE, related_name="+")
    fecha = models.DateField()
    modalidad = models.CharField(max_length=10, choices=MODALIDADES, default=INDIVIDUAL)
    alumnos = models.ManyToManyField(Alumno, related_name="sesiones_tutoria")
    tema = models.CharField(max_length=160)
    acuerdos = models.TextField("acuerdos y compromisos (los ve el alumno)", blank=True)
    notas_privadas = models.TextField("notas privadas (solo el tutor)", blank=True)
    canalizacion = models.CharField(max_length=20, choices=CANALIZACIONES, blank=True)
    seguimiento = models.DateField("fecha de seguimiento", null=True, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "sesión de tutoría"
        verbose_name_plural = "sesiones de tutoría"
        ordering = ["-fecha", "-creada"]
