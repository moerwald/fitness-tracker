# Dependabot updates the versions and digests in the FROM lines.
FROM astral/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# Installs exactly the libraries in uv.lock, without development tools.
FROM python:3.14.11-alpine3.25@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193 AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    uv sync --locked --no-dev --no-install-project --compile-bytecode

FROM python:3.14.11-alpine3.25@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193
# Security fixes of Alpine that the base image does not have yet. pip is not
# needed to run the app. The database folder belongs to the app user, and a new
# volume takes over owner and mode from it.
RUN apk upgrade --no-cache \
    && python -m pip uninstall --yes --root-user-action ignore pip \
    && adduser -S -D -H -u 10001 app \
    && install -d -o 10001 -m 700 /data
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY fitness_tracker fitness_tracker
ENV FITNESS_TRACKER_DB=/data/fitness-tracker.db
USER 10001
EXPOSE 8000
# 0.0.0.0 is inside the container only. Publish the port on 127.0.0.1.
CMD [".venv/bin/uvicorn", "--factory", "fitness_tracker.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
