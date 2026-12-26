.PHONY: run test lint clean

run:
	python3 app.py

test:
	python3 -m pytest -v

clean:
	find . -type d \( -name "__pycache__" -o -name ".pytest_cache" \) -exec rm -rf {} +
