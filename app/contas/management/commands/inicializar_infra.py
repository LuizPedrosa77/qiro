from django.conf import settings
from django.core.management.base import BaseCommand
from app.infra import garantir_bucket_minio, verificar_status_infra


class Command(BaseCommand):
    help = 'Inicializa o bucket do MinIO (se ativo) e verifica conectividade com PostgreSQL, Redis e MinIO.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--nao-falhar',
            action='store_true',
            help='Retorna código 0 mesmo se MinIO ou Redis estiverem temporariamente indisponíveis.',
        )

    def handle(self, *args, **options):
        nao_falhar = options['nao_falhar']
        erros = []

        if getattr(settings, 'USE_MINIO', False):
            try:
                res = garantir_bucket_minio(aplicar_politica_publica=True)
                acao = 'criado' if res['criado'] else 'já existente'
                self.stdout.write(
                    self.style.SUCCESS(f"[MinIO] Bucket '{res['bucket']}' {acao} e política pública aplicada.")
                )
            except Exception as exc:
                erros.append(f"MinIO: {exc}")
                self.stdout.write(self.style.WARNING(f"[MinIO] Falha ao inicializar bucket: {exc}"))
        else:
            self.stdout.write("[MinIO] Desativado (USE_MINIO=False). Usando armazenamento local.")

        status = verificar_status_infra()
        for nome, info in status.items():
            if info['ativo'] and not info['ok']:
                erros.append(f"{nome}: {info['detalhe']}")
            estado = 'OK' if (info['ok'] or not info['ativo']) else 'ERRO'
            self.stdout.write(f"[{nome.upper()}] {estado} — {info['detalhe']}")

        if erros and not nao_falhar:
            raise SystemExit(1)
