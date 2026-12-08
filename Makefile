.PHONY: install env test simulate train site serve up down token
install:
	pip install -r requirements-dev.txt
env:
	python3 scripts/make_env.py
test:
	python3 web/build.py && python3 -m pytest -q tests
simulate:
	python3 scripts/simulate.py && cp reports/cost_per_claim.svg web/assets/
train:
	python3 scripts/train_vision.py
site:
	python3 web/build.py
serve:
	PYTHONPATH=backend python3 -m casefile.cli serve
up:
	docker compose up --build -d
down:
	docker compose down
token:
	docker compose exec api python -m casefile.cli token --sub reviewer-1
