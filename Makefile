SHELL := /bin/sh
DOTNET := $(if $(wildcard $(CURDIR)/.tools/dotnet/dotnet),$(CURDIR)/.tools/dotnet/dotnet,dotnet)
export PATH := $(CURDIR)/.tools/dotnet:$(PATH)
export DOTNET_CLI_HOME := $(CURDIR)/.tools
export DOTNET_CLI_TELEMETRY_OPTOUT := 1
export GOCACHE := $(CURDIR)/.tools/gocache
ARTIFACTS := $(CURDIR)/artifacts

.PHONY: setup generate check-generated verify build test pack

setup:
	cd sdks/python && uv venv --allow-existing --python 3.13 && uv pip sync --require-hashes requirements-dev.txt
	cd sdks/typescript && pnpm install --frozen-lockfile
	cd sdks/rust && cargo fetch --locked
	$(DOTNET) restore conformance/csharp

generate:
	python3 generator/generate.py
	python3 generator/type_coverage.py

check-generated:
	python3 generator/generate.py --check
	python3 generator/type_coverage.py --check

verify:
	python3 -m unittest discover -s generator
	sdks/python/.venv/bin/ruff check generator
	sdks/python/.venv/bin/ruff format --check generator
	python3 generator/verify.py
	cd sdks/python && .venv/bin/python scripts/contracts.py && .venv/bin/mypy proofline && .venv/bin/ruff check proofline
	cd sdks/typescript && npm run lint && node check-claims.mjs
	cd sdks/go && go vet ./...
	cd sdks/rust && cargo fmt --check

build:
	cd sdks/typescript && npm run build
	cd sdks/go && go build ./...
	cd sdks/rust && cargo build --locked
	$(DOTNET) build sdks/csharp

test: build verify
	python3 conformance/typecheck.py
	cd sdks/python && .venv/bin/python -m pytest -q
	cd sdks/typescript && npm test
	python3 conformance/run.py

pack: build
	mkdir -p "$(ARTIFACTS)"
	cd sdks/typescript && npm pack --ignore-scripts --pack-destination "$(ARTIFACTS)"
	cd sdks/python && .venv/bin/python -m build --no-isolation --outdir "$(ARTIFACTS)"
	$(DOTNET) pack sdks/csharp -o "$(ARTIFACTS)"
	cd sdks/rust && cargo package --locked --allow-dirty --offline && cp target/package/*.crate "$(ARTIFACTS)/"
	tar -czf "$(ARTIFACTS)/proofline-go.tar.gz" -C sdks/go go.mod LICENSE README.md $(notdir $(filter-out %_test.go,$(wildcard sdks/go/*.go)))
