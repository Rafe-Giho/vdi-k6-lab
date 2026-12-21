FROM docker:29.10.2-cli AS cli
FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Seoul OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-eng tesseract-ocr fonts-dejavu-core tzdata openssl && rm -rf /var/lib/apt/lists/*
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
WORKDIR /opt/lab
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
ENV LAB_VERSION=1.0.1
LABEL org.opencontainers.image.title="VDI k6 Lab" \
      org.opencontainers.image.version="${LAB_VERSION}" \
      org.opencontainers.image.source="https://github.com/Rafe-Giho/vdi-k6-lab" \
      org.opencontainers.image.licenses="MIT"
COPY LICENSE .
COPY examples/ examples/
COPY app app
COPY k6 k6
COPY Dockerfile.resize k6/
COPY shared shared
COPY bootstrap.py clock_check.py scope.example.json nginx.conf ./
COPY tests tests
ENTRYPOINT ["python","/opt/lab/bootstrap.py"]
