# Back up a catalog

A backup is one `.zip` file of a whole [catalog](storage.md#catalogs). You download it and keep
it where you want.

## Make one

1. Open **Settings** → **Catalogs and storage**.
2. On the catalog, press **Back up this catalog**.
3. Choose what it holds:
    - **Everything**: originals, passes, products and the projects' settings.
    - **Without what can be made again**: originals, records, measurements and settings. Viewing
      copies, previews and the results of passes are left out; a new pass makes them again. What
      each pass was made with stays in.
4. Press **Download the backup**.

The file is written while your browser saves it, so it takes as long as the download. Keep the
Studio running until it ends. A download that breaks off leaves a file that does not open: make
the backup again. Beside the button the Studio says when the last whole one was made.

<!-- screenshot: Settings, Catalogs and storage, the backup dialog with the two choices -->

Check that the disk you save to has room, and that it takes files larger than 4 GB (a disk
formatted FAT32 does not).

## What is in it

A folder for each project, the workflows you made that a project uses with their develop presets,
and `READ ME.txt`, which
says in plain words what the file is and names anything that was missing or damaged.

It holds no tokens, keys, share links, paired phones, linked servers or render nodes: set those up
again. Projects and photographs in the trash are not in it. Your photographs can say where they
were taken, so keep the file somewhere safe.

## Bring it back

1. On the catalog that takes the projects, press **Import a backup**.
2. Choose the `.zip` as it was saved. Do not unpack it.

A project that the catalog has already is left as it is. The disk needs room for the file and for
what it unpacks to.

For one project alone, unpack the backup, compress that project's folder, and use
**Import a project** on the **Projects** page.

!!! note "Safari"

    Safari may unpack a downloaded zip and put the zip in the Trash. Take the zip from the Trash,
    or switch off **Open "safe" files after downloading**.

!!! warning "Not tried on Windows or Linux desktops"

    The archive is checked with macOS's and Info-ZIP's unpacking tools. Opening it by a double
    click has not been tried on any system.
