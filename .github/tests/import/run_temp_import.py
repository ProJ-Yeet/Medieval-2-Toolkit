"""Temporary import: with the toggle on, Import Unit converts into
<temp>/Medieval2Toolkit-temp-import/<pid>/<unit id>/, nothing goes to Unit
Output, saving packs the temp textures, stale folders of dead sessions are
removed on register. The folder itself must be gone after Blender exits:
run_temp_import.sh checks that from outside."""
import importlib, json, os, shutil, sys, tempfile
from pathlib import Path
import bpy

SOURCE = Path(os.environ['MED2_ADDON_SOURCE']) if os.environ.get('MED2_ADDON_SOURCE') else next(
    candidate for parent in Path(__file__).resolve().parents
    for candidate in (parent / 'Medieval-2-Toolkit-main', parent) if (candidate / 'm2formats').is_dir())
game = Path(os.environ.get('MED2_GAME_ROOT', 'C:/Program Files (x86)/Steam/steamapps/common/Medieval II Total War'))
data = game / 'mods/Divide_and_Conquer_EUR/data'

temp = Path(tempfile.mkdtemp(prefix='temp_import_'))
root = Path(tempfile.gettempdir()) / 'Medieval2Toolkit-temp-import'
stale = root / '4000000000'   # no such process id
stale.mkdir(parents=True, exist_ok=True); (stale / 'old.glb').write_bytes(b'x')

source = temp / 'test_addon'
shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns('__pycache__', '.git', '.github', 'text', 'images'))
sys.path.insert(0, str(temp))
addon = importlib.import_module('test_addon')
addon.register()
ti = importlib.import_module('test_addon.tasks.temp_import')
edu = importlib.import_module('test_addon.panels.edu_panel')
edu.showResultsPopup = lambda *a: None
assert not stale.exists(), 'stale folder survived register'
print('PASS stale session folder removed on register', flush=True)

session = ti.sessionFolder()
assert session == root / str(os.getpid())
output = temp / 'output'
reader = bpy.context.scene.med2_toolkit_reader
reader.mods_filtered = 'custom'; reader.directory_mod_data = str(data); reader.directory_med2 = str(game)
reader.directory_models = str(output); reader.directory_iwte = str(temp / 'iwte')
reader.backend_battle_import = 'BUILTIN'
units = bpy.context.scene.med2_toolkit_units
units.hide_toggle = False; units.frame_toggle = False; units.textured_toggle = False
units.primary_secondary = 'primary'; units.import_filter = 'ownership'
unit = {'ID': 'Native test', 'Type': 'Native test', 'Model': ['citadel_guard2'], 'Attachment': 'unused',
        'Officers': [], 'Owners': {'ownership': ['sicily']}}
files = {'available_factions.json': {'Sicily': 'sicily'}, 'unit_dictionary.json': {'Native test': unit},
         'attachment_dictionary.json': {},
         'model_dictionary.json': {'citadel_guard2': {'Mesh': 'citadel_guard2_lod0.glb', 'Folder': 'unused',
                                                         'Textures': {'sicily': ['unused.dds', 'unused.dds']}}}}
for name, contents in files.items():
    (source / 'text' / name).write_text(json.dumps(contents), encoding='utf-8')
units.import_faction = 'sicily'; units.single_import_upgrades = (True, False, False, False)
units.import_unit = json.dumps(unit)

units.temp_import = True
assert bpy.ops.medieval2toolkit.unit_importer() == {'FINISHED'}
assert (session / 'Native test' / 'citadel_guard2_lod0.glb').is_file()
assert list((session / 'Native test' / 'textures').glob('*.dds'))
assert not output.exists() or not any(output.iterdir()), list(output.iterdir())
images = [i for i in bpy.data.images if i.source == 'FILE']
assert images and all(Path(bpy.path.abspath(i.filepath)).resolve().is_relative_to(session.resolve()) for i in images)
print('PASS temp on: mesh + textures in %s, Unit Output untouched' % session, flush=True)

units.temp_import = False
assert bpy.ops.medieval2toolkit.unit_importer() == {'FINISHED'}
assert (output / 'Native test' / 'citadel_guard2_lod0.glb').is_file()
print('PASS temp off: imports to Unit Output as before', flush=True)

blend = temp / 'saved.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
temp_images = [i for i in bpy.data.images if Path(bpy.path.abspath(i.filepath)).resolve().is_relative_to(session.resolve())]
out_images = [i for i in bpy.data.images if Path(bpy.path.abspath(i.filepath)).resolve().is_relative_to(output.resolve())]
assert temp_images and all(i.packed_file for i in temp_images), [(i.name, i.packed_file) for i in temp_images]
assert out_images and not any(i.packed_file for i in out_images)
print('PASS save packs the %d temp textures, leaves %d Unit Output ones external' % (len(temp_images), len(out_images)), flush=True)

Path(os.environ.get('TEMP_IMPORT_MARKER', str(temp / 'marker'))).write_text(str(session))
assert session.is_dir()
shutil.rmtree(temp, ignore_errors=True)
print('session folder exists before quit:', session, flush=True)
