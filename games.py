"""Local foreground game detection. No window titles, process lists or game hooks."""
from dataclasses import dataclass
import os
import time

WIN = os.name == 'nt'
MAX_RULES = 96
# Match whole directory components, never a substring of a home directory.
LIBRARIES = (
    '/steamapps/common/', '/xboxgames/', '/epic games/', '/gog games/',
    '/games/', '/ea games/', '/origin games/', '/riot games/',
    '/binaries/win64/', '/binaries/win32/',
)
ENGINES = frozenset('unitywndclass unrealwindow valve001 grcwindow cryengine '
                    'lwjgl lwjgl3 godotengine godot_engine'.split())
IGNORE_CLASSES = ('chrome_widgetwin','mozillawindowclass','shell_','progman','workerw')
IGNORE_PARTS = ('launcher','crashhandler','crashreport','easyanticheat',
                'unins','setup','splashscreen','webhelper')
IGNORE_ENDINGS = ('editor','_be','_eac','_eac_eos')
# Shell surfaces, common launchers, editors, video players and browsers can all
# fill a monitor without being games. Explicit per-PC rules take priority.
SKIP = frozenset(
    'pulse pulselite explorer dwm applicationframehost shellexperiencehost '
    'startmenuexperiencehost searchhost taskmgr lockapp gamebar gamebarftserver '
    'steam steamwebhelper steamservice epicgameslauncher epicwebhelper galaxyclient '
    'battle.net agent riotclientux riotclientuxrender riotclientservices origin '
    'eadesktop ealauncher ubisoftconnect upc uplay xboxpcapp gamingservices '
    'playnite.desktopapp playnite.fullscreenapp heroic lutris gamescope '
    'chrome chrome_proxy chromium chromium-browser google-chrome google-chrome-stable '
    'firefox firefox-esr msedge msedgewebview2 brave brave-browser opera operagx '
    'vivaldi waterfox librewolf zen browser iexplore arc thorium floorp '
    'vlc mpv mpc-hc mpc-hc64 mpc-be mpc-be64 wmplayer microsoft.media.player '
    'moviesandtv kodi plex netflix spotify obs obs64 '
    'discord discordcanary teams ms-teams zoom slack mstsc virtualboxvm vmware '
    'vmware-vmx vmware-view vmconnect anydesk parsecd rustdesk remmina '
    'powerpnt winword excel acrord32 acrobat sumatrapdf photos microsoft.photos '
    'code devenv rider64 blender unity unityhub unrealeditor ue4editor godot '
    'windowsterminal powershell pwsh cmd conhost notepad python pythonw python3 '
    'gnome-shell plasmashell xfdesktop xfce4-panel cinnamon kwin_x11 xterm konsole '
    'totem haruna celluloid smplayer parole eog feh libreoffice soffice.bin '
    'xwayland wallpaper32 wallpaper64 wallpaperengine losslessscaling'.split())


def rule_name(name):
    if (isinstance(name,str) and 0<len(name)<=180 and name.isprintable()
            and name==name.strip() and not any(ch in name for ch in '/\\:=')):
        return name.lower()
    return ''


def rules(values):
    valid = {}
    if isinstance(values,dict):
        for key,value in values.items():
            name = rule_name(key)
            if name and type(value) is bool:
                valid[name] = value
                if len(valid)==MAX_RULES:
                    break
    return valid


def fps_program(value):
    """An exact Windows executable name, suitable for the console filter."""
    name = rule_name(value)
    if (name.isascii() and name.endswith('.exe') and len(name)>4 and
            not any(ch in name for ch in '<>"|?*') and not name.startswith('-')):
        return name
    return ''


@dataclass(frozen=True)
class Window:
    key: tuple
    path: str
    kind: str
    fullscreen: bool
    center: tuple = None
    steam: bool = False

    def is_game(self,overrides):
        path = self.path.lower().replace('\\','/')
        name = path.rsplit('/',1)[-1]
        kind = self.kind.lower()
        # Wine often exposes the Windows executable as its X11 class.
        alias = kind if kind.endswith('.exe') and not WIN else ''
        for candidate in (alias,name):
            if candidate and candidate in overrides:
                return overrides[candidate]
        base = (alias or name or kind).removesuffix('.exe')
        if (not base or base in SKIP or kind in SKIP or
                kind.startswith(IGNORE_CLASSES) or any(part in base for part in IGNORE_PARTS) or
                base.endswith(IGNORE_ENDINGS) or
                '/windows/system32/' in path or '/windows/syswow64/' in path):
            return False
        steam_class = kind.startswith('steam_app_') and kind[10:].isdigit()
        return (self.steam or steam_class or kind in ENGINES or
                base.endswith(('-shipping','.x86_64','.x86')) or
                any(folder in path for folder in LIBRARIES) or self.fullscreen)


class GameFocus:
    """Sample only the focused window. A dismissed game stays hidden across Alt+Tab."""
    def __init__(self):
        self.source = None
        self.next_check = 0.
        self.dismissed = None

    def current(self,overrides):
        try:
            if self.source is None:
                if WIN:
                    from win_fps import GameWindow
                else:
                    from linux_overlay import GameWindow
                self.source = GameWindow()
            window = self.source.read()
        except (ImportError,AttributeError,OSError,ValueError):
            self.close()
            self.next_check = time.monotonic()+10
            return None
        if window and window.is_game(overrides):
            if window.key!=self.dismissed:
                self.dismissed = None
            return window
        return None

    def close(self):
        if self.source is not None:
            self.source.close()
            self.source = None
        self.next_check = 0.
        self.dismissed = None
