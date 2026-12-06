"""Shared UI strings, also serializable for the future settings bridge."""
import logging

logger = logging.getLogger(__name__)
STRINGS = {
    "en": {
        "enabled": "Enabled", "settings": "Settings…", "history": "History…",
        "open_log": "Open log", "quit": "Quit", "idle": "Ready",
        "loading": "Loading model…", "error": "Error – see log",
        "recording": "Recording", "processing": "Processing",
        "disabled": "Disabled", "stopped": "Stopped", "hold": "hold", "toggle": "toggle",
    },
    "de": {
        "enabled": "Aktiviert", "settings": "Einstellungen…", "history": "Verlauf…",
        "open_log": "Log öffnen", "quit": "Beenden", "idle": "Bereit",
        "loading": "Modell wird geladen…", "error": "Fehler – siehe Log",
        "recording": "Aufnahme", "processing": "Verarbeitung",
        "disabled": "Deaktiviert", "stopped": "Beendet", "hold": "halten", "toggle": "umschalten",
    },
}
_missing = set()


def t(key: str, lang: str = "en") -> str:
    if key in STRINGS.get(lang, {}):
        return STRINGS[lang][key]
    if (lang, key) not in _missing:
        _missing.add((lang, key))
        logger.warning("Missing translation %s:%s; falling back to English", lang, key)
    return STRINGS["en"].get(key, key)

# Settings and first-run wizard share the tray translation catalog.
_SETTINGS_STRINGS = {
    'settings_tab': ('Settings', 'Einstellungen'), 'history_tab': ('History', 'Verlauf'),
    'offline': ('Offline', 'Offline'), 'microphone': ('Microphone', 'Mikrofon'),
    'system_default': ('System default', 'Systemstandard'), 'input_level': ('Input level', 'Eingangspegel'),
    'mic_hint': ('Speak to test your microphone.', 'Sprich, um dein Mikrofon zu testen.'),
    'mic_error': ('Microphone unavailable', 'Mikrofon nicht verfügbar'),
    'trigger': ('Trigger', 'Auslöser'), 'trigger_mode': ('Trigger mode', 'Auslösemodus'),
    'hold_label': ('Hold to talk', 'Halten zum Sprechen'),
    'toggle_label': ('Press to toggle', 'Drücken zum Umschalten'),
    'mouse_x1': ('Mouse button 4', 'Maustaste 4'),
    'mouse_x2': ('Mouse button 5', 'Maustaste 5'),
    'mouse_middle': ('Middle mouse button', 'Mittlere Maustaste'),
    'virtual_key': ('Key {number}', 'Taste {number}'),
    'set_key': ('Set key', 'Taste setzen'), 'press_key': ('Press a key…', 'Taste drücken…'),
    'capture_timeout': ('No key captured. Try again.', 'Keine Taste erkannt. Erneut versuchen.'),
    'cleanup': ('Text cleanup', 'Textbereinigung'), 'cleanup_mode': ('Cleanup mode', 'Bereinigungsmodus'),
    'off': ('Off', 'Aus'), 'rules': ('Rules', 'Regeln'), 'haiku': ('Haiku', 'Haiku'),
    'haiku_hint': ('Requires ANTHROPIC_API_KEY. Text is sent to Claude for cleanup.', 'Benötigt ANTHROPIC_API_KEY. Text wird zur Bereinigung an Claude gesendet.'),
    'general': ('General', 'Allgemein'), 'autostart': ('Start with Windows', 'Mit Windows starten'),
    'overlay': ('Recording overlay', 'Aufnahme-Overlay'), 'live_typing': ('Live typing', 'Live-Texteingabe'),
    'restart_hint': ('Applies after restart', 'Gilt nach einem Neustart'),
    'language': ('Interface language', 'Oberflächensprache'), 'en': ('EN', 'EN'), 'de': ('DE', 'DE'),
    'save_history': ('Save history', 'Verlauf speichern'), 'clear_history': ('Clear history', 'Verlauf löschen'),
    'clear_confirm': ('Delete all saved dictations? This cannot be undone.', 'Alle gespeicherten Diktate endgültig löschen?'),
    'history_empty': ('Your dictations will appear here.', 'Deine Diktate erscheinen hier.'),
    'copy': ('Copy', 'Kopieren'), 'copied': ('Copied', 'Kopiert'), 'saved': ('Saved', 'Gespeichert'),
    'operation_failed': ('Could not complete the action. See settings.log for details.', 'Aktion fehlgeschlagen. Details stehen in settings.log.'),
    'welcome': ('Your voice. Your flow.', 'Deine Stimme. Dein Flow.'),
    'welcome_text': ('Welcome to PushScribe. Set up your microphone and trigger, then dictate wherever you type.', 'Willkommen bei PushScribe. Richte Mikrofon und Auslöser ein und diktiere überall, wo du tippst.'),
    'model': ('Speech model', 'Sprachmodell'), 'model_loading': ('Downloading / loading speech model… first start can take a few minutes.', 'Sprachmodell wird heruntergeladen / geladen… der erste Start kann einige Minuten dauern.'),
    'model_ready': ('Ready — try it: hold {key} and speak.', 'Bereit — probiere es: {key} gedrückt halten und sprechen.'),
    'model_ready_toggle': ('Ready — press {key}, speak, then press again to finish.', 'Bereit — {key} drücken, sprechen und zum Beenden erneut drücken.'),
    'model_offline': ('PushScribe is offline. Start the app to load the speech model.', 'PushScribe ist offline. Starte die App, um das Sprachmodell zu laden.'),
    'model_error': ('Model loading failed. See pushscribe.log and restart the app.', 'Modell konnte nicht geladen werden. Prüfe pushscribe.log und starte die App neu.'),
    'done': ('Ready when you are.', 'Bereit für dich.'),
    'done_text': ('Your preferences are saved. PushScribe is available from the system tray.', 'Deine Einstellungen sind gespeichert. Du findest PushScribe im Infobereich.'),
    'setup_progress': ('Setup step', 'Einrichtungsschritt'), 'back': ('Back', 'Zurück'),
    'continue': ('Continue', 'Weiter'), 'finish': ('Finish setup', 'Einrichtung abschließen'),
}
for _key, (_en, _de) in _SETTINGS_STRINGS.items():
    STRINGS['en'][_key] = _en
    STRINGS['de'][_key] = _de
