"""A protected project (owner, 2026-12-26): nothing of it is lost by one action."""

import pytest
from svc_helpers import upload

from recon.project import ProjectStore

API = "/api/v1"
WHY = "Protected: switch protection off first"


def protect(client, project, on=True):
    answer = client.patch(f"{API}/projects/{project}", json={"protected": on})
    assert answer.status_code == 200 and answer.json()["protected"] is on
    return answer


def refused(answer):
    assert answer.status_code == 409, answer.text
    assert answer.json()["detail"] == WHY


def photos(client, project):
    return client.get(f"{API}/projects/{project}/photos").json()["photos"]


def reject(client, base, photo):
    named = {"run_id": photo["run_id"], "photo_id": photo["photo_id"]}
    answer = client.patch(f"{base}/photos", json={"photos": [named], "flag": "rejected"})
    assert answer.status_code == 200, answer.text


def test_the_switch_shows_in_the_list_and_on_the_project(client, project):
    assert client.get(f"{API}/projects").json()[0]["protected"] is False
    protect(client, project)
    assert client.get(f"{API}/projects").json()[0]["protected"] is True
    assert client.get(f"{API}/projects/{project}").json()["protected"] is True


def test_a_protected_project_is_not_deleted_until_the_switch_is_off(client, project):
    protect(client, project)
    url = f"{API}/projects/{project}?confirm=Test%20place"
    refused(client.delete(url))
    assert client.get(f"{API}/projects/{project}").status_code == 200
    protect(client, project, False)
    assert client.delete(url).status_code == 200


def test_its_runs_photographs_and_trash_are_not_deleted(client, project, run):
    upload(client, project, run, 1, color=(1, 2, 3))
    upload(client, project, run, 2, color=(4, 5, 6))
    client.post(f"{API}/projects/{project}/runs/{run}/end")
    first, second = photos(client, project)
    base = f"{API}/projects/{project}"
    reject(client, base, first)
    batch = client.post(f"{base}/photos/delete-rejected").json()["trash"].rsplit("/", 1)[1]
    reject(client, base, second)

    protect(client, project)
    refused(client.post(f"{base}/photos/delete-rejected"))
    refused(client.delete(f"{base}/runs/{run}"))
    refused(client.delete(f"{base}/trash/{batch}"))
    refused(client.delete(f"{base}/set-aside/1"))
    assert [p["photo_id"] for p in photos(client, project)] == [second["photo_id"]]
    assert [b["id"] for b in client.get(f"{base}/trash").json()["batches"]] == [batch]
    # Putting back loses nothing.
    assert client.post(f"{base}/trash/{batch}/restore").status_code == 200

    protect(client, project, False)
    assert client.post(f"{base}/photos/delete-rejected").status_code == 200
    assert client.delete(f"{base}/runs/{run}").status_code == 200


def test_an_empty_run_is_still_removed(client, project, run):
    protect(client, project)
    answer = client.delete(f"{API}/projects/{project}/runs/{run}")
    assert answer.status_code == 200 and answer.json()["trash"] is None


@pytest.mark.parametrize("damaged", [False, True])
def test_a_catalog_with_a_protected_project_keeps_its_files(client, tmp_path, damaged):
    made = ProjectStore(tmp_path / "kept").create("Church")
    ProjectStore(tmp_path / "kept").create("Shed")
    made.update_meta(protected=True)
    if damaged:  # whether it is protected cannot be read any more
        (made.recce_dir / "project.json").write_text("{")
    added = client.post(f"{API}/catalogs", json={"name": "Kept", "path": str(tmp_path / "kept")})
    [catalog] = [c for c in added.json()["catalogs"] if c["name"] == "Kept"]
    url = f"{API}/catalogs/{catalog['id']}"
    preview = client.get(f"{url}/delete-preview").json()
    assert preview.get("protected") == (None if damaged else ["Church"])
    answer = client.delete(f"{url}?delete_files=true&confirm=Kept")
    assert answer.status_code == 409
    said = answer.json()["detail"]
    if damaged:
        assert made.path.name in said and "cannot be read" in said
    else:
        assert said == "Protected projects in this catalog: Church: switch protection off first"
    assert made.path.is_dir() and (tmp_path / "kept" / "Shed").is_dir()
    # Off the list alone loses nothing.
    assert client.delete(url).status_code == 200 and made.path.is_dir()


def test_an_export_and_its_import_keep_the_protection(client, project):
    protect(client, project)
    made = client.get(f"{API}/projects/{project}/export")
    assert made.status_code == 200, made.text
    back = client.post(
        f"{API}/projects/import-archive",
        files={"file": ("p.zip", made.content, "application/zip")},
    )
    assert back.status_code == 200, back.text
    assert back.json()["id"] != project and back.json()["protected"] is True


def test_a_project_whose_record_is_gone_is_not_deleted_with_its_catalog(client, tmp_path):
    made = ProjectStore(tmp_path / "kept").create("Church")
    added = client.post(f"{API}/catalogs", json={"name": "Kept", "path": str(tmp_path / "kept")})
    [catalog] = [c for c in added.json()["catalogs"] if c["name"] == "Kept"]
    (made.recce_dir / "project.json").unlink()
    answer = client.delete(f"{API}/catalogs/{catalog['id']}?delete_files=true&confirm=Kept")
    assert answer.status_code == 409, answer.text
    assert made.path.name in answer.json()["detail"] and made.catalog_path.is_file()
