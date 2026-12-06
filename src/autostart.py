"""Windows per-user startup registration."""
import winreg

from .config import PROJECT_ROOT

# winreg requires Windows registry separators, unlike filesystem paths.
RUN_KEY = "Software/Microsoft/Windows/CurrentVersion/Run".replace("/", chr(92))
VALUE_NAME = "PushScribe"
LEGACY_VALUE_NAME = "VoiceFlow"


def set_autostart(enabled: bool) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        try:
            winreg.DeleteValue(key, LEGACY_VALUE_NAME)
        except FileNotFoundError:
            pass  # No legacy registration to migrate.
        if enabled:
            executable = (PROJECT_ROOT / ".venv/Scripts/pythonw.exe").as_posix()
            launcher = (PROJECT_ROOT / "pushscribe.pyw").as_posix()
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, f'"{executable}" "{launcher}"')
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass  # Already disabled.


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except FileNotFoundError:
        return False
