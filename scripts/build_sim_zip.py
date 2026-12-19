"""Build the installable simulator ZIP (custom_components/anchor_alarm_sim/...)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "simulator" / "custom_components" / "anchor_alarm_sim"


def build(out: Path, version: str | None) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(SRC.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            arc = Path("custom_components", "anchor_alarm_sim", path.relative_to(SRC))
            if path.name == "manifest.json" and version:
                manifest = json.loads(path.read_text(encoding="utf-8"))
                manifest["version"] = version
                zf.writestr(arc.as_posix(), json.dumps(manifest, indent=2) + "\n")
            else:
                zf.write(path, arc.as_posix())
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="dist/anchor_alarm_sim.zip")
    parser.add_argument("--version", default=None)
    args = parser.parse_args()
    print(build(Path(args.out), args.version))


if __name__ == "__main__":
    main()
