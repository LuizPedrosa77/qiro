from django.urls import path
from contas import views

urlpatterns = [
    path('', views.tela_inicial, name='tela_inicial'),
    path('cliente/login/', views.cliente_login, name='cliente_login'),
    path('cliente/recuperar-senha/', views.recuperar_senha, name='recuperar_senha'),
    path('cliente/recuperar-senha/codigo/', views.redefinir_senha_codigo, name='redefinir_senha_codigo'),
    path('cliente/redefinir-senha/<uidb64>/<token>/', views.redefinir_senha_token, name='redefinir_senha_token'),
    path('cliente/cadastro/', views.cliente_cadastro, name='cliente_cadastro'),
    path('cliente/logout/', views.cliente_logout, name='cliente_logout'),
    path('cliente/secretaria/', views.cliente_secretaria, name='cliente_secretaria'),
    path('cliente/minhas-senhas/', views.cliente_minhas_senhas, name='cliente_minhas_senhas'),
    path('cliente/pagamentos/', views.cliente_pagamentos, name='cliente_pagamentos'),
    path('cliente/perfil/', views.cliente_perfil, name='cliente_perfil'),
    path('cliente/perfil/whatsapp-comunidade/', views.cliente_toggle_whatsapp_comunidade, name='cliente_toggle_whatsapp_comunidade'),
    path('cliente/comprar/', views.cliente_comprar, name='cliente_comprar'),
    path('equipe/login/', views.equipe_login, name='equipe_login'),
    path('equipe/hub/', views.equipe_hub, name='equipe_hub'),
    path('equipe/ti/contas/', views.ti_gerenciar_contas, name='ti_gerenciar_contas'),
    path('equipe/ti/contas/<uuid:user_id>/alterar-tipo/', views.ti_alterar_tipo_conta, name='ti_alterar_tipo_conta'),
]
