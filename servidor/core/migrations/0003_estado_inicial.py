from django.db import migrations


def marcar_publicadas(apps, schema_editor):
    """Las calificaciones de periodos ya publicados quedan esperando el enterado del alumno."""
    Calificacion = apps.get_model("core", "Calificacion")
    from django.utils import timezone
    Calificacion.objects.filter(periodo__publicado=True).update(estado="PUBLICADA", publicada_en=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("core", "0002_enterado_y_revision")]
    operations = [migrations.RunPython(marcar_publicadas, migrations.RunPython.noop)]
