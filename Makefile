PY ?= .venv/bin/python

dev-api:
	$(PY) -m uvicorn server:app --host 127.0.0.1 --port 8080 --reload

dev-web:
	pnpm --dir web dev

collect:
	$(PY) cli.py collect

rebuild:
	$(PY) cli.py rebuild

doctor:
	$(PY) cli.py doctor

test:
	$(PY) -m pytest

typecheck:
	pnpm --dir web typecheck

build:
	docker build -t appdials:dev .

export:
	$(PY) cli.py export --out appdials-backup.tar.gz

.PHONY: dev-api dev-web collect rebuild doctor test typecheck build export
