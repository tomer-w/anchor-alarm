"""Check the bundled Home Assistant branding and simulator release archive."""

from pathlib import Path
import struct
import zipfile

import pytest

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


def test_simulator_zip_includes_brand_assets(tmp_path: Path) -> None:
    """The release archive retains all three assets at the install path."""
    brand = "custom_components/anchor_alarm_sim/brand"
    with zipfile.ZipFile(build(tmp_path / "anchor_alarm_sim.zip", "2026.12.0")) as archive:
        for filename in ("icon.png", "icon@2x.png", "icon.svg"):
            asset = f"{brand}/{filename}"
            assert archive.read(asset) == (ROOT / "simulator" / asset).read_bytes()
