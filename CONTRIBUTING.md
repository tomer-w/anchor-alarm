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
- Keep `version` in `manifest.json` and `pyproject.toml` the same; CI checks it. The release workflow sets both, so you don't edit them by hand.
- Update `README.md` and `docs/` when behaviour changes. They describe current behaviour, not history.
- Try changes in Home Assistant with the simulator in `simulator/custom_components/anchor_alarm_sim`.

## Pull requests

Keep each pull request focused, include tests for behaviour changes, and make sure CI passes.

## Releasing

Versions are CalVer: `<year>.<month>.<patch>`, tagged `v<version>`.

1. Release Drafter keeps a draft release up to date on every push to main, titled `⚓ v<version>`. It bumps the patch number of the latest published release unless a merged pull request is labelled `minor` or `major`. In a new month, edit the draft's tag and title to `v<year>.<month>.0`.
2. Add a `## <version> (<date>)` section to `CHANGELOG.md` on main. The release workflow warns if it is missing; it doesn't write it.
3. Publish the draft. The release workflow then writes the version into both manifests and `pyproject.toml`, commits `Bump version to <version>` to main as github-actions[bot], moves the tag to that commit, and attaches `anchor_alarm.zip` (HACS) and `anchor_alarm_sim.zip` built from it.
