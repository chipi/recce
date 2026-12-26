# Share and export

Both need a finished full pass.

## Make a share link

A share publishes the pass's mesh and its About card on the Recce server.

1. Open the project's **Shares** tab.
2. Choose **Who can open it**: **Anyone with the link**, or **Anyone with the link and the
   password** (8 characters or more).
3. Choose how long it **Works for**: **Never** expires, **1 day**, **7 days** or **30 days**.
4. Press **Make a share link**, then copy it.

The **Share** panel in the live view makes a link with no password in one press.

**Remove** stops a link for everyone.

## Who can reach a link

A link opens only for people who can reach your server. The Studio says beside the link when only
this computer, or only your network or tailnet, can open it. A server with no public address
gives links of that kind. If your server has a public address, set it under **Settings** →
**Recce servers** → **Public address for share links**.

## Export the model

In the live view, open **Export the model**.

| Group | Formats |
| --- | --- |
| For other tools | OBJ (with textures), GLB (one file, textures inside), PLY (colour per point), Point cloud PLY (every dense point, when the pass made one) |
| For a 3D printer | STL (shape only), 3MF (with colour) |

For a print, choose:

- **Fit to a size** (the longest side in mm), or **At scale 1:N**, which needs a
  [known size](quality-report.md#the-size);
- the **Shape**: **Shell** (a wall on a base), **Solid to the base** (terrain, seabeds) or
  **Solid object**;
- optionally your **Printer bed**, as `220x220x250`. A larger model is cut into pieces.

The page then says the size, the number of pieces and whether the print is closed. No print made
this way has been tried on a printer yet.

To export a whole project with its photographs, see [archives](storage.md#archive-a-project).

## Print scale markers

**Print scale markers** gives an A4 sheet to lay in your scene; see
[set the size with printed markers](quality-report.md#set-the-size-with-printed-markers). Print it
at 100%.
