"""Phase 2 contract checks. Runs with the standard library, no hardware/model downloads."""
import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, ROOT.as_posix())
from src import config, history, i18n, settings


class PhaseTwoTests(unittest.TestCase):
    def test_assets_and_translations(self):
        web = ROOT / 'src/webui'
        self.assertTrue((web / 'index.html').exists())
        js = (web / 'app.js').read_text(encoding='utf-8-sig')
        keys = set(re.findall(r'''(?:\bt\(['"]|data-i18n=['"])([\w-]+)''', js))
        # Dynamic keys: segments, cards, wizard titles, switch labels, state labels.
        keys.update('settings_tab history_tab offline microphone trigger trigger_mode cleanup cleanup_mode off rules haiku general autostart overlay live_typing restart_hint language en de save_history welcome model done hold toggle idle loading recording processing error disabled stopped'.split())
        for lang in ('en', 'de'):
            self.assertFalse(keys - i18n.STRINGS[lang].keys())
        self.assertEqual(i18n.STRINGS['en'].keys(), i18n.STRINGS['de'].keys())
        for font in re.findall(r"url\('([^']+)'\)", (web/'app.css').read_text(encoding='utf-8-sig')):
            self.assertTrue((web/font).exists())
        self.assertEqual(len(list((web/'fonts').glob('OFL*.txt'))), 2)

    def test_offline_first(self):
        # Mock only the optional numerical dependency if unavailable.
        try:
            import numpy
        except ImportError:
            numpy = types.ModuleType('numpy')
        with patch.dict(sys.modules, {'numpy': numpy}):
            from src.transcriber import Transcriber
            for device in ('cpu', 'cuda'):
                factory = Mock()
                module = types.ModuleType('faster_whisper')
                module.WhisperModel = factory
                with patch.dict(sys.modules, {'faster_whisper': module}), patch.object(Transcriber, '_smoke_test'), patch('src.transcriber._add_nvidia_dll_dirs'):
                    Transcriber('test-model', device, 'auto').load()
                    self.assertTrue(factory.call_args.kwargs['local_files_only'])
                    self.assertEqual(factory.call_count, 1)
                    factory.reset_mock()
                    factory.side_effect = [OSError('not cached'), Mock()]
                    Transcriber('test-model', device, 'auto').load()
                    self.assertTrue(factory.call_args_list[0].kwargs['local_files_only'])
                    self.assertNotIn('local_files_only', factory.call_args_list[1].kwargs)

    def test_status(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'PROJECT_ROOT', Path(directory)), patch.object(settings, '_pid_alive', return_value=True):
            self.assertEqual(settings.read_status()['state'], 'offline')
            path = Path(directory)/'status.json'
            data = dict(state='idle', pid=123, modelsReady=True, updatedAt=datetime.now(timezone.utc).isoformat())
            path.write_text(json.dumps(data))
            self.assertEqual(settings.read_status()['state'], 'idle')
            with patch.object(settings, '_pid_alive', return_value=False):
                self.assertEqual(settings.read_status()['state'], 'offline')
            data['updatedAt'] = (datetime.now(timezone.utc)-timedelta(seconds=6)).isoformat()
            path.write_text(json.dumps(data))
            self.assertFalse(settings.read_status()['modelsReady'])

    def test_bridge_save_setup_history(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'CONFIG_PATH', Path(directory)/'config.json'), patch.object(history, 'HISTORY_PATH', Path(directory)/'history.json'):
            api = settings.SettingsAPI(setup=True)
            api.set_config({'audio': {'device': 7}, 'cleanup': {'backend': 'rules'}})
            api.set_config({'uiLanguage': 'de'})
            self.assertEqual(config.load_config()['audio']['device'], 7)
            self.assertFalse(config.load_config()['setupComplete'])
            api.finish_setup()
            self.assertTrue(config.load_config()['setupComplete'])
            self.assertFalse(api.setup)
            with self.assertRaises(ValueError):
                api.set_config({'hotkeyMode': 'invalid'})
            history.append_entry('hello', 100)
            self.assertEqual(api.get_history()[0]['text'], 'hello')
            api.clear_history()
            self.assertEqual(api.get_history(), [])
            api.close()
            self.assertEqual(api.get_level(), 0)

    def test_meter_reopens_and_closes(self):
        sd = types.ModuleType('sounddevice')
        sd.InputStream = Mock(side_effect=lambda **kw: Mock())
        np = types.ModuleType('numpy')
        cfg = {'audio': {'device': 1}}
        with patch.dict(sys.modules, {'sounddevice': sd, 'numpy': np}), patch.object(config, 'load_config', return_value=cfg):
            api = settings.SettingsAPI()
            self.assertEqual(api.get_level(), 0)
            first = api._stream
            api.get_level()
            self.assertEqual(sd.InputStream.call_count, 1)
            cfg['audio']['device'] = 2
            api.get_level()
            first.stop.assert_called_once()
            first.close.assert_called_once()
            self.assertEqual(sd.InputStream.call_args.kwargs['device'], 2)
            second = api._stream
            api.close()
            second.close.assert_called_once()

    def test_hotkey_capture_keyboard_vk_mouse(self):
        class KeyCode:
            def __init__(self, char=None, vk=None):
                self.char, self.vk = char, vk
        for key, button, expected in ((KeyCode('A'), None, 'a'),
                                      (KeyCode(vk=175), None, 'vk175'),
                                      (types.SimpleNamespace(name='f9'), None, 'f9'),
                                      (None, 'x2', 'mouse:x2')):
            keyboard = types.SimpleNamespace(KeyCode=KeyCode)
            mouse = types.SimpleNamespace()
            def keyboard_listener(on_press):
                return Mock(start=lambda: on_press(key) if key else None)
            def mouse_listener(on_click):
                return Mock(start=lambda: on_click(0, 0, types.SimpleNamespace(name=button), True) if button else None)
            keyboard.Listener = keyboard_listener
            mouse.Listener = mouse_listener
            with patch.dict(sys.modules, {'pynput': types.SimpleNamespace(keyboard=keyboard, mouse=mouse)}):
                self.assertEqual(settings.SettingsAPI().capture_hotkey(), expected)

    def test_webview_failure_uses_legacy(self):
        webview = types.ModuleType('webview')
        webview.create_window = Mock(side_effect=RuntimeError('WebView2 unavailable'))
        legacy = types.ModuleType('src.settings_legacy')
        legacy.main = Mock()
        with patch.dict(sys.modules, {'webview': webview, 'src.settings_legacy': legacy}), patch.object(sys, 'argv', ['settings', '--page', 'history']), patch.object(settings, 'read_status', return_value={'state': 'idle'}), patch.object(config, 'load_config', return_value={'setupComplete': True}), patch.object(settings.logging, 'basicConfig'), patch.object(settings.logging, 'FileHandler'), self.assertLogs(settings.logger, level='ERROR'):
            settings.main()
        legacy.main.assert_called_once()
        self.assertEqual(webview.create_window.call_args.kwargs['js_api'].page, 'history')

    def test_ui_sounds_hot_reload(self):
        from src import ui
        with patch.object(ui, 'load_config', return_value={'ui': {'sounds': False}}), patch.object(ui.threading, 'Thread') as thread_cls:
            ui.TrayUI.beep_start()
            ui.TrayUI.beep_error()
            thread_cls.assert_not_called()
        with patch.object(ui, 'load_config', return_value={'ui': {'sounds': True}}), patch.object(ui.threading, 'Thread') as thread_cls:
            ui.TrayUI.beep_start()
            thread_cls.assert_called_once()

    def test_syntax(self):
        for folder in ('src', 'scripts'):
            for path in (ROOT/folder).rglob('*.py'):
                ast.parse(path.read_text(encoding='utf-8-sig'), filename=path.as_posix())


def run_checks():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PhaseTwoTests))
    return result.wasSuccessful()


if __name__ == '__main__':
    sys.exit(0 if run_checks() else 1)
