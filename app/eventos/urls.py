from django.urls import path
from eventos import views

urlpatterns = [
    path('', views.lista_vaquejadas, name='lista_vaquejadas'),
    path('gerenciar/', views.gerenciar_eventos, name='gerenciar_eventos'),
    path('cadastrar/', views.cadastrar_vaquejada, name='cadastrar_vaquejada'),
    path('editar/<uuid:evento_id>/', views.editar_vaquejada, name='editar_vaquejada'),
    path('coordenador/', views.coordenador_dashboard, name='coordenador_dashboard'),
]
