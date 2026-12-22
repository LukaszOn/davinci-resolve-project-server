FROM python:3.13-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /panel
COPY LICENSE THIRD-PARTY-NOTICES.md /usr/share/doc/project-manager/
RUN test -s /usr/share/common-licenses/GPL-3 && test -s /usr/share/common-licenses/LGPL-3
COPY requirements.txt .
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends upgrade \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall -y pip
COPY app/ .
COPY sql/registry-layout.sql sql/
COPY start.sh .
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["sh", "/panel/start.sh"]
CMD ["gunicorn", "--bind=0.0.0.0:8080", "--workers=1", "--threads=4", "--worker-tmp-dir=/tmp", "--no-control-socket", "app:app"]
