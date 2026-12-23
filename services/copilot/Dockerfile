# syntax=docker/dockerfile:1
# Built from the repository root, because the contracts live there. One image, three programs: the copilot, the Claude
# writer (python -m copilot.claude) and the MCP server (python -m copilot.mcp_server).
FROM python:3.14.11-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/
WORKDIR /app
COPY services/copilot/pyproject.toml services/copilot/uv.lock ./
RUN UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy uv sync --locked --no-dev --no-cache --compile-bytecode

FROM python:3.14.11-slim-trixie
# Nothing is installed here any more, and pip brings an old setuptools with it.
RUN python -m pip uninstall --yes --root-user-action ignore pip && rm -r /usr/local/lib/python3.14/ensurepip
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY contracts/gen/python contracts
COPY services/copilot/src src
RUN python -m compileall -q src contracts
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app/src:/app/contracts PYTHONDONTWRITEBYTECODE=1
USER 65532:65532
CMD ["python", "-m", "copilot"]
