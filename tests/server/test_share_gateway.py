import io
import re
import zipfile

import pytest
import scene
from fastapi.testclient import TestClient

from recon.share import BundleError, build_bundle, create_gateway, unpack_bundle

B = "/server/v1"
GOOD = {"mesh.glb": b"glTF-fake", "about.json": b"{}"}


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_publish_and_serve(server, tmp_path):
    bundle = build_bundle(b"glTF-fake", {"scale": {"statement": "Size unknown."}})
    server.put(f"{B}/blobs/{scene.sha(bundle)}", content=bundle)
    share = server.post(f"{B}/shares", json={"bundle": scene.sha(bundle)}).json()

    assert re.fullmatch(r"[0-9a-f]{32}", share["share_id"])  # 128 bits
    assert share["url"].endswith(f"/s/{share['share_id']}/")

    gw = TestClient(create_gateway(tmp_path / "bundles"))
    page = gw.get(f"/s/{share['share_id']}/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    (script,) = re.findall(r'<script type="module" src="([^"]+)">', page.text)
    viewer = gw.get(f"/s/{share['share_id']}/{script}").text  # the fixed viewer
    assert "mesh.glb" in viewer and "about.json" in viewer
    glb = gw.get(f"/s/{share['share_id']}/mesh.glb")
    assert glb.content == b"glTF-fake" and glb.headers["content-type"] == "model/gltf-binary"
    assert "Size unknown." in gw.get(f"/s/{share['share_id']}/about.json").json()["lines"]


def test_share_ids_are_not_repeated(tmp_path):
    ids = {unpack_bundle(_zip(GOOD), tmp_path, 1000) for _ in range(5)}
    assert len(ids) == 5


@pytest.mark.parametrize(
    "path",
    [
        "/s/{id}/%2e%2e/{other}/secret.txt",
        "/s/{id}/..%2f{other}%2fsecret.txt",
        "/s/{id}/%2e%2e%2f%2e%2e%2fsecret.txt",
        "/s/{id}//secret.txt",
        "/s/{id}/link",
        "/s/{id}/index.html",
    ],
)
def test_gateway_refuses_traversal(tmp_path, path):
    root = tmp_path / "bundles"
    sid, other = "a" * 32, "b" * 32
    (root / sid).mkdir(parents=True)
    (root / other).mkdir()
    (root / other / "secret.txt").write_text("secret")
    (tmp_path / "secret.txt").write_text("secret")
    (root / sid / "link").symlink_to(root / other / "secret.txt")
    gw = TestClient(create_gateway(root))
    r = gw.get(path.format(id=sid, other=other))
    assert r.status_code == 404 and "secret" not in r.text


def test_gateway_never_lists_and_has_no_write_route(tmp_path):
    root = tmp_path / "bundles"
    sid = "c" * 32
    (root / sid / "sub").mkdir(parents=True)
    gw = TestClient(create_gateway(root))
    assert gw.get("/s/").status_code == 404
    assert gw.get("/").status_code == 404
    assert gw.get(f"/s/{sid}/sub").status_code == 404  # a directory is not served
    assert gw.get("/s/short/").status_code == 404  # not a 128-bit id
    assert gw.get(f"/s/{'d' * 32}/").status_code == 404  # no such share, no viewer
    assert gw.put(f"/s/{sid}/mesh.glb", content=b"x").status_code == 405
    assert gw.post(f"/s/{sid}/", content=b"x").status_code == 405


@pytest.mark.parametrize(
    "files",
    [
        {"mesh.glb": b"x"},
        {**GOOD, "index.html": b"<script>"},
        {**GOOD, "../evil": b"x"},
        {**GOOD, "/abs": b"x"},
    ],
)
def test_unpack_accepts_only_the_two_data_files(tmp_path, files):
    with pytest.raises(BundleError):
        unpack_bundle(_zip(files), tmp_path / "b", 1000)
    assert not (tmp_path / "evil").exists()


def test_unpack_refuses_oversize_and_non_zip(tmp_path):
    with pytest.raises(BundleError):
        unpack_bundle(_zip({"mesh.glb": b"x" * 2000, "about.json": b"{}"}), tmp_path / "b", 1000)
    with pytest.raises(BundleError):
        unpack_bundle(b"not a zip", tmp_path / "b", 1000)


def test_server_rejects_bad_bundle_over_http(server):
    bad = _zip({"nope.txt": b"x"})
    server.put(f"{B}/blobs/{scene.sha(bad)}", content=bad)
    assert server.post(f"{B}/shares", json={"bundle": scene.sha(bad)}).status_code == 400


def _publish(server, tmp_path):
    bundle = build_bundle(b"glTF-fake", {})
    server.put(f"{B}/blobs/{scene.sha(bundle)}", content=bundle)
    return server.post(f"{B}/shares", json={"bundle": scene.sha(bundle)}).json()["share_id"]


def test_a_share_can_be_removed(server, tmp_path):
    share = _publish(server, tmp_path)
    assert (tmp_path / "bundles" / share).is_dir()
    assert server.delete(f"{B}/shares/{share}").status_code == 200
    assert not (tmp_path / "bundles" / share).exists()
    gw = TestClient(create_gateway(tmp_path / "bundles"))
    assert gw.get(f"/s/{share}/").status_code == 404
    assert server.delete(f"{B}/shares/{share}").status_code == 404


@pytest.mark.parametrize(
    "name", ["..", "%2e%2e", "..%2fserver", "a" * 31, "A" * 32, ".incoming-" + "a" * 32, "x/y"]
)
def test_removing_a_share_refuses_anything_but_an_id(server, tmp_path, name):
    keep = tmp_path / "bundles" / "keep"
    keep.mkdir(parents=True)
    assert server.delete(f"{B}/shares/{name}").status_code in (400, 404)
    assert keep.is_dir()


def test_removing_a_share_needs_a_token(server):
    server.headers.pop("Authorization")
    assert server.delete(f"{B}/shares/{'a' * 32}").status_code == 401
