"""Make a model a flagbearer: the left forearm bent forward, all on the upper arm.

Ported from Unit Transfer's Armory (``unittransfer/flagbearer.py``, 2026-12-08).
The left forearm and hand turn 90 degrees forward about ``bone_Lelbow`` in
the mesh itself while the skeleton keeps its T-pose (Blender's "apply pose as
rest shape"), then every ``bone_Lelbow`` and ``bone_Lhand`` weight goes to
``bone_Lupperarm``, so the arm never bends at the elbow or the wrist and the
flag moves with the upper arm. All 60 of Divide and Conquer's spear-skeleton
flag officers are rigged the same way.

A vertex turns by its share of ``bone_Lelbow`` + ``bone_Lhand`` weight, as
skinning would turn it. Selected meshes with no weight on those bones are the
flag: they go whole on ``bone_Lupperarm`` where they stand, so a flag can be
moved into the bent hand first and rigged after.

Axes, measured on the bundled Spear_Sample: Blender holds the game's
(x, y, z) as (x, z, y), so forward (the toes) is +Y and the left arm runs
along -X. The game's turn of -x to +z is a -90 degree turn about Z here.
"""
import math
import os
import re
import shutil
import time
from collections import Counter

from mathutils import Matrix

#: the joint the forearm turns about
ELBOW = 'bone_lelbow'
#: the bone the whole arm, the bent forearm, the hand and the flag ride
ARM = 'bone_lupperarm'
#: the bones whose share of a vertex turns with the forearm
TURNS = {'bone_lelbow', 'bone_lhand'}
#: marks an object already bent, so a second press never bends it twice
BENT = 'm2_flagbent'
#: marks the armature Make Flagbearer was run on
RIG = 'm2_flagbearer'
#: an officer entry that carries a flag, by its name (as Unit Transfer reads it)
FLAG_NAME = re.compile(r'flag|banner|standard|bearer', re.I)

_TURN = Matrix.Rotation(-math.pi / 2, 4, 'Z')


def flagArmature(context):
    """The one armature the selection belongs to, or None."""
    rigs = set()
    for obj in context.selected_objects:
        if obj.type == 'ARMATURE':
            rigs.add(obj)
        elif obj.type == 'MESH':
            rig = obj.find_armature() or (obj.parent if obj.parent and obj.parent.type == 'ARMATURE' else None)
            if rig is not None:
                rigs.add(rig)
    return rigs.pop() if len(rigs) == 1 else None


def _turnGroups(obj):
    return {g.index for g in obj.vertex_groups if g.name.lower() in TURNS}


def _armGroup(obj, rig):
    for g in obj.vertex_groups:
        if g.name.lower() == ARM:
            return g
    name = next((b.name for b in rig.data.bones if b.name.lower() == ARM), 'bone_Lupperarm')
    return obj.vertex_groups.new(name=name)


def _isFlag(obj):
    turns = _turnGroups(obj)
    return not any(g.group in turns and g.weight > 0 for v in obj.data.vertices for g in v.groups)


def _rigFlag(obj, rig):
    """The whole flag on bone_Lupperarm where it stands."""
    if obj.find_armature() is not rig:
        world = obj.matrix_world.copy()
        obj.parent = rig
        obj.matrix_world = world
        for mod in [m for m in obj.modifiers if m.type == 'ARMATURE']:
            obj.modifiers.remove(mod)
        obj.modifiers.new('Armature', 'ARMATURE').object = rig
    obj.vertex_groups.clear()
    _armGroup(obj, rig).add(list(range(len(obj.data.vertices))), 1.0, 'REPLACE')
    obj[BENT] = True


def _bend(obj, rig, pivot):
    """Turn the forearm and hand of ``obj`` about ``pivot`` (armature space)
    and fold their weights into bone_Lupperarm. Answers the vertices moved."""
    mesh = obj.data
    turns = _turnGroups(obj)
    shares = []
    for v in mesh.vertices:
        shares.append(sum(g.weight for g in v.groups if g.group in turns))
    if not any(shares):
        return 0
    to_rig = rig.matrix_world.inverted() @ obj.matrix_world
    about = Matrix.Translation(pivot) @ _TURN @ Matrix.Translation(-pivot)
    turn = to_rig.inverted() @ about @ to_rig
    turn3 = turn.to_3x3()

    def moved(co, share):
        return co + share * (turn @ co - co)

    custom = None
    if mesh.has_custom_normals:
        custom = []
        for loop, normal in zip(mesh.loops, mesh.corner_normals):
            share = shares[loop.vertex_index]
            n = normal.vector.copy()
            custom.append((n + share * (turn3 @ n - n)).normalized() if share else n)
    blocks = mesh.shape_keys.key_blocks if mesh.shape_keys else ()
    for kb in blocks:
        for i, share in enumerate(shares):
            if share:
                kb.data[i].co = moved(kb.data[i].co, share)
    for v, share in zip(mesh.vertices, shares):
        if share:
            v.co = moved(v.co, share)
    if custom is not None:
        mesh.normals_split_custom_set(custom)

    arm = _armGroup(obj, rig)
    for v, share in zip(mesh.vertices, shares):
        if share:
            have = next((g.weight for g in v.groups if g.group == arm.index), 0.0)
            arm.add([v.index], have + share, 'REPLACE')
    for g in [g for g in obj.vertex_groups if g.index in turns]:
        g.remove([v.index for v, share in zip(mesh.vertices, shares) if share])
    mesh.update()
    obj[BENT] = True
    return sum(1 for share in shares if share)


def makeFlagbearer(context):
    """Bend every visible mesh of the selection's armature and rig the selected
    flag. Answers ``[(level, message)]``; raises ValueError when nothing can be
    done."""
    rig = flagArmature(context)
    if rig is None:
        raise ValueError('Select one Medieval 2 armature, or the meshes and flag of one unit')
    elbow = next((b for b in rig.data.bones if b.name.lower() == ELBOW), None)
    if elbow is None:
        raise ValueError('%s has no bone_Lelbow to bend the forearm at' % rig.name)
    pivot = elbow.head_local.copy()
    selected = set(context.selected_objects)
    meshes = [o for o in context.view_layer.objects if o.type == 'MESH' and o.find_armature() is rig]
    # a body bent earlier has no forearm weight left, but it is not a flag; a
    # mesh not yet rigged to this armature (a flag brought in from another
    # model, whatever its old weights) is one
    flags = [o for o in selected if o.type == 'MESH' and not o.get(BENT)
             and (o.find_armature() is not rig or _isFlag(o))]
    reports = []
    shared = set()
    for obj in meshes:
        if obj in flags or obj.get(BENT) or not obj.visible_get():
            continue
        if obj.library or obj.data.library or obj.override_library:
            reports.append(('WARNING', '%s: linked from a library, make it local to bend it' % obj.name))
            continue
        if obj.data in shared:
            obj[BENT] = True
            continue
        count = _bend(obj, rig, pivot)
        if count:
            shared.add(obj.data)
            reports.append(('INFO', '%s: %d vertices of the forearm and hand bent forward, now on bone_Lupperarm'
                            % (obj.name, count)))
    for obj in flags:
        _rigFlag(obj, rig)
        reports.append(('INFO', '%s: the flag, whole on bone_Lupperarm' % obj.name))
    if not any(level == 'INFO' for level, _ in reports):
        raise ValueError('Nothing in the model is on the left forearm or hand, and no flag is selected: '
                         'select the flag first')
    # the BMDB Entry panel offers the flag officer install for a rig marked so
    rig[RIG] = True
    return reports


# --- into a mod: the flag officer's skeletons and the unit's flag officer slot --

def flagEntry(unit_dictionary, db, unit_type=''):
    """The flag officer entry a flagbearer installed on ``unit_type`` plays the
    skeletons of: the unit's own, else the one the mod's units use most; ''
    when the mod has none. Unit Transfer's ``flagbearer.flag_entry``."""
    def flags(info):
        return [o.lower() for o in (info.get('Officers') or [])
                if FLAG_NAME.search(o) and db.get(o) is not None]

    for info in unit_dictionary.values():
        if info.get('Type') == unit_type and flags(info):
            return flags(info)[0]
    used = Counter(o for info in unit_dictionary.values() for o in flags(info))
    return used.most_common(1)[0][0] if used else ''


def unitFile(mod_folder, unit_info):
    """The text file holding the unit's block: its EOP unit file, else the
    mod's own export_descr_unit.txt (loose, never one read out of a pack)."""
    return unit_info.get('EOP') or os.path.join(mod_folder, 'export_descr_unit.txt')


# eopOnlyType is EOP's spelling of the same line (edu_reader.TYPE_KEYWORDS)
_TYPE_LINE = re.compile(r'^\s*(?:type|eoponlytype)\s+([^;]*)', re.I)
_OFFICER_LINE = re.compile(r'^(\s*officer\s+)(\S+)(.*)$', re.I)
_SOLDIER_LINE = re.compile(r'^\s*soldier\s', re.I)


def planFlagOfficer(path, unit_type, entry_name):
    """``(text, message)``: the unit file with ``entry_name`` in the officer
    slot of ``unit_type`` that holds its flag, else as a new officer after the
    last officer (or the soldier line). ``text`` is None when nothing changes.
    Raises ValueError when the unit cannot be found. Read and written as
    latin-1, so every other byte of the file stays as it is."""
    with open(path, 'r', encoding='latin-1', newline='') as unit_file:
        text = unit_file.read()
    lines = text.splitlines(keepends=True)
    start = end = None
    for i, line in enumerate(lines):
        match = _TYPE_LINE.match(line.rstrip('\r\n'))
        if not match:
            continue
        if start is not None:
            end = i
            break
        # compared as edu_reader keeps the type: lowercased, commas dropped,
        # one space between words
        if ' '.join(match.group(1).replace(',', ' ').lower().split()) == unit_type.lower():
            start = i
    if start is None:
        raise ValueError("No unit '%s' in %s" % (unit_type, os.path.basename(path)))
    end = end if end is not None else len(lines)
    officers = [i for i in range(start, end) if _OFFICER_LINE.match(lines[i])]
    for i in officers:
        match = _OFFICER_LINE.match(lines[i].rstrip('\r\n'))
        if FLAG_NAME.search(match.group(2)):
            if match.group(2).lower() == entry_name.lower():
                return None, "%s already has %s as its flag officer" % (unit_type, entry_name)
            eol = lines[i][len(lines[i].rstrip('\r\n')):]
            lines[i] = match.group(1) + entry_name + match.group(3) + eol
            return ''.join(lines), "%s: flag officer %s -> %s" % (unit_type, match.group(2), entry_name)
    anchor = officers[-1] if officers else next(
        (i for i in range(start, end) if _SOLDIER_LINE.match(lines[i])), None)
    if anchor is None:
        raise ValueError("%s has no soldier line to put an officer after" % unit_type)
    body = lines[anchor].rstrip('\r\n')
    eol = lines[anchor][len(body):] or '\n'
    lines[anchor] = body + eol
    lines.insert(anchor + 1, 'officer\t\t\t %s%s' % (entry_name, eol))
    return ''.join(lines), "%s had no flag officer: %s added as officer %d" % (unit_type, entry_name, len(officers) + 1)


def applyFlagOfficer(path, text, backup=True):
    """Write a planned unit file, first copying it as a timestamped .bak when
    ``backup``. Answers ``[(level, message)]``."""
    results = []
    if backup:
        copy = '%s.%s.bak' % (path, time.strftime('%Y%m%d_%H%M%S'))
        try:
            shutil.copy2(path, copy)
        except OSError as error:
            return [('ERROR', 'Could not back up %s: %s' % (os.path.basename(path), error))]
        results.append(('INFO', 'Backed up %s -> %s' % (os.path.basename(path), os.path.basename(copy))))
    temp = path + '.tmp'
    try:
        with open(temp, 'w', encoding='latin-1', newline='') as unit_file:
            unit_file.write(text)
        os.replace(temp, path)
    except OSError as error:
        return results + [('ERROR', 'Could not write %s: %s' % (os.path.basename(path), error))]
    return results
