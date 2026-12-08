# syntax=docker/dockerfile:1
# okasa command line image. Build from the repository root:
#   docker build -t okasa:1.0.0 .
# Run:
#   docker run --rm -v "$PWD":/work okasa:1.0.0 render /work/spec.yaml -o /work/out.svg

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/okasa
WORKDIR /src
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# Locked install of the package with the data extras. No dev tools.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --extra data --extra parquet

FROM python:3.12-slim
LABEL org.opencontainers.image.title="okasa" \
      org.opencontainers.image.description="Draw scientific computation as clear, reusable figures." \
      org.opencontainers.image.version="1.0.0"
RUN useradd --create-home --uid 1000 okasa
COPY --from=build /opt/okasa /opt/okasa
ENV PATH="/opt/okasa/bin:${PATH}" \
    PYTHONUNBUFFERED=1
USER okasa
WORKDIR /work
ENTRYPOINT ["okasa"]
CMD ["--help"]
