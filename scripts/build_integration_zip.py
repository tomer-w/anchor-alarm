"""Build the HACS release ZIP: the contents of custom_components/anchor_alarm at the archive root."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def build(out: Path, version: str | None, root: Path = ROOT) -> Path:
    src = root / "custom_components" / "anchor_alarm"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            arc = path.relative_to(src).as_posix()
            if arc == "manifest.json":
                manifest = json.loads(path.read_text(encoding="utf-8"))
                if version and manifest["version"] != version:
                    raise SystemExit(f"manifest.json version {manifest['version']} != {version}")
            zf.write(path, arc)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="dist/anchor_alarm.zip")
    parser.add_argument("--version", default=None, help="fail unless manifest.json has this version")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository checkout to package")
    args = parser.parse_args()
    print(build(Path(args.out), args.version, args.root))


if __name__ == "__main__":
    main()
