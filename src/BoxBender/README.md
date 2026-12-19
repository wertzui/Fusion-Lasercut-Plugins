# Box Bender

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="resources/BoxBender/BoxBender-dark.svg">
  <img src="resources/BoxBender/BoxBender.svg" alt="Box Bender logo" width="128"/>
</picture>

**Box Bender** is an [Autodesk Fusion](https://www.autodesk.com/products/fusion-360/overview) add-in that splits a rectangular box into three parts (outer / middle / outer) and folds the two outer parts upwards about the cut lines on a selected face. The outer parts are stretched so that their top-view length is preserved.

## Before & After

| Before | After |
|--------|-------|
| ![Before](../../docs/BoxBender/before.png) | ![After](../../docs/BoxBender/after.png) |

The example uses a 140 × 50 × 10 mm box, a middle width of 60 mm and an angle of 35°.

## Features

- Splits the box into a middle part of the requested width (centered on the selected edge) and two equal outer parts.
- Folds both outer parts upwards by an angle between 0° and 90° (exclusive), using the line where each cut plane meets the selected face as the rotation axis.
- Stretches the outer parts from length *a* to *a / cos(angle)* so their top-view length stays unchanged.
- Optionally calculates the angle from a **target face** so the outer top edges touch it.
- Optionally puts the resulting parts into new components.
- Everything is created as normal timeline features (construction planes, split body, offset face, move) and grouped into a single **Box Bender** group.
- The last used values are remembered.

## Installation

### Using the install script (recommended)

1. Open a PowerShell terminal in the repository root.
2. Run:

   ```powershell
   .\src\install.ps1 -Plugin BoxBender
   ```

   The script copies the `BoxBender` folder to:

   ```text
   %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\
   ```

### Manual copy

Copy the `src\BoxBender` folder (including all its contents) to the folder above. The final path should look like:

```text
%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\BoxBender\BoxBender.py
```

### Enabling the add-in in Autodesk Fusion

1. Open Autodesk Fusion.
2. Go to **Utilities** → **Add-ins** (or press **Shift+S**).
3. Switch to the **Add-ins** tab.
4. Find **BoxBender** in the list and click **Run**. To load it automatically on every start, check **Run on Startup**.

## Using the command

Once enabled, the **Box Bender** command appears in the **Design** workspace under:

**Solid** → **Modify** → **Box Bender**

1. Select a planar **Face** of the box and a straight **Edge** of that face; the edge direction defines the box's length.
2. Configure the options:
   - **Middle width** — width of the part that stays in place.
   - **Angle** — fold angle (0° to less than 90°).
   - **Target face (optional)** — a parallel face above the selected face; if set, the angle is calculated so the outer top edge of the folded parts touches it.
   - **Create new components** — put the resulting parts into new components.
3. Click **OK**.

## Project structure

| File | Responsibility |
|------|---------------|
| `BoxBender.py` | Add-in entry point and all logic — lifecycle (`run`/`stop`), dialog, settings, splitting, stretching and rotating |
| `BoxBender.manifest` | Add-in manifest read by Fusion |
| `BoxBenderSettings.json` | Last used values (created at runtime) |
| `resources/` | Command icons (light and dark) |
