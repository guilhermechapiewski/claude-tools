GDIR := mcp-servers/google-services
VENV := $(GDIR)/.venv/bin

.PHONY: help test install install-deps setup

help: ## Show available targets
	@echo "Usage: make <target>"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | \
		awk -F ':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

test: ## Run unit tests
	$(VENV)/python -m pytest $(GDIR)/test_server.py -v

install: ## Install tools/skills into Claude Code
	bash install.sh

install-deps: ## Install Python dependencies into venv
	$(VENV)/pip install -r $(GDIR)/requirements.txt

setup: ## Run OAuth setup
	$(VENV)/python $(GDIR)/setup.py
