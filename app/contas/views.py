from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.decorators import login_required
from django.contrib.auth.tokens import default_token_generator
from django.contrib import messages
from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.contrib.auth.hashers import make_password, check_password
from django.db.models import Q, Prefetch
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from datetime import datetime
from io import BytesIO
import base64
import hashlib
import logging
import secrets
import uuid
from django.utils import timezone
from PIL import Image, ImageOps

from contas.models import Usuario
from eventos.models import Evento
from senhas.models import Categoria, SenhaInscricao
from competidores.models import Animal
from financeiro.models import Transacao
from senhas.webhooks import (
    disparar_webhook_cadastro_cliente,
    disparar_webhook_n8n,
    disparar_webhook_recuperacao_senha,
)
from auditoria.models import AuditoriaLog

logger = logging.getLogger(__name__)


def tela_inicial(request):
    """
    Tela Inicial QIRO (Conforme Imagem 1 do Usuário).
    - Topbar com Início, Quem Somos, Vaquejada, Comprar Senha e botões destacados Login / Cadastrar.
    - Seletor de Estado no Centro: AL, BA, CE, PE, RN, SE e TODOS ESTADOS.
    - Vitrine com todas as vaquejadas públicas ativas (inscrições ou em andamento).
    - Botão/menus levando para o catálogo completo.
    - Rodapé com botão destacado 'Área restrita ao Parque'.
    """
    estado_filtro = request.GET.get('estado', '').strip().upper()

    eventos_qs = Evento.objects.filter(
        status__in=[Evento.Status.INSCRICOES, Evento.Status.EM_ANDAMENTO]
    ).select_related('parque').prefetch_related(
        Prefetch(
            'categorias',
            queryset=Categoria.objects.filter(ativo=True).order_by('ordem_apresentacao', 'nome_exibicao'),
            to_attr='categorias_ativas',
        )
    ).order_by('data_inicio')

    if estado_filtro and estado_filtro != 'TODOS':
        eventos_qs = eventos_qs.filter(parque__estado=estado_filtro)

    # A página inicial deve refletir todos os eventos públicos ativos do gerenciamento.
    # Rascunhos e encerrados permanecem apenas no painel interno.
    eventos_destaque = eventos_qs
    estados_principais = ['AL', 'BA', 'CE', 'PE', 'RN', 'SE']

    return render(request, 'home.html', {
        'eventos_destaque': eventos_destaque,
        'estados_principais': estados_principais,
        'estado_selecionado': estado_filtro,
        'total_vaquejadas': eventos_qs.count(),
    })


def cliente_login(request):
    """
    Login do Cliente com flexibilidade: CPF ou E-mail + Senha.
    """
    if request.user.is_authenticated:
        return redirect('cliente_secretaria')

    if request.method == 'POST':
        identificador = request.POST.get('identificador', '').strip()
        senha = request.POST.get('senha', '')

        if not identificador or not senha:
            messages.error(request, 'Por favor, informe seu CPF ou E-mail e sua senha.')
            return render(request, 'cliente/login.html')

        user = authenticate(request, username=identificador, password=senha)
        if user is not None:
            login(request, user)
            messages.success(request, f'Bem-vindo de volta, {user.first_name or user.username}!')
            return redirect('cliente_secretaria')
        else:
            messages.error(request, 'CPF/E-mail ou senha incorretos. Verifique e tente novamente.')

    return render(request, 'cliente/login.html')


def _buscar_usuario_por_identificador(identificador):
    """Localiza usuário ativo por CPF (com/sem pontuação), e-mail ou username."""
    identificador = (identificador or '').strip()
    if not identificador:
        return None

    cpf_numeros = ''.join(filter(str.isdigit, identificador))
    filtro = Q(username__iexact=identificador) | Q(email__iexact=identificador)
    if cpf_numeros:
        cpf_formatado = (
            f"{cpf_numeros[:3]}.{cpf_numeros[3:6]}.{cpf_numeros[6:9]}-{cpf_numeros[9:]}"
            if len(cpf_numeros) == 11 else cpf_numeros
        )
        filtro |= Q(cpf=identificador) | Q(cpf=cpf_numeros) | Q(cpf=cpf_formatado)

    return Usuario.objects.filter(filtro, is_active=True).first()


def _chave_otp_recuperacao(user_id):
    return f"qiro:reset_otp:{user_id}"


def _chave_rate_reset(prefix, value):
    digest = hashlib.sha256(str(value).strip().lower().encode('utf-8')).hexdigest()[:32]
    return f"qiro:reset_rate:{prefix}:{digest}"


def _ip_request(request):
    return (request.META.get('REMOTE_ADDR') or 'unknown')[:64]


def _incrementar_rate_limit(chave, janela):
    """Incremento compatível com Redis e cache local, evitando janela sem TTL."""
    if cache.add(chave, 1, timeout=janela):
        return 1
    try:
        return cache.incr(chave)
    except ValueError:
        valor = int(cache.get(chave, 0)) + 1
        cache.set(chave, valor, timeout=janela)
        return valor


def _registrar_auditoria_reset(request, acao, observacao, usuario=None):
    try:
        AuditoriaLog.objects.create(
            usuario=usuario if getattr(usuario, 'is_authenticated', False) else None,
            acao=acao,
            entidade='RecuperacaoSenha',
            registro_id=str(getattr(usuario, 'pk', 'anonymous')),
            ip_origem=_ip_request(request) if request.META.get('REMOTE_ADDR') else None,
            observacao=observacao,
        )
    except Exception:
        logger.exception('Falha ao registrar auditoria de recuperação de senha')


def _invalidar_sessoes_usuario(user):
    """Remove sessões existentes do usuário depois da troca da senha."""
    user_id = str(user.pk)
    for session in Session.objects.filter(expire_date__gte=timezone.now()):
        try:
            if str(session.get_decoded().get('_auth_user_id')) == user_id:
                session.delete()
        except Exception:
            logger.warning('Não foi possível invalidar sessão durante recuperação', exc_info=True)


def _url_login_por_origem(origem):
    return '/equipe/login/' if origem == 'equipe' else '/cliente/login/'


def _validar_e_atualizar_nova_senha(user, nova_senha, confirmar_senha):
    """Aplica todos os validadores Django, atualiza senha e remove o OTP."""
    if nova_senha != confirmar_senha:
        return 'As senhas digitadas não conferem.'

    try:
        validate_password(nova_senha, user=user)
    except ValidationError as exc:
        return ' '.join(str(error) for error in exc.messages)

    user.set_password(nova_senha)
    user.save(update_fields=['password'])
    cache.delete(_chave_otp_recuperacao(user.pk))
    _invalidar_sessoes_usuario(user)
    return None


def _enviar_email_recuperacao(usuario, corpo):
    """Envia o e-mail e diferencia entrega aceita de falha de configuração."""
    backend = getattr(settings, 'EMAIL_BACKEND', '')
    if backend == 'django.core.mail.backends.console.EmailBackend':
        logger.warning(
            'Recuperação de senha para %s está usando o backend console; '
            'nenhum e-mail externo será entregue. Configure EMAIL_BACKEND/SMTP.',
            usuario.email,
        )

    try:
        enviados = send_mail(
            subject='QIRO — Recuperação de Senha',
            message=corpo,
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@qiro.testedev.online'),
            recipient_list=[usuario.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception('Falha ao enviar recuperação por e-mail para %s', usuario.email)
        return False

    if enviados != 1:
        logger.error('Backend de e-mail não aceitou a recuperação para %s (resultado=%s)', usuario.email, enviados)
        return False
    return True


def recuperar_senha(request):
    """
    Solicitação de recuperação de senha via CPF ou E-mail.
    Gera link com token oficial do Django + código OTP de 6 dígitos (15 min)
    e envia pelos canais configurados (E-mail e Webhook n8n/WhatsApp).
    """
    origem = (request.GET.get('origem') or request.POST.get('origem') or 'cliente').strip().lower()
    if origem not in ('cliente', 'equipe'):
        origem = 'cliente'
    url_login = _url_login_por_origem(origem)
    enviado = False

    if request.method == 'POST':
        identificador = request.POST.get('identificador', '').strip()
        if not identificador:
            messages.error(request, 'Informe seu CPF, e-mail ou nome de usuário.')
            return render(request, 'cliente/recuperar_senha.html', {
                'origem': origem,
                'url_login': url_login,
                'enviado': False,
            })

        ip_key = _chave_rate_reset('ip', _ip_request(request))
        identifier_key = _chave_rate_reset('identifier', identificador)
        rate_limit = int(getattr(settings, 'PASSWORD_RESET_RATE_LIMIT', 3))
        rate_window = int(getattr(settings, 'PASSWORD_RESET_RATE_WINDOW', 900))
        ip_count = int(cache.get(ip_key, 0) or 0)
        identifier_count = int(cache.get(identifier_key, 0) or 0)
        if int(ip_count) >= rate_limit or int(identifier_count) >= rate_limit:
            _registrar_auditoria_reset(request, AuditoriaLog.TipoAcao.EDICAO, 'Solicitação bloqueada por limite de recuperação.')
            messages.error(request, 'Muitas solicitações. Aguarde alguns minutos e tente novamente.')
            return render(request, 'cliente/recuperar_senha.html', {
                'origem': origem, 'url_login': url_login, 'enviado': False,
            })
        _incrementar_rate_limit(ip_key, rate_window)
        _incrementar_rate_limit(identifier_key, rate_window)

        usuario = _buscar_usuario_por_identificador(identificador)
        if usuario:
            uidb64 = urlsafe_base64_encode(force_bytes(usuario.pk))
            token = default_token_generator.make_token(usuario)
            caminho_reset = reverse('redefinir_senha_token', kwargs={'uidb64': uidb64, 'token': token})
            if origem == 'equipe':
                caminho_reset = f"{caminho_reset}?origem=equipe"
            public_app_url = getattr(settings, 'PUBLIC_APP_URL', '').rstrip('/')
            link_redefinicao = (
                f"{public_app_url}{caminho_reset}"
                if public_app_url else request.build_absolute_uri(caminho_reset)
            )

            codigo_otp = f"{secrets.randbelow(1000000):06d}"
            ttl = int(getattr(settings, 'PASSWORD_RESET_TIMEOUT', 900))
            cache.set(
                _chave_otp_recuperacao(usuario.pk),
                {'codigo_hash': make_password(codigo_otp), 'tentativas': 0},
                timeout=ttl,
            )

            if usuario.email:
                ttl_minutos = max(1, ttl // 60)
                corpo = (
                    f"Olá, {usuario.first_name or usuario.username}!\n\n"
                    f"Recebemos uma solicitação para redefinir sua senha no QIRO.\n"
                    f"Código de verificação: {codigo_otp} (válido por {ttl_minutos} minutos)\n"
                    f"Ou acesse o link abaixo para criar sua nova senha:\n{link_redefinicao}\n\n"
                    f"Se você não solicitou essa alteração, ignore esta mensagem."
                )
                _enviar_email_recuperacao(usuario, corpo)

            disparar_webhook_recuperacao_senha(
                usuario,
                link_redefinicao=link_redefinicao,
                codigo_otp=codigo_otp,
                expira_minutos=max(1, ttl // 60),
            )

        enviado = True
        _registrar_auditoria_reset(request, AuditoriaLog.TipoAcao.EDICAO, 'Solicitação de recuperação processada.', usuario)

    return render(request, 'cliente/recuperar_senha.html', {
        'origem': origem,
        'url_login': url_login,
        'enviado': enviado,
        'reset_timeout_minutes': max(1, int(getattr(settings, 'PASSWORD_RESET_TIMEOUT', 900)) // 60),
    })


def redefinir_senha_token(request, uidb64, token):
    """
    Redefinição de senha via link com token criptográfico enviado por e-mail/WhatsApp.
    """
    origem = (request.GET.get('origem') or request.POST.get('origem') or 'cliente').strip().lower()
    if origem not in ('cliente', 'equipe'):
        origem = 'cliente'
    url_login = _url_login_por_origem(origem)

    usuario = None
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        usuario = Usuario.objects.filter(pk=uid, is_active=True).first()
    except (TypeError, ValueError, OverflowError):
        usuario = None

    token_valido = bool(usuario and default_token_generator.check_token(usuario, token))

    if request.method == 'POST' and token_valido:
        nova_senha = request.POST.get('nova_senha', '')
        confirmar_senha = request.POST.get('confirmar_senha', '')
        erro = _validar_e_atualizar_nova_senha(usuario, nova_senha, confirmar_senha)
        if erro:
            messages.error(request, erro)
        else:
            _registrar_auditoria_reset(request, AuditoriaLog.TipoAcao.EDICAO, 'Senha redefinida via token.', usuario)
            messages.success(request, 'Senha redefinida com sucesso! Já pode acessar sua conta.')
            return redirect(url_login)

    if request.method == 'POST' and not token_valido:
        _registrar_auditoria_reset(request, AuditoriaLog.TipoAcao.EDICAO, 'Tentativa com token de recuperação inválido.', usuario)
        messages.error(request, 'Este link é inválido ou já expirou. Solicite uma nova recuperação.')

    return render(request, 'cliente/redefinir_senha.html', {
        'modo': 'token',
        'token_valido': token_valido,
        'origem': origem,
        'url_login': url_login,
    })


def redefinir_senha_codigo(request):
    """
    Redefinição de senha usando o código OTP de 6 dígitos enviado por WhatsApp/e-mail.
    """
    origem = (request.GET.get('origem') or request.POST.get('origem') or 'cliente').strip().lower()
    if origem not in ('cliente', 'equipe'):
        origem = 'cliente'
    url_login = _url_login_por_origem(origem)

    if request.method == 'POST':
        identificador = request.POST.get('identificador', '').strip()
        codigo = request.POST.get('codigo', '').strip()
        nova_senha = request.POST.get('nova_senha', '')
        confirmar_senha = request.POST.get('confirmar_senha', '')

        usuario = _buscar_usuario_por_identificador(identificador)
        registro = cache.get(_chave_otp_recuperacao(usuario.pk)) if usuario else None

        if not usuario or not registro:
            messages.error(request, 'Código inválido ou expirado. Solicite uma nova recuperação.')
            return render(request, 'cliente/redefinir_senha.html', {
                'modo': 'codigo',
                'token_valido': True,
                'origem': origem,
                'url_login': url_login,
                'identificador': identificador,
            })

        if not check_password(codigo, registro.get('codigo_hash', '')):
            tentativas = int(registro.get('tentativas', 0)) + 1
            if tentativas >= 5:
                cache.delete(_chave_otp_recuperacao(usuario.pk))
                messages.error(request, 'Muitas tentativas incorretas. Solicite um novo código.')
            else:
                cache.set(
                    _chave_otp_recuperacao(usuario.pk),
                    {'codigo_hash': registro.get('codigo_hash'), 'tentativas': tentativas},
                    timeout=int(getattr(settings, 'PASSWORD_RESET_TIMEOUT', 900)),
                )
                messages.error(request, 'Código incorreto. Verifique e tente novamente.')

            return render(request, 'cliente/redefinir_senha.html', {
                'modo': 'codigo',
                'token_valido': True,
                'origem': origem,
                'url_login': url_login,
                'identificador': identificador,
            })

        erro = _validar_e_atualizar_nova_senha(usuario, nova_senha, confirmar_senha)
        if erro:
            messages.error(request, erro)
            return render(request, 'cliente/redefinir_senha.html', {
                'modo': 'codigo',
                'token_valido': True,
                'origem': origem,
                'url_login': url_login,
                'identificador': identificador,
            })

        messages.success(request, 'Senha redefinida com sucesso! Já pode acessar sua conta.')
        _registrar_auditoria_reset(request, AuditoriaLog.TipoAcao.EDICAO, 'Senha redefinida via OTP.', usuario)
        return redirect(url_login)

    return render(request, 'cliente/redefinir_senha.html', {
        'modo': 'codigo',
        'token_valido': True,
        'origem': origem,
        'url_login': url_login,
    })


def _processar_foto_perfil(request):
    """
    Lê a foto enviada por upload (FILES['foto_perfil']) ou capturada pela câmera
    em base64 (POST['foto_camera_data']), valida com Pillow, normaliza orientação
    EXIF, redimensiona para no máximo 600x600 e converte em JPEG leve.

    Retorna (ContentFile | None, erro | None).
    """
    max_bytes = 10 * 1024 * 1024  # 10 MB de entrada bruta
    raw_bytes = None

    arquivo = request.FILES.get('foto_perfil')
    foto_camera_data = request.POST.get('foto_camera_data', '').strip()

    if foto_camera_data:
        try:
            if ',' in foto_camera_data:
                _, b64_payload = foto_camera_data.split(',', 1)
            else:
                b64_payload = foto_camera_data
            raw_bytes = base64.b64decode(b64_payload, validate=True)
        except Exception:
            return None, 'A foto capturada pela câmera é inválida. Tente novamente.'
    elif arquivo:
        if arquivo.size > max_bytes:
            return None, 'A imagem deve ter no máximo 10 MB.'
        raw_bytes = arquivo.read()

    if raw_bytes is None:
        return None, None

    if len(raw_bytes) > max_bytes:
        return None, 'A imagem deve ter no máximo 10 MB.'

    try:
        img = Image.open(BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA', 'P'):
            fundo = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'P':
                img = img.convert('RGBA')
            fundo.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
            img = fundo
        elif img.mode != 'RGB':
            img = img.convert('RGB')

        img.thumbnail((600, 600), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        img.save(buffer, format='JPEG', quality=85, optimize=True)
        buffer.seek(0)
        return ContentFile(buffer.read(), name=f"{uuid.uuid4().hex}.jpg"), None
    except Exception:
        return None, 'Formato de imagem inválido. Envie uma foto JPG, PNG ou WEBP.'


def cliente_cadastro(request):
    """
    Cadastro completo do Vaqueiro / Cliente.
    Coleta Nome, Data de Nascimento, E-mail, CPF, Endereço Completo, Telefone/WhatsApp e Senha.
    """
    if request.user.is_authenticated:
        return redirect('cliente_secretaria')

    if request.method == 'POST':
        nome = request.POST.get('nome', '').strip()
        sobrenome = request.POST.get('sobrenome', '').strip()
        data_nasc_str = request.POST.get('data_nascimento', '').strip()
        cpf = request.POST.get('cpf', '').strip()
        email = request.POST.get('email', '').strip().lower()
        telefone = request.POST.get('telefone', '').strip()
        
        # Endereço
        cep = request.POST.get('cep', '').strip()
        endereco = request.POST.get('endereco', '').strip()
        numero = request.POST.get('numero', '').strip()
        bairro = request.POST.get('bairro', '').strip()
        cidade = request.POST.get('cidade', '').strip()
        estado = request.POST.get('estado', '').strip().upper()

        senha = request.POST.get('senha', '')
        confirmar_senha = request.POST.get('confirmar_senha', '')

        # Validações
        if senha != confirmar_senha:
            messages.error(request, 'As senhas digitadas não conferem.')
            return render(request, 'cliente/cadastro.html', {'dados': request.POST})

        if len(senha) < 6:
            messages.error(request, 'A senha deve ter no mínimo 6 caracteres.')
            return render(request, 'cliente/cadastro.html', {'dados': request.POST})

        cpf_clean = ''.join(filter(str.isdigit, cpf))
        if Usuario.objects.filter(Q(cpf=cpf) | Q(cpf=cpf_clean)).exists():
            messages.error(request, 'Este CPF já está cadastrado. Faça login ou recupere seu acesso.')
            return render(request, 'cliente/cadastro.html', {'dados': request.POST})

        if Usuario.objects.filter(email=email).exists():
            messages.error(request, 'Este e-mail já está em uso.')
            return render(request, 'cliente/cadastro.html', {'dados': request.POST})

        data_nasc = None
        if data_nasc_str:
            try:
                data_nasc = datetime.strptime(data_nasc_str, '%Y-%m-%d').date()
            except ValueError:
                pass

        foto_arquivo, erro_foto = _processar_foto_perfil(request)
        if erro_foto:
            messages.error(request, erro_foto)
            return render(request, 'cliente/cadastro.html', {'dados': request.POST})

        username = cpf_clean if cpf_clean else f"user_{email.split('@')[0]}"

        # Criação do usuário
        aceita_whatsapp = request.POST.get('aceita_whatsapp_comunidade') == 'on'
        user = Usuario.objects.create(
            username=username,
            first_name=nome,
            last_name=sobrenome,
            email=email,
            cpf=cpf_clean,
            data_nascimento=data_nasc,
            telefone=telefone,
            cep=cep,
            endereco=endereco,
            numero=numero,
            bairro=bairro,
            cidade=cidade,
            estado=estado,
            aceita_whatsapp_comunidade=aceita_whatsapp,
            papel=Usuario.Papel.COMPETIDOR
        )
        user.set_password(senha)
        if foto_arquivo:
            user.foto_perfil.save(foto_arquivo.name, foto_arquivo, save=False)
        user.save()

        # Dispara evento para n8n (WhatsApp de boas-vindas / comunidade)
        disparar_webhook_cadastro_cliente(user)

        # Autentica e loga automaticamente
        login(request, user, backend='contas.backends.EmailOrCPFBackend')
        messages.success(request, f'Cadastro realizado com sucesso! Bem-vindo ao QIRO, {user.first_name}.')
        return redirect('cliente_secretaria')

    return render(request, 'cliente/cadastro.html')


def cliente_logout(request):
    logout(request)
    messages.info(request, 'Você saiu da sua conta.')
    return redirect('tela_inicial')


def equipe_login(request):
    """
    Login de acesso restrito da Equipe e Administração:
    - Autentica e direciona todos os perfis autorizados (ADM, Coordenador, Locutor, Juiz, Secretaria)
      para o Hub Operacional Central da Área Restrita (/equipe/hub/).
    """
    if request.method == 'POST':
        usuario_str = request.POST.get('usuario', '').strip()
        senha = request.POST.get('senha', '')

        user = authenticate(request, username=usuario_str, password=senha)
        if user is not None and (
            user.is_superuser or user.papel in [
                Usuario.Papel.ADMIN, Usuario.Papel.COORDENADOR, Usuario.Papel.ORGANIZADOR,
                Usuario.Papel.LOCUTOR, Usuario.Papel.JUIZ, Usuario.Papel.SECRETARIA
            ]
        ):
            login(request, user)
            return redirect('/equipe/hub/')
        else:
            messages.error(request, 'Credenciais inválidas ou você não possui permissão de acesso restrito.')

    return render(request, 'equipe/login.html')


@login_required(login_url='/equipe/login/')
def equipe_hub(request):
    """
    Console Central da Área Restrita (Hub Operacional).
    Exibe os cartões de controle e cabines baseados estritamente no papel do usuário:
    - ADM Geral: Controle total (Vaquejadas, Auditoria, Locução, Juiz, Secretaria, Telão).
    - Coordenador: Painel de relatórios financeiros e auditoria de inscrições do seu evento.
    - Locutor: Acesso à Cabine Oficial de Locução.
    - Juiz: Acesso ao Terminal de Julgamento da Bateria Oficial.
    - Secretaria: Mapa e emissão de senhas na portaria.
    """
    user = request.user
    if not (user.is_superuser or user.papel in [
        Usuario.Papel.ADMIN, Usuario.Papel.COORDENADOR, Usuario.Papel.ORGANIZADOR,
        Usuario.Papel.LOCUTOR, Usuario.Papel.JUIZ, Usuario.Papel.SECRETARIA
    ]):
        messages.error(request, 'Você não possui permissão de acesso à Área Restrita.')
        return redirect('tela_inicial')

    evento_ativo = Evento.objects.filter(status=Evento.Status.EM_ANDAMENTO).first() or Evento.objects.first()

    return render(request, 'equipe/hub.html', {
        'usuario': user,
        'evento_ativo': evento_ativo,
    })


TIPOS_CONTA_TI = [
    {
        'codigo': 'TI',
        'nome': 'Conta de TI',
        'descricao': 'Acesso total técnico (Staff + Superusuário), gestão de contas e webhooks.',
        'papel': Usuario.Papel.ADMIN,
        'is_staff': True,
        'is_superuser': True,
        'badge_class': 'bg-danger text-white',
    },
    {
        'codigo': 'ADMIN',
        'nome': 'Conta Administrador',
        'descricao': 'Acesso completo aos módulos de gestão do evento, sem ferramentas técnicas de TI.',
        'papel': Usuario.Papel.ADMIN,
        'is_staff': False,
        'is_superuser': False,
        'badge_class': 'bg-warning text-black',
    },
    {
        'codigo': 'COORDENADOR',
        'nome': 'Conta Coordenador',
        'descricao': 'Acesso ao painel do coordenador, dashboard e acompanhamento do evento.',
        'papel': Usuario.Papel.COORDENADOR,
        'is_staff': False,
        'is_superuser': False,
        'badge_class': 'bg-success text-white',
    },
    {
        'codigo': 'JUIZ',
        'nome': 'Conta Juiz(es)',
        'descricao': 'Acesso à Mesa de Julgamento oficial da pista.',
        'papel': Usuario.Papel.JUIZ,
        'is_staff': False,
        'is_superuser': False,
        'badge_class': 'bg-primary text-white',
    },
    {
        'codigo': 'LOCUTOR',
        'nome': 'Conta Locutor(es)',
        'descricao': 'Acesso à Cabine Oficial de Locução e chamada da boiada.',
        'papel': Usuario.Papel.LOCUTOR,
        'is_staff': False,
        'is_superuser': False,
        'badge_class': 'bg-info text-black',
    },
    {
        'codigo': 'COMPETIDOR',
        'nome': 'Conta Vaqueiro(s)',
        'descricao': 'Acesso à Área do Vaqueiro (Secretaria online, compra de senhas e perfil).',
        'papel': Usuario.Papel.COMPETIDOR,
        'is_staff': False,
        'is_superuser': False,
        'badge_class': 'bg-secondary text-white',
    },
]

_MAPA_TIPOS_CONTA_TI = {item['codigo']: item for item in TIPOS_CONTA_TI}


def _usuario_eh_ti(user):
    return bool(user.is_authenticated and user.is_active and user.is_staff and user.is_superuser)


@login_required(login_url='/equipe/login/')
def ti_gerenciar_contas(request):
    """
    Painel exclusivo da conta de TI para criar novas contas e designar seu tipo:
    TI, Administrador, Coordenador, Juiz, Locutor ou Vaqueiro.
    """
    if not _usuario_eh_ti(request.user):
        messages.error(request, 'Acesso restrito exclusivamente à conta de TI.')
        return redirect('/equipe/hub/')

    dados_form = {}
    if request.method == 'POST':
        dados_form = request.POST
        tipo_codigo = request.POST.get('tipo_conta', '').strip().upper()
        username = request.POST.get('username', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        cpf = request.POST.get('cpf', '').strip()
        cpf_clean = ''.join(filter(str.isdigit, cpf)) or None
        telefone = request.POST.get('telefone', '').strip()
        apelido_locucao = request.POST.get('apelido_locucao', '').strip()
        cidade = request.POST.get('cidade', '').strip()
        estado = request.POST.get('estado', '').strip().upper()[:2]
        senha = request.POST.get('senha', '')
        confirmar_senha = request.POST.get('confirmar_senha', '')

        config_tipo = _MAPA_TIPOS_CONTA_TI.get(tipo_codigo)
        erro = None

        if not config_tipo:
            erro = 'Selecione um tipo de conta válido.'
        elif not username or not first_name:
            erro = 'Informe o usuário de login e o primeiro nome.'
        elif Usuario.objects.filter(username__iexact=username).exists():
            erro = f'O usuário "{username}" já está em uso.'
        elif email and Usuario.objects.filter(email__iexact=email).exists():
            erro = f'O e-mail "{email}" já está cadastrado.'
        elif cpf_clean and Usuario.objects.filter(Q(cpf=cpf) | Q(cpf=cpf_clean)).exists():
            erro = 'Este CPF já está cadastrado em outra conta.'
        elif len(senha) < 6:
            erro = 'A senha deve ter no mínimo 6 caracteres.'
        elif senha != confirmar_senha:
            erro = 'As senhas digitadas não conferem.'

        if erro:
            messages.error(request, erro)
        else:
            novo_usuario = Usuario.objects.create(
                username=username,
                first_name=first_name,
                last_name=last_name,
                email=email,
                cpf=cpf_clean,
                telefone=telefone,
                apelido_locucao=apelido_locucao,
                cidade=cidade,
                estado=estado,
                papel=config_tipo['papel'],
                is_active=True,
                is_staff=config_tipo['is_staff'],
                is_superuser=config_tipo['is_superuser'],
            )
            novo_usuario.set_password(senha)
            novo_usuario.save()

            AuditoriaLog.objects.create(
                usuario=request.user,
                acao=AuditoriaLog.TipoAcao.CRIACAO,
                entidade='Usuario',
                registro_id=str(novo_usuario.pk),
                ip_origem=request.META.get('REMOTE_ADDR'),
                dados_novos={
                    'username': novo_usuario.username,
                    'tipo_conta': tipo_codigo,
                    'papel': novo_usuario.papel,
                    'is_staff': novo_usuario.is_staff,
                    'is_superuser': novo_usuario.is_superuser,
                },
                observacao=f'Conta "{config_tipo["nome"]}" criada pela área de TI: {novo_usuario.username}.',
            )
            messages.success(
                request,
                f'{config_tipo["nome"]} criada com sucesso para "{novo_usuario.get_full_name() or novo_usuario.username}" (login: {novo_usuario.username}).'
            )
            return redirect('ti_gerenciar_contas')

    filtro_tipo = request.GET.get('tipo', '').strip().upper()
    usuarios_qs = Usuario.objects.all().order_by('-criado_em')
    if filtro_tipo == 'TI':
        usuarios_qs = usuarios_qs.filter(is_staff=True, is_superuser=True)
    elif filtro_tipo == 'ADMIN':
        usuarios_qs = usuarios_qs.filter(papel=Usuario.Papel.ADMIN, is_superuser=False)
    elif filtro_tipo in ('COORDENADOR', 'JUIZ', 'LOCUTOR', 'COMPETIDOR'):
        usuarios_qs = usuarios_qs.filter(papel=filtro_tipo)

    resumo_contas = {
        'TI': Usuario.objects.filter(is_staff=True, is_superuser=True).count(),
        'ADMIN': Usuario.objects.filter(papel=Usuario.Papel.ADMIN, is_superuser=False).count(),
        'COORDENADOR': Usuario.objects.filter(papel=Usuario.Papel.COORDENADOR).count(),
        'JUIZ': Usuario.objects.filter(papel=Usuario.Papel.JUIZ).count(),
        'LOCUTOR': Usuario.objects.filter(papel=Usuario.Papel.LOCUTOR).count(),
        'COMPETIDOR': Usuario.objects.filter(papel=Usuario.Papel.COMPETIDOR).count(),
    }

    return render(request, 'equipe/ti_contas.html', {
        'usuario': request.user,
        'tipos_conta': TIPOS_CONTA_TI,
        'usuarios_lista': usuarios_qs[:50],
        'filtro_tipo': filtro_tipo,
        'resumo_contas': resumo_contas,
        'dados': dados_form,
    })


@login_required(login_url='/equipe/login/')
def ti_alterar_tipo_conta(request, user_id):
    """
    Altera o tipo/nível de permissão de uma conta existente (ex.: Vaqueiro -> Juiz/Locutor/Coordenador/Admin/TI).
    Exclusivo da conta de TI.
    """
    if not _usuario_eh_ti(request.user):
        messages.error(request, 'Acesso restrito exclusivamente à conta de TI.')
        return redirect('/equipe/hub/')

    if request.method != 'POST':
        return redirect('ti_gerenciar_contas')

    filtro_retorno = request.POST.get('filtro_retorno', '').strip().upper()
    url_retorno = f"/equipe/ti/contas/?tipo={filtro_retorno}" if filtro_retorno else "/equipe/ti/contas/"

    alvo = get_object_or_404(Usuario, pk=user_id)
    tipo_codigo = request.POST.get('tipo_conta', '').strip().upper()
    config_tipo = _MAPA_TIPOS_CONTA_TI.get(tipo_codigo)

    if not config_tipo:
        messages.error(request, 'Tipo de conta inválido.')
        return redirect(url_retorno)

    if alvo.pk == request.user.pk and tipo_codigo != 'TI':
        messages.error(request, 'Você não pode rebaixar sua própria conta de TI logada.')
        return redirect(url_retorno)

    dados_anteriores = {
        'papel': alvo.papel,
        'is_staff': alvo.is_staff,
        'is_superuser': alvo.is_superuser,
    }

    alvo.papel = config_tipo['papel']
    alvo.is_staff = config_tipo['is_staff']
    alvo.is_superuser = config_tipo['is_superuser']
    alvo.save(update_fields=['papel', 'is_staff', 'is_superuser'])

    AuditoriaLog.objects.create(
        usuario=request.user,
        acao=AuditoriaLog.TipoAcao.EDICAO,
        entidade='Usuario',
        registro_id=str(alvo.pk),
        ip_origem=request.META.get('REMOTE_ADDR'),
        dados_anteriores=dados_anteriores,
        dados_novos={
            'tipo_conta': tipo_codigo,
            'papel': alvo.papel,
            'is_staff': alvo.is_staff,
            'is_superuser': alvo.is_superuser,
        },
        observacao=f'Tipo de conta alterado para "{config_tipo["nome"]}" pela área de TI: {alvo.username}.',
    )

    messages.success(
        request,
        f'Conta "{alvo.get_full_name() or alvo.username}" alterada para {config_tipo["nome"]} com sucesso!'
    )
    return redirect(url_retorno)


@login_required(login_url='/cliente/login/')
def cliente_secretaria(request):
    """Visão geral do vaqueiro (conteúdo limpo para nova construção)."""
    return render(request, 'cliente/visao_geral.html')


@login_required(login_url='/cliente/login/')
def cliente_minhas_senhas(request):
    """Lista pesquisável das inscrições pertencentes ao vaqueiro logado."""
    busca = request.GET.get('busca', '').strip()
    status = request.GET.get('status', '').strip()
    cpf_numeros = ''.join(filter(str.isdigit, request.user.cpf or ''))
    senhas = SenhaInscricao.objects.filter(
        Q(vaqueiro_puxador=request.user) |
        Q(vaqueiro_puxador__cpf=request.user.cpf) |
        Q(vaqueiro_puxador__cpf=cpf_numeros)
    ).select_related('evento', 'evento__parque', 'categoria', 'cavalo_puxador', 'cavalo_esteireiro').prefetch_related('passadas').order_by('-criado_em')
    if busca:
        senhas = senhas.filter(
            Q(evento__nome__icontains=busca) |
            Q(categoria__nome_exibicao__icontains=busca) |
            Q(numero_senha__icontains=busca)
        )
    if status:
        senhas = senhas.filter(status=status)
    return render(request, 'cliente/minhas_senhas.html', {
        'senhas': senhas,
        'busca': busca,
        'status_selecionado': status,
        'status_opcoes': SenhaInscricao.StatusSenha.choices,
    })


@login_required(login_url='/cliente/login/')
def cliente_pagamentos(request):
    """Histórico financeiro do cliente, separado dos dados de inscrição."""
    status = request.GET.get('status', '').strip()
    pagamentos = Transacao.objects.filter(usuario=request.user).select_related(
        'senha', 'senha__evento', 'senha__categoria'
    ).order_by('-criado_em')
    if status:
        pagamentos = pagamentos.filter(status=status)
    return render(request, 'cliente/pagamentos.html', {
        'pagamentos': pagamentos,
        'status_selecionado': status,
        'status_opcoes': Transacao.StatusPagamento.choices,
    })


@login_required(login_url='/cliente/login/')
def cliente_perfil(request):
    """Atualiza os dados de contato do cliente; CPF permanece imutável."""
    user = request.user
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        if email and Usuario.objects.exclude(pk=user.pk).filter(email=email).exists():
            messages.error(request, 'Este e-mail já está sendo usado por outra conta.')
        else:
            foto_arquivo, erro_foto = _processar_foto_perfil(request)
            if erro_foto:
                messages.error(request, erro_foto)
                return render(request, 'cliente/perfil.html', {'estados': ['AL', 'BA', 'CE', 'PE', 'PB', 'PI', 'RN', 'SE']})

            user.first_name = request.POST.get('nome', '').strip()
            user.last_name = request.POST.get('sobrenome', '').strip()
            user.email = email
            user.telefone = request.POST.get('telefone', '').strip()
            user.cidade = request.POST.get('cidade', '').strip()
            user.estado = request.POST.get('estado', '').strip().upper()[:2]
            user.endereco = request.POST.get('endereco', '').strip()
            user.numero = request.POST.get('numero', '').strip()
            user.bairro = request.POST.get('bairro', '').strip()
            user.cep = request.POST.get('cep', '').strip()
            user.aceita_whatsapp_comunidade = request.POST.get('aceita_whatsapp_comunidade') == 'on'
            if request.POST.get('remover_foto') == '1' and not foto_arquivo:
                if user.foto_perfil:
                    user.foto_perfil.delete(save=False)
                user.foto_perfil = None
            elif foto_arquivo:
                if user.foto_perfil:
                    user.foto_perfil.delete(save=False)
                user.foto_perfil.save(foto_arquivo.name, foto_arquivo, save=False)
            user.save()
            messages.success(request, 'Seus dados foram atualizados.')
            return redirect('cliente_perfil')
    return render(request, 'cliente/perfil.html', {'estados': ['AL', 'BA', 'CE', 'PE', 'PB', 'PI', 'RN', 'SE']})


@login_required(login_url='/cliente/login/')
def cliente_toggle_whatsapp_comunidade(request):
    """Salva instantaneamente a preferência de Comunidade WhatsApp do usuário logado."""
    from django.http import JsonResponse
    import json

    if request.method != 'POST':
        return JsonResponse({'sucesso': False, 'erro': 'Método não permitido.'}, status=405)

    try:
        dados = json.loads(request.body.decode('utf-8') or '{}')
        aceita = bool(dados.get('aceita_whatsapp_comunidade', False))
    except (ValueError, TypeError):
        return JsonResponse({'sucesso': False, 'erro': 'Payload inválido.'}, status=400)

    user = request.user
    user.aceita_whatsapp_comunidade = aceita
    user.save(update_fields=['aceita_whatsapp_comunidade'])

    return JsonResponse({
        'sucesso': True,
        'aceita_whatsapp_comunidade': user.aceita_whatsapp_comunidade,
    })


@login_required(login_url='/cliente/login/')
def cliente_comprar(request):
    """
    Fluxo de compra de senha com Mapa Interativo (Grade 1 a 200) e Tabela de Preços,
    selecionando especificamente a Vaquejada e Categoria desejada.
    Suporta os 4 estados visuais: Disponível, Reservada (Aguardando Pix), Paga e No Carrinho.
    """
    evento_id = request.GET.get('evento') or request.POST.get('evento_id')
    if evento_id:
        evento = get_object_or_404(Evento, id=evento_id)
    else:
        evento = Evento.objects.filter(status=Evento.Status.EM_ANDAMENTO).first() or Evento.objects.first()

    categorias = Categoria.objects.filter(evento=evento, ativo=True) if evento else Categoria.objects.none()

    # Categoria selecionada
    cat_id = request.GET.get('categoria')
    if cat_id:
        categoria_atual = categorias.filter(id=cat_id).first() or categorias.first()
    else:
        categoria_atual = categorias.filter(tipo=Categoria.TipoCategoria.AMADOR).first() or categorias.first()

    dia_selecionado = request.GET.get('dia', 'Quinta')

    # Senhas já compradas ou reservadas
    agora = timezone.now()
    senhas_pagas = set()
    senhas_reservadas = set()

    if evento and categoria_atual:
        senhas_qs = SenhaInscricao.objects.filter(evento=evento, categoria=categoria_atual)
        for s in senhas_qs:
            if s.status == SenhaInscricao.StatusSenha.PAGA:
                senhas_pagas.add(s.numero_senha)
            elif s.status == SenhaInscricao.StatusSenha.RESERVADA:
                if s.reservada_ate and s.reservada_ate < agora:
                    # Reserva expirada, considera livre
                    pass
                else:
                    senhas_reservadas.add(s.numero_senha)

    total_grid = categoria_atual.limite_senhas if (categoria_atual and categoria_atual.limite_senhas) else 200
    grade_senhas = []
    total_disponiveis = 0
    total_reservadas_count = 0
    total_pagas_count = 0

    for num in range(1, total_grid + 1):
        if num in senhas_pagas:
            estado = 'paga'
            total_pagas_count += 1
        elif num in senhas_reservadas:
            estado = 'reservada'
            total_reservadas_count += 1
        else:
            estado = 'disponivel'
            total_disponiveis += 1

        grade_senhas.append({
            'numero': num,
            'estado': estado,
            'ocupada': estado in ['paga', 'reservada'],
        })

    if request.method == 'POST':
        categoria_id = request.POST.get('categoria_id')
        categoria = get_object_or_404(Categoria, id=categoria_id, evento=evento)
        
        numero_senha_str = request.POST.get('numero_senha', '').strip()
        if not numero_senha_str:
            messages.error(request, 'Por favor, selecione ao menos um número disponível no Mapa de Senhas.')
            return redirect(f"/cliente/comprar/?evento={evento.id}&categoria={categoria.id}&dia={dia_selecionado}")

        # Suporta número único ou lista separada por vírgula (carrinho multi-senhas)
        numeros_selecionados = []
        for pedaco in numero_senha_str.split(','):
            pedaco = pedaco.strip()
            if pedaco.isdigit():
                numeros_selecionados.append(int(pedaco))

        if not numeros_selecionados:
            messages.error(request, 'Nenhum número válido foi selecionado.')
            return redirect(f"/cliente/comprar/?evento={evento.id}&categoria={categoria.id}&dia={dia_selecionado}")

        # Checagem de disponibilidade
        conflitos = SenhaInscricao.objects.filter(
            evento=evento,
            categoria=categoria,
            numero_senha__in=numeros_selecionados,
            status=SenhaInscricao.StatusSenha.PAGA
        ).values_list('numero_senha', flat=True)

        if conflitos:
            messages.error(request, f'A(s) senha(s) #{", #".join(map(str, conflitos))} já foi(ram) comprada(s). Por favor, escolha outros números.')
            return redirect(f"/cliente/comprar/?evento={evento.id}&categoria={categoria.id}&dia={dia_selecionado}")

        dia_corrida = request.POST.get('dia_corrida', dia_selecionado)
        cavalo_puxador_nome = request.POST.get('cavalo_puxador', '').strip() or 'Cavalo Puxador'
        esteireiro_nome = request.POST.get('esteireiro', '').strip() or 'Esteireiro'
        cavalo_esteira_nome = request.POST.get('cavalo_esteira', '').strip() or 'Cavalo Esteira'
        representacao = request.POST.get('representacao', '').strip() or 'Haras Independente'
        tem_boi_tv = request.POST.get('tem_boi_tv') == 'on'

        # Vaqueiro esteireiro
        vaq_esteira = None
        if esteireiro_nome:
            vaq_esteira = Usuario.objects.filter(first_name=esteireiro_nome.split()[0]).first()
            if not vaq_esteira:
                vaq_esteira = Usuario.objects.create(
                    username=f"est_{uuid.uuid4().hex[:8]}",
                    first_name=esteireiro_nome.split()[0],
                    last_name=' '.join(esteireiro_nome.split()[1:]) if len(esteireiro_nome.split()) > 1 else '',
                    papel=Usuario.Papel.COMPETIDOR
                )

        # Cavalos
        cav_pux, _ = Animal.objects.get_or_create(
            nome=cavalo_puxador_nome,
            defaults={'funcao': Animal.Funcao.PUXADOR, 'proprietario': request.user}
        )
        cav_est, _ = Animal.objects.get_or_create(
            nome=cavalo_esteira_nome,
            defaults={'funcao': Animal.Funcao.ESTEIRA, 'proprietario': request.user}
        )

        valor_base = categoria.valor_senha
        valor_tv = categoria.valor_boi_tv if tem_boi_tv else Decimal('0.00')
        valor_total_unidade = valor_base + valor_tv

        senhas_geradas = []
        eh_kit_casadinha = len(numeros_selecionados) >= 2
        segunda_num = numeros_selecionados[1] if eh_kit_casadinha else None

        for idx, num_s in enumerate(numeros_selecionados):
            senha_obj = SenhaInscricao.objects.create(
                evento=evento,
                categoria=categoria,
                numero_senha=num_s,
                vaqueiro_puxador=request.user,
                cavalo_puxador=cav_pux,
                vaqueiro_esteireiro=vaq_esteira,
                cavalo_esteireiro=cav_est,
                representacao=representacao,
                tem_boi_tv=tem_boi_tv,
                status=SenhaInscricao.StatusSenha.PAGA,
                valor_total=valor_total_unidade,
                dia_corrida=dia_corrida,
                origem_venda=SenhaInscricao.OrigemVenda.ONLINE,
                forma_pagamento=SenhaInscricao.FormaPagamento.PIX,
                eh_kit=eh_kit_casadinha,
                numero_segunda_senha=segunda_num if idx == 0 else None
            )
            senhas_geradas.append(senha_obj)

            # Registra a Transação financeira da senha
            Transacao.objects.create(
                senha=senha_obj,
                usuario=request.user,
                valor_base=valor_base,
                valor_adicional_tv=valor_tv,
                valor_total=valor_total_unidade,
                metodo=Transacao.MetodoPagamento.PIX,
                status=Transacao.StatusPagamento.PAGO,
                comprovante_id=f"ONLINE-{senha_obj.codigo_autenticidade.hex[:8].upper()}",
                pago_em=timezone.now()
            )

            # Dispara automação assíncrona para n8n (WhatsApp / Planilhas)
            disparar_webhook_n8n(senha_obj, evento_tipo='INSCRICAO_CONFIRMADA')

        if len(senhas_geradas) == 1:
            messages.success(request, f'Parabéns! Senha #{numeros_selecionados[0]} garantida com sucesso na {categoria.nome_exibicao} ({evento.nome})!')
        else:
            nums_txt = ", ".join(f"#{s.numero_senha}" for s in senhas_geradas)
            messages.success(request, f'Parabéns! {len(senhas_geradas)} senhas ({nums_txt}) garantidas com sucesso na {categoria.nome_exibicao} ({evento.nome})!')

        return redirect('cliente_secretaria')

    return render(request, 'cliente/comprar.html', {
        'evento': evento,
        'categorias': categorias,
        'categoria_atual': categoria_atual,
        'dia_selecionado': dia_selecionado,
        'grade_senhas': grade_senhas,
        'total_disponiveis': total_disponiveis,
        'total_reservadas': total_reservadas_count,
        'total_pagas': total_pagas_count,
        'senhas_feitas_total': total_pagas_count + total_reservadas_count,
        'senhas_livres_total': total_disponiveis,
        'total_grid': total_grid,
    })
