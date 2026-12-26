# Contributing

The most useful report is a public repository that archbrief maps wrongly. Open an issue with the repository,
the line that is wrong or missing in the overview, and the source line it should come from.

For a code change:

```bash
pip install -e ".[dev]"
python -m pytest -q
ruff check . && ruff format --check .
```

- Add a small fixture repository to a test (see `tests/test_real_world.py`): tests use no network.
- Never import or run the analysed code, and never print a configuration value.
- Prefer a visible gap ("built at run time") to a guess: a wrong path misleads an agent more than a missing one.
