# BroomBuster

Street-sweeping map for the San Francisco Bay Area, Southern and Central California, Portland, Bellingham and Chicago ([sources](data/README.md#sources)).

## Run

```bash
uv sync --locked --all-extras
./run.sh        # http://localhost:8000
```

Before a UI change, run the layout and accessibility check locally (not in CI, not enforced):
`uv run --extra visual python scripts/visual_scenarios.py` (screenshots in `build/visual/`).

## Docs

- [Requirements](docs/requirements.md): scope, UI rules, locked decisions
- [Architecture](docs/architecture.md): diagram, code map, deployment, security
- [Data](data/README.md): sources per city, rebuild, formats
- [Validation](docs/validation.md): schedules checked against Street View

## License

MIT (`LICENSE`). Vendored libraries: [frontend/vendor/README.md](frontend/vendor/README.md).
