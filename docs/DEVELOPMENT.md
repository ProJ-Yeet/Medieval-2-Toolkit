# Development

How the toolkit is put together, for anyone changing it. What it does for a modder is in the
[README](../README.md).

## Layout

| Path | What is in it |
|---|---|
| `__init__.py` | `bl_info`, the workmode selector, and registration of everything below |
| `directories.py` | Path handling, and all reading and writing of the `text/` data files |
| `updater.py`, `update_core.py` | The in-app updater: Blender side, and the download / unpack / install part that needs no Blender |
| `panels/` | One module per workmode or shared panel: properties, operators and drawing |
| `tasks/` | The work the panels start: reading mods, importing, checking, exporting, rendering |
| `m2formats/` | Readers and writers for the game's formats. Vendored and Blender-free: read [its README](../m2formats/README.md) before changing anything there |
| `armatures/`, `normals/`, `iwte_tasks/`, `assets/` | Bundled skeletons, blank normal maps, IWTE sample tasks and the pose library |
| `bin/texconv.exe` | Texture conversion (run through Wine off Windows) |
| `text/` | Created on first start, never committed. See below |
| `.github/tests/` | Test scripts |

`panels/` may import from `tasks/`, and `tasks/` from `m2formats/`, not the other way round. The one
exception is `tasks/importer.py`, which imports the animation panel inside a function.

### Panels

| Module | Workmode |
|---|---|
| `mod_data.py` | **Paths**, shared: folders, backends, **Read Mod Data** |
| `edu_panel.py`, `bmdb_panel.py` | Import |
| `unit_export_panel.py` | Export, plus the results popup the other panels use (`reportResults`) |
| `strat_panel.py`, `strat_import_panel.py` | Strat |
| `settlements_panel.py` | Settlement |
| `unit_info_panel.py` | Unit Cards |
| `qol_panel.py`, `pose_panel.py`, `animation_panel.py` | QOL, poses and game animations |
| `multi_panel.py` | The sidebar itself. A new panel has to be added to `EMBEDDED_PANELS` here |

### Main flows

- **Read Mod Data**: `mod_data.readMod` runs `tasks/edu_reader.py`, `bmdb_reader.py` and
  `settlements_reader.py`. They write the dictionaries in `text/`; every list and dropdown reads those.
- **Unit import**: `edu_panel` calls `tasks/importer.py`, which goes to `battle_import.py`
  (Built-in) or through a `.glb` made by IWTE (`task_writer.py`, `iwte_run.py`).
- **Unit export**: `export_checks.py` validates the rig, `unit_exporter.py` writes the GLB and
  textures, `battle_export.py` or IWTE makes the `.mesh`, and `bmdb_install.py` puts it in the mod.
- **Strat**: `strat_model.py` builds the campaign model, `strat_cas_export.py` writes the `.cas`;
  `strat_reader.py` and `strat_importer.py` go the other way.
- **Unit cards**: `card_renderer.py`.

Files are looked for the way the game does it: the mod's loose files, the mod's packs, then the base
game's loose files and packs. Use `text_io.dataPath` or `battle_import.findDataFile`, not a plain join.

## Data files

All in `text/`, all JSON, all created by `directories.ensureDataFiles`.

| File | Holds | Written by |
|---|---|---|
| `directories.json` | Paths, backends, last-used values | Paths panel, `storeValue` |
| `menu_settings.json` | Saved toggles | `saveSettings` |
| `available_factions.json`, `unit_dictionary.json`, `attachment_dictionary.json` | Factions, EDU units, mounts and engines | `edu_reader` |
| `model_dictionary.json` | Models and textures of `battle_models.modeldb` (8 MB for a large mod) | `bmdb_reader` |
| `settlement_folders.json`, `settlement_pkgs.json` | Settlements | `settlements_reader` |

- Read them with `readJsonCached`, or `loadDirectories` / `loadMenuSettings` for the two settings
  files. The result is shared, so never change it.
- Write them with `writeJson`, which cannot leave half a file behind.
- A new setting goes in `DEFAULT_DIRECTORIES` or `DEFAULT_MENU_SETTINGS`; that covers existing installs.
- A damaged settings file is renamed to `<name>.corrupt` at start-up and replaced with the defaults.
  A damaged dictionary reads as empty until the next **Read Mod Data**.

## Updater

`updater.background_check` is a Blender timer: it looks 10 seconds after start-up, then hourly, and asks
GitHub when the last answer is a day old. That answer is kept under `update_check` in
`directories.json`. It does not run in background mode, with Online Access off, or when it is switched off.
Network and unpacking happen on a worker thread that must not touch `bpy`; `poll_results` hands the result to
Blender's main thread, and only runs while there is one to wait for. A `quiet` job never shows an error.
Downloads wait in `med2-update-downloads`, beside the `addons` folder, and are used only when their
checksum matches the one GitHub publishes.

## Conventions

- `camelCase` functions, `snake_case` variables, LF line endings. `m2formats/` and `tasks/modeldb.py`
  keep the `snake_case` of the project they come from.
- Comments say why, not what: which file or crash made the code look like this.
- Do not reorder the items of an enum property. Blender stores the position, so saved `.blend` files
  would change meaning.
- An operator that changes several things lists each one (`old -> new`) through `reportResults`,
  errors first. A failure names the file or model and what to do about it.
- Anything written into a mod goes through a temporary file and `os.replace`, with a `.bak` first.
- Find newly imported objects by comparing the scene before and after, never by name: Blender adds `.001`.

## Tests

The scripts in `.github/tests/` find the addon they sit in; `MED2_ADDON_SOURCE` points them at another
copy. These need only Python:

```
python .github/tests/core/test_core.py
python .github/tests/v2c/test_writer.py
python .github/tests/v2i/check_new.py
```

The rest run in Blender 5.0 or newer:

```
blender --background --factory-startup --python-exit-code 1 --python .github/tests/v2k/check_inputs.py
```

Some need a mod installed (Divide and Conquer or Heirs of Elendil) and take `MED2_GAME_ROOT`,
`MED2_MOD_DATA` or `MED2_ANIMATION_DATA`; each folder's README says which. No game files are in the
repository. In background mode an operator that reports an error raises `RuntimeError`.

## Releases

1. Set the version in `bl_info` in `__init__.py`, in both `name` and `version`.
2. Tag it `v<version>` and publish a release with the asset `Medieval-2-Toolkit-v<version>.zip`,
   holding one folder, `Medieval-2-Toolkit-main`.

The updater depends on that exact asset name, on a tag that matches `bl_info`, and on the release
not being a draft or pre-release. The folder name is what Blender installs the addon as, so
changing it would orphan every existing install.
