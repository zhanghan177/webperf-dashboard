# Platform control surface. `make help` lists everything.
# Compose project = base infra + every services/*/service.compose.yaml (glob),
# so adding a service needs NO edit here — drop the folder and it's included.

COMPOSE_FILES := -f compose.base.yaml $(foreach f,$(wildcard services/*/service.compose.yaml),-f $(f))
COMPOSE := docker compose $(COMPOSE_FILES)
SHA := $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)

.DEFAULT_GOAL := help
.PHONY: help up down restart-all ps logs deploy rollback stop start restart \
        traffic traffic-stop urls clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.env: ## Create local .env from the example if missing
	cp .env.example .env

up: .env ## Build + start the whole system, wait until ready
	$(COMPOSE) up -d --build
	@printf "waiting for API"
	@for i in $$(seq 1 90); do curl -sf http://localhost:8000/healthz >/dev/null 2>&1 && break; printf "."; sleep 2; done; echo " ok"
	@$(MAKE) --no-print-directory urls

down: ## Stop and remove all containers (keeps volumes)
	$(COMPOSE) --profile demo down

clean: ## Stop everything and delete volumes (full reset)
	$(COMPOSE) --profile demo down -v

ps: ## Show service status
	$(COMPOSE) ps

logs: ## Tail logs (all, or SERVICE=<name>)
	$(COMPOSE) logs -f --tail=100 $(SERVICE)

deploy: ## Build + roll out one service. Usage: make deploy SERVICE=api
	@test -n "$(SERVICE)" || { echo "usage: make deploy SERVICE=<name>"; exit 1; }
	-docker tag webperf/$(SERVICE):current webperf/$(SERVICE):previous
	$(COMPOSE) build $(SERVICE)
	-docker tag webperf/$(SERVICE):current webperf/$(SERVICE):$(SHA)
	$(COMPOSE) up -d --no-deps --force-recreate --wait --wait-timeout 120 $(SERVICE) || \
	  { echo ">> $(SERVICE) did not come up healthy. Roll back with: make rollback SERVICE=$(SERVICE)"; exit 1; }
	@echo ">> deployed $(SERVICE) ($(SHA))"

rollback: ## Revert one service to its previous image. Usage: make rollback SERVICE=api
	@test -n "$(SERVICE)" || { echo "usage: make rollback SERVICE=<name>"; exit 1; }
	@docker image inspect webperf/$(SERVICE):previous >/dev/null 2>&1 || { echo "no previous image for $(SERVICE)"; exit 1; }
	docker tag webperf/$(SERVICE):previous webperf/$(SERVICE):current
	$(COMPOSE) up -d --no-deps --force-recreate $(SERVICE)
	@echo ">> rolled back $(SERVICE) to previous image"

stop: ## Stop one service (for failure demos). Usage: make stop SERVICE=worker
	@test -n "$(SERVICE)" || { echo "usage: make stop SERVICE=<name>"; exit 1; }
	$(COMPOSE) stop $(SERVICE)

start: ## Start one stopped service. Usage: make start SERVICE=worker
	@test -n "$(SERVICE)" || { echo "usage: make start SERVICE=<name>"; exit 1; }
	$(COMPOSE) start $(SERVICE)

restart: ## Restart one service. Usage: make restart SERVICE=worker
	@test -n "$(SERVICE)" || { echo "usage: make restart SERVICE=<name>"; exit 1; }
	$(COMPOSE) restart $(SERVICE)

scale-worker: ## Scale worker replicas (same consumer group). Usage: make scale-worker N=2
	@test -n "$(N)" || { echo "usage: make scale-worker N=<count>"; exit 1; }
	$(COMPOSE) up -d --no-deps --no-recreate --scale worker=$(N) worker
	@echo ">> worker scaled to $(N). Partitions rebalance across replicas; watch Grafana 'Active workers' + per-worker rate."

traffic: ## Start the demo traffic generator (streams events to the API)
	$(COMPOSE) --profile demo up -d --build traffic-generator
	@echo ">> traffic-generator running. Stop with: make traffic-stop"

traffic-stop: ## Stop the demo traffic generator
	$(COMPOSE) --profile demo stop traffic-generator

urls: ## Print the service URLs
	@echo ""
	@echo "  Dashboard   http://localhost:8080"
	@echo "  API         http://localhost:8000  (/healthz /metrics /docs)"
	@echo "  Grafana     http://localhost:3000  (anonymous admin)"
	@echo "  Prometheus  http://localhost:9090"
	@echo "  Worker      http://localhost:9100/metrics"
	@echo ""
