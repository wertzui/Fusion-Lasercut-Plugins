# Fusion Lasercut Plugins

A collection of [Autodesk Fusion](https://www.autodesk.com/products/fusion-360/overview) add-ins that help with designing parts for laser cutting (and CNC milling): build boxes from flat panels, cut slots, fold parts, and lay everything out flat.

## Plugins

| | Plugin | Description |
|:-:|--------|-------------|
| <picture><source media="(prefers-color-scheme: dark)" srcset="src/Flatten-Layout/resources/Flatten-Layout-dark.svg"><img src="src/Flatten-Layout/resources/Flatten-Layout.svg" alt="Flatten & Layout" width="48"></picture> | [Flatten & Layout](src/Flatten-Layout/README.md) | Rotates each body onto its largest flat face and arranges all bodies in a non-overlapping grid, ready for cutting. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="src/BoxCreator/resources/BoxCreator/box-dark.svg"><img src="src/BoxCreator/resources/BoxCreator/box.svg" alt="Box Creator" width="48"></picture> | [Box Creator](src/BoxCreator/README.md) | Creates a parametric hollow box (walls, floor and optional inner dividers) as separate components. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="src/BoxBender/resources/BoxBender/BoxBender-dark.svg"><img src="src/BoxBender/resources/BoxBender/BoxBender.svg" alt="Box Bender" width="48"></picture> | [Box Bender](src/BoxBender/README.md) | Splits a box into three parts and folds the two outer parts upwards, preserving their top-view length. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="src/RotateAndStretch/resources/RotateAndStretch/RotateAndStretch-dark.svg"><img src="src/RotateAndStretch/resources/RotateAndStretch/RotateAndStretch.svg" alt="Rotate & Stretch" width="48"></picture> | [Rotate & Stretch](src/RotateAndStretch/README.md) | Rotates a box about an edge and stretches the diagonally opposite face to restore the original height. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="src/SlotCutter/resources/slotcutter-dark.svg"><img src="src/SlotCutter/resources/slotcutter.svg" alt="Slot Cutter" width="48"></picture> | [Slot Cutter](src/SlotCutter/README.md) | Cuts a rounded slot into a solid body from a face and an adjacent edge, as a single timeline feature. |

## Installation

### Using the install script (recommended)

1. Open a PowerShell terminal in the repository root.
2. Install all plugins:

   ```powershell
   .\src\install.ps1
   ```

   Or only selected ones:

   ```powershell
   .\src\install.ps1 -Plugin BoxCreator, SlotCutter
   ```

   Each plugin folder is copied to:

   ```text
   %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\
   ```

   Saved plugin settings (`*Settings.json`) are not overwritten when you re-run the script.

### Manual copy

Copy the plugin folders you want from `src\` (for example `src\BoxCreator`, including all contents) to `%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\`.

## Enabling a plugin in Autodesk Fusion

1. Open Autodesk Fusion.
2. Go to **Utilities** → **Add-ins** (or press **Shift+S**).
3. Switch to the **Add-ins** tab.
4. Select the plugin in the list and click **Run**. To load it automatically on every start, check **Run on Startup**.

See each plugin's README for how to use its command.

## Repository structure

```text
src/
  install.ps1          Installs all (or selected) plugins
  <PluginName>/        One folder per add-in, with its own README.md and <PluginName>.manifest
docs/
  <PluginName>/        Images used by the plugin READMEs
```

To add a new plugin, create `src/<PluginName>/` containing a `<PluginName>.manifest` and `<PluginName>.py`; the install script picks it up automatically. Then add a `README.md` for it and list it in the table above.

## License

See [LICENSE](LICENSE).
