import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Carrega o .env local sem substituir variáveis já fornecidas pelo Docker/Stack.
# Em produção, o arquivo pode não existir: nesse caso, o ambiente do container
# continua sendo a fonte oficial das configurações.
load_dotenv(BASE_DIR.parent / '.env', override=False)

SECRET_KEY = os.getenv(
    'SECRET_KEY', 'django-insecure-&4e3ludd03h16pca&6zr87#9_cm@)r-v)qhr#u*i0ir^^t9iby')

DEBUG = os.getenv('DEBUG', 'True').lower() in ('true', '1', 't')

ALLOWED_HOSTS = ['*']

CSRF_TRUSTED_ORIGINS = [
    'https://qiro.com.br',
    'http://qiro.com.br',
    'https://www.qiro.com.br',
    'http://www.qiro.com.br',
    'https://*.qiro.com.br',
    'http://*.qiro.com.br',
    'https://*.ngrok-free.app',
    'http://localhost:8000',
    'http://127.0.0.1:8000',
]

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Apps do Sistema QIRO
    'contas.apps.ContasConfig',
    'eventos.apps.EventosConfig',
    'competidores.apps.CompetidoresConfig',
    'senhas.apps.SenhasConfig',
    'pista.apps.PistaConfig',
    'financeiro.apps.FinanceiroConfig',
    'auditoria.apps.AuditoriaConfig',
    'publico.apps.PublicoConfig',
    'leiloes.apps.LeiloesConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'app.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'app.wsgi.application'

# Conexão com o PostgreSQL Remoto / Docker
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME', 'qiro'),
        'USER': os.getenv('DB_USER', 'postgres'),
        'PASSWORD': os.getenv('DB_PASSWORD', 'hub123nexusai'),
        'HOST': os.getenv('DB_HOST', '163.176.141.183'),
        'PORT': os.getenv('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
    }
}

# Modelo de Usuário Customizado (RBAC)
AUTH_USER_MODEL = 'contas.Usuario'

AUTHENTICATION_BACKENDS = [
    'contas.backends.EmailOrCPFBackend',
    'django.contrib.auth.backends.ModelBackend',
]

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Localização e Fuso Horário Brasil
LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True

# ═══════════════════════════════════════════════════════════════
# ARQUIVOS ESTÁTICOS (WHITENOISE) & MÍDIA / IMAGENS (MINIO S3)
# ═══════════════════════════════════════════════════════════════
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_ROOT = BASE_DIR / 'media'

USE_MINIO = os.getenv('USE_MINIO', 'False').lower() in (
    'true', '1', 'yes', 't')
MINIO_ENDPOINT_URL = os.getenv('MINIO_ENDPOINT_URL', 'http://minio:9000')
MINIO_PUBLIC_DOMAIN = os.getenv('MINIO_PUBLIC_DOMAIN', 's3.testedev.online')
MINIO_ACCESS_KEY = os.getenv('MINIO_ACCESS_KEY', 'hubnexusai')
MINIO_SECRET_KEY = os.getenv('MINIO_SECRET_KEY', 'hub123nexusai')
MINIO_BUCKET_NAME = os.getenv('MINIO_BUCKET_NAME', 'qiro-media')
MINIO_USE_SSL = os.getenv('MINIO_USE_SSL', 'False').lower() in (
    'true', '1', 'yes', 't')
MINIO_PUBLIC_PROTOCOL = f"{os.getenv('MINIO_PUBLIC_PROTOCOL', 'https').rstrip(':')}:"

if USE_MINIO:
    if 'storages' not in INSTALLED_APPS:
        INSTALLED_APPS.append('storages')

    AWS_ACCESS_KEY_ID = MINIO_ACCESS_KEY
    AWS_SECRET_ACCESS_KEY = MINIO_SECRET_KEY
    AWS_STORAGE_BUCKET_NAME = MINIO_BUCKET_NAME
    AWS_S3_ENDPOINT_URL = MINIO_ENDPOINT_URL
    AWS_S3_USE_SSL = MINIO_USE_SSL
    AWS_S3_REGION_NAME = os.getenv('MINIO_REGION', 'us-east-1')
    AWS_S3_ADDRESSING_STYLE = 'path'
    AWS_S3_SIGNATURE_VERSION = 's3v4'
    AWS_QUERYSTRING_AUTH = False
    AWS_S3_FILE_OVERWRITE = False
    AWS_DEFAULT_ACL = None

    if MINIO_PUBLIC_DOMAIN:
        AWS_S3_CUSTOM_DOMAIN = f"{MINIO_PUBLIC_DOMAIN}/{MINIO_BUCKET_NAME}"
        AWS_S3_URL_PROTOCOL = MINIO_PUBLIC_PROTOCOL
        MEDIA_URL = f"{MINIO_PUBLIC_PROTOCOL}//{MINIO_PUBLIC_DOMAIN}/{MINIO_BUCKET_NAME}/"
    else:
        MEDIA_URL = f"{MINIO_ENDPOINT_URL.rstrip('/')}/{MINIO_BUCKET_NAME}/"

    _default_storage_backend = 'storages.backends.s3.S3Storage'
else:
    MEDIA_URL = '/media/'
    _default_storage_backend = 'django.core.files.storage.FileSystemStorage'

STORAGES = {
    'default': {
        'BACKEND': _default_storage_backend,
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# ═══════════════════════════════════════════════════════════════
# REDIS (CACHE, SESSÕES RÁPIDAS & LOCKS ANTI-DUPLICIDADE)
# ═══════════════════════════════════════════════════════════════
REDIS_ENABLED = os.getenv('REDIS_ENABLED', 'False').lower() in (
    'true', '1', 'yes', 't')
REDIS_HOST = os.getenv('REDIS_HOST', 'redis')
REDIS_PORT = os.getenv('REDIS_PORT', '6379')
REDIS_DB = os.getenv('REDIS_DB', '3')
REDIS_PASSWORD = os.getenv('REDIS_PASSWORD', '')

if REDIS_PASSWORD:
    _redis_default_url = f"redis://:{REDIS_PASSWORD}@{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
else:
    _redis_default_url = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"

REDIS_URL = os.getenv('REDIS_URL', _redis_default_url)

if REDIS_ENABLED:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
            'TIMEOUT': int(os.getenv('REDIS_CACHE_TIMEOUT', '300')),
        }
    }
    SESSION_ENGINE = 'django.contrib.sessions.backends.cached_db'
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'qiro-local-cache',
        }
    }

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ═══════════════════════════════════════════════════════════════
# E-MAIL & RECUPERAÇÃO DE SENHA
# ═══════════════════════════════════════════════════════════════
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', '').strip()
EMAIL_HOST = os.getenv('EMAIL_HOST', '').strip()
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
if not EMAIL_BACKEND and EMAIL_HOST:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
elif not EMAIL_BACKEND:
    # Em desenvolvimento o console é útil; em produção ele não entrega nada.
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

if EMAIL_BACKEND == 'django.core.mail.backends.smtp.EmailBackend':
    EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
    EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True').lower() in (
        'true', '1', 'yes', 't')
    EMAIL_USE_SSL = os.getenv('EMAIL_USE_SSL', 'False').lower() in (
        'true', '1', 'yes', 't')
    EMAIL_TIMEOUT = int(os.getenv('EMAIL_TIMEOUT', '15'))

DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', '').strip() or (
    f'QIRO <{EMAIL_HOST_USER}>' if EMAIL_HOST_USER
    else 'QIRO Vaquejada <noreply@qiro.com.br>'
)
PASSWORD_RESET_TIMEOUT = int(os.getenv('PASSWORD_RESET_TIMEOUT', '900'))
PUBLIC_APP_URL = os.getenv('PUBLIC_APP_URL', 'https://qiro.com.br').rstrip('/')
PASSWORD_RESET_RATE_LIMIT = int(os.getenv('PASSWORD_RESET_RATE_LIMIT', '3'))
PASSWORD_RESET_RATE_WINDOW = int(
    os.getenv('PASSWORD_RESET_RATE_WINDOW', '900'))

# ═══════════════════════════════════════════════════════════════
# INTEGRAÇÃO N8N & WEBHOOKS DE VAQUEJADA
# ═══════════════════════════════════════════════════════════════
N8N_WEBHOOK_URL = os.environ.get(
    'N8N_WEBHOOK_URL',
    'https://webhook.testedev.online/webhook/qiro'
)
N8N_WEBHOOK_ATIVO = os.environ.get(
    'N8N_WEBHOOK_ATIVO', 'True').lower() in ('true', '1', 'yes')
