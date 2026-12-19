# Contributing

Thanks for helping improve Smart Anchor Alarm. Issues and pull requests are welcome.

## Before you start

- For a bug, open an issue with the boat's diagnostics file (**Settings → Devices & services → Smart Anchor Alarm → ⋮ → Download diagnostics**).
- For a larger change, open an issue first so we can agree on the behaviour.
- A missed, late, or false alarm is a safety issue. Say so in the issue title.

## Development

You need Python 3.14 and Node.js 22.

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q tests
node --test tests/js/*.test.mjs
```

- `engine.py` and the modules it imports are pure Python without Home Assistant imports. Put watch logic there and cover it with tests in `tests/test_engine.py`.
- Keep `strings.json` and `translations/en.json` identical for each integration; CI compares them.
- Keep `version` in `manifest.json` and `pyproject.toml` the same; CI checks it.
- Update `README.md` and `docs/` when behaviour changes. They describe current behaviour, not history.
- Try changes in Home Assistant with the simulator in `simulator/custom_components/anchor_alarm_sim`.

## Pull requests

Keep each pull request focused, include tests for behaviour changes, and make sure CI passes.
