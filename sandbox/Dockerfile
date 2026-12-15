# Disposable sandbox image for running untrusted, generated tests.
# Build:  docker build -t testsmith-sandbox:latest sandbox/
# Used by testsmith/sandbox.py with --network none, --read-only, non-root user,
# all capabilities dropped and memory/CPU/PID limits.
FROM python:3.12-slim
ENV PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install "pytest>=8,<10" "coverage>=7.4,<8"
USER 65534:65534
WORKDIR /work
CMD ["python", "-c", "print('testsmith sandbox ready')"]
