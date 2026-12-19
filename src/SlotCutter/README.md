# Slot Cutter

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="resources/slotcutter-dark.svg">
  <img src="resources/slotcutter.svg" alt="Slot Cutter logo" width="128"/>
</picture>

**Slot Cutter** is an [Autodesk Fusion](https://www.autodesk.com/products/fusion-360/overview) add-in that creates a rounded-slot cutout in an existing solid body from a selected face and an adjacent edge.

## Before & After

| Before | After |
|--------|-------|
| ![Before](../../docs/SlotCutter/before.png) | ![After](../../docs/SlotCutter/after.png) |

The example cuts a slot with a width of 30 mm, a height of 40 mm, no offset and a fillet radius of 5 mm into a 120 × 80 × 10 mm plate.

## Features

- Cuts a slot with a rounded bottom, aligned with a selected edge and going fully through the body.
- Width, height, offset along the edge and fillet radius are adjustable.
- The two sharp corners where the slot meets the edge are rounded automatically.
- Everything is grouped under a single **Slot Cutout** entry in the timeline that can be edited afterwards.
- The last used values are remembered.

### Resulting shape

The cutout tool is a slot shape: a `Width x Height` box whose top side sits on the selected edge, combined with a cylinder of diameter `Width` centered on the box's bottom edge, so it rounds off the bottom of the box. Internally the add-in builds this as two separate cut extrudes (a rectangle and a tangent circle), so no depth input is needed and the cut always goes fully through the body.

Because the rounded bottom is tangent to the slot's side walls, no sharp corners remain there. The only sharp corners created by the cut are where the two straight side walls meet the face bordering the selected edge — those two edges are automatically rounded with the given **Fillet Radius**.

### Single timeline entry (Custom Feature)

The sketches, cut extrudes and fillet that make up a cutout are grouped under a single **Slot Cutout** entry in the timeline (with its own icon). Its Width, Height, Offset from Center and Fillet Radius are also shown together in the **Parameters** dialog.

To change a cutout after creating it, double-click its **Slot Cutout** entry in the timeline (or right-click → **Edit Feature**) and adjust the four values. The original Face/Edge selection cannot be changed this way — delete the feature and create a new one if you need to cut a different face/edge.

> **Note:** this uses Fusion's Custom Feature API, which Autodesk currently documents as a **preview** capability that may change in a future Fusion release.

## Installation

### Using the install script (recommended)

1. Open a PowerShell terminal in the repository root.
2. Run:

   ```powershell
   .\src\install.ps1 -Plugin SlotCutter
   ```

   The script copies the `SlotCutter` folder to:

   ```text
   %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\
   ```

### Manual copy

Copy the `src\SlotCutter` folder (including all its contents) to the folder above. The final path should look like:

```text
%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\SlotCutter\SlotCutter.py
```

### Enabling the add-in in Autodesk Fusion

1. Open Autodesk Fusion.
2. Go to **Utilities** → **Add-ins** (or press **Shift+S**).
3. Switch to the **Add-ins** tab.
4. Find **SlotCutter** in the list and click **Run**. To load it automatically on every start, check **Run on Startup**.

## Using the command

Once enabled, the **Create Slot Cutout** command appears in the **Design** workspace under:

**Solid** → **Modify** → **Create Slot Cutout** (it falls back to the **Create** panel if the Modify panel is not found)

1. **Face** — select the planar face that will contain the cutout.
2. **Edge** — select a straight edge that borders the selected face (the dialog advances to this step automatically once a face is picked). The cutout's top side is aligned with this edge.
3. Adjust the parameters (each remembers the last value you used):

   | Input | Meaning |
   |---|---|
   | Width | Width of the slot, measured along the selected edge. Default 30 mm. |
   | Height | How far the straight-sided part of the slot extends from the edge into the face. Default 50 mm. |
   | Offset from Center | Shifts the slot along the edge, away from the edge's midpoint. Default 0 mm. |
   | Fillet Radius | Radius applied to the two straight edges where the slot's side walls meet the face bordering the selected edge. Default 10 mm. |

4. Click **OK** to commit the feature.

### Notes / limitations

- Only planar faces and straight (linear) edges are supported.
- The selected edge must border the selected face.
- The slot (width and offset) must fit within the length of the selected edge, otherwise the command reports an error and asks you to adjust Width/Offset.
- The last used values are stored in `SlotCutterSettings.json` next to this add-in and are offered as the defaults the next time the command is run.

## Project structure

| File | Responsibility |
|------|---------------|
| `SlotCutter.py` | Add-in entry point and all logic — lifecycle (`run`/`stop`), dialog, settings, slot geometry, custom feature |
| `SlotCutter.manifest` | Add-in manifest read by Fusion |
| `SlotCutterSettings.json` | Last used values (created at runtime) |
| `resources/` | Command icons (light and dark) |
