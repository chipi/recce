# Storage, protection and archives

## Catalogs

A catalog is a folder that holds projects. The Studio keeps several and has one open. The default
is `~/Recce`.

Under **Settings** → **Catalogs and storage** you can create, rename and **Open** catalogs,
**Remove from the list** (files stay) or **Delete its files…** (cannot be undone). The paired
phone follows the open catalog.

## Where a catalog's parts live

Each catalog lists where its **Catalog**, **Photographs**, **Results** and **Caches** are, with
the space used and free. You can put parts on other disks. The catalog's databases and the results
stay on a local disk.

## Move to another disk

1. Press **Change…** on the row (or on the catalog's row to move the whole catalog).
2. Choose a folder. The Studio checks it, then press **Move**.

The catalog is closed while it moves. Each file is copied and read back before the old copy is
removed. An interrupted move offers **Resume** or **Discard**.

!!! warning "Not tried on real disks"

    Moves are tested in the test suite only, with a simulated second disk. They have not been run
    on a real second disk or a network share. Keep a backup of your photographs before you move
    them.

When a disk is gone for good, **Stop using this folder…** makes the catalog usable again. It
moves and deletes nothing, and the dialog lists what is lost unless the disk returns.

## Protect a project

In the project card's menu choose **Protect**, or switch on **Protect this project** in the live
view. While it is on, the project, its runs, its photographs and its trash cannot be deleted, and
a catalog holding it cannot have its files deleted.

Protection does not copy anything. It is no substitute for a backup.

## Delete a project

**Delete…** asks for the project's name. The project leaves the Studio and its folder moves to the
trash folder in the projects folder, where you can recover it by hand.

## Back up a catalog

**Back up this catalog** downloads every project as one file: see [Back up a catalog](backup.md).

## Archive a project

From the project card's menu:

- **Export with results** downloads the photographs and the reconstructions.
- **Export photographs only** downloads the photographs.

**Import a project**, on the **Projects** page, reads such a `.zip` on this or another Studio.
When an export lacks files, the Studio says which; read that message before you rely on the
archive.
