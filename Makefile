IMAGE ?= yubi-mm

.PHONY: run test lint docker-build

# Single command for graders: builds the container and runs the evaluation end-to-end.
run: docker-build
	docker run --rm $(IMAGE)

docker-build:
	docker build -t $(IMAGE) .

test:
	uv run --frozen pytest -q

lint:
	uv run --frozen ruff check src tests
