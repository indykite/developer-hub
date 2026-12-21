# human-made
#
#   make media                build media/ from the Free Music Archive dataset (FMA_SMALL, FMA_METADATA)
#   make images               build the fleet, auth0-bridge and console images
#   make keys                 render the Token Service and audit configs (needs AUTH0_DOMAIN in .env), once
#   make up / down / logs     run the stack
#   make test / lint          unit tests (fleet, console, bridge), ruff over the demo

COMPOSE := docker compose
FMA_SMALL ?= $(HOME)/Downloads/fma_small
FMA_METADATA ?= $(HOME)/Downloads/fma_metadata

.PHONY: media images keys up down logs test lint

# The audio is not in git: this marks the twelve tracks from the dataset with
# the records already in registry/records.json.
media:
	uv run --no-project --with cryptography python tools/build_dataset.py \
		--fma-small "$(FMA_SMALL)" --fma-metadata "$(FMA_METADATA)" --media-only

# The fleet is one image for four containers.
images:
	$(COMPOSE) build agent-front-desk auth0-bridge console

# Runs in the console image, whose service has AUTH0_DOMAIN and the two
# audiences from .env, as the invoking user so the generated files belong to
# you. Run it once: new keys
# would no longer match the public key provisioned on the platform.
keys:
	$(COMPOSE) run --rm --no-deps --user "$$(id -u):$$(id -g)" \
		-v "$(CURDIR):/work" console \
		python /work/tools/keygen.py --template /work/token-service/token-service.template.yaml \
		--out /work/token-service/token-service.yaml \
		--audit-template /work/audit-config.template.yaml --audit-out /work/audit-config.yaml

up:
	$(COMPOSE) up -d --wait

down:
	$(COMPOSE) down --remove-orphans

logs:
	$(COMPOSE) logs -f --tail=100

# Tests run from throwaway interpreters with each part's own requirements
# (uvx keeps the repo root free of uv.lock/.venv). The fleet's tests need
# media/ built.
test:
	cd fleet && uvx --with-requirements requirements.txt --with pytest pytest -q tests
	cd console && uvx --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest -q tests
	cd auth0_bridge && uvx --with-requirements requirements.txt --with pytest pytest -q tests

lint:
	uvx ruff check . && uvx ruff format --check .
