.PHONY: setup lint typecheck security complexity test test-unit coverage quality precommit

SRC := mcp_gateway tests
UV := uv run --frozen

setup:
	$(UV) python -c "import fastmcp; print(fastmcp.__version__)"

lint:
	$(UV) ruff check $(SRC)

typecheck:
	$(UV) mypy mcp_gateway

security:
	$(UV) bandit -r mcp_gateway -ll

complexity:
	@output=$$($(UV) radon cc mcp_gateway --min C -s); \
	status=$$?; \
	if [ $$status -ne 0 ]; then exit $$status; fi; \
	if [ -n "$$output" ]; then echo "$$output"; exit 1; fi

test:
	$(UV) pytest -v

test-unit:
	$(UV) pytest -v

coverage:
	$(UV) pytest --cov --cov-report=term-missing

quality: lint typecheck security complexity coverage

precommit: lint typecheck security
