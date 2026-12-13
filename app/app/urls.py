"""
URL configuration for app project.
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from eventos.views import lista_vaquejadas, coordenador_dashboard

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('contas.urls')),
    path('vaquejadas/', lista_vaquejadas, name='lista_vaquejadas'),
    path('coordenador/', coordenador_dashboard, name='coordenador_dashboard'),
    path('eventos/', include('eventos.urls')),
    path('pista/', include('pista.urls')),
    path('senhas/', include('senhas.urls')),
    path('publico/', include('publico.urls')),
]

if not getattr(settings, 'USE_MINIO', False) and settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
