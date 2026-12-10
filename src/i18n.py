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
    "fr": {
        "enabled": "Activé", "settings": "Paramètres…", "history": "Historique…",
        "open_log": "Ouvrir le journal", "quit": "Quitter", "idle": "Prêt",
        "loading": "Chargement du modèle…", "error": "Erreur – voir le journal",
        "recording": "Enregistrement", "processing": "Traitement",
        "disabled": "Désactivé", "stopped": "Arrêté", "hold": "maintenir", "toggle": "basculer",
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
    'settings_tab': ('Settings', 'Einstellungen', 'Configuración', 'Paramètres'),
    'history_tab': ('History', 'Verlauf', 'Historial', 'Historique'),
    'offline': ('Offline', 'Offline', 'Sin conexión', 'Hors ligne'),
    'microphone': ('Microphone', 'Mikrofon', 'Micrófono', 'Microphone'),
    'system_default': ('System default', 'Systemstandard', 'Predeterminado del sistema', 'Par défaut du système'),
    'input_level': ('Input level', 'Eingangspegel', 'Nivel de entrada', 'Niveau d’entrée'),
    'mic_hint': ('Speak to test your microphone.', 'Sprich, um dein Mikrofon zu testen.', 'Habla para probar tu micrófono.', 'Parlez pour tester votre microphone.'),
    'mic_error': ('Microphone unavailable', 'Mikrofon nicht verfügbar', 'Micrófono no disponible', 'Microphone indisponible'),
    'trigger': ('Trigger', 'Auslöser', 'Atajo', 'Déclencheur'),
    'trigger_mode': ('Trigger mode', 'Auslösemodus', 'Modo de activación', 'Mode de déclenchement'),
    'hold_label': ('Hold to talk', 'Halten zum Sprechen', 'Mantener para hablar', 'Maintenir pour parler'),
    'toggle_label': ('Press to toggle', 'Drücken zum Umschalten', 'Pulsar para alternar', 'Appuyer pour basculer'),
    'mouse_x1': ('Mouse button 4', 'Maustaste 4', 'Botón 4 del ratón', 'Bouton 4 de la souris'),
    'mouse_x2': ('Mouse button 5', 'Maustaste 5', 'Botón 5 del ratón', 'Bouton 5 de la souris'),
    'mouse_middle': ('Middle mouse button', 'Mittlere Maustaste', 'Botón central del ratón', 'Bouton central de la souris'),
    'virtual_key': ('Key {number}', 'Taste {number}', 'Tecla {number}', 'Touche {number}'),
    'set_key': ('Set key', 'Taste setzen', 'Asignar tecla', 'Définir la touche'),
    'press_key': ('Press a key…', 'Taste drücken…', 'Pulsa una tecla…', 'Appuyez sur une touche…'),
    'capture_timeout': ('No key captured. Try again.', 'Keine Taste erkannt. Erneut versuchen.', 'No se detectó ninguna tecla. Inténtalo de nuevo.', 'Aucune touche détectée. Réessayez.'),
    'cleanup': ('Text cleanup', 'Textbereinigung', 'Limpieza de texto', 'Nettoyage du texte'),
    'cleanup_mode': ('Cleanup mode', 'Bereinigungsmodus', 'Modo de limpieza', 'Mode de nettoyage'),
    'off': ('Off', 'Aus', 'Desactivado', 'Désactivé'),
    'rules': ('Rules', 'Regeln', 'Reglas', 'Règles'),
    'haiku': ('Haiku', 'Haiku', 'Haiku', 'Haiku'),
    'haiku_hint': ('Requires ANTHROPIC_API_KEY. Text is sent to Claude for cleanup.', 'Benötigt ANTHROPIC_API_KEY. Text wird zur Bereinigung an Claude gesendet.', 'Requiere ANTHROPIC_API_KEY. El texto se envía a Claude para limpiarlo.', 'Nécessite ANTHROPIC_API_KEY. Le texte est envoyé à Claude pour le nettoyage.'),
    'general': ('General', 'Allgemein', 'General', 'Général'),
    'autostart': ('Start with Windows', 'Mit Windows starten', 'Iniciar con Windows', 'Démarrer avec Windows'),
    'overlay': ('Recording overlay', 'Aufnahme-Overlay', 'Superposición de grabación', 'Superposition d’enregistrement'),
    'sounds': ('Sound effects', 'Signaltöne', 'Efectos de sonido', 'Effets sonores'),
    'live_typing': ('Live typing', 'Live-Texteingabe', 'Escritura en vivo', 'Saisie en direct'),
    'restart_hint': ('Applies after restart', 'Gilt nach einem Neustart', 'Se aplica tras reiniciar', 'S’applique après redémarrage'),
    'language': ('Interface language', 'Oberflächensprache', 'Idioma de la interfaz', 'Langue de l’interface'),
    'en': ('EN', 'EN', 'EN', 'EN'),
    'de': ('DE', 'DE', 'DE', 'DE'),
    'es': ('ES', 'ES', 'ES', 'ES'),
    'fr': ('FR', 'FR', 'FR', 'FR'),
    'save_history': ('Save history', 'Verlauf speichern', 'Guardar historial', 'Enregistrer l’historique'),
    'clear_history': ('Clear history', 'Verlauf löschen', 'Borrar historial', 'Effacer l’historique'),
    'clear_confirm': ('Delete all saved dictations? This cannot be undone.', 'Alle gespeicherten Diktate endgültig löschen?', '¿Eliminar todos los dictados guardados? Esta acción no se puede deshacer.', 'Supprimer toutes les dictées enregistrées ? Cette action est irréversible.'),
    'history_empty': ('Your dictations will appear here.', 'Deine Diktate erscheinen hier.', 'Tus dictados aparecerán aquí.', 'Vos dictées apparaîtront ici.'),
    'copy': ('Copy', 'Kopieren', 'Copiar', 'Copier'),
    'copied': ('Copied', 'Kopiert', 'Copiado', 'Copié'),
    'saved': ('Saved', 'Gespeichert', 'Guardado', 'Enregistré'),
    'operation_failed': ('Could not complete the action. See settings.log for details.', 'Aktion fehlgeschlagen. Details stehen in settings.log.', 'No se pudo completar la acción. Consulta settings.log para más detalles.', 'Impossible d’effectuer l’action. Consultez settings.log pour plus de détails.'),
    'welcome': ('Your voice. Your flow.', 'Deine Stimme. Dein Flow.', 'Tu voz. Tu ritmo.', 'Votre voix. Votre rythme.'),
    'welcome_text': ('Welcome to PushScribe. Set up your microphone and trigger, then dictate wherever you type.', 'Willkommen bei PushScribe. Richte Mikrofon und Auslöser ein und diktiere überall, wo du tippst.', 'Bienvenido a PushScribe. Configura tu micrófono y atajo, y dicta donde quieras escribir.', 'Bienvenue dans PushScribe. Configurez votre microphone et votre déclencheur, puis dictez partout où vous écrivez.'),
    'model': ('Speech model', 'Sprachmodell', 'Modelo de voz', 'Modèle vocal'),
    'model_loading': ('Downloading / loading speech model… first start can take a few minutes.', 'Sprachmodell wird heruntergeladen / geladen… der erste Start kann einige Minuten dauern.', 'Descargando / cargando modelo de voz… el primer inicio puede tardar unos minutos.', 'Téléchargement / chargement du modèle vocal… le premier démarrage peut prendre quelques minutes.'),
    'model_ready': ('Ready — try it: hold {key} and speak.', 'Bereit — probiere es: {key} gedrückt halten und sprechen.', 'Listo — pruébalo: mantén {key} y habla.', 'Prêt — essayez : maintenez {key} et parlez.'),
    'model_ready_toggle': ('Ready — press {key}, speak, then press again to finish.', 'Bereit — {key} drücken, sprechen und zum Beenden erneut drücken.', 'Listo — pulsa {key}, habla y pulsa de nuevo para terminar.', 'Prêt — appuyez sur {key}, parlez, puis appuyez à nouveau pour terminer.'),
    'model_offline': ('PushScribe is offline. Start the app to load the speech model.', 'PushScribe ist offline. Starte die App, um das Sprachmodell zu laden.', 'PushScribe está sin conexión. Inicia la app para cargar el modelo de voz.', 'PushScribe est hors ligne. Lancez l’application pour charger le modèle vocal.'),
    'model_error': ('Model loading failed. See pushscribe.log and restart the app.', 'Modell konnte nicht geladen werden. Prüfe pushscribe.log und starte die App neu.', 'Error al cargar el modelo. Consulta pushscribe.log y reinicia la app.', 'Échec du chargement du modèle. Consultez pushscribe.log et redémarrez l’application.'),
    'done': ('Ready when you are.', 'Bereit für dich.', 'Listo cuando quieras.', 'Prêt quand vous l’êtes.'),
    'done_text': ('Your preferences are saved. PushScribe is available from the system tray.', 'Deine Einstellungen sind gespeichert. Du findest PushScribe im Infobereich.', 'Tus preferencias están guardadas. PushScribe está disponible en la bandeja del sistema.', 'Vos préférences sont enregistrées. PushScribe est disponible dans la zone de notification.'),
    'setup_progress': ('Setup step', 'Einrichtungsschritt', 'Paso de configuración', 'Étape de configuration'),
    'back': ('Back', 'Zurück', 'Atrás', 'Retour'),
    'continue': ('Continue', 'Weiter', 'Continuar', 'Continuer'),
    'finish': ('Finish setup', 'Einrichtung abschließen', 'Finalizar configuración', 'Terminer la configuration'),
}
for _key, (_en, _de, _es, _fr) in _SETTINGS_STRINGS.items():
    STRINGS['en'][_key] = _en
    STRINGS['de'][_key] = _de
    STRINGS['es'][_key] = _es
    STRINGS['fr'][_key] = _fr
