import csv

from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.http import HttpResponse

from auditoria.models import AuditoriaLog
from contas.models import Usuario


@admin.action(description='Exportar usuários selecionados para Excel (CSV)')
def exportar_usuarios_csv(modeladmin, request, queryset):
    """Gera CSV UTF-8 com BOM, compatível com Excel em português."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="usuarios_qiro.csv"'
    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow([
        'ID', 'Usuário', 'Nome', 'E-mail', 'CPF', 'Telefone', 'Papel',
        'Ativo', 'Staff', 'Superusuário', 'Cidade', 'UF', 'Criado em',
    ])

    usuarios = list(queryset.order_by('first_name', 'last_name', 'username'))
    for usuario in usuarios:
        writer.writerow([
            str(usuario.pk), usuario.username, usuario.get_full_name(),
            usuario.email, usuario.cpf or '', usuario.telefone or '',
            usuario.get_papel_display(), 'Sim' if usuario.is_active else 'Não',
            'Sim' if usuario.is_staff else 'Não',
            'Sim' if usuario.is_superuser else 'Não', usuario.cidade or '',
            usuario.estado or '',
            usuario.criado_em.strftime('%d/%m/%Y %H:%M') if usuario.criado_em else '',
        ])

    AuditoriaLog.objects.create(
        usuario=request.user, acao=AuditoriaLog.TipoAcao.EDICAO,
        entidade='Usuario', registro_id='exportacao',
        ip_origem=request.META.get('REMOTE_ADDR'),
        observacao=f'Exportação de {len(usuarios)} usuário(s) para CSV compatível com Excel.',
    )
    return response


@admin.action(description='Desativar usuários selecionados')
def desativar_usuarios(modeladmin, request, queryset):
    protegidos = queryset.filter(pk=request.user.pk)
    alvo = queryset.exclude(pk=request.user.pk)
    total = alvo.update(is_active=False)

    if protegidos.exists():
        messages.warning(request, 'Sua própria conta foi protegida e não foi desativada.')
    if total:
        AuditoriaLog.objects.create(
            usuario=request.user, acao=AuditoriaLog.TipoAcao.EDICAO,
            entidade='Usuario', registro_id='lote',
            ip_origem=request.META.get('REMOTE_ADDR'),
            observacao=f'Desativação em massa de {total} usuário(s).',
        )
        messages.success(request, f'{total} usuário(s) desativado(s).')


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    list_display = (
        'username', 'nome_completo', 'email', 'cpf', 'papel', 'telefone',
        'is_active', 'is_staff', 'is_superuser',
    )
    list_filter = ('papel', 'is_staff', 'is_superuser', 'is_active', 'estado')
    search_fields = (
        'username', 'first_name', 'last_name', 'cpf', 'apelido_locucao',
        'email', 'telefone',
    )
    ordering = ('first_name', 'last_name', 'username')
    list_per_page = 50
    actions = (exportar_usuarios_csv, desativar_usuarios, 'delete_selected')

    fieldsets = UserAdmin.fieldsets + (
        ('Dados Vaquejada QIRO', {
            'fields': ('cpf', 'papel', 'apelido_locucao', 'telefone', 'cidade', 'estado', 'foto_perfil')
        }),
    )

    @admin.display(description='Nome completo', ordering='first_name')
    def nome_completo(self, obj):
        return obj.get_full_name() or obj.username

    def delete_model(self, request, obj):
        if obj.pk == request.user.pk:
            self.message_user(request, 'A conta atualmente conectada não pode ser excluída.', messages.ERROR)
            return
        AuditoriaLog.objects.create(
            usuario=request.user, acao=AuditoriaLog.TipoAcao.EXCLUSAO,
            entidade='Usuario', registro_id=str(obj.pk),
            ip_origem=request.META.get('REMOTE_ADDR'),
            observacao=f'Usuário excluído pelo administrador: {obj.username}.',
        )
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        protegidos = queryset.filter(pk=request.user.pk)
        alvo = queryset.exclude(pk=request.user.pk)
        total = alvo.count()
        if total:
            AuditoriaLog.objects.create(
                usuario=request.user, acao=AuditoriaLog.TipoAcao.EXCLUSAO,
                entidade='Usuario', registro_id='lote',
                ip_origem=request.META.get('REMOTE_ADDR'),
                observacao=f'Exclusão em massa de {total} usuário(s).',
            )
            alvo.delete()
        if protegidos.exists():
            self.message_user(request, 'Sua própria conta foi protegida e não foi excluída.', messages.WARNING)
