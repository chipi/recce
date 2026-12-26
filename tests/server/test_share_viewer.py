"""The share page's own files: the gateway serves all of them, and nothing comes from elsewhere."""

import base64
import hashlib
import json
import posixpath
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recon.share import create_gateway
from recon.share.access import hash_password, meta_path, write_json_atomic
from recon.share.gateway import _viewer_files

ROOT = Path(__file__).resolve().parents[2]
SID = "e" * 32
PAGE = f"/s/{SID}/"
_IMPORT = re.compile(r"""^(?:import|export|\})[^'"\n]*?\bfrom\s*['"]([^'"]+)['"]""", re.M)


@pytest.fixture
def gw(tmp_path):
    root = tmp_path / "bundles"
    _share(root, SID, kind="anonymous")
    (tmp_path / "secret.txt").write_text("secret")
    return TestClient(create_gateway(root))


def _policy(response) -> dict[str, list[str]]:
    parts = (p.split() for p in response.headers["content-security-policy"].split(";"))
    return {p[0]: p[1:] for p in parts if p}


def _import_map(page: str) -> tuple[str, dict[str, str]]:
    (text,) = re.findall(r'<script type="importmap">(.*?)</script>', page, re.S)
    return text, json.loads(text)["imports"]


def _loaded(gw) -> dict[str, object]:
    """Every file the page loads, followed through the modules' own imports, by its path."""
    page = gw.get(PAGE).text
    _, mapped = _import_map(page)
    wanted = [posixpath.normpath(PAGE + ref) for ref in re.findall(r'(?:href|src)="([^"]+)"', page)]
    found: dict[str, object] = {}
    while wanted:
        path = wanted.pop()
        if path in found:
            continue
        found[path] = got = gw.get(path)
        assert got.status_code == 200, path
        for name in _IMPORT.findall(got.text):
            if name.startswith("."):
                wanted.append(posixpath.normpath(posixpath.join(posixpath.dirname(path), name)))
                continue
            key = "three" if name == "three" else "three/addons/"
            assert name == "three" or name.startswith(key), f"{path} imports {name}"
            wanted.append(posixpath.normpath(PAGE + mapped[key] + name.removeprefix(key)))
    return found


def test_the_page_and_its_policy_name_no_outside_origin(gw):
    page = gw.get(PAGE)
    assert "://" not in page.text
    assert "://" not in page.headers["content-security-policy"]
    policy = _policy(page)
    assert "'unsafe-inline'" not in policy["script-src"] + policy["style-src"]
    assert policy["default-src"] == ["'none'"]


def test_the_one_inline_script_is_allowed_by_its_hash(gw):
    page = gw.get(PAGE)
    inline, _ = _import_map(page.text)
    hashed = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
    assert _policy(page)["script-src"] == ["'self'", f"'sha256-{hashed}'"]
    assert re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page.text) == ['<script type="importmap">']
    assert "<style" not in page.text and "style=" not in page.text


def test_textures_inside_a_model_may_be_read(gw):
    # three.js takes a texture out of a GLB as a blob: URL and fetches it.
    policy = _policy(gw.get(PAGE))
    assert policy["connect-src"] == ["'self'", "blob:"]
    assert "blob:" in policy["img-src"]


def test_the_gateway_serves_every_file_the_page_loads(gw):
    found = _loaded(gw)
    names = {p.rsplit("/", 1)[1] for p in found}
    assert names >= {
        "viewer.js",
        "viewer.css",
        "three.module.js",
        "three.core.js",
        "GLTFLoader.js",
        "OrbitControls.js",
    }
    for path, got in found.items():
        kind = "text/css" if path.endswith(".css") else "text/javascript"
        assert got.headers["content-type"].startswith(kind), path
        assert got.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert got.headers["x-content-type-options"] == "nosniff"
    ours = [got.text for p, got in found.items() if "/vendor/" not in p]
    assert ours and not any("://" in text for text in ours)


def test_the_licence_goes_with_the_library(gw):
    (module,) = [p for p in _loaded(gw) if p.endswith("/three.module.js")]
    licence = gw.get(module.replace("three.module.js", "LICENSE"))
    assert "MIT License" in licence.text and "three.js authors" in licence.text


@pytest.mark.parametrize(
    "path",
    [
        "{base}/%2e%2e/index.html",
        "{base}/..%2findex.html",
        "{base}/%2e%2e%2f%2e%2e%2fgateway.py",
        "{base}/vendor/three/%2e%2e/%2e%2e/%2e%2e/gateway.py",
        "{base}//etc/hosts",
        "{base}/%2fetc%2fhosts",
        "{base}/index.html",
        "{base}/vendor",
        "{base}/",
        "/s/_viewer/0000000000000000/viewer.js",
        "/s/_viewer/viewer.js",
        "/s/_viewer/%2e%2e/%2e%2e/secret.txt",
    ],
)
def test_the_viewer_route_serves_only_its_own_files(gw, path):
    (script,) = re.findall(r'src="([^"]+viewer\.js)"', gw.get(PAGE).text)
    base = posixpath.dirname(posixpath.normpath(PAGE + script))
    got = gw.get(path.format(base=base))
    assert got.status_code == 404 and "secret" not in got.text and "import" not in got.text


def _share(root: Path, sid: str, **meta) -> None:
    (root / sid).mkdir(parents=True)
    write_json_atomic(meta_path(root, sid), meta)


@pytest.mark.parametrize(
    "meta",
    [
        {"kind": "anonymous"},
        {"kind": "protected", "password": hash_password("long enough")},
        {"kind": "anonymous", "expires_at": 4_000_000_000},
    ],
)
@pytest.mark.parametrize("mounted", [False, True])
def test_an_address_without_its_slash_is_sent_to_the_one_with_it(server, tmp_path, meta, mounted):
    _share(tmp_path / "bundles", SID, **meta)
    app = server.app if mounted else create_gateway(tmp_path / "bundles")
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as anyone:
        for query, kept in (("", ""), ("?a=1&b=%2F", "?a=1&b=%2F")):
            got = anyone.get(f"/s/{SID}{query}")
            assert got.status_code == 308
            # Relative, so a proxy's path prefix is kept.
            assert got.headers["location"] == f"{SID}/{kept}"
        # A redirect is remembered by browsers for good unless told otherwise.
        stays = meta == {"kind": "anonymous"}
        assert got.headers["cache-control"] == ("private, max-age=60" if stays else "no-store")


@pytest.mark.parametrize("sid", ["f" * 32, "short", "_viewer"])
def test_an_unknown_id_without_its_slash_is_still_not_found(gw, sid):
    got = gw.get(f"/s/{sid}", follow_redirects=False)
    assert got.status_code == 404 and "location" not in got.headers


def test_an_expired_share_without_its_slash_still_says_it_expired(tmp_path):
    _share(tmp_path, SID, kind="anonymous", expires_at=10)
    got = TestClient(create_gateway(tmp_path)).get(f"/s/{SID}", follow_redirects=False)
    assert got.status_code == 410 and "location" not in got.headers


def test_the_server_serves_them_without_a_token(server):
    with TestClient(server.app, base_url="http://testserver") as anyone:
        gone = anyone.get("/s/_viewer/0000000000000000/viewer.js")
        assert gone.status_code == 404
        _, _, assets = _viewer_files()
        for name in assets:
            assert anyone.get(f"/s/_viewer/{name}").status_code == 200, name


def test_the_copy_is_of_the_version_the_studio_uses():
    lock = json.loads((ROOT / "apps" / "studio" / "package-lock.json").read_text())
    vendored = ROOT / "src" / "recon" / "share" / "viewer" / "vendor" / "three" / "VERSION"
    assert vendored.read_text().strip() == lock["packages"]["node_modules/three"]["version"], (
        "run scripts/vendor_three.py"
    )
