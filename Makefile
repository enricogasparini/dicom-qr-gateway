.PHONY: help install dev lint format test cov run docker-build clean

help:
	@echo "Targets:"
	@echo "  install       Install runtime dependencies"
	@echo "  dev           Install dev + runtime dependencies"
	@echo "  lint          Run ruff check + ruff format --check + mypy"
	@echo "  format        Auto-format with ruff format + ruff --fix"
	@echo "  test          Run pytest"
	@echo "  cov           Run pytest with coverage report"
	@echo "  run           Run the API locally with uvicorn (dev mode)"
	@echo "  docker-build  Build the Docker image"
	@echo "  clean         Remove caches and build artifacts"

install:
	pip install -e .

dev:
	pip install -e ".[dev]"

lint:
	ruff check .
	ruff format --check .
	mypy .

format:
	ruff format .
	ruff check --fix .

test:
	pytest

cov:
	pytest --cov-report=html
	@echo "HTML report: htmlcov/index.html"

run:
	uvicorn app:app --reload --host 0.0.0.0 --port 6000

docker-build:
	docker build -t dicom-qr-gateway:local .

clean:
	rm -rf build dist *.egg-info .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml
	find . -type d -name __pycache__ -exec rm -rf {} +
