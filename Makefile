
.PHONY: check-env force-stop
check-env:
	@python scripts/check_env.py --fill

force-stop:
	@python scripts/force_stop.py

.PHONY: check-env up down down-wipe validate lint test test-ui test-ui-e2e test-fast test-live-extended eval-ai audit promotion-gate release-evidence-verify qualification-summary dora-metrics compose-validate sweep openapi predeploy backup backup-verify dr dr-ps1 perf reliability oidc-matrix monitor-up monitor-down monitor-down-wipe agent-keys tls-certs prune-audit
# validate: full pre-merge gate — lint + schema check + pytest + UI lint/test

# Images record the commit they are built from (deploy/docker-compose.yaml, x-build-args).
ifndef APP_COMMIT
APP_COMMIT := $(shell git rev-parse HEAD)
endif
export APP_COMMIT

# With the ports of the internal services open on 127.0.0.1, for development. `up-closed` runs
# what the installed app runs: only the console and the API gateway can be reached.
up: check-env tls-certs
	docker compose --env-file .env -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d --build

.PHONY: up-closed image-pins
up-closed: check-env tls-certs
	docker compose --env-file .env -f deploy/docker-compose.yaml up -d --build

image-pins:
	python scripts/check_image_pins.py

# ---------------------------------------------------------------------------
# Teardown targets.
#
# `down*` targets STOP the stack and PRESERVE volumes. They used to pass `-v`,
# which removes every named volume — postgres-data, redis-data,
# object-store-data, and mission-control-vault. That destroyed
# the studio's database, the knowledge stores, AND the operator's stored provider
# credentials on every ordinary stop, and it wiped the database at least once in
# practice (2026-06-30).
#
# Destroying data is now an explicit choice: use the `*-wipe` targets. This
# follows the same dry-run-by-default convention applied to every other
# destructive script in this repo.
# ---------------------------------------------------------------------------

down:
	docker compose --env-file .env -f deploy/docker-compose.yaml down

down-wipe:
	@echo "WARNING: removing ALL named volumes — production database, knowledge stores, and the operator vault."
	docker compose --env-file .env -f deploy/docker-compose.yaml down -v

# Builds this checkout's images under the names the installed desktop app runs.
.PHONY: desktop-images version-check
desktop-images:
	python scripts/preload_desktop_images.py --build

version-check:
	python scripts/sync_version.py --check

monitor-up:
	docker compose -f deploy/docker-compose.monitoring.yaml up -d

monitor-down:
	docker compose -f deploy/docker-compose.monitoring.yaml down

monitor-down-wipe:
	docker compose -f deploy/docker-compose.monitoring.yaml down -v

validate:
	ruff check services shared_runtime tests scripts
	ruff format --check services shared_runtime tests scripts
	python scripts/check_file_sizes.py
	mypy
	python scripts/sync_version.py --check
	python scripts/check_image_pins.py
	python scripts/validate_documentation.py
	python scripts/export_openapi.py --check
	python scripts/generate_error_codes.py --check
	python scripts/validate_schemas.py
	pytest --tb=short -q
	cd apps/mission-control && npm run lint && npm run test

lint:
	ruff check services shared_runtime tests scripts
	ruff format --check services shared_runtime tests scripts
	python scripts/check_file_sizes.py
	mypy

test:
	pytest --cov=services --cov=shared_runtime --cov-report=term-missing --cov-report=xml --cov-fail-under=90
	python scripts/check_coverage_thresholds.py \
		--coverage-file coverage.xml \
		--global-threshold 90 \
		--line-threshold 90 \
		--branch-threshold 70 \
		--module-threshold services/protocol-bus-mcp/protocol_bus/mcp_server.py=100 \
		--module-threshold services/protocol-bus-mcp/protocol_bus/messages.py=100 \
		--module-threshold services/protocol-bus-mcp/protocol_bus/delivery.py=100 \
		--module-threshold services/orchestrator/orchestrator/protocol.py=100 \
		--module-threshold services/orchestrator/orchestrator/runtime.py=80 \
		--module-threshold services/orchestrator/orchestrator/agent_personas.py=100 \
		--module-threshold services/orchestrator/orchestrator/agent_integrations.py=100 \
		--module-threshold services/orchestrator/orchestrator/agent_registry.py=100 \
		--module-threshold services/orchestrator/orchestrator/storage_spend.py=90 \
		--module-threshold services/orchestrator/orchestrator/storage_productions.py=90 \
		--module-threshold services/orchestrator/orchestrator/storage_rows.py=90 \
		--module-threshold services/orchestrator/orchestrator/storage_shots.py=90 \
		--module-threshold services/orchestrator/orchestrator/storage_takes.py=90 \
		--module-threshold services/orchestrator/orchestrator/storage_assets.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/cost.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/rights.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/provenance.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/workload.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/routing.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/providers/xai.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/episode.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/storage_policy.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/bible.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/feature.py=90 \
		--module-threshold services/orchestrator/orchestrator/studio/sound.py=90 \
		--module-threshold services/render-worker/render_worker/main.py=80 \
		--module-threshold services/render-worker/render_worker/assemble.py=80 \
		--module-threshold services/render-worker/render_worker/tools.py=80

test-ui:
	cd apps/mission-control && npm run lint && npm run test

test-ui-e2e:
	cd apps/mission-control && npm run test:e2e

test-fast:
	pytest

test-live-extended:
	pytest -q tests/services/test_live_production_flow_integration.py

eval-ai:
	pytest -q tests/eval/test_prompt_registry_evals.py tests/eval/test_safety_evals.py

eval:
	pytest tests/eval/ -v --tb=short -x \
		-m "not live_llm" \
		--no-header


audit:
	python scripts/production_review_audit.py

promotion-gate:
	python scripts/export_agent_model_inventory.py \
		--output-file reports/agent-model-inventory.local.json
	python scripts/qualification_gate_summary.py \
		--policy-file deploy/promotion-policy.json \
		--output-file reports/qualification-gate-summary.local.json
	python scripts/promotion_gate.py \
		--policy-file deploy/promotion-policy.json \
		--ref refs/heads/main \
		--ci-status success \
		--attestation-verified true \
		--signed-tag-verified false \
		--model-inventory-file reports/agent-model-inventory.local.json \
		--qualification-summary-file reports/qualification-gate-summary.local.json \
		--output-file reports/promotion-decision.local.json

release-evidence-verify:
	python scripts/verify_release_evidence.py \
		--release-manifest-file reports/release-manifest.json \
		--attestation-verification-file reports/attestation-verification.txt \
		--promotion-decision-file reports/promotion-decision.json

qualification-summary:
	python scripts/qualification_gate_summary.py \
		--policy-file deploy/promotion-policy.json \
		--output-file docs/evidence/qualification_gate_summary_latest.json

dora-metrics:
	python scripts/dora_metrics_summary.py \
		--output-file docs/evidence/dora_metrics_latest.json

agent-keys:
	python scripts/generate_agent_service_keys.py

prune-audit:
	python scripts/prune_audit_tables.py $(if $(RETENTION_DAYS),--retention-days $(RETENTION_DAYS),)

tls-certs:
	powershell -ExecutionPolicy Bypass -File scripts/generate_dev_tls_certs.ps1

compose-validate:
	docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.dev.yaml config
	docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml config
	docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.staging.yaml config
	docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.prod.yaml config
	docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.installer.yaml config

openapi:
	python scripts/export_openapi.py

predeploy:
	powershell -ExecutionPolicy Bypass -File scripts/pre_deploy_check.ps1

backup:
	powershell -ExecutionPolicy Bypass -File scripts/backup_postgres.ps1

backup-verify:
ifndef BACKUP_FILE
	$(error BACKUP_FILE is required, for example BACKUP_FILE=backups/ulr_20260329_000000.sql)
endif
ifndef MANIFEST_FILE
	$(error MANIFEST_FILE is required, for example MANIFEST_FILE=backups/ulr_20260329_000000.sql.json)
endif
	python scripts/verify_backup_artifacts.py \
		--backup-file "$(BACKUP_FILE)" \
		--manifest-file "$(MANIFEST_FILE)" \
		--output-file reports/backup-verification.local.json

dr:
	python scripts/run_automated_dr_drill.py $(if $(EXECUTE),--execute,)

dr-ps1:
	powershell -ExecutionPolicy Bypass -File scripts/dr_drill.ps1

perf:
	powershell -ExecutionPolicy Bypass -File scripts/perf_smoke.ps1

reliability:
	powershell -ExecutionPolicy Bypass -File scripts/reliability_qualification.ps1




oidc-matrix:
	powershell -ExecutionPolicy Bypass -File scripts/operator_route_auth_matrix_qualification.ps1


sweep:
	powershell -ExecutionPolicy Bypass -File scripts/debug_sweep.ps1




