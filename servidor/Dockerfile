# Imagen para publicar el Sistema Escolar en Docker / Coolify.
# Los datos (base de datos, caché, clave secreta y respaldos) viven en /datos:
# en Coolify monta ahí un volumen persistente para que no se borren al actualizar.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ESCUELA_DATOS=/datos \
    ESCUELA_PROXY_WAITRESS=* \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Usuario sin privilegios; /app debe ser escribible porque servir.py hace collectstatic al arrancar
RUN useradd --system --uid 1000 --home-dir /app escuela \
    && mkdir -p /datos \
    && chown -R escuela:escuela /app /datos

USER escuela
EXPOSE 8000

# Coolify reinicia el contenedor si el sistema o la base dejan de responder
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "salud.py"]

# servir.py aplica migraciones, junta los archivos estáticos y arranca Gunicorn con varios procesos
# (uno por núcleo, hasta 4; cámbialo con ESCUELA_PROCESOS)
CMD ["python", "servir.py"]
