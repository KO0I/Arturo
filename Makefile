
.PHONY: test install

test:
	./scripts/run_tests.sh

install:
	python3 -m pip install .
