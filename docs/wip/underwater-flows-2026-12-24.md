# Underwater flows: from a dive to a print, and what Recce lacks (2026-12-24)

Working note. The owner named the flow on 2026-12-24: divers photograph a reef, a wreck or a structure
(a rig, pipes), often over several dives, and want the model on screen and as a physical 3D print.
Becky Kagan Schott (Liquid Productions) and Bart Pitala (underwater-3d.com) are the people Recce
should serve. This note records what the published sources say they do, then the gaps against
Recce as built on this date. The research went through web summaries; Sketchfab model pages did not
render, and no vendor manual was read. Every fact carries its source.

## What the practitioners do

| | Becky Kagan Schott | Bart Pitala | NOAA Ocean Exploration |
|---|---|---|---|
| Sites | Great Lakes wrecks (Windiate 56 m, Chisholm, Congdon, Detroit), a B-17 in Croatia, Bonaire reefs | More than 20 Baltic wrecks to 85 m | Deep wrecks (Yorktown at about 5 km, Industry at 1,845 m), Great Lakes |
| Capture | Stills under video lights (Light & Motion); three passes: along the hull, 45° down around the gunwale, 8 ft above the deck; 50 to 80% overlap | "Every side"; no further detail published | ROV video cut into stills, or an AUV stereo imager (Voyis) |
| Photographs | 1,844 (Windiate, one 37-min dive), 2,280 (Chisholm), 2,866 (Congdon) | More than 20,000 over three dives (Boelcke) | 1,670 to 10,041 stills |
| Software, time | Metashape; dense cloud 12 h or more, mesh and texture about a day, three days or more in all | Not stated | Metashape (Standard and Professional), Rhino 8; 19 h for Yorktown |
| Delivers | Sketchfab (54 models, about 1.4 M vertices each), VR and phone "virtual dives", museum exhibits, prints (3 to 4 days each) | Hand-painted printed replicas, 35 cm usual, up to 1 m (a week or more of printing); models on his site | Interactive models, orthomosaics, plan and bow views, animations |
| Pain | Bottom time, cold, unknown visibility and light, tall masts, fine parts that break in a print | "Challenges underwater", not detailed | Gaps in footage bridged with smaller models aligned to ship plans |

Sources: liquidproductions.com/services/underwater-photogrammetry, dan.org (Alert Diver, "Bringing
shipwrecks to life"), sketchfab.com/BeckyKaganSchott, underwater-3d.com, oceanexplorer.noaa.gov/photogrammetry
(Industry, USS Yorktown 2025, Northerner).

Printable models on Sketchfab: "printable" means a cleaned mesh (Shemogue: 795 photos, Nikon D500 in an
Aquatica dome housing, Metashape, cleaned in Blender, OBJ) or a mesh split into pieces that fit the
printer bed (Thistlegorm: 2.8 M triangles, 70 × 32 × 10 cm from a 25 cm bed). Watertight meshes and
bases are not mentioned on the pages read. A full-colour print takes 3MF with the materials extension.

Science and inspection add: reef plots with permanent targets screwed into the reef and colour
charts, surveyed again years later and compared colony by colony (NOAA Fisheries; MDPI Remote Sensing
15(16):4077); metrics of 3D surface area, planar area, rugosity; scale bars with coded targets
(0.2 mm mean error in one Florida Keys check, 3dmag.com); ROV inspection of quays, hulls and wind
farms kept for comparison between inspections (Blue Atlas Robotics, 3DF Zephyr).

## Gaps against Recce, 2026-12-24

What Recce has: the photo-only path (COLMAP, 88 of 89 photographs registered on the desk), OpenMVS
dense mesh, Brush splats, render nodes across machines, an honest datasheet that says "arbitrary
scale" without a reference, advice for a diver's next capture, project export between Studios.

| # | Gap | Who needs it | Today |
|---|---|---|---|
| 1 | Sets of 2,000 to 20,000 photographs | Becky, Bart | Measured to 529; exhaustive matching to 150, sequential with 20 neighbours beyond, which misses passes that come back along the hull. Needs retrieval matching (vocabulary tree) and the partitioning of RFC-0003. |
| 2 | Several dives into one model | Becky, Bart, reef surveys | Runs of one project go into one reconstruction, untested across dives; no check that a dive overlaps the others, no "add dive 3 to the finished model". |
| 3 | Video in | NOAA, ROVs, GoPro divers | None: no frame extraction, no sharpness-based frame choice. |
| 4 | RAW in, one development for the set | DSLR divers | None (RFC-0010 is a draft). |
| 5 | Scale | Everyone who prints to a size or measures | Arbitrary without depth. No known-distance entry, no scale-bar or coded-target detection. |
| 6 | Colour underwater | Everyone | None. The reconstruction gives a range per pixel, which Sea-thru needs; nothing uses it yet. |
| 7 | Backscatter and fish | Everyone | No masking; moving fish become noise in the dense mesh. |
| 8 | Dome and flat ports | DSLR divers | Treated as a pinhole camera with one radial term; RFC-0009 is a draft. |
| 9 | Print export | Becky, Bart | GLB only. Missing: STL, OBJ, 3MF (colour), watertight closing, a base, a size in millimetres, splitting to a printer bed, a check of thin parts (masts, bowsprits). |
| 10 | Exports for others' tools | Everyone | Missing OBJ and PLY with textures, Sketchfab upload. |
| 11 | Views for reports | NOAA, archaeology, inspection | No orthomosaic, plan or side views, no measurements or annotations in the viewer, no flythrough video. |
| 12 | Change between surveys | Reef monitoring, inspection | None: no alignment of two surveys on fixed targets, no distance map between them, no reef metrics. |
| 13 | Viewing a photo-only model | Everyone | Fit does not frame it (arbitrary frame and scale), the "none placed" overlay covers it, and the datasheet says 0 of 89 photographs registered when COLMAP registered 88. |
| 14 | Our own test set | The project | No dive set yet; the brief's plan is a friend's large dive set with their Metashape result as the baseline. |

## Proposed order

1. Make the photo-only model usable on screen (13) and give it a size (5: two points and a distance,
   then scale bars).
2. Print export (9): watertight, base, size in millimetres, STL and 3MF, split to a bed; and the plain
   exports (10).
3. A real dive set end to end (14), then large sets (1), several dives (2), video (3).
4. Underwater image quality: colour from range (6), masking (7), ports (8), RAW (4).
5. Report views and change between surveys (11, 12).
