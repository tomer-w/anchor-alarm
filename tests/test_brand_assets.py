"""Check the bundled Home Assistant branding and the release archives."""

from pathlib import Path
import struct
import zipfile

import pytest

from scripts import build_integration_zip
from scripts.build_sim_zip import build

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "component",
    ["custom_components/anchor_alarm", "simulator/custom_components/anchor_alarm_sim"],
)
def test_brand_icon_sizes(component: str) -> None:
    """Home Assistant expects square PNGs at two resolutions."""
    for filename, size in (("icon.png", 256), ("icon@2x.png", 512)):
        png = (ROOT / component / "brand" / filename).read_bytes()
        assert png[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", filename
        assert struct.unpack(">II", png[16:24]) == (size, size), filename


@pytest.mark.parametrize(
    "component",
    ["custom_components/anchor_alarm", "simulator/custom_components/anchor_alarm_sim"],
)
def test_brand_directory_has_only_supported_images(component: str) -> None:
    """HACS default submissions reject hassfest brand-image warnings."""
    allowed = {
        f"{theme}{image}{resolution}.png"
        for theme in ("", "dark_")
        for image in ("icon", "logo")
        for resolution in ("", "@2x")
    }
    assert {path.name for path in (ROOT / component / "brand").iterdir()} <= allowed


def test_simulator_zip_includes_brand_assets(tmp_path: Path) -> None:
    """The release archive retains both supported icons at the install path."""
    brand = "custom_components/anchor_alarm_sim/brand"
    with zipfile.ZipFile(build(tmp_path / "anchor_alarm_sim.zip", "2026.12.0")) as archive:
        for filename in ("icon.png", "icon@2x.png"):
            asset = f"{brand}/{filename}"
            assert archive.read(asset) == (ROOT / "simulator" / asset).read_bytes()
        assert f"{brand}/icon.svg" not in archive.namelist()


def test_integration_zip_has_contents_at_root(tmp_path: Path) -> None:
    """HACS zip_release extracts the archive into custom_components/anchor_alarm."""
    src = ROOT / "custom_components" / "anchor_alarm"
    with zipfile.ZipFile(build_integration_zip.build(tmp_path / "anchor_alarm.zip", None)) as archive:
        names = set(archive.namelist())
        for name in (
            "manifest.json",
            "__init__.py",
            "brand/icon.png",
            "brand/icon@2x.png",
            "frontend/anchor-alarm.js",
        ):
            assert archive.read(name) == (src / name).read_bytes()
        assert "brand/icon.svg" not in names
        assert not any(n.startswith("custom_components/") or "__pycache__" in n for n in names)
    with pytest.raises(SystemExit):
        build_integration_zip.build(tmp_path / "bad.zip", "0.0.0")
