FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Dependências do sistema para compilação e PostgreSQL
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Instalação das dependências Python
COPY app/requirements.txt /app/
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r requirements.txt

# Cópia do código da aplicação
COPY app/ /app/

# Porta de execução
EXPOSE 8000

# Coleta estáticos, inicializa infra (MinIO/Redis) e inicia Gunicorn apontando para app.wsgi:application
CMD ["sh", "-c", "python manage.py collectstatic --noinput && python manage.py inicializar_infra --nao-falhar && gunicorn --bind 0.0.0.0:8000 --workers 3 app.wsgi:application"]
