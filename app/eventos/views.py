from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db.models import Q, Sum, Count
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import uuid
from PIL import Image, ImageOps

from auditoria.models import AuditoriaLog
from eventos.models import Parque, Evento
from senhas.models import Categoria, SenhaInscricao
from contas.models import Usuario


def lista_vaquejadas(request):
    """
    Catálogo Completo de Vaquejadas (Conforme Imagem 2).
    Apresenta a busca por nome/parque/cidade e filtros por estado.
    Grade completa de todas as vaquejadas ativas.
    """
    busca = request.GET.get('busca', '').strip()
    estado_filtro = request.GET.get('estado', '').strip().upper()

    eventos = Evento.objects.filter(
        status__in=[Evento.Status.INSCRICOES, Evento.Status.EM_ANDAMENTO]
    ).select_related('parque').prefetch_related('categorias').order_by('data_inicio')

    if busca:
        eventos = eventos.filter(
            Q(nome__icontains=busca) |
            Q(parque__nome__icontains=busca) |
            Q(parque__cidade__icontains=busca) |
            Q(circuito_chancela__icontains=busca)
        )

    if estado_filtro and estado_filtro != 'TODOS':
        eventos = eventos.filter(parque__estado=estado_filtro)

    estados_principais = ['AL', 'BA', 'CE', 'PE', 'RN', 'SE']

    return render(request, 'eventos/lista.html', {
        'eventos': eventos,
        'estados_principais': estados_principais,
        'estado_selecionado': estado_filtro,
        'busca': busca,
        'total_eventos': eventos.count(),
    })


def _usuario_pode_gerenciar_eventos(user):
    return bool(user.is_authenticated and (user.is_superuser or user.papel == Usuario.Papel.ADMIN))


def _parse_valor_decimal(valor_str, padrao='0'):
    """Converte string monetária (com vírgula ou ponto) para Decimal com segurança."""
    bruto = (valor_str or '').strip()
    if not bruto:
        return Decimal(padrao)
    if ',' in bruto:
        bruto = bruto.replace('.', '').replace(',', '.')
    try:
        return Decimal(bruto)
    except (InvalidOperation, ValueError):
        return Decimal(padrao)


def _processar_cartaz_evento(request):
    """
    Valida e otimiza a imagem de cartaz/flyer enviada em FILES['cartaz']
    para envio leve ao MinIO (/media/cartazes/). Retorna (ContentFile | None, erro | None).
    """
    arquivo = request.FILES.get('cartaz')
    if not arquivo:
        return None, None

    if arquivo.size > 15 * 1024 * 1024:
        return None, 'A imagem do cartaz deve ter no máximo 15 MB.'

    try:
        img = Image.open(BytesIO(arquivo.read()))
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA', 'P'):
            fundo = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'P':
                img = img.convert('RGBA')
            fundo.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
            img = fundo
        elif img.mode != 'RGB':
            img = img.convert('RGB')

        img.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        img.save(buffer, format='JPEG', quality=88, optimize=True)
        buffer.seek(0)
        return ContentFile(buffer.read(), name=f"{uuid.uuid4().hex}.jpg"), None
    except Exception:
        return None, 'Formato de cartaz inválido. Envie uma imagem JPG, PNG ou WEBP.'


def _resolver_parque_post(request, parques):
    parque_id = request.POST.get('parque_id')
    nome_parque_novo = request.POST.get('nome_parque_novo', '').strip()
    cidade_parque = request.POST.get('cidade_parque', '').strip()
    estado_parque = request.POST.get('estado_parque', '').strip().upper()[:2]

    if parque_id and parque_id != 'novo':
        return get_object_or_404(Parque, id=parque_id)
    if nome_parque_novo:
        parque, _ = Parque.objects.get_or_create(
            nome=nome_parque_novo,
            defaults={
                'cidade': cidade_parque or 'Caruaru',
                'estado': estado_parque or 'PE',
                'responsavel': request.user.get_full_name() or request.user.username,
            },
        )
        return parque
    return parques.first()


def _aplicar_equipes_evento(request, evento, substituir_existentes=False):
    """Vincula coordenadores, locutores e juízes existentes e/ou cria novos membros."""
    coord_ids = [cid for cid in request.POST.getlist('coordenador_existente_ids') if cid]
    if substituir_existentes:
        evento.coordenadores.set(Usuario.objects.filter(id__in=coord_ids))
    elif coord_ids:
        evento.coordenadores.add(*Usuario.objects.filter(id__in=coord_ids))

    nome_coord_novo = request.POST.get('nome_coord_novo', '').strip()
    email_coord_novo = request.POST.get('email_coord_novo', '').strip().lower()
    cpf_coord_novo = request.POST.get('cpf_coord_novo', '').strip()
    tel_coord_novo = request.POST.get('tel_coord_novo', '').strip()
    if nome_coord_novo and (email_coord_novo or cpf_coord_novo):
        username_coord = cpf_coord_novo or email_coord_novo.split('@')[0]
        coord_novo, _ = Usuario.objects.get_or_create(
            username=username_coord,
            defaults={
                'first_name': nome_coord_novo,
                'email': email_coord_novo,
                'cpf': cpf_coord_novo or None,
                'telefone': tel_coord_novo,
                'papel': Usuario.Papel.COORDENADOR,
            },
        )
        coord_novo.papel = Usuario.Papel.COORDENADOR
        coord_novo.set_password('qiro123')
        coord_novo.save()
        evento.coordenadores.add(coord_novo)

    loc_ids = [lid for lid in request.POST.getlist('locutor_existente_ids') if lid]
    if substituir_existentes:
        evento.locutores.set(Usuario.objects.filter(id__in=loc_ids))
    elif loc_ids:
        evento.locutores.add(*Usuario.objects.filter(id__in=loc_ids))

    nome_loc_novo = request.POST.get('nome_loc_novo', '').strip()
    email_loc_novo = request.POST.get('email_loc_novo', '').strip().lower()
    apelido_loc_novo = request.POST.get('apelido_loc_novo', '').strip()
    if nome_loc_novo:
        username_loc = email_loc_novo.split('@')[0] if email_loc_novo else f"locutor.{nome_loc_novo.split()[0].lower()}"
        loc_novo, _ = Usuario.objects.get_or_create(
            username=username_loc,
            defaults={
                'first_name': nome_loc_novo,
                'email': email_loc_novo,
                'apelido_locucao': apelido_loc_novo or nome_loc_novo,
                'papel': Usuario.Papel.LOCUTOR,
            },
        )
        loc_novo.papel = Usuario.Papel.LOCUTOR
        loc_novo.set_password('qiro123')
        loc_novo.save()
        evento.locutores.add(loc_novo)

    juiz_ids = [jid for jid in request.POST.getlist('juiz_existente_ids') if jid]
    if substituir_existentes:
        evento.juizes.set(Usuario.objects.filter(id__in=juiz_ids))
    elif juiz_ids:
        evento.juizes.add(*Usuario.objects.filter(id__in=juiz_ids))

    nome_juiz_novo = request.POST.get('nome_juiz_novo', '').strip()
    email_juiz_novo = request.POST.get('email_juiz_novo', '').strip().lower()
    if nome_juiz_novo:
        username_juiz = email_juiz_novo.split('@')[0] if email_juiz_novo else f"juiz.{nome_juiz_novo.split()[0].lower()}"
        juiz_novo, _ = Usuario.objects.get_or_create(
            username=username_juiz,
            defaults={
                'first_name': nome_juiz_novo,
                'email': email_juiz_novo,
                'papel': Usuario.Papel.JUIZ,
            },
        )
        juiz_novo.papel = Usuario.Papel.JUIZ
        juiz_novo.set_password('qiro123')
        juiz_novo.save()
        evento.juizes.add(juiz_novo)


def _parse_int_positivo(valor_str, padrao):
    try:
        val = int(str(valor_str or '').strip())
        return val if val >= 1 else padrao
    except (ValueError, TypeError):
        return padrao


_CATEGORIAS_PADRAO = [
    (Categoria.TipoCategoria.ABERTA, 'Aberta', '800.00', '50.00', 200, 2, 20, True, 1),
    (Categoria.TipoCategoria.AMADOR, 'Amador', '600.00', '50.00', 200, 2, 20, True, 2),
    (Categoria.TipoCategoria.ASPIRANTE, 'Aspirante', '450.00', '50.00', 200, 2, 20, True, 3),
    (Categoria.TipoCategoria.PROFISSIONAL, 'Profissional', '1000.00', '100.00', 200, 2, 20, False, 4),
    (Categoria.TipoCategoria.FEMININA, 'Feminina', '350.00', '50.00', 200, 2, 20, False, 5),
    (Categoria.TipoCategoria.MASTER, 'Master', '400.00', '50.00', 200, 2, 20, True, 6),
    (Categoria.TipoCategoria.JOVEM, 'Jovem / Mirim', '250.00', '50.00', 200, 2, 20, True, 7),
    (Categoria.TipoCategoria.DERBY, 'Derby / Potro', '500.00', '50.00', 200, 2, 20, False, 8),
]


def _montar_categorias_form(evento=None):
    """Monta a lista das 8 categorias do sistema com os valores atuais do evento ou padrão."""
    existentes = {c.tipo: c for c in evento.categorias.all()} if evento else {}
    lista = []
    for tipo, nome_padrao, val_padrao, tv_padrao, lim_padrao, bois_padrao, pts_padrao, ativa_padrao, ordem in _CATEGORIAS_PADRAO:
        cat = existentes.get(tipo)
        if cat:
            lista.append({
                'tipo': tipo,
                'label': dict(Categoria.TipoCategoria.choices).get(tipo, nome_padrao),
                'nome_exibicao': cat.nome_exibicao,
                'valor_senha': f"{cat.valor_senha:.2f}",
                'valor_boi_tv': f"{cat.valor_boi_tv:.2f}",
                'limite_senhas': cat.limite_senhas,
                'bois_classificatoria': cat.bois_classificatoria,
                'pontos_para_bater': cat.pontos_para_bater,
                'ativo': cat.ativo,
            })
        else:
            lista.append({
                'tipo': tipo,
                'label': dict(Categoria.TipoCategoria.choices).get(tipo, nome_padrao),
                'nome_exibicao': nome_padrao,
                'valor_senha': val_padrao,
                'valor_boi_tv': tv_padrao,
                'limite_senhas': lim_padrao,
                'bois_classificatoria': bois_padrao,
                'pontos_para_bater': pts_padrao,
                'ativo': False if evento else ativa_padrao,
            })
    return lista


def _sincronizar_categorias_evento(request, evento):
    """Cria ou atualiza todas as categorias do evento com seus valores, limites e regras de pista."""
    if request.POST.get('usar_categorias_completas') == '1':
        for tipo, nome_padrao, val_padrao, tv_padrao, lim_padrao, bois_padrao, pts_padrao, _, ordem in _CATEGORIAS_PADRAO:
            ativo = request.POST.get(f'cat_ativa_{tipo}') == 'on'
            nome = request.POST.get(f'cat_nome_{tipo}', '').strip() or nome_padrao
            valor_senha = _parse_valor_decimal(request.POST.get(f'cat_valor_{tipo}'), val_padrao)
            valor_boi_tv = _parse_valor_decimal(request.POST.get(f'cat_tv_{tipo}'), tv_padrao)
            limite_senhas = _parse_int_positivo(request.POST.get(f'cat_limite_{tipo}'), lim_padrao)
            bois_classificatoria = _parse_int_positivo(request.POST.get(f'cat_bois_{tipo}'), bois_padrao)
            pontos_para_bater = _parse_int_positivo(request.POST.get(f'cat_pontos_{tipo}'), pts_padrao)

            cat = Categoria.objects.filter(evento=evento, tipo=tipo).first()
            if cat:
                cat.nome_exibicao = nome
                cat.valor_senha = valor_senha
                cat.valor_boi_tv = valor_boi_tv
                cat.limite_senhas = limite_senhas
                cat.bois_classificatoria = bois_classificatoria
                cat.pontos_para_bater = pontos_para_bater
                cat.ativo = ativo
                cat.save(update_fields=[
                    'nome_exibicao', 'valor_senha', 'valor_boi_tv',
                    'limite_senhas', 'bois_classificatoria', 'pontos_para_bater', 'ativo',
                ])
            elif ativo:
                Categoria.objects.create(
                    evento=evento,
                    tipo=tipo,
                    nome_exibicao=nome,
                    valor_senha=valor_senha,
                    valor_boi_tv=valor_boi_tv,
                    limite_senhas=limite_senhas,
                    bois_classificatoria=bois_classificatoria,
                    pontos_para_bater=pontos_para_bater,
                    ordem_apresentacao=ordem,
                    ativo=True,
                )
        return

    # Compatibilidade com payloads legados
    categorias_base = [
        (Categoria.TipoCategoria.ABERTA, 'Aberta', _parse_valor_decimal(request.POST.get('preco_aberta'), '800'), True),
        (Categoria.TipoCategoria.AMADOR, 'Amador', _parse_valor_decimal(request.POST.get('preco_amador'), '600'), True),
        (Categoria.TipoCategoria.ASPIRANTE, 'Aspirante', _parse_valor_decimal(request.POST.get('preco_aspirante'), '450'), True),
        (Categoria.TipoCategoria.MASTER, 'Master', _parse_valor_decimal(request.POST.get('preco_master'), '400'), request.POST.get('incluir_master') == 'on'),
        (Categoria.TipoCategoria.JOVEM, 'Jovem', _parse_valor_decimal(request.POST.get('preco_jovem'), '250'), request.POST.get('incluir_jovem') == 'on'),
    ]

    for tipo, nome, preco, ativo in categorias_base:
        cat = Categoria.objects.filter(evento=evento, tipo=tipo).first()
        if cat:
            cat.valor_senha = preco
            cat.ativo = ativo
            cat.save(update_fields=['valor_senha', 'ativo'])
        elif ativo:
            Categoria.objects.create(
                evento=evento,
                tipo=tipo,
                nome_exibicao=nome,
                valor_senha=preco,
                valor_boi_tv=Decimal('50.00'),
                limite_senhas=200,
                ativo=True,
            )


@login_required(login_url='/equipe/login/')
def gerenciar_eventos(request):
    """
    Painel de listagem e gerenciamento de eventos para Administrador e TI.
    Permite visualizar todos os eventos cadastrados e acessar a criação ou edição.
    """
    if not _usuario_pode_gerenciar_eventos(request.user):
        messages.error(request, 'Acesso restrito! Apenas Administrador ou TI podem gerenciar eventos.')
        return redirect('/equipe/login/')

    eventos = Evento.objects.select_related('parque', 'organizador').annotate(
        total_categorias=Count('categorias', distinct=True),
        total_senhas=Count('senhas', distinct=True),
    ).order_by('-data_inicio')

    return render(request, 'eventos/gerenciar.html', {
        'eventos': eventos,
        'usuario': request.user,
    })


@login_required(login_url='/equipe/login/')
def cadastrar_vaquejada(request):
    """
    ÁREA EXCLUSIVA DO ADM e TI.
    Permite cadastrar Parques, Vaquejadas, Categorias com preços e as FICHAS DE EQUIPE.
    """
    if not _usuario_pode_gerenciar_eventos(request.user):
        messages.error(request, 'Acesso restrito! Apenas o Administrador Geral tem permissão para cadastrar vaquejadas e gerenciar equipes.')
        return redirect('/equipe/login/')

    parques = Parque.objects.filter(ativo=True).order_by('nome')
    coordenadores_existentes = Usuario.objects.filter(papel=Usuario.Papel.COORDENADOR).order_by('first_name')
    locutores_existentes = Usuario.objects.filter(papel=Usuario.Papel.LOCUTOR).order_by('first_name')
    juizes_existentes = Usuario.objects.filter(papel=Usuario.Papel.JUIZ).order_by('first_name')
    eventos_existentes = Evento.objects.select_related('parque').order_by('-data_inicio')

    if request.method == 'POST':
        cartaz_arquivo, erro_cartaz = _processar_cartaz_evento(request)
        if erro_cartaz:
            messages.error(request, erro_cartaz)
            return redirect('cadastrar_vaquejada')

        parque = _resolver_parque_post(request, parques)
        nome_evento = request.POST.get('nome_evento', '').strip()
        edicao = request.POST.get('edicao', '').strip()
        circuito_chancela = request.POST.get('circuito_chancela', '').strip() or 'Circuito Oficial'
        banner_url = request.POST.get('banner_url', '').strip()
        status_req = request.POST.get('status', Evento.Status.INSCRICOES).strip()
        status_valido = status_req if status_req in dict(Evento.Status.choices) else Evento.Status.INSCRICOES
        exige_gta = request.POST.get('exige_gta') == 'on'
        permite_casadinha = request.POST.get('permite_casadinha') == 'on'
        data_inicio_str = request.POST.get('data_inicio')
        data_fim_str = request.POST.get('data_fim')
        premiacao_total = _parse_valor_decimal(request.POST.get('premiacao_total'), '0')
        descricao = request.POST.get('descricao', '').strip()

        data_inicio = datetime.strptime(data_inicio_str, '%Y-%m-%d').date() if data_inicio_str else datetime.now().date()
        data_fim = datetime.strptime(data_fim_str, '%Y-%m-%d').date() if data_fim_str else data_inicio

        evento = Evento.objects.create(
            parque=parque,
            nome=nome_evento,
            edicao=edicao,
            data_inicio=data_inicio,
            data_fim=data_fim,
            premiacao_total=premiacao_total,
            circuito_chancela=circuito_chancela,
            banner_url=banner_url,
            descricao=descricao,
            status=status_valido,
            exige_gta=exige_gta,
            permite_casadinha=permite_casadinha,
            organizador=request.user,
        )
        if cartaz_arquivo:
            evento.cartaz.save(cartaz_arquivo.name, cartaz_arquivo, save=True)

        _sincronizar_categorias_evento(request, evento)
        _aplicar_equipes_evento(request, evento, substituir_existentes=False)

        messages.success(
            request,
            f'Vaquejada "{evento.nome}" cadastrada com sucesso! Todas as categorias e as fichas de equipe foram gravadas no banco de dados.'
        )
        return redirect('lista_vaquejadas')

    return render(request, 'eventos/cadastrar.html', {
        'modo_edicao': False,
        'status_choices': Evento.Status.choices,
        'parques': parques,
        'coordenadores_existentes': coordenadores_existentes,
        'locutores_existentes': locutores_existentes,
        'juizes_existentes': juizes_existentes,
        'eventos_existentes': eventos_existentes,
        'categorias_form': _montar_categorias_form(None),
        'coord_selecionados_ids': [],
        'loc_selecionados_ids': [],
        'juiz_selecionados_ids': [],
    })


@login_required(login_url='/equipe/login/')
def editar_vaquejada(request, evento_id):
    """
    Edição completa de um evento existente (Parque, Dados do Evento, Categorias/Preços e Equipe).
    Acesso restrito a Administrador e TI.
    """
    if not _usuario_pode_gerenciar_eventos(request.user):
        messages.error(request, 'Acesso restrito! Apenas Administrador ou TI podem editar eventos.')
        return redirect('/equipe/login/')

    evento = get_object_or_404(Evento, id=evento_id)
    parques = Parque.objects.filter(ativo=True).order_by('nome')
    coordenadores_existentes = Usuario.objects.filter(papel=Usuario.Papel.COORDENADOR).order_by('first_name')
    locutores_existentes = Usuario.objects.filter(papel=Usuario.Papel.LOCUTOR).order_by('first_name')
    juizes_existentes = Usuario.objects.filter(papel=Usuario.Papel.JUIZ).order_by('first_name')
    eventos_existentes = Evento.objects.select_related('parque').order_by('-data_inicio')

    if request.method == 'POST':
        cartaz_arquivo, erro_cartaz = _processar_cartaz_evento(request)
        if erro_cartaz:
            messages.error(request, erro_cartaz)
            return redirect('editar_vaquejada', evento_id=evento.id)

        dados_anteriores = {
            'nome': evento.nome,
            'edicao': evento.edicao,
            'status': evento.status,
            'parque': str(evento.parque_id),
            'data_inicio': str(evento.data_inicio),
            'data_fim': str(evento.data_fim),
            'premiacao_total': str(evento.premiacao_total),
            'circuito_chancela': evento.circuito_chancela,
            'exige_gta': evento.exige_gta,
            'permite_casadinha': evento.permite_casadinha,
        }

        parque = _resolver_parque_post(request, parques)
        evento.parque = parque
        evento.nome = request.POST.get('nome_evento', '').strip() or evento.nome
        evento.edicao = request.POST.get('edicao', '').strip()
        evento.circuito_chancela = request.POST.get('circuito_chancela', '').strip() or 'Circuito Oficial'
        evento.banner_url = request.POST.get('banner_url', '').strip()

        status_req = request.POST.get('status', evento.status).strip()
        if status_req in dict(Evento.Status.choices):
            evento.status = status_req

        evento.exige_gta = request.POST.get('exige_gta') == 'on'
        evento.permite_casadinha = request.POST.get('permite_casadinha') == 'on'

        data_inicio_str = request.POST.get('data_inicio')
        data_fim_str = request.POST.get('data_fim')
        if data_inicio_str:
            evento.data_inicio = datetime.strptime(data_inicio_str, '%Y-%m-%d').date()
        if data_fim_str:
            evento.data_fim = datetime.strptime(data_fim_str, '%Y-%m-%d').date()

        evento.premiacao_total = _parse_valor_decimal(request.POST.get('premiacao_total'), str(evento.premiacao_total))
        evento.descricao = request.POST.get('descricao', '').strip()

        cartaz_antigo = evento.cartaz.name if evento.cartaz else None
        if cartaz_arquivo:
            evento.cartaz.save(cartaz_arquivo.name, cartaz_arquivo, save=False)
            if cartaz_antigo and cartaz_antigo != evento.cartaz.name:
                evento.cartaz.storage.delete(cartaz_antigo)
        elif request.POST.get('remover_cartaz') == '1' and evento.cartaz:
            evento.cartaz.delete(save=False)
            evento.cartaz = None

        evento.save()

        _sincronizar_categorias_evento(request, evento)
        _aplicar_equipes_evento(request, evento, substituir_existentes=True)

        AuditoriaLog.objects.create(
            usuario=request.user,
            acao=AuditoriaLog.TipoAcao.EDICAO,
            entidade='Evento',
            registro_id=str(evento.pk),
            ip_origem=request.META.get('REMOTE_ADDR'),
            dados_anteriores=dados_anteriores,
            dados_novos={
                'nome': evento.nome,
                'edicao': evento.edicao,
                'status': evento.status,
                'parque': str(evento.parque_id),
                'data_inicio': str(evento.data_inicio),
                'data_fim': str(evento.data_fim),
                'premiacao_total': str(evento.premiacao_total),
                'circuito_chancela': evento.circuito_chancela,
                'exige_gta': evento.exige_gta,
                'permite_casadinha': evento.permite_casadinha,
            },
            observacao=f'Evento "{evento.nome}" atualizado por {request.user.username}.',
        )

        messages.success(request, f'Vaquejada "{evento.nome}" atualizada com sucesso!')
        return redirect('gerenciar_eventos')

    return render(request, 'eventos/cadastrar.html', {
        'modo_edicao': True,
        'evento_editando': evento,
        'status_choices': Evento.Status.choices,
        'parques': parques,
        'coordenadores_existentes': coordenadores_existentes,
        'locutores_existentes': locutores_existentes,
        'juizes_existentes': juizes_existentes,
        'eventos_existentes': eventos_existentes,
        'categorias_form': _montar_categorias_form(evento),
        'coord_selecionados_ids': list(evento.coordenadores.values_list('id', flat=True)),
        'loc_selecionados_ids': list(evento.locutores.values_list('id', flat=True)),
        'juiz_selecionados_ids': list(evento.juizes.values_list('id', flat=True)),
    })


@login_required(login_url='/equipe/login/')
def coordenador_dashboard(request):
    """
    PAINEL DO COORDENADOR DO EVENTO (Proprietário do Parque / Dono da Prova).
    Nível de acesso privilegiado: Visualiza relatórios financeiros, lista de inscrições,
    andamento e mapa da prova, sem poder cadastrar outros usuários.
    """
    user = request.user
    if not (user.is_superuser or user.papel in [Usuario.Papel.ADMIN, Usuario.Papel.COORDENADOR, Usuario.Papel.ORGANIZADOR]):
        messages.error(request, 'Acesso negado ao painel de coordenação.')
        return redirect('/equipe/login/')

    if user.is_superuser or user.papel == Usuario.Papel.ADMIN:
        eventos = Evento.objects.all().order_by('-data_inicio')
    else:
        eventos = Evento.objects.filter(
            Q(coordenadores=user) | Q(organizador=user)
        ).distinct().order_by('-data_inicio')

    evento_id = request.GET.get('evento')
    if evento_id:
        evento_selecionado = eventos.filter(id=evento_id).first()
    else:
        evento_selecionado = eventos.first()

    metricas = {
        'faturamento_total': 0.0,
        'total_senhas': 0,
        'senhas_pagas': 0,
        'senhas_pendentes': 0,
    }
    senhas_evento = []

    if evento_selecionado:
        qs = SenhaInscricao.objects.filter(evento=evento_selecionado)
        metricas['total_senhas'] = qs.count()
        metricas['senhas_pagas'] = qs.filter(status__in=[
            SenhaInscricao.StatusSenha.PAGA, 
            SenhaInscricao.StatusSenha.BATIDA, 
            SenhaInscricao.StatusSenha.NA_BOIADA, 
            SenhaInscricao.StatusSenha.NA_PISTA
        ]).count()
        metricas['senhas_pendentes'] = qs.filter(status=SenhaInscricao.StatusSenha.RESERVADA).count()
        faturado = qs.filter(status__in=[
            SenhaInscricao.StatusSenha.PAGA, 
            SenhaInscricao.StatusSenha.BATIDA,
            SenhaInscricao.StatusSenha.NA_BOIADA, 
            SenhaInscricao.StatusSenha.NA_PISTA
        ]).aggregate(total=Sum('valor_total'))['total']
        metricas['faturamento_total'] = faturado or 0.0

        senhas_evento = qs.select_related(
            'categoria', 'vaqueiro_puxador', 'cavalo_puxador', 'cavalo_esteireiro'
        ).order_by('numero_senha')[:100]

    return render(request, 'eventos/coordenador_dashboard.html', {
        'eventos': eventos,
        'evento_selecionado': evento_selecionado,
        'metricas': metricas,
        'senhas_evento': senhas_evento,
    })
