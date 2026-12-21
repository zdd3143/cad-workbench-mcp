# Contributing

Use Python 3.12 or newer in a clean virtual environment.

```sh
python -m pip install -e ".[test]"
ruff check src tests
ruff format --check src tests
python -m pytest -q
```

Tests construct small independent primitives in a temporary directory. No drawings, model keys, desktop session or ODA installation are required. Exercise the installed stdio server as well as the edit engine when changing tool behavior. Include a refusal case for each new write operation.

Use invented strings, synthetic geometry and relative paths. Never attach real drawings, screenshots, previews, customer details, application logs or credentials. The Git allowlist protects common cases only. Check the staged diff before committing. Keep examples and documentation in sync with the tool schemas.
