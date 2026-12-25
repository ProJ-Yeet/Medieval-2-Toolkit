"""Release controls shared by the sidebar and addon preferences.

Once a day GitHub is asked, in the background, for the latest release. Nothing
is shown unless there is a newer one, and then it is one button in the panel
header. Problems with the background check are never shown, and nothing is
installed without a click.
"""
from pathlib import Path
import queue
import shutil
import tempfile
import threading
import time
import bpy
from . import update_core
from .directories import loadStoredValue, storeValue

ADDON_FOLDER = Path(__file__).parent
# beside the addons folder, so a download survives a restart of Blender
DOWNLOADS = ADDON_FOLDER.parent.parent / 'med2-update-downloads'

CHECK_EVERY = 24 * 60 * 60
# how long after start-up the first look is, and how often a long session looks
# whether a day has passed
FIRST_LOOK, LOOK_EVERY = 10, 60 * 60

_results = queue.Queue()
_pending = 0            # workers whose result has not been handled yet
_busy = False
_active = False
_release = None         # the latest release known, newer than this one or not
_downloaded = False     # its ZIP is on disk already
_download_tried = False
_restart = False
_message = 'Not checked for updates yet'
_error = False
_install_failed = False
_generation = 0


def current_version():
    from . import bl_info
    return tuple(bl_info['version'])


def version_text(version):
    return 'v' + '.'.join(map(str, version))


def online():
    return getattr(bpy.app, 'online_access', True)


def newer_release():
    return _release is not None and _release['version'] > current_version()


def preference(name, default):
    addon = bpy.context.preferences.addons.get(__package__)
    return getattr(addon.preferences, name, default) if addon else default


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()


def start(action='check', quiet=False):
    """Run 'check', 'download' or 'install' on a worker thread. A quiet one was
    not asked for by the user, so it does not report progress or failure."""
    global _pending, _busy, _message, _error
    if _busy or _restart or not _active:
        return
    if not online():
        _message, _error = 'Enable Online Access in Blender Preferences > System', True
        return
    _busy = True
    if not quiet:
        _error = False
        _message = 'Checking GitHub...' if action == 'check' else 'Downloading update...'
    generation = _generation
    release = _release
    installed = current_version()
    blender_version = tuple(bpy.app.version)

    def worker():
        # All network and extraction work stays off Blender's main thread.
        try:
            if action == 'check':
                result = update_core.latest_release()
            else:
                result, archive = update_core.fetch_release(release, DOWNLOADS)
                if result['version'] <= installed:
                    raise ValueError('The newer release has been withdrawn')
            if action == 'install':
                work = tempfile.TemporaryDirectory(prefix='med2-update-', dir=ADDON_FOLDER.parent)
                try:
                    staged = update_core.stage_archive(archive, Path(work.name) / 'stage',
                                                       result['version'], blender_version)
                except Exception:
                    work.cleanup()
                    raise
                result = (work, staged)
            _results.put((generation, action, quiet, result))
        except Exception as exc:
            _results.put((generation, action, quiet, exc))

    _pending += 1
    threading.Thread(target=worker, daemon=True).start()
    if not bpy.app.timers.is_registered(poll_results):
        bpy.app.timers.register(poll_results, first_interval=0.25, persistent=True)
    if not quiet:
        redraw()


def poll_results():
    """Timer that hands the workers' results to Blender's main thread. It only
    runs while there is one to wait for."""
    global _pending, _busy
    while True:
        try:
            generation, action, quiet, result = _results.get_nowait()
        except queue.Empty:
            break
        _pending -= 1
        if _active and generation == _generation:
            _busy = False
            finish(action, quiet, result)
        elif action == 'install' and not isinstance(result, Exception):
            result[0].cleanup()
    return 0.25 if _pending else None


def finish(action, quiet, result):
    global _message, _release, _downloaded, _restart, _error, _install_failed
    if isinstance(result, Exception):
        if quiet:
            print('Medieval 2 Toolkit: background update %s failed: %s' % (action, result))
            return
        _message = '%s failed: %s' % ('Update' if action == 'install' else 'Update check', result)
        _error, _install_failed = True, action == 'install'
    elif action == 'install':
        work, staged = result
        try:
            backup = update_core.install_staged(staged, ADDON_FOLDER)
            _restart = True
            _message = 'Update installed. Save your work and restart Blender.'
            print('Toolkit update backup:', backup)
            shutil.rmtree(DOWNLOADS, ignore_errors=True)
        except Exception as exc:
            _message, _error, _install_failed = 'Update failed: ' + str(exc), True, True
        finally:
            work.cleanup()
    else:
        _downloaded = action == 'download'
        _release, _error, _install_failed = result, False, False
        _message = ('New version: ' + version_text(result['version']) if newer_release()
                    else 'Up to date' if result['version'] == current_version()
                    else 'Installed version is newer than the latest release')
        try:
            storeValue('update_check', {'time': time.time(), 'release': result})
        except OSError as exc:
            print('Medieval 2 Toolkit: could not save the update check: %s' % exc)
        if quiet and not newer_release():
            return
        if action == 'check':
            download_quietly()
    redraw()


def download_quietly():
    """Fetch a newer release ahead of the click, if the user has asked for
    that. Tried once a session, so a bad connection is not used up on it."""
    global _download_tried
    if newer_release() and not _downloaded and not _download_tried and preference('download_updates', False):
        _download_tried = True
        start('download', quiet=True)


def background_check():
    """Timer: check once a day, and do nothing at all when it is switched off."""
    if not _active:
        return None
    if not _busy and not _restart and online() and preference('check_updates', True):
        stored = loadStoredValue('update_check', {})
        checked = stored.get('time', 0) if isinstance(stored, dict) else 0
        if 0 <= time.time() - checked < CHECK_EVERY:
            download_quietly()
        else:
            start(quiet=True)
    return LOOK_EVERY


def stored_release():
    """The newer release an earlier session found, so the button is there from
    the start and not only after the next check."""
    try:
        release = loadStoredValue('update_check', {})['release']
        release = dict(release, version=tuple(release['version']))
        return release if release['version'] > current_version() else None
    except (KeyError, TypeError):
        return None


def draw(layout):
    box = layout.box()
    box.label(text='Toolkit ' + version_text(current_version()))
    message = _message if online() else 'Enable Online Access in Preferences > System'
    # Sidebar widths vary; keep status/error messages readable in narrow panels.
    import textwrap
    for line in textwrap.wrap(message, width=38):
        box.label(text=line, icon='ERROR' if _error else 'INFO')
    row = box.row(align=True)
    buttons = row.row(align=True)
    buttons.enabled = not _busy and not _restart and online()
    buttons.operator('medieval2toolkit.check_update', icon='FILE_REFRESH')
    if newer_release():
        buttons.operator('medieval2toolkit.install_update', icon='IMPORT')
    row.operator('medieval2toolkit.open_release', icon='URL')


def draw_settings(layout, preferences):
    col = layout.column(align=True)
    col.prop(preferences, 'check_updates')
    sub = col.row()
    sub.enabled = preferences.check_updates
    sub.prop(preferences, 'download_updates')


def draw_header(layout):
    """The sidebar's quiet version of draw(): one icon in the main panel's header,
    with the status in its tooltip. Words only appear when something needs the
    user - a newer release, a failure, or a restart after installing."""
    row = layout.row(align=True)
    if _restart:
        row.alert = True
        row.label(text='Restart Blender', icon='FILE_REFRESH')
        return
    if newer_release() and not _busy and online():
        # one short word: the button covers the panel's title in a narrow
        # sidebar. The tooltip has the version, and what went wrong if it did
        if _install_failed:
            row.operator('medieval2toolkit.open_release', text='Update', icon='URL')
        else:
            row.operator('medieval2toolkit.install_update', text='Update', icon='IMPORT')
        return
    sub = row.row(align=True)
    sub.enabled = not _busy and online()
    sub.alert = _error
    sub.operator('medieval2toolkit.check_update', text='',
                 icon='SORTTIME' if _busy else 'ERROR' if _error else 'FILE_REFRESH')


class MED2_OT_Check_Update(bpy.types.Operator):
    bl_idname = 'medieval2toolkit.check_update'
    bl_label = 'Check for Updates'
    bl_description = 'Check the latest published stable toolkit release on GitHub'

    @classmethod
    def description(cls, context, properties):
        # The header shows only an icon, so the tooltip carries the status.
        message = _message if online() else 'Enable Online Access in Preferences > System'
        return 'Toolkit %s - %s.\nCheck the latest published stable toolkit release on GitHub' % (
            version_text(current_version()), message.rstrip('.'))

    def execute(self, context):
        start()
        return {'FINISHED'}


class MED2_OT_Install_Update(bpy.types.Operator):
    bl_idname = 'medieval2toolkit.install_update'
    bl_label = 'Update Toolkit'
    bl_description = 'Install the latest release, keeping settings and saved poses; restart Blender afterwards'

    @classmethod
    def description(cls, context, properties):
        if not newer_release():
            return cls.bl_description
        return ('Toolkit %s is out, you have %s.\nInstall it (%s), keeping settings and saved poses. '
                'Restart Blender afterwards' % (
                    version_text(_release['version']), version_text(current_version()),
                    'already downloaded' if _downloaded else '%.0f MB download' % (_release['size'] / 1024 / 1024)))

    @classmethod
    def poll(cls, context):
        return not _busy and not _restart and online() and newer_release()

    def execute(self, context):
        start('install')
        return {'FINISHED'}


class MED2_OT_Open_Release(bpy.types.Operator):
    bl_idname = 'medieval2toolkit.open_release'
    bl_label = 'Release Page'
    bl_description = "Open the latest release on GitHub: what is new, and the .zip to install by hand"

    @classmethod
    def description(cls, context, properties):
        return (_message.rstrip('.') + '.\n' if _install_failed else '') + cls.bl_description

    def execute(self, context):
        bpy.ops.wm.url_open(url=update_core.RELEASE_PAGE)
        return {'FINISHED'}


classes = (MED2_OT_Check_Update, MED2_OT_Install_Update, MED2_OT_Open_Release)


def register():
    global _active, _generation, _busy, _release, _message
    _active = True
    _generation += 1
    _busy = False
    for cls in classes:
        bpy.utils.register_class(cls)
    if _release is None:
        _release = stored_release()
        if _release:
            _message = 'New version: ' + version_text(_release['version'])
    # never for a render or a script run without a window
    if not bpy.app.background:
        bpy.app.timers.register(background_check, first_interval=FIRST_LOOK, persistent=True)


def unregister():
    global _active
    _active = False
    if bpy.app.timers.is_registered(background_check):
        bpy.app.timers.unregister(background_check)
    # A worker still running has temporary files that are cleaned up when its
    # result arrives, so poll_results is left to wait for it.
    if not _pending and bpy.app.timers.is_registered(poll_results):
        bpy.app.timers.unregister(poll_results)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
