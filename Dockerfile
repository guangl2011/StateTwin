# StateTwin container image (I06-8, REQ-REL-01).
#
# Built by CI from a tagged commit (see .github/workflows/release.yml).
# The image runs the read-only service (REQ-SVC-01) and nothing else;
# REQ-SVC-02 (authentication unless loopback-only) is enforced at the
# deployment layer, so the entrypoint binds 0.0.0.0 and the deployment
# decides who can reach it.
FROM python:3.12-slim

WORKDIR /app

COPY dist/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl && rm -rf /tmp/*.whl

# Credentials come from the environment (REQ-SRC-03); the image carries none.
ENV STATETWIN_HOST=0.0.0.0 \
    STATETWIN_PORT=8080

EXPOSE 8080

# Read-only towards equipment: the service offers GET routes only
# (tests/unit/test_service.py proves the route table).
ENTRYPOINT ["python", "-m", "statetwin.service"]
