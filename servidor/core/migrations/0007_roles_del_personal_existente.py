"""Las cuentas de personal que existían (is_staff sin ser superusuario) conservan lo que podían hacer:
reciben los tres roles administrativos. El administrador general puede quitarles los que no necesiten."""
from django.db import migrations


def asignar(apps, schema_editor):
    User = apps.get_model("auth", "User")
    RolPersonal = apps.get_model("core", "RolPersonal")
    for u in User.objects.filter(is_staff=True, is_superuser=False):
        for rol in ("direccion", "control_escolar", "coordinacion"):
            RolPersonal.objects.get_or_create(usuario=u, rol=rol)
        u.is_staff = False  # el panel técnico de Django queda solo para el administrador general
        u.save(update_fields=["is_staff"])


class Migration(migrations.Migration):
    dependencies = [("core", "0006_roles_citas_tramites")]
    operations = [migrations.RunPython(asignar, migrations.RunPython.noop)]
