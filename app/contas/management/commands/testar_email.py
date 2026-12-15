from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Verifica a configuração de e-mail e envia uma mensagem de teste.'

    def add_arguments(self, parser):
        parser.add_argument('destinatario', help='Endereço que deve receber o teste.')

    def handle(self, *args, **options):
        destinatario = options['destinatario'].strip()
        if '@' not in destinatario:
            raise CommandError('Informe um endereço de e-mail válido.')

        backend = getattr(settings, 'EMAIL_BACKEND', '')
        self.stdout.write(f'Backend: {backend}')
        if backend == 'django.core.mail.backends.console.EmailBackend':
            self.stdout.write(self.style.WARNING(
                'Atenção: o backend console apenas imprime a mensagem nos logs; não entrega e-mail.'
            ))

        try:
            with get_connection(fail_silently=False) as connection:
                enviados = send_mail(
                    'QIRO — Teste de e-mail',
                    'Se você recebeu esta mensagem, o SMTP do QIRO está funcionando.',
                    getattr(settings, 'DEFAULT_FROM_EMAIL', None),
                    [destinatario],
                    connection=connection,
                    fail_silently=False,
                )
        except Exception as exc:
            raise CommandError(f'Falha ao conectar/enviar pelo e-mail: {exc}') from exc

        if enviados != 1:
            raise CommandError(f'O backend não aceitou a mensagem (resultado={enviados}).')
        self.stdout.write(self.style.SUCCESS('E-mail de teste aceito pelo backend.'))
