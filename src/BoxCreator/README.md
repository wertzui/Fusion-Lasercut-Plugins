# Box Creator

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="resources/BoxCreator/box-dark.svg">
  <img src="resources/BoxCreator/box.svg" alt="Box Creator logo" width="128"/>
</picture>

**Box Creator** is an [Autodesk Fusion](https://www.autodesk.com/products/fusion-360/overview) add-in that builds a parametric hollow box from flat panels — a good starting point for laser-cut boxes. You enter width, depth, height and a wall thickness; the add-in creates the four side walls and the floor, plus optional inner divider walls, each as its own component.

## Before & After

| Without inner walls | With inner walls |
|---------------------|------------------|
| ![Box without inner walls](../../docs/BoxCreator/before.png) | ![Box with three inner walls](../../docs/BoxCreator/after.png) |

Both boxes use 80 × 120 × 50 mm and a 3 mm wall; the right one adds three inner walls with a 20 mm gap each.

## Features

- Width, depth and height can each be given as either the **Outer** (overall) or **Inner** (usable) dimension.
- One wall thickness is used for the side walls, the floor and the dividers.
- Optional straight **inner divider walls**, added with the **+** / **−** buttons in the *Inner Walls* table. Each row is the clearance between the previous wall (or the outer wall) and the divider.
- Dividers share one height (**Outer** = measured from the bottom of the box, **Inner** = clear height above the floor) and run in one direction (*Front to Back* or *Left to Right*).
- Every wall and the floor becomes its **own component and body** under a single parent `Box` component, so each part can be flattened or exported separately (for example with [Flatten & Layout](../Flatten-Layout/README.md)).
- The last used values are remembered.

## Installation

### Using the install script (recommended)

1. Open a PowerShell terminal in the repository root.
2. Run:

   ```powershell
   .\src\install.ps1 -Plugin BoxCreator
   ```

   The script copies the `BoxCreator` folder to:

   ```text
   %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\
   ```

### Manual copy

Copy the `src\BoxCreator` folder (including all its contents) to the folder above. The final path should look like:

```text
%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\BoxCreator\BoxCreator.py
```

### Enabling the add-in in Autodesk Fusion

1. Open Autodesk Fusion.
2. Go to **Utilities** → **Add-ins** (or press **Shift+S**).
3. Switch to the **Add-ins** tab.
4. Find **BoxCreator** in the list and click **Run**. To load it automatically on every start, check **Run on Startup**.

## Using the command

Once enabled, the **Box Creator** command appears in the **Design** workspace under:

**Solid** → **Create** → **Box Creator** (it is also promoted to the toolbar)

1. Set **Width Type** / **Width**, **Depth Type** / **Depth** and **Height Type** / **Height**.
2. Set the **Wall Thickness**.
3. Optionally choose the **Inner Wall Direction** and **Inner Wall Height Type** / **Inner Wall Height**, and add dividers with **+** in the *Inner Walls* table.
4. Click **OK**. A `Box` component containing one component per wall, per divider and for the floor is created in the active design.

### Notes / limitations

- Fusion's *Part* design type allows only a single component. If the active document is a Part, the add-in asks you to convert it to an *Assembly* first; it does not convert the document itself because that can discard existing content.
- Adjacent walls deliberately overlap in the corners, and the floor overlaps all walls along the outer perimeter (the floor is as large as the outer footprint).
- The last used values are stored in `BoxCreatorSettings.json` next to the add-in.

## Project structure

| File | Responsibility |
|------|---------------|
| `BoxCreator.py` | Add-in entry point and all logic — lifecycle (`run`/`stop`), dialog, settings, box geometry |
| `BoxCreator.manifest` | Add-in manifest read by Fusion |
| `BoxCreatorSettings.json` | Last used values (created at runtime) |
| `resources/` | Command icons (light and dark) |
