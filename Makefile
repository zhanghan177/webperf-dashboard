# Platform control surface. `make help` lists everything.
# Two stacks on a shared network:
#   webperf-platform (compose.infra.yaml)  — redpanda, postgres, observability
#   webperf-apps     (compose.apps.yaml + services/*/service.compose.yaml glob)
# Adding a service needs NO edit here — drop the folder and the glob includes it.

NET := webperf_net
INFRA := docker compose -f compose.infra.yaml
APP_FILES := -f compose.apps.yaml $(foreach f,$(wildcard services/*/service.compose.yaml),-f $(f))
APPS := docker compose $(APP_FILES)
SHA := $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)

.DEFAULT_GOAL := help
.PHONY: help net up down clean ps logs logs-infra deploy rollback \
        stop start restart scale-worker traffic traffic-stop urls

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.env: ## Create local .env from the example if missing
	cp .env.example .env

net: ## Create the shared network if missing
	@docker network inspect $(NET) >/dev/null 2>&1 || docker network create $(NET)

up: .env net ## Bring up the platform, then the apps; wait until ready
	$(INFRA) up -d
	@echo ">> waiting for schema migration + topic init..."
	$(INFRA) wait migrate redpanda-init
	$(APPS) up -d --build
	@printf ">> waiting for API"
	@for i in $$(seq 1 90); do curl -sf http://localhost:8000/healthz >/dev/null 2>&1 && break; printf "."; sleep 2; done; echo " ok"
	@$(MAKE) --no-print-directory urls

down: ## Stop + remove both stacks (keeps volumes + network)
	-$(APPS) --profile demo down
	-$(INFRA) down

clean: ## Stop everything, delete volumes + network (full reset)
	-$(APPS) --profile demo down -v
	-$(INFRA) down -v
	-docker network rm $(NET)

ps: ## Show status of both stacks
	@$(INFRA) ps
	@$(APPS) ps

logs: ## Tail app logs (all, or SERVICE=<name>)
	$(APPS) logs -f --tail=100 $(SERVICE)

logs-infra: ## Tail platform logs (all, or SERVICE=<name>)
	$(INFRA) logs -f --tail=100 $(SERVICE)

deploy: ## Build + roll out one app service. Usage: make deploy SERVICE=api
	@test -n "$(SERVICE)" || { echo "usage: make deploy SERVICE=<name>"; exit 1; }
	-docker tag webperf/$(SERVICE):current webperf/$(SERVICE):previous
	$(APPS) build $(SERVICE)
	-docker tag webperf/$(SERVICE):current webperf/$(SERVICE):$(SHA)
	$(APPS) up -d --no-deps --force-recreate --wait --wait-timeout 120 $(SERVICE) || \
	  { echo ">> $(SERVICE) did not come up healthy. Roll back with: make rollback SERVICE=$(SERVICE)"; exit 1; }
	@echo ">> deployed $(SERVICE) ($(SHA))"

rollback: ## Revert one app service to its previous image. Usage: make rollback SERVICE=api
	@test -n "$(SERVICE)" || { echo "usage: make rollback SERVICE=<name>"; exit 1; }
	@docker image inspect webperf/$(SERVICE):previous >/dev/null 2>&1 || { echo "no previous image for $(SERVICE)"; exit 1; }
	docker tag webperf/$(SERVICE):previous webperf/$(SERVICE):current
	$(APPS) up -d --no-deps --force-recreate $(SERVICE)
	@echo ">> rolled back $(SERVICE) to previous image"

stop: ## Stop one app service (for failure demos). Usage: make stop SERVICE=worker
	@test -n "$(SERVICE)" || { echo "usage: make stop SERVICE=<name>"; exit 1; }
	$(APPS) stop $(SERVICE)

start: ## Start one stopped app service. Usage: make start SERVICE=worker
	@test -n "$(SERVICE)" || { echo "usage: make start SERVICE=<name>"; exit 1; }
	$(APPS) start $(SERVICE)

restart: ## Restart one app service. Usage: make restart SERVICE=worker
	@test -n "$(SERVICE)" || { echo "usage: make restart SERVICE=<name>"; exit 1; }
	$(APPS) restart $(SERVICE)

scale-worker: ## Scale worker replicas (same consumer group). Usage: make scale-worker N=2
	@test -n "$(N)" || { echo "usage: make scale-worker N=<count>"; exit 1; }
	$(APPS) up -d --no-deps --no-recreate --scale worker=$(N) worker
	@echo ">> worker scaled to $(N). Watch Grafana 'Active workers' + per-worker rate."

traffic: ## Start the demo traffic generator (streams events to the API)
	$(APPS) --profile demo up -d --build traffic-generator
	@echo ">> traffic-generator running. Stop with: make traffic-stop"

traffic-stop: ## Stop the demo traffic generator
	$(APPS) --profile demo stop traffic-generator

urls: ## Print the service URLs
	@echo ""
	@echo "  Dashboard   http://localhost:8080"
	@echo "  API         http://localhost:8000  (/healthz /metrics /docs)"
	@echo "  Grafana     http://localhost:3000  (anonymous admin)"
	@echo "  Prometheus  http://localhost:9090"
	@echo ""
