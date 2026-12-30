"""Workflows: the step catalogue, the system set, resolution and a person's store."""

import json

import pytest

from recon import workflows as wf

CATALOGUE = [
    ("input", "photos", "always", "studio", None, True),
    ("input", "video", "optional", "studio", None, True),
    ("input", "phone", "optional", "phone", None, True),
    ("prepare", "develop", "optional", "studio", None, True),
    ("prepare", "frames", "optional", "studio", None, True),
    ("prepare", "groups", "always", "studio", None, True),
    ("geometry", "preview", "optional", "studio", None, True),
    ("geometry", "sfm", "always", "node", "sfm/colmap", True),
    ("geometry", "scale", "optional", "node", None, True),
    ("products", "fused", "optional", "node", "mesh/tsdf", True),
    ("products", "dense", "optional", "node", "mesh/openmvs", True),
    ("products", "splat", "optional", "node", "splat/brush", True),
    ("colour", "texture", "optional", "node", "mesh/textured", True),
    ("colour", "range", "optional", "node", None, False),
    ("deliver", "sheet", "always", "node", "datasheet/full", True),
    ("deliver", "share", "optional", "studio", None, True),
    ("deliver", "print", "optional", "studio", None, True),
]
SYSTEM = ["iphone", "camera", "action", "dslr", "uw-dslr", "uw-action", "drone", "cameras"]


def test_the_catalogue_is_the_contracts_table():
    cat = wf.catalogue()
    assert [p["id"] for p in cat["phases"]] == [
        "input", "prepare", "geometry", "products", "colour", "deliver",
    ]  # fmt: skip
    assert [p["name"] for p in cat["phases"]] == [
        "Input", "Prepare", "Geometry", "Products", "Colour", "Deliver",
    ]  # fmt: skip
    keys = ("phase", "id", "kind", "runs_on", "stage", "built")
    assert [tuple(s[k] for k in keys) for s in cat["steps"]] == CATALOGUE
    for s in cat["steps"]:
        assert set(s) == {"id", "phase", "name", "sub", "kind", "runs_on", "stage", "built",
                          "settings"}  # fmt: skip
        assert s["name"] and s["sub"]
        for setting in s["settings"]:
            assert set(setting) <= {"key", "label", "type", "choices", "default", "min", "max"}
            assert setting["type"] in ("choice", "number", "text")
    develop = next(s for s in cat["steps"] if s["id"] == "develop")
    assert [(x["key"], x["default"]) for x in develop["settings"]] == [("look", None)]


def test_each_number_setting_carries_its_range():
    settings = [s for step in wf.catalogue()["steps"] for s in step["settings"]]
    numbers = {s["key"]: (s["min"], s["max"]) for s in settings if s["type"] == "number"}
    assert numbers == {
        "min_confidence": (0, 2),
        "resolution_level": (0, 6),
        "splat_resolution": (640, 4096),
        "splat_steps": (1000, 100000),
        "frames_per_second": (0.2, 10.0),
        "max_frames": (10, 5000),
    }
    assert all("min" not in s for s in settings if s["type"] != "number")


def test_the_system_set_resolves_and_never_switches_on_what_is_not_built():
    built = {s["id"]: s["built"] or s["kind"] == "always" for s in wf.catalogue()["steps"]}
    assert [w["id"] for w in wf.SYSTEM_WORKFLOWS] == SYSTEM
    for doc in wf.SYSTEM_WORKFLOWS:
        assert doc["system"] is True and doc["version"] == 1 and doc["based_on"] is None
        steps = wf.resolve(doc)
        assert list(steps) == list(built)
        for sid, step in steps.items():
            assert set(step) == {"on", "settings", "nodes"}
            assert built[sid] or step["on"] is False, f"{doc['id']}.{sid}"
        assert steps["photos"]["on"] and steps["sfm"]["on"] and steps["sheet"]["on"]


def test_resolve_fills_the_defaults():
    steps = wf.resolve({"steps": {"fused": {"on": True}}})
    assert steps["fused"] == {"on": True, "settings": {"min_confidence": 1}, "nodes": None}
    assert steps["develop"]["settings"] == {"look": None}
    assert steps["groups"]["on"] is True  # mandatory is on, built or not


@pytest.mark.parametrize(
    ("steps", "match"),
    [
        ({"warp": {"on": True}}, "unknown step"),
        ({"sfm": {"settings": {"speed": 9}}}, "unknown setting"),
        ({"sfm": {"on": False}}, "cannot be switched off"),
        ({"groups": {"on": False}}, "cannot be switched off"),
        ({"range": {"on": True}}, "not built"),
        ({"sfm": {"nodes": []}}, "nodes"),
        ({"sfm": {"nodes": "x3"}}, "nodes"),
        ({"sfm": {"nodes": [""]}}, "nodes"),
        ({"preview": {"nodes": ["x3"]}}, "nodes"),
        ({"fused": {"settings": {"min_confidence": 7}}}, "min_confidence"),
        ({"fused": {"settings": {"min_confidence": "1"}}}, "min_confidence"),
        ({"sfm": {"settings": {"pairs": "all"}}}, "pairs"),
        ({"develop": {"settings": {"look": 3}}}, "look"),
        ({"sfm": {"on": "yes"}}, "on"),
        ({"sfm": {"colour": 1}}, "unknown field"),
        ({"sfm": []}, "must be an object"),
        ([], "must be an object"),
    ],
)
def test_validation_says_what_is_wrong(steps, match):
    with pytest.raises(wf.WorkflowError, match=match):
        wf.resolve({"steps": steps})


def test_the_contracts_example_file_resolves():
    steps = {
        "develop": {"on": True, "settings": {"look": "underwater-lights"}},
        "sfm": {"on": True, "settings": {"pairs": "auto"}, "nodes": None},
        "dense": {"on": True, "settings": {}, "nodes": ["x3"]},
    }
    assert wf.resolve({"steps": steps})["dense"]["nodes"] == ["x3"]


def test_saving_back_every_step_of_an_unchanged_workflow_makes_no_version(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    for source in SYSTEM:
        made = store.create(source, source={"id": source})
        every = wf.resolve(made)
        assert every["groups"]["on"] is True
        assert store.save(made["id"], every)["version"] == 1
        assert store.get(made["id"])["steps"] == made["steps"]


def test_store_creates_saves_versions_and_deletes(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    made = store.create("My Reef!")
    assert made["id"].startswith("my-reef-") and made["version"] == 1
    assert made["system"] is False and made["based_on"] is None
    assert (tmp_path / "workflows" / f"{made['id']}.json").is_file()

    same = store.save(made["id"], {"fused": {"on": True, "settings": {}, "nodes": None}})
    assert same["version"] == 1, "identical steps, name and description make no new version"
    two = store.save(made["id"], {"dense": {"on": True}}, description="Reefs")
    assert two["version"] == 2 and two["name"] == "My Reef!"
    three = store.save(made["id"], {"dense": {"on": True}}, name="Reef")
    assert three["version"] == 3 and three["description"] == "Reefs"
    assert store.versions(made["id"]) == [1, 2, 3]
    assert store.get(made["id"], 1)["name"] == "My Reef!"
    assert store.get(made["id"])["version"] == 3
    assert store.get(made["id"], 2)["steps"] == {"dense": {"on": True}}, "only what differs"

    store.delete(made["id"])
    with pytest.raises(wf.UnknownWorkflowError):
        store.get(made["id"])


def test_store_duplicates_any_version_and_records_where_from(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    copy = store.create("Deep", source={"id": "uw-dslr"})
    assert copy["based_on"] == {"id": "uw-dslr", "version": 1}
    assert wf.resolve(copy) == wf.resolve(store.get("uw-dslr"))
    store.save(copy["id"], {})
    again = store.create("Again", source={"id": copy["id"], "version": 1})
    assert again["based_on"] == {"id": copy["id"], "version": 1}
    assert wf.resolve(again) == wf.resolve(store.get("uw-dslr"))
    with pytest.raises(wf.UnknownWorkflowError):
        store.create("x", source={"id": copy["id"], "version": 9})


def test_system_workflows_cannot_be_saved_or_deleted(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    with pytest.raises(wf.SystemWorkflowError):
        store.save("iphone", {})
    with pytest.raises(wf.SystemWorkflowError):
        store.delete("iphone")
    assert [w["id"] for w in store.latest()] == SYSTEM


def test_store_refuses_names_and_ids_it_cannot_use(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    for name in ("  ", "x" * 201):
        with pytest.raises(wf.WorkflowError, match="name"):
            store.create(name)
    for wid in ("../x", "..", "nope"):
        with pytest.raises(wf.UnknownWorkflowError):
            store.get(wid)


def test_export_and_import(tmp_path):
    store = wf.WorkflowStore(tmp_path / "a")
    made = store.create("Wreck")
    store.save(made["id"], {"dense": {"on": True, "nodes": ["x3"]}}, description="d")
    doc = store.export(made["id"])
    assert json.loads(json.dumps(doc)) == doc and doc["version"] == 2

    other = wf.WorkflowStore(tmp_path / "b")
    first = other.import_document(doc)
    assert first["id"] == made["id"] and first["version"] == 1 and first["system"] is False
    assert wf.resolve(first)["dense"]["nodes"] == ["x3"]
    second = other.import_document(doc)
    assert second["id"] != made["id"]


@pytest.mark.parametrize("wid", ["iphone", "../../evil", "Bad Id", None, 7])
def test_an_import_never_becomes_or_overwrites_a_system_workflow(tmp_path, wid):
    store = wf.WorkflowStore(tmp_path)
    doc = {"id": wid, "name": "Mine", "system": True, "version": 1, "steps": {}}
    made = store.import_document(doc)
    assert made["id"] != wid and made["system"] is False
    assert store.get("iphone")["name"] != "Mine"
    assert [p.name for p in (tmp_path / "workflows").iterdir()] == [f"{made['id']}.json"]


@pytest.mark.parametrize(
    "doc", [[], {}, {"name": "x", "steps": {"warp": {}}}, {"name": 3, "steps": {}}]
)
def test_an_import_that_is_not_a_workflow_is_refused(tmp_path, doc):
    with pytest.raises(wf.WorkflowError):
        wf.WorkflowStore(tmp_path).import_document(doc)


def test_products_and_targets():
    def of(**steps):
        return wf.products_and_targets(wf.resolve({"steps": steps}))

    assert of() == (["mesh_textured"], {})
    assert of(texture={"on": False}) == (["mesh"], {})
    assert of(fused={"on": False}, dense={"on": True}, splat={"on": True}) == (
        ["mesh_dense", "splat"],
        {},
    )
    products, targets = of(
        sfm={"nodes": ["a"]},
        dense={"on": True, "nodes": ["b", "c"]},
        splat={"on": False, "nodes": ["d"]},
        sheet={"nodes": ["a"]},
    )
    assert products == ["mesh_textured", "mesh_dense"]
    assert targets == {"sfm/colmap": ["a"], "mesh/openmvs": ["b", "c"], "datasheet/full": ["a"]}


def test_the_system_workflows_ask_for_the_products_that_fit_them():
    store = {w["id"]: wf.products_and_targets(wf.resolve(w))[0] for w in wf.SYSTEM_WORKFLOWS}
    assert store["iphone"] == ["mesh_textured"]
    assert store["camera"] == store["drone"] == ["mesh_dense"]
    for wid in ("action", "dslr", "uw-dslr", "uw-action"):
        assert store[wid] == ["mesh_dense", "splat"]
    # Only the phone has poses for the live preview.
    assert [w["id"] for w in wf.SYSTEM_WORKFLOWS if wf.resolve(w)["preview"]["on"]] == ["iphone"]


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["a.ARW", "b.arw"], "dslr"),
        (["a.jpg", "b.dng"], "camera"),
        (["GX01.MP4"], "action"),
        (["a.jpg", "GX01.MP4"], "camera"),
        (["a.jpg", "b.heic"], "camera"),
        ([], "camera"),
    ],
)
def test_suggest(files, expected):
    got = wf.suggest(files)
    assert got["id"] == expected and got["reason"]
    assert wf.suggest(files, captured=True)["id"] == "iphone"


def test_the_raw_and_underwater_system_workflows_develop():
    got = {
        w["id"]: (step["on"], step["settings"]["look"])
        for w in wf.SYSTEM_WORKFLOWS
        for step in [wf.resolve(w)["develop"]]
    }
    assert got == {
        "iphone": (False, None),
        "camera": (False, None),
        "action": (False, None),
        "dslr": (True, None),
        "uw-dslr": (True, "underwater-lights"),
        "uw-action": (True, "underwater-lights"),
        "drone": (False, None),
        "cameras": (False, None),
    }


def test_a_preset_is_checked_where_a_workflow_is_written(tmp_path):
    store = wf.WorkflowStore(tmp_path, presets=lambda: ["warm-abc"])
    made = store.create("Mine")
    step = {"develop": {"on": True, "settings": {"look": "warm-abc"}}}
    assert store.save(made["id"], step)["version"] == 2
    with pytest.raises(wf.WorkflowError, match="preset"):
        store.save(made["id"], {"develop": {"settings": {"look": "nope"}}})
    # A preset deleted since leaves the workflow readable.
    assert wf.resolve(wf.WorkflowStore(tmp_path).get(made["id"]))["develop"]["on"] is True


@pytest.mark.parametrize(
    ("stored", "look"),
    [
        ({"preset": "underwater-blue"}, "underwater-blue"),
        ({"preset": "underwater-blue", "look": "daylight"}, "daylight"),
        ({"preset": "neutral"}, None),
        ({"preset": "neutral", "look": "daylight"}, "daylight"),
    ],
)
def test_a_workflow_written_with_a_preset_reads_it_as_its_look(stored, look):
    steps = wf.resolve({"steps": {"develop": {"on": True, "settings": stored}}})
    assert steps["develop"]["settings"] == {"look": look}


def test_the_dense_and_splat_steps_offer_their_stages_settings():
    from recon import stages

    cat = {s["id"]: s for s in wf.catalogue()["steps"]}
    offered = {
        "dense": {x["key"]: x["default"] for x in cat["dense"]["settings"]},
        "splat": {x["key"]: x["default"] for x in cat["splat"]["settings"]},
    }
    assert offered == {
        "dense": {"resolution_level": 1, "crop_to_subject": "off"},
        "splat": {"splat_resolution": 1920, "splat_steps": 15000},
    }
    # A workflow's range is the stage's own: what passes here is not refused on a node.
    for step, stage in (("dense", "mesh/openmvs"), ("splat", "splat/brush")):
        for key in offered[step]:
            declared = stages.STAGES[stage].params[key]
            if declared.choices:
                (setting,) = [x for x in cat[step]["settings"] if x["key"] == key]
                assert tuple(setting["choices"]) == declared.choices
            else:
                assert wf._RANGES[key] == (declared.low, declared.high)
    with pytest.raises(wf.WorkflowError, match="splat_steps"):
        wf.resolve({"steps": {"splat": {"on": True, "settings": {"splat_steps": 10}}}})


def test_the_camera_step_offers_the_feature_search_and_every_system_workflow_keeps_the_standard():
    from recon import stages

    cat = {s["id"]: s for s in wf.catalogue()["steps"]}
    (sift,) = [x for x in cat["sfm"]["settings"] if x["key"] == "sift"]
    assert (sift["type"], sift["choices"], sift["default"]) == (
        "choice", ["standard", "thorough"], "standard",
    )  # fmt: skip
    assert tuple(sift["choices"]) == stages.STAGES["sfm/colmap"].params["sift"].choices
    for workflow in wf.SYSTEM_WORKFLOWS:
        assert wf.resolve(workflow)["sfm"]["settings"]["sift"] == "standard"
    chosen = wf.resolve({"steps": {"sfm": {"settings": {"sift": "thorough"}}}})
    assert chosen["sfm"]["settings"]["sift"] == "thorough"
    with pytest.raises(wf.WorkflowError, match="sift"):
        wf.resolve({"steps": {"sfm": {"settings": {"sift": "fast"}}}})
