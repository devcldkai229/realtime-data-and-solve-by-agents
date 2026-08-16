.PHONY: up down topics logs ps doctor host

COMPOSE ?= docker compose
INFRA := redpanda redpanda-console redis timescaledb emqx topic-init rp-connect
export PYTHONPATH := src

up:
	$(COMPOSE) up -d $(INFRA)
	$(COMPOSE) wait topic-init || true

down:
	$(COMPOSE) down -v

topics:
	$(COMPOSE) exec redpanda rpk topic list

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=80

doctor:
	python tools/check_infra.py

host:
	powershell -File scripts/run_host.ps1
