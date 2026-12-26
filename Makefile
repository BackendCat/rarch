# Copy a built judge and the matching command into a fresh directory.
JUDGE ?= .cache/judge
DIR ?= rarch-local

.PHONY: bundle
bundle:
	test -x "$(JUDGE)"
	mkdir "$(DIR)"
	install -Dm755 "$(JUDGE)" "$(DIR)/.cache/judge"
	install -Dm755 rarch "$(DIR)/rarch"
	install -Dm644 -t "$(DIR)/cli/rarchlib" cli/rarchlib/*.py
	install -m644 LICENSE README.md "$(DIR)"
	install -Dm644 docs/files.md "$(DIR)/docs/files.md"
	install -Dm644 -t "$(DIR)/tests" tests/example.py tests/root.py
