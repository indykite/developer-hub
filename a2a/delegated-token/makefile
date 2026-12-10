# delegated-token
#
#   make keys                 render the Token Service and audit configs (needs AUTH0_DOMAIN in .env), once
#   make images               build the console, fleet and auth0-bridge images
#   make up / down / logs     run the stack
#   make test / lint          unit tests (console, fleet, bridge), ruff over the demo

COMPOSE := docker compose

.PHONY: keys images up down logs test lint

# Runs as the invoking user so the generated files belong to you, not to the
# image's uid.
keys:
	$(COMPOSE) run --rm --no-deps --user "$$(id -u):$$(id -g)" \
		-v "$(CURDIR)/token-service:/work/token-service" \
		-v "$(CURDIR):/work/demo" console \
		python -m app.keygen --template /work/token-service/token-service.template.yaml \
		--out /work/token-service/token-service.yaml \
		--audit-template /work/demo/audit-config.template.yaml --audit-out /work/demo/audit-config.yaml

# The fleet is one image for four containers.
images:
	$(COMPOSE) build console agent-concierge auth0-bridge

up:
	$(COMPOSE) up -d --wait

down:
	$(COMPOSE) down --remove-orphans

logs:
	$(COMPOSE) logs -f --tail=100

# Tests run from throwaway interpreters with each part's own requirements
# (uvx keeps the repo root free of uv.lock/.venv). The fleet's tests start the
# agents, the MCP server and stand-in gateways on loopback ports.
test:
	cd console && uvx --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest -q tests
	cd fleet && uvx --with-requirements requirements.txt --with pytest pytest -q tests
	cd auth0_bridge && uvx --with-requirements requirements.txt --with pytest pytest -q tests

lint:
	uvx ruff check . && uvx ruff format --check .
