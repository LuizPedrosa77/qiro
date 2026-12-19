import getpass

from django.core.management.base import BaseCommand, CommandError

from contas.models import Usuario


class Command(BaseCommand):
    help = 'Cria ou atualiza uma conta administrativa de suporte do QIRO.'

    def add_arguments(self, parser):
        parser.add_argument('--username', required=True, help='Usuário usado no login administrativo.')
        parser.add_argument('--email', required=True, help='E-mail da conta administrativa.')
        parser.add_argument('--nome', default='Suporte QIRO', help='Nome exibido no painel.')

    def handle(self, *args, **options):
        username = options['username'].strip()
        email = options['email'].strip().lower()
        nome = options['nome'].strip()

        if not username or not email or '@' not in email:
            raise CommandError('Informe username e um e-mail válido.')

        senha = getpass.getpass('Senha da conta administrativa: ')
        confirmacao = getpass.getpass('Confirme a senha: ')
        if not senha or senha != confirmacao:
            raise CommandError('As senhas não conferem ou estão vazias.')
        if len(senha) < 10:
            raise CommandError('Use uma senha com pelo menos 10 caracteres.')

        usuario, criado = Usuario.objects.get_or_create(username=username)
        usuario.email = email
        usuario.first_name = nome
        usuario.papel = Usuario.Papel.ADMIN
        usuario.is_active = True
        usuario.is_staff = True
        usuario.is_superuser = True
        usuario.set_password(senha)
        usuario.save()

        acao = 'criada' if criado else 'atualizada'
        self.stdout.write(self.style.SUCCESS(
            f'Conta administrativa {acao}: {usuario.username} ({usuario.email}).'
        ))
