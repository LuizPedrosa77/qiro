"""
Utilitários de infraestrutura do QIRO (MinIO S3, Redis e diagnóstico de serviços).
"""
import json
import logging
from django.conf import settings
from django.core.cache import cache
from django.db import connection

logger = logging.getLogger(__name__)


def obter_cliente_minio():
    """Retorna cliente boto3 S3 apontando para o MinIO configurado em settings."""
    import boto3
    from botocore.config import Config

    return boto3.client(
        's3',
        endpoint_url=getattr(settings, 'MINIO_ENDPOINT_URL', 'http://minio:9000'),
        aws_access_key_id=getattr(settings, 'MINIO_ACCESS_KEY', ''),
        aws_secret_access_key=getattr(settings, 'MINIO_SECRET_KEY', ''),
        region_name=getattr(settings, 'MINIO_REGION', 'us-east-1'),
        use_ssl=getattr(settings, 'MINIO_USE_SSL', False),
        config=Config(
            signature_version='s3v4',
            s3={'addressing_style': 'path'},
            connect_timeout=2,
            read_timeout=4,
            retries={'max_attempts': 1},
        ),
    )


def garantir_bucket_minio(aplicar_politica_publica=True):
    """
    Garante que o bucket de mídia exista no MinIO e tenha permissão de leitura pública
    para exibição direta de fotos de perfil e cartazes nos navegadores e no telão.
    """
    from botocore.exceptions import ClientError

    bucket = getattr(settings, 'MINIO_BUCKET_NAME', 'qiro-media')
    client = obter_cliente_minio()
    criado = False

    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as exc:
        codigo = str(exc.response.get('Error', {}).get('Code', ''))
        if codigo in ('404', 'NoSuchBucket', 'NotFound'):
            client.create_bucket(Bucket=bucket)
            criado = True
        else:
            raise

    if aplicar_politica_publica:
        politica = {
            'Version': '2012-10-17',
            'Statement': [
                {
                    'Sid': 'PublicReadGetObject',
                    'Effect': 'Allow',
                    'Principal': '*',
                    'Action': ['s3:GetObject'],
                    'Resource': [f'arn:aws:s3:::{bucket}/*'],
                }
            ],
        }
        client.put_bucket_policy(Bucket=bucket, Policy=json.dumps(politica))

    return {'bucket': bucket, 'criado': criado, 'politica_publica': aplicar_politica_publica}


def obter_cliente_redis():
    """Retorna cliente redis-py configurado com timeout curto."""
    import redis

    return redis.Redis.from_url(
        getattr(settings, 'REDIS_URL', 'redis://redis:6379/3'),
        socket_connect_timeout=2,
        socket_timeout=2,
        decode_responses=True,
    )


def chave_lock_senha(categoria_id, numero_senha):
    """Monta a chave padronizada de trava temporária de senha no cache/Redis."""
    return f"qiro:lock:senha:{categoria_id}:{numero_senha}"


def adquirir_lock_senha(categoria_id, numero_senha, dono_id, ttl_segundos=900):
    """
    Tenta reservar atomicamente uma senha no Redis/Cache pelo TTL informado.
    Retorna True se conseguiu a trava (ou já pertence ao mesmo dono), False se ocupada.
    """
    chave = chave_lock_senha(categoria_id, numero_senha)
    dono = str(dono_id)
    if cache.add(chave, dono, timeout=ttl_segundos):
        return True
    return cache.get(chave) == dono


def liberar_lock_senha(categoria_id, numero_senha, dono_id=None):
    """Libera a trava da senha no Redis/Cache (se dono_id for passado, só libera se pertencer ao dono)."""
    chave = chave_lock_senha(categoria_id, numero_senha)
    if dono_id is not None and cache.get(chave) not in (None, str(dono_id)):
        return False
    cache.delete(chave)
    return True


def verificar_status_infra():
    """Verifica conectividade com PostgreSQL, Redis e MinIO sem lançar exceções."""
    status = {
        'postgres': {'ativo': True, 'ok': False, 'detalhe': ''},
        'redis': {'ativo': getattr(settings, 'REDIS_ENABLED', False), 'ok': False, 'detalhe': ''},
        'minio': {'ativo': getattr(settings, 'USE_MINIO', False), 'ok': False, 'detalhe': ''},
    }

    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        status['postgres']['ok'] = True
        status['postgres']['detalhe'] = 'Conectado'
    except Exception as exc:
        status['postgres']['detalhe'] = str(exc)

    if status['redis']['ativo']:
        try:
            client = obter_cliente_redis()
            status['redis']['ok'] = bool(client.ping())
            status['redis']['detalhe'] = f"Conectado ({getattr(settings, 'REDIS_HOST', 'redis')}:{getattr(settings, 'REDIS_PORT', '6379')}/{getattr(settings, 'REDIS_DB', '3')})"
        except Exception as exc:
            status['redis']['detalhe'] = str(exc)
    else:
        status['redis']['detalhe'] = 'Modo local (LocMemCache)'

    if status['minio']['ativo']:
        try:
            bucket = getattr(settings, 'MINIO_BUCKET_NAME', 'qiro-media')
            obter_cliente_minio().head_bucket(Bucket=bucket)
            status['minio']['ok'] = True
            status['minio']['detalhe'] = f"Bucket '{bucket}' acessível"
        except Exception as exc:
            status['minio']['detalhe'] = str(exc)
    else:
        status['minio']['detalhe'] = 'Modo local (FileSystemStorage)'

    return status
