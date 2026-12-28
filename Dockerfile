# Build directly from the Git checkout. No generated application files or secrets are required.
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS frontend
WORKDIR /ui
RUN npm install --global --no-audit --no-fund pnpm@10.28.2
COPY apps/design-workbench/package.json apps/design-workbench/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts
COPY apps/design-workbench/ ./
RUN pnpm run build

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS base

FROM base AS dependencies
COPY services/local_app/requirements.lock deployment/dokploy/cutout-requirements.lock deployment/dokploy/market-requirements.lock /
RUN python -m pip install --no-cache-dir --no-compile --disable-pip-version-check --only-binary=:all: \
    --timeout 90 --retries 5 --prefix=/install -r /requirements.lock -r /cutout-requirements.lock -r /market-requirements.lock

FROM base AS resources
WORKDIR /inputs
COPY experiments/background-runtime/model-lock.json experiments/creative-runtime/font-lock.json ./
COPY deployment/dokploy/BiRefNet-LICENSE.txt deployment/dokploy/fetch_assets.py ./
RUN python -u fetch_assets.py

FROM base AS runtime
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MPLCONFIGDIR=/tmp/aiec-mpl \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/services/local_app \
    AIEC_IMAGE_PYTHON=/usr/local/bin/python AIEC_IMAGE_ASSETS_DIR=/opt/aiec/cutout \
    AIEC_CREATIVE_FONT_ASSETS_DIR=/opt/aiec/fonts
WORKDIR /app
COPY --from=resources /system/libfribidi0.deb /tmp/libfribidi0.deb
RUN dpkg -i /tmp/libfribidi0.deb && rm /tmp/libfribidi0.deb
COPY --from=dependencies /install/ /usr/local/
RUN python -m pip check && install -d -o 10001 -g 10001 -m 0700 /data
COPY --from=resources /assets/ /opt/aiec/
RUN chmod -R a-w /opt/aiec && \
    install -o 10001 -g 10001 -m 0600 /dev/null /opt/aiec/cutout/.aiec-inference.lock
COPY services/local_app/aiec/ services/local_app/aiec/
COPY services/local_app/fixtures/ services/local_app/fixtures/
COPY services/local_app/requirements.lock services/local_app/
COPY contracts/ contracts/
COPY fixtures/audience-package-20261031/ fixtures/audience-package-20261031/
COPY fixtures/image-samples-20261030/ fixtures/image-samples-20261030/
COPY experiments/ experiments/
COPY --from=frontend /ui/dist/ dist/
COPY deployment/dokploy/server.py deployment/dokploy/login.html ./
USER 10001:10001
RUN python server.py --check-runtime && python -c "from prophet import Prophet; from statsmodels.tsa.arima.model import ARIMA; Prophet()"
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/healthz', timeout=3).close()"]
CMD ["python", "server.py"]
