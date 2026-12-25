"""Settings files, mod readers and IWTE task files, without Blender or a mod.

Run: python .github/tests/core/test_core.py
"""
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest

SOURCE = Path(os.environ['MED2_ADDON_SOURCE']) if os.environ.get('MED2_ADDON_SOURCE') else next(
    folder for parent in Path(__file__).resolve().parents for folder in (parent/'Medieval-2-Toolkit-main', parent)
    if (folder/'directories.py').is_file())

# The modules under test only need bpy for its path helper and the scene
# settings, so a stand-in is enough. The addon's own folder name has hyphens
# and cannot be imported, hence the package made by hand.
work = Path(tempfile.mkdtemp(prefix='m2_core_'))
unittest.addModuleCleanup(shutil.rmtree, work, ignore_errors=True)
addon = work/'mt'
for folder in ('tasks', 'm2formats'):
    for source in (SOURCE/folder).glob('*.py'):
        (addon/folder).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, addon/folder/source.name)
shutil.copyfile(SOURCE/'directories.py', addon/'directories.py')
reader = types.SimpleNamespace(directory_iwte=str(work/'iwte'), directory_mod_data='')
bpy = sys.modules['bpy'] = types.ModuleType('bpy')
bpy.path = types.SimpleNamespace(abspath=lambda path: path)
bpy.context = types.SimpleNamespace(scene=types.SimpleNamespace(med2_toolkit_reader=reader))
for name, path in (('mt', addon), ('mt.tasks', addon/'tasks')):
    sys.modules[name] = types.ModuleType(name)
    sys.modules[name].__path__ = [str(path)]

directories = importlib.import_module('mt.directories')
edu_reader = importlib.import_module('mt.tasks.edu_reader')
bmdb_reader = importlib.import_module('mt.tasks.bmdb_reader')
bmdb_install = importlib.import_module('mt.tasks.bmdb_install')
settlements_reader = importlib.import_module('mt.tasks.settlements_reader')
task_writer = importlib.import_module('mt.tasks.task_writer')


def saved(name):
    return json.loads((addon/'text'/name).read_text())


class Settings(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(addon/'text', ignore_errors=True)
        directories._json_cache.clear()

    def test_missing_files_are_created(self):
        directories.ensureDataFiles()
        for name, default in directories.DEFAULT_DATA_FILES.items():
            self.assertEqual(saved(name), default)

    def test_damaged_files_are_reset_and_kept(self):
        directories.ensureDataFiles()
        for damaged in ('', '{"directory_med2": "C:', '[]', 'null'):
            (addon/'text/directories.json').write_text(damaged)
            directories.ensureDataFiles()
            self.assertEqual(saved('directories.json'), directories.DEFAULT_DIRECTORIES)
            self.assertEqual((addon/'text/directories.json.corrupt').read_text(), damaged)

    def test_good_files_are_left_alone(self):
        directories.ensureDataFiles()
        (addon/'text/directories.json').write_text('{"directory_med2": "mine", "extra": 1}')
        (addon/'text/attachment_dictionary.json').write_text('{"horse": {}}')
        directories.ensureDataFiles()
        self.assertEqual(saved('directories.json'), {'directory_med2': 'mine', 'extra': 1})
        self.assertEqual(saved('attachment_dictionary.json'), {'horse': {}})
        self.assertEqual(directories.loadDirectories()['directory_med2'], 'mine')
        # a key an older toolkit never wrote
        self.assertEqual(directories.loadDirectories()['directory_eop'], '')

    def test_store_value_keeps_other_keys(self):
        directories.ensureDataFiles()
        directories.storeValue('last_iwte_task_template', 'a.txt')
        directories.storeValue('directory_mod_list', 'one,two')
        self.assertEqual(directories.loadStoredValue('last_iwte_task_template'), 'a.txt')
        self.assertEqual(directories.loadDirectories()['directory_mod_list'], 'one,two')

    def test_failed_write_keeps_the_old_file(self):
        directories.ensureDataFiles()
        directories.storeValue('directory_mod_list', 'before')
        with self.assertRaises(TypeError):
            directories.writeJson('directories.json', {'bad': object()})
        self.assertEqual(saved('directories.json')['directory_mod_list'], 'before')


class Readers(unittest.TestCase):
    def setUp(self):
        directories.ensureDataFiles()
        self.data = Path(tempfile.mkdtemp(dir=work))/'data'
        for name, text, encoding in (
                ('descr_sm_factions.txt', 'faction england, shadowing france\nfaction france\n', 'utf-8'),
                ('text/expanded.txt', '{ENGLAND}Cyrodiil\n{ENGLAND_DESCR}no\n{FRANCE}France\n', 'utf-16'),
                ('text/export_units.txt', '{knight}Knight\n', 'utf-16'),
                ('export_descr_unit.txt', 'type knight\ndictionary knight\nsoldier knight_a, 60\nmount horse\n', 'utf-8'),
                ('descr_mount.txt', '  ; the type of horse\ntype horse\nmodel horse_m\nrider_offset 0, 1, 2\n', 'utf-8'),
                ('descr_engines.txt', '\t; type below\ntype catapult\nengine_mesh a/b/cat.mesh, 10\n'
                                      'engine_dock_dist 3\nobstacle_x_radius 2\n', 'utf-8')):
            self.write(name, text, encoding)

    def write(self, name, text, encoding='utf-8'):
        path = self.data/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding=encoding)

    def test_edu(self):
        self.assertEqual(edu_reader.eduReader(str(self.data)), 'Finished')
        self.assertEqual(saved('available_factions.json'), {'Cyrodiil': 'england', 'France': 'france'})
        self.assertEqual(saved('unit_dictionary.json')['Knight']['Attachment'], ['mount', 'horse'])
        attachments = saved('attachment_dictionary.json')
        self.assertEqual(attachments['horse'], {'Model': 'horse_m', 'Crew': [['0', '2', '1']]})
        self.assertIn('catapult', attachments)

    def test_modeldb(self):
        self.write('unit_models/battle_models.modeldb',
                   '22 serialization::archive 3 0 0 0 0 3 0 0 5 blank 0 '
                   '6 inf_a 1 1 21 unit_models/a/x.mesh 100 1 7 england 25 unit_models/a/t1.texture '
                   '25 unit_models/a/n1.texture 0 ')
        self.assertEqual(bmdb_reader.bmdbReader(str(self.data)), 'Finished')
        self.assertEqual(saved('model_dictionary.json'), {'inf_a': {
            'Mesh': 'x.glb', 'Folder': 'unit_models/a', 'Textures': {'england': ['t1.dds', 'n1.dds']}}})

    def test_empty_modeldb_is_reported(self):
        self.write('unit_models/battle_models.modeldb', '')
        self.assertIn('empty', bmdb_reader.bmdbReader(str(self.data)))

    def test_bad_settlement_file_is_skipped(self):
        reader.mods_filtered = str(self.data)
        self.write('settlements/town/good.worldpkgdesc',
                   'archive town settlement data/settlements/town/town.worldculture x')
        self.write('settlements/town/bad.worldpkgdesc', 'nothing useful')
        result = settlements_reader.findPKGs()
        self.assertIn('bad.worldpkgdesc', result)
        self.assertNotIn('good.worldpkgdesc', result)
        self.assertEqual(list(saved('settlement_pkgs.json')), ['good.worldpkgdesc'])


class InstallModeldb(unittest.TestCase):
    def test_line_endings_are_kept(self):
        path = work/'line_endings.modeldb'
        for original in (b'22 serialization\r\n5 blank\r\n', b'22 serialization\n5 blank\n'):
            path.write_bytes(original)
            text = path.read_text(encoding='latin-1')
            self.assertEqual(bmdb_install._writeModeldb(str(path), text), '')
            self.assertEqual(path.read_bytes(), original)


class TaskFiles(unittest.TestCase):
    def test_each_model_is_listed_once(self):
        task = work/'iwte/iwte_tasks/task.txt'
        task.parent.mkdir(parents=True)
        task.write_text('<modeldb_type_name_list>')
        for model in ('a', 'b', 'a', 'b', 'c'):
            task_writer.appendToTask(reader.directory_iwte, 'task.txt', model)
        self.assertEqual(task.read_text().split('\n'), ['<modeldb_type_name_list>', 'a', 'b', 'c'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
