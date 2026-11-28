.PHONY: test-unit test-integration test-ranking-scale test-host test-e2e lint contracts contracts-check test check-compose
COMPOSE_TEST = docker compose -p talentvector-tests -f compose.yaml -f compose.test.yaml
# !reset requires Docker Compose >= 2.24.4.
check-compose:
	@python3 -c 'import re,subprocess; v=tuple(map(int,re.findall(r"\d+",subprocess.check_output(["docker","compose","version","--short"],text=True))[:3])); assert v >= (2,24,4), "Docker Compose >=2.24.4 required"'
test-unit:
	docker compose run --rm --no-deps api uv run --frozen pytest tests/unit $(ARGS)
	docker compose run --rm --no-deps web npm run test:unit -- $(WEB_ARGS)
test-integration:
	docker compose up -d db
	docker compose run --rm -e APP_ENV=test api uv run --frozen pytest -m "not host and not ranking_scale" tests/integration $(ARGS)
test-ranking-scale: check-compose
	$(COMPOSE_TEST) up -d --wait db
	$(COMPOSE_TEST) run --build --rm --no-deps -e APP_DEMO_MODE=off api uv run --frozen pytest -s -m ranking_scale tests/integration/test_recruiter_ranking.py $(ARGS)
test-host:
	uv run --project apps/api pytest apps/api/tests/integration/test_release_boundary.py
test-e2e: check-compose
	$(COMPOSE_TEST) up --build -d --wait
	$(COMPOSE_TEST) run --rm --no-deps -v "$(CURDIR)/scripts:/workspace/scripts:ro" api python /workspace/scripts/reset_test_db.py
	$(COMPOSE_TEST) --profile test run --build --rm e2e npm run test:e2e -- $(ARGS)
lint:
	docker compose run --rm --no-deps api uv run --frozen ruff check .
	docker compose run --rm --no-deps api uv run --frozen mypy --show-traceback --no-incremental app
	docker compose run --rm --no-deps -v "$(CURDIR)/scripts:/workspace/scripts:ro" api python /workspace/scripts/check_boundaries.py
	docker compose run --rm --no-deps web npm run lint
	docker compose run --rm --no-deps web npm run typecheck
contracts:
	python3 scripts/check_contracts.py --write
contracts-check:
	python3 scripts/check_contracts.py
test: test-unit test-integration test-host test-e2e lint contracts-check
