import secrets
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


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

    class Meta:
        ordering = ["ciclo", "orden"]
        unique_together = [("ciclo", "orden")]

    def __str__(self):
        return f"{self.nombre} ({self.ciclo})"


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

    class Meta:
        verbose_name = "calificación"
        verbose_name_plural = "calificaciones"
        unique_together = [("alumno", "asignacion", "periodo")]

    def __str__(self):
        return f"{self.alumno} · {self.asignacion.materia} · {self.periodo.nombre}: {self.valor}"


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
    """Llave de acceso que usa el programa de escritorio de los maestros."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tokens")
    llave = models.CharField(max_length=64, unique=True, db_index=True)
    equipo = models.CharField(max_length=80, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    ultimo_uso = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "token del programa"
        verbose_name_plural = "tokens del programa"

    def save(self, *args, **kwargs):
        if not self.llave:
            self.llave = secrets.token_hex(32)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.usuario} – {self.equipo or 'equipo'}"
