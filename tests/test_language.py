import os
import sys
import unittest
from unittest.mock import patch

from agent.i18n import system_language, translate


class LocaleTests(unittest.TestCase):
    def test_only_japanese(self):
        for value in ('ja', 'ja_JP.UTF-8', 'ja-JP', 'JA_jp', 'ja_JP@calendar'):
            self.assertEqual(system_language({'LANG': value}), 'ja')
        for value in ('', 'C', 'POSIX', 'C.UTF-8', 'en_US.UTF-8', 'zh_CN', 'fr', 'japanese'):
            self.assertEqual(system_language({'LANG': value}), 'en')
        self.assertEqual(system_language({}), 'en')

    def test_precedence(self):
        self.assertEqual(system_language({'LANG': 'ja', 'LC_MESSAGES': 'fr_FR'}), 'en')
        self.assertEqual(system_language({'LC_ALL': 'ja_JP', 'LC_MESSAGES': 'de'}), 'ja')
        self.assertEqual(system_language({'LANGUAGE': 'en:ja', 'LANG': 'ja'}), 'en')
        self.assertEqual(system_language({'LANGUAGE': 'ja:en', 'LANG': 'en'}), 'ja')

    def test_status_and_error(self):
        self.assertEqual(translate('発話中', 'en'), 'Speaking')
        self.assertEqual(translate('発話中', 'ja'), '発話中')
        self.assertEqual(translate('モデルがありません: /例/model', 'en'), 'Model not found: /例/model')


@unittest.skipUnless(sys.platform in ('darwin', 'win32') or os.environ.get('DISPLAY'), 'requires a desktop')
class WindowTests(unittest.TestCase):
    def test_recognition_follows_ui_without_override(self):
        from agent.ui import Window
        from main import parse
        with patch('agent.ui.system_language', return_value='en'):
            w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        self.assertEqual(w.values['language'].get(), 'Auto-detect')
        w.set_language('ja')
        self.assertEqual(w.values['language'].get(), '日本語')
        w.set_language('en')
        with patch.object(w, 'run_session'):
            w.start_button.invoke()
            w.worker.join()
        self.assertEqual(w.cfg.language, 'auto')
        w.end()

    def test_explicit_recognition_language(self):
        from agent.ui import Window
        from main import parse
        w = Window(parse(['--language', 'en']))
        self.addCleanup(w.root.destroy)
        w.set_language('ja')
        self.assertEqual(w.values['language'].get(), '英語')

    def test_toggle_does_not_change_input_or_recognition(self):
        from agent.ui import Window
        from main import parse
        with patch('agent.ui.system_language', return_value='ja'):
            w = Window(parse(['--query', '元の文']))
        self.addCleanup(w.root.destroy)
        w.root.update()
        self.assertEqual(w.start_button['text'], '開始')
        w.queries.insert('end', 'です')
        w.localized_menus['language'][0].current(2)
        w.widgets['language'].event_generate('<<ComboboxSelected>>')
        self.assertEqual(w.values['language'].get(), '英語')
        w.set_language('en')
        self.assertEqual(w.values['language'].get(), 'English')
        w.localized_menus['language'][0].current(1)
        w.widgets['language'].event_generate('<<ComboboxSelected>>')
        w.values['whisper'].set('large-v3-turbo')
        for language in ('en', 'ja', 'en'):
            w.languages[language].invoke()
            self.assertEqual(w.localized_menus['language'][0].current(), 1)
        self.assertEqual(w.start_button['text'], 'Start')
        self.assertEqual(w.values['camera'].get(), 'Off')
        with patch.object(w, 'run_session'):
            w.start_button.invoke()
            w.worker.join()
        self.assertEqual(w.cfg.language, 'auto')
        self.assertIsNone(w.cfg.camera)
        self.assertEqual(w.cfg.query, ['元の文です'])
        self.assertEqual(w.cfg.whisper, 'large-v3-turbo')
        w.root.update()
        w.events.put(('state', '音声認識中'))
        w.events.put(('temperature', 20))
        w.tick()
        self.assertEqual(w.canvas.itemcget(w.status, 'text'), 'Transcribing')
        self.assertEqual(w.canvas.itemcget(w.temp, 'text'), 'AC 20°C')
        w.end()
        self.assertEqual(w.start_button['text'], 'Start')
