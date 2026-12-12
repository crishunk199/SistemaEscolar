from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import RedirectView

from core.views import EntrarView

urlpatterns = [
    # el acceso a la administración pasa por la misma pantalla con límite de intentos
    path("administracion/login/", RedirectView.as_view(url="/entrar/", query_string=True)),
    path("administracion/", admin.site.urls),
    path("entrar/", EntrarView.as_view(), name="login"),
    path("salir/", auth_views.LogoutView.as_view(), name="logout"),
    path("cambiar-contrasena/", auth_views.PasswordChangeView.as_view(
        template_name="core/cambiar_contrasena.html", success_url="/"), name="cambiar_contrasena"),
    path("", include("core.urls")),
]
