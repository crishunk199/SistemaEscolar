import hashlib

from django.db import migrations


def a_huella(apps, schema_editor):
    """Los tokens ya emitidos pasan a guardarse como huella: el programa de escritorio sigue funcionando."""
    TokenAPI = apps.get_model("core", "TokenAPI")
    for t in TokenAPI.objects.all():
        t.llave = hashlib.sha256(t.llave.encode("utf-8")).hexdigest()
        t.save(update_fields=["llave"])


class Migration(migrations.Migration):
    dependencies = [("core", "0004_tokens_con_huella")]
    operations = [migrations.RunPython(a_huella, migrations.RunPython.noop)]
