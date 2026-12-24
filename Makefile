PYTHON ?= python3
PORT ?=
DB ?= data/dashboard.sqlite3

.DEFAULT_GOAL := help
.PHONY: help start serve sync test

help: ## Show available targets
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-8s %s\n", $$1, $$2}'
	@echo "  Variables: PORT=<port> (default 8770, or a free port if busy), DB=<sqlite path>, ORCA_BIN=<orca path>"

start: ## Sync once, then serve on 127.0.0.1 with a sync every 15 minutes
	PORT=$(PORT) DASHBOARD_DB="$(DB)" $(PYTHON) -m dashboard start

serve: ## Serve without the initial sync (still syncs on page open and every 15 minutes)
	PORT=$(PORT) DASHBOARD_DB="$(DB)" $(PYTHON) -m dashboard serve

sync: ## Sync once from the Orca CLI (read-only) and exit
	DASHBOARD_DB="$(DB)" $(PYTHON) -m dashboard sync

test: ## Run unit tests (fixture data only)
	$(PYTHON) -m unittest discover -s tests -t . -v
