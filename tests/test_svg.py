import tempfile
from pathlib import Path

from robo_draw.api import _authorized, _write_upload
from robo_draw.core.drawings import SvgDrawing


def test_group_transform_is_applied():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">
      <g transform="translate(100,50) scale(2)">
        <path d="M0 0 L10 0"/>
      </g>
    </svg>
    """
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "moved.svg"
        path.write_text(svg, encoding="utf-8")
        loaded = SvgDrawing().load(path)
    assert abs(loaded[0].start - (100 + 50j)) < 1e-4
    assert abs(loaded[0].end - (120 + 50j)) < 1e-4


def test_millimetre_width_scales_the_viewbox():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 50 50">
      <path d="M0 0 L10 0"/>
    </svg>
    """
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "units.svg"
        path.write_text(svg, encoding="utf-8")
        loaded = SvgDrawing().load(path)
    assert abs(loaded[0].end - 20) < 1e-4


def test_upload_name_cannot_escape_the_temp_dir():
    path = _write_upload("../outside.svg", b"<svg/>")
    try:
        assert path.parent.name == "robo_draw"
        assert ".." not in path.name
        assert path.suffix == ".svg"
        assert path.read_bytes() == b"<svg/>"
    finally:
        path.unlink(missing_ok=True)


def test_api_token_header():
    assert _authorized({}, "")
    assert not _authorized({}, "secret")
    assert _authorized({"authorization": "Bearer secret"}, "secret")
    assert _authorized({"x-api-token": "secret"}, "secret")
    assert not _authorized({"authorization": "Bearer no"}, "secret")
