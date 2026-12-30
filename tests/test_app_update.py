import hashlib
from io import BytesIO
import pytest
import app_update as u


def release(tag=None):
    if tag is None:
        major, minor, patch = u.VERSION.split(".")
        tag = f"v{major}.{minor}.{int(patch) + 1}"
    return dict(tag_name=tag, prerelease=False, draft=False, assets=[dict(
        name=u.EXE, size=3, digest="sha256:" + hashlib.sha256(b"abc").hexdigest(),
        browser_download_url=f"{u.RELEASES}/download/{tag}/{u.EXE}")])


def test_versions():
    assert u.parse_release(release(f"v{u.VERSION}")) is None
    assert u.parse_release(release(), "1.9.0")
    assert u.parse_release(release("v1.0.0")) is None
    for key in ("draft", "prerelease"):
        assert u.parse_release(dict(release(), **{key: True})) is None
    with pytest.raises(ValueError):
        u.parse_release(release("v2.0.0-beta"))


@pytest.mark.parametrize("field", ["digest", "browser_download_url", "name"])
def test_invalid_asset(field):
    data = release()
    data["assets"][0][field] = "other"
    with pytest.raises(ValueError):
        u.parse_release(data)


def test_download(tmp_path, monkeypatch):
    def response(data):
        stream = BytesIO(data)
        stream.geturl = lambda: "https://github.com/test"
        monkeypatch.setattr(u, "urlopen", lambda *a, **kw: stream)
    for bad in (b"ab", b"abd", b"abcd"):
        response(bad)
        with pytest.raises(ValueError):
            u.download(u.parse_release(release()), tmp_path)
        assert not list(tmp_path.iterdir())
    response(b"abc")
    assert u.download(u.parse_release(release()), tmp_path).read_bytes() == b"abc"
