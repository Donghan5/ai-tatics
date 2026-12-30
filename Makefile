PYTHON ?= python3
PREFIX ?= $(HOME)/.local

.DEFAULT_GOAL := help

.PHONY: help install uninstall clean quality check test

help:
	@printf "AI Tactics (orch) Makefile targets:\n"
	@printf "  make help       Show this help message\n"
	@printf "  make install    Install orch under PREFIX (default: ~/.local)\n"
	@printf "  make uninstall  Remove owned orch installation under PREFIX\n"
	@printf "  make clean      Remove local build and Python cache artifacts\n"
	@printf "  make quality    Run 40-line function and syntax quality checker\n"
	@printf "  make check      Run quality checks and Clean Architecture tests\n"
	@printf "  make test       Run quality checks and full offline unittest suite\n"

install:
	@ORCH_PREFIX='$(PREFIX)' $(PYTHON) scripts/install_orch.py install

uninstall:
	@ORCH_PREFIX='$(PREFIX)' $(PYTHON) scripts/install_orch.py uninstall

clean:
	@find . \( -name ".git" -o -name ".venv" -o -name "venv" -o -name "node_modules" \) -prune -o \
		-type d \( -name "__pycache__" -o -name "*.egg-info" -o -name ".pytest_cache" \) -prune -exec rm -rf {} +
	@rm -rf build dist

quality:
	@$(PYTHON) scripts/check_quality.py

check: quality
	@PYTHONPATH=src $(PYTHON) -m unittest tests.test_quality_gate tests.test_architecture -v

test: quality
	@PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v
