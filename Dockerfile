# Dependabot updates the versions and digests in the FROM lines.
FROM astral/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# Installs exactly the libraries in uv.lock, without development tools.
FROM python:3.15.3-alpine3.25@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    uv sync --locked --no-dev --no-install-project --compile-bytecode

FROM python:3.15.3-alpine3.25@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b
# Security fixes of Alpine that the base image does not have yet. pip is not
# needed to run the app. The database folder belongs to the app user, and a new
# volume takes over owner and mode from it.
RUN apk upgrade --no-cache \
    && python -m pip uninstall --yes --root-user-action ignore pip \
    && adduser -S -D -H -u 10001 app \
    && install -d -o 10001 -m 700 /data
# The version of the server files that this image needs: the number in
# server/version (HOST-21, tests/test_server_files.py).
LABEL io.github.moerwald.fitness-tracker.server-files="1"
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY fitness_tracker fitness_tracker
# PATH: so that "docker compose exec app python -m ..." finds the app's Python.
ENV FITNESS_TRACKER_DB=/data/fitness-tracker.db PATH="/app/.venv/bin:$PATH"
USER 10001
EXPOSE 8000
# 0.0.0.0 is inside the container only. Publish the port on 127.0.0.1.
CMD [".venv/bin/uvicorn", "--factory", "fitness_tracker.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
