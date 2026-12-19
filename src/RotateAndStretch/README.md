# Rotate & Stretch

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="resources/RotateAndStretch/RotateAndStretch-dark.svg">
  <img src="resources/RotateAndStretch/RotateAndStretch.svg" alt="Rotate & Stretch logo" width="128"/>
</picture>

**Rotate & Stretch** is an [Autodesk Fusion](https://www.autodesk.com/products/fusion-360/overview) add-in that rotates a rectangular box body about a selected edge and automatically stretches the diagonally opposite face outward, so the box's original top reference plane is restored.

## Before & After

| Before | After |
|--------|-------|
| ![Before](../../docs/RotateAndStretch/before.png) | ![After](../../docs/RotateAndStretch/after.png) |

The example rotates a 60 × 20 × 50 mm box by 25° about its bottom front edge.

## Features

- Rotates the whole body about the selected edge, like a wall tipping over on its hinge.
- Automatically finds the face that has to be pushed and the exact distance that restores the original plane.
- Accepts a typed angle or the on-screen manipulator, just like Fusion's built-in Rotate command.
- Reports degenerate cases (for example a face rotated edge-on to the original plane) instead of producing a broken body.
- The last used angle is remembered.

### How it works

1. The edge diagonally opposite the rotation edge is found via the faces opposite the two faces adjacent to the rotation edge.
2. Of the two faces adjacent to that diagonal edge, the one with the smaller area is the face to push.
3. After the rotation, that face is pushed (Offset Face) by exactly the distance that places the diagonal edge back on the original plane of the face.

The pushed face stays tilted; only the diagonal reference edge is guaranteed to land on the original plane.

## Installation

### Using the install script (recommended)

1. Open a PowerShell terminal in the repository root.
2. Run:

   ```powershell
   .\src\install.ps1 -Plugin RotateAndStretch
   ```

   The script copies the `RotateAndStretch` folder to:

   ```text
   %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\
   ```

### Manual copy

Copy the `src\RotateAndStretch` folder (including all its contents) to the folder above. The final path should look like:

```text
%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\RotateAndStretch\RotateAndStretch.py
```

### Enabling the add-in in Autodesk Fusion

1. Open Autodesk Fusion.
2. Go to **Utilities** → **Add-ins** (or press **Shift+S**).
3. Switch to the **Add-ins** tab.
4. Find **RotateAndStretch** in the list and click **Run**. To load it automatically on every start, check **Run on Startup**.

## Using the command

Once enabled, the **Rotate & Stretch** command appears in the **Design** workspace under:

**Solid** → **Modify** → **Rotate & Stretch**

1. Select a **Body** — it must be a simple rectangular box (6 planar faces, 12 edges).
2. Select the **Rotation Axis Edge** — a straight edge of the body.
3. Enter the **Angle** or drag the manipulator.
4. Click **OK**.

## Project structure

| File | Responsibility |
|------|---------------|
| `RotateAndStretch.py` | Add-in entry point and all logic — lifecycle (`run`/`stop`), dialog, settings, rotation and stretching |
| `RotateAndStretch.manifest` | Add-in manifest read by Fusion |
| `RotateAndStretchSettings.json` | Last used angle (created at runtime) |
| `resources/` | Command icons (light and dark) |
