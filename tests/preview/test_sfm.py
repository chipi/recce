"""recon.sfm on a small synthetic scene: the model the dense products start from."""

import numpy as np
import synthetic_scene as sc

from recon import sfm


def test_a_model_at_known_poses_is_refined_and_stays_in_their_frame(tmp_path):
    shots = []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        rot, trans = sc.look_at(centre)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        shots.append(sfm.Shot(f"{i:06d}.jpg", image, (sc.FOCAL, sc.FOCAL, sc.W / 2, sc.H / 2),
                              rot, trans))  # fmt: skip
    out = tmp_path / "model"
    stats = sfm.build(shots, out, features=2000, partners=6)
    assert stats["images"] == len(shots)
    assert stats["points"] > 200 and stats["reprojection_px"] < 1.5
    # One similarity brings the refined model back onto the given poses: scale near 1.
    assert abs(stats["sim3_scale"] - 1) < 0.05
    undistorted = out / "undistorted"
    assert len(list((undistorted / "images").iterdir())) == len(shots)
    assert (undistorted / "sparse_txt" / "images.txt").is_file()
    import pycolmap

    rec = pycolmap.Reconstruction(undistorted / "sparse")
    centres = {img.name: img.projection_center() for img in rec.images.values()}
    for s in shots:
        given = -s.rotation.T @ s.translation
        assert np.linalg.norm(centres[s.name] - given) < 0.05  # metres, on a 4 m arc


def test_a_model_from_the_photographs_alone(tmp_path):
    """No poses, no intrinsics: COLMAP finds the camera and the poses; the shape is right up to
    one similarity."""
    images, centres = [], []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        images.append(sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre)))
        centres.append(centre)
    stats = sfm.build_from_images(images, tmp_path / "model", features=2000)
    assert stats["images"] >= 6
    assert stats["scale"] == "arbitrary" and len(stats["cameras"]) == 1
    assert abs(stats["cameras"][0]["params"][0] - sc.FOCAL) / sc.FOCAL < 0.15
    assert (tmp_path / "model" / "undistorted" / "sparse_txt" / "images.txt").is_file()
