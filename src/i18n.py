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
    "es": {
        "enabled": "Activado", "settings": "Configuración…", "history": "Historial…",
        "open_log": "Abrir registro", "quit": "Salir", "idle": "Listo",
        "loading": "Cargando modelo…", "error": "Error – ver registro",
        "recording": "Grabando", "processing": "Procesando",
        "disabled": "Desactivado", "stopped": "Detenido", "hold": "mantener", "toggle": "alternar",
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
    'settings_tab': ('Settings', 'Einstellungen', 'Configuración'),
    'history_tab': ('History', 'Verlauf', 'Historial'),
    'offline': ('Offline', 'Offline', 'Sin conexión'),
    'microphone': ('Microphone', 'Mikrofon', 'Micrófono'),
    'system_default': ('System default', 'Systemstandard', 'Predeterminado del sistema'),
    'input_level': ('Input level', 'Eingangspegel', 'Nivel de entrada'),
    'mic_hint': ('Speak to test your microphone.', 'Sprich, um dein Mikrofon zu testen.', 'Habla para probar tu micrófono.'),
    'mic_error': ('Microphone unavailable', 'Mikrofon nicht verfügbar', 'Micrófono no disponible'),
    'trigger': ('Trigger', 'Auslöser', 'Atajo'),
    'trigger_mode': ('Trigger mode', 'Auslösemodus', 'Modo de activación'),
    'hold_label': ('Hold to talk', 'Halten zum Sprechen', 'Mantener para hablar'),
    'toggle_label': ('Press to toggle', 'Drücken zum Umschalten', 'Pulsar para alternar'),
    'mouse_x1': ('Mouse button 4', 'Maustaste 4', 'Botón 4 del ratón'),
    'mouse_x2': ('Mouse button 5', 'Maustaste 5', 'Botón 5 del ratón'),
    'mouse_middle': ('Middle mouse button', 'Mittlere Maustaste', 'Botón central del ratón'),
    'virtual_key': ('Key {number}', 'Taste {number}', 'Tecla {number}'),
    'set_key': ('Set key', 'Taste setzen', 'Asignar tecla'),
    'press_key': ('Press a key…', 'Taste drücken…', 'Pulsa una tecla…'),
    'capture_timeout': ('No key captured. Try again.', 'Keine Taste erkannt. Erneut versuchen.', 'No se detectó ninguna tecla. Inténtalo de nuevo.'),
    'cleanup': ('Text cleanup', 'Textbereinigung', 'Limpieza de texto'),
    'cleanup_mode': ('Cleanup mode', 'Bereinigungsmodus', 'Modo de limpieza'),
    'off': ('Off', 'Aus', 'Desactivado'),
    'rules': ('Rules', 'Regeln', 'Reglas'),
    'haiku': ('Haiku', 'Haiku', 'Haiku'),
    'haiku_hint': ('Requires ANTHROPIC_API_KEY. Text is sent to Claude for cleanup.', 'Benötigt ANTHROPIC_API_KEY. Text wird zur Bereinigung an Claude gesendet.', 'Requiere ANTHROPIC_API_KEY. El texto se envía a Claude para limpiarlo.'),
    'general': ('General', 'Allgemein', 'General'),
    'autostart': ('Start with Windows', 'Mit Windows starten', 'Iniciar con Windows'),
    'overlay': ('Recording overlay', 'Aufnahme-Overlay', 'Superposición de grabación'),
    'sounds': ('Sound effects', 'Signaltöne', 'Efectos de sonido'),
    'live_typing': ('Live typing', 'Live-Texteingabe', 'Escritura en vivo'),
    'restart_hint': ('Applies after restart', 'Gilt nach einem Neustart', 'Se aplica tras reiniciar'),
    'language': ('Interface language', 'Oberflächensprache', 'Idioma de la interfaz'),
    'en': ('EN', 'EN', 'EN'),
    'de': ('DE', 'DE', 'DE'),
    'es': ('ES', 'ES', 'ES'),
    'save_history': ('Save history', 'Verlauf speichern', 'Guardar historial'),
    'clear_history': ('Clear history', 'Verlauf löschen', 'Borrar historial'),
    'clear_confirm': ('Delete all saved dictations? This cannot be undone.', 'Alle gespeicherten Diktate endgültig löschen?', '¿Eliminar todos los dictados guardados? Esta acción no se puede deshacer.'),
    'history_empty': ('Your dictations will appear here.', 'Deine Diktate erscheinen hier.', 'Tus dictados aparecerán aquí.'),
    'copy': ('Copy', 'Kopieren', 'Copiar'),
    'copied': ('Copied', 'Kopiert', 'Copiado'),
    'saved': ('Saved', 'Gespeichert', 'Guardado'),
    'operation_failed': ('Could not complete the action. See settings.log for details.', 'Aktion fehlgeschlagen. Details stehen in settings.log.', 'No se pudo completar la acción. Consulta settings.log para más detalles.'),
    'welcome': ('Your voice. Your flow.', 'Deine Stimme. Dein Flow.', 'Tu voz. Tu ritmo.'),
    'welcome_text': ('Welcome to PushScribe. Set up your microphone and trigger, then dictate wherever you type.', 'Willkommen bei PushScribe. Richte Mikrofon und Auslöser ein und diktiere überall, wo du tippst.', 'Bienvenido a PushScribe. Configura tu micrófono y atajo, y dicta donde quieras escribir.'),
    'model': ('Speech model', 'Sprachmodell', 'Modelo de voz'),
    'model_loading': ('Downloading / loading speech model… first start can take a few minutes.', 'Sprachmodell wird heruntergeladen / geladen… der erste Start kann einige Minuten dauern.', 'Descargando / cargando modelo de voz… el primer inicio puede tardar unos minutos.'),
    'model_ready': ('Ready — try it: hold {key} and speak.', 'Bereit — probiere es: {key} gedrückt halten und sprechen.', 'Listo — pruébalo: mantén {key} y habla.'),
    'model_ready_toggle': ('Ready — press {key}, speak, then press again to finish.', 'Bereit — {key} drücken, sprechen und zum Beenden erneut drücken.', 'Listo — pulsa {key}, habla y pulsa de nuevo para terminar.'),
    'model_offline': ('PushScribe is offline. Start the app to load the speech model.', 'PushScribe ist offline. Starte die App, um das Sprachmodell zu laden.', 'PushScribe está sin conexión. Inicia la app para cargar el modelo de voz.'),
    'model_error': ('Model loading failed. See pushscribe.log and restart the app.', 'Modell konnte nicht geladen werden. Prüfe pushscribe.log und starte die App neu.', 'Error al cargar el modelo. Consulta pushscribe.log y reinicia la app.'),
    'done': ('Ready when you are.', 'Bereit für dich.', 'Listo cuando quieras.'),
    'done_text': ('Your preferences are saved. PushScribe is available from the system tray.', 'Deine Einstellungen sind gespeichert. Du findest PushScribe im Infobereich.', 'Tus preferencias están guardadas. PushScribe está disponible en la bandeja del sistema.'),
    'setup_progress': ('Setup step', 'Einrichtungsschritt', 'Paso de configuración'),
    'back': ('Back', 'Zurück', 'Atrás'),
    'continue': ('Continue', 'Weiter', 'Continuar'),
    'finish': ('Finish setup', 'Einrichtung abschließen', 'Finalizar configuración'),
}
for _key, (_en, _de, _es) in _SETTINGS_STRINGS.items():
    STRINGS['en'][_key] = _en
    STRINGS['de'][_key] = _de
    STRINGS['es'][_key] = _es
