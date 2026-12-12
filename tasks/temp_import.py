"""Temporary import: converted meshes and textures go to a folder of this
Blender session in the system temp folder instead of Unit Output, and that
folder is deleted when Blender closes. A session that crashed leaves its
folder behind; the next start deletes it."""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

import bpy
from bpy.app.handlers import persistent

TEMP_ROOT = Path(tempfile.gettempdir()) / 'Medieval2Toolkit-temp-import'


def sessionFolder():
    """<temp>/Medieval2Toolkit-temp-import/<this Blender's process id>"""
    return TEMP_ROOT / str(os.getpid())


def enabled():
    units = getattr(bpy.context.scene, 'med2_toolkit_units', None)
    return bool(units and units.temp_import)


def _processAlive(pid):
    if os.name == 'nt':
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def removeStaleFolders():
    """Delete folders left by Blender sessions that are no longer running."""
    if not TEMP_ROOT.is_dir():
        return
    for folder in TEMP_ROOT.iterdir():
        if folder.is_dir() and folder.name.isdigit() and not _processAlive(int(folder.name)):
            shutil.rmtree(folder, ignore_errors=True)


def removeSessionFolder():
    shutil.rmtree(sessionFolder(), ignore_errors=True)
    try:
        TEMP_ROOT.rmdir()  # only when no other session is using it
    except OSError:
        pass


def _inSessionFolder(path):
    try:
        Path(bpy.path.abspath(path)).resolve().relative_to(sessionFolder().resolve())
        return True
    except (ValueError, OSError):
        return False


@persistent
def packTempImages(*_args):
    """Saving a .blend that uses temporary textures packs them into it, or
    reopening it after Blender closed would find them gone."""
    for image in bpy.data.images:
        if image.packed_file is None and image.source == 'FILE' and _inSessionFolder(image.filepath):
            try:
                image.pack()
            except RuntimeError as error:
                print("Temporary import: could not pack %s: %s" % (image.name, error))


def register():
    removeStaleFolders()
    atexit.register(removeSessionFolder)
    if packTempImages not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(packTempImages)


def unregister():
    if packTempImages in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(packTempImages)
