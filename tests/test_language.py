import os
import sys
import unittest
from unittest.mock import patch

from agent.i18n import translate


class LocaleTests(unittest.TestCase):
    def test_status_and_error(self):
        self.assertEqual(translate('発話中', 'en'), 'Speaking')
        self.assertEqual(translate('発話中', 'ja'), '発話中')
        self.assertEqual(translate('モデルがありません: /例/model', 'en'), 'Model not found: /例/model')


@unittest.skipUnless(sys.platform in ('darwin', 'win32') or os.environ.get('DISPLAY'), 'requires a desktop')
class WindowTests(unittest.TestCase):
    def test_recognition_follows_ui_without_override(self):
        from agent.ui import Window
        from main import parse
        with patch.dict(os.environ, LANG='en_US.UTF-8', LC_ALL='C', LANGUAGE='en'):
            w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        self.assertEqual(w.start_button['text'], '開始')
        self.assertEqual(w.values['language'].get(), '日本語')
        w.set_language('en')
        self.assertEqual(w.values['language'].get(), 'Auto-detect')
        w.set_language('ja')
        self.assertEqual(w.values['language'].get(), '日本語')
        w.set_language('en')
        with patch.object(w, 'run_session'):
            w.start_button.invoke()
            w.worker.join()
        self.assertEqual(w.cfg.language, 'auto')
        w.end()

    def test_voice_agent_e4b_scroll_keeps_neuron(self):
        from agent.download import prepare_models
        from agent.ui import Window
        from main import parse
        with patch('agent.models.AiliaLLM.get_model_name', return_value='mt8391'), \
                patch('agent.models.AiliaSpeechModel.get_model_name', return_value='mt8391'), \
                patch('agent.models.GPTSoVITSV2Pro.get_model_name', return_value='mt8391'):
            w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        w.details.invoke()
        w.root.update()
        w.widgets['gemma'].current(1)
        w.sync()
        for key in ('llm', 'voice', 'speech'):
            menu = w.widgets[key]
            self.assertEqual(tuple(menu['values']), ('CPU', 'NPU'))
            if w.root.tk.call('tk', 'windowingsystem') == 'x11':
                menu.event_generate('<Button-4>')
                self.assertEqual(menu.get(), 'NPU')
                menu.event_generate('<Button-5>')
            menu.event_generate('<MouseWheel>', delta=120)
            self.assertEqual(menu.get(), 'NPU')
        with patch.object(w, 'run_session'):
            w.start_button.invoke()
            w.worker.join()
        with patch('agent.download.fetch') as fetch:
            prepare_models(w.cfg)
        names = [call.args[1].name for call in fetch.call_args_list]
        self.assertIn('gemma4-e4b-mt8391-int16-mtp.neuron', names)
        self.assertIn('gemma4-e4b-mt8391-int16-mtp-assistant.neuron', names)
        self.assertIn('gpt_sovits_v2_pro_mt8391_int16.neuron', names)
        self.assertFalse(any(name.endswith('.qnn') for name in names))
        w.end()

    def test_cpu_and_auto_npu_only(self):
        from agent.ui import Window
        from main import parse
        with patch('agent.models.AiliaLLM.get_model_name', return_value='sm8550'), \
                patch('agent.models.AiliaSpeechModel.get_model_name', return_value=''), \
                patch('agent.models.GPTSoVITSV2Pro.get_model_name', return_value='sm8550'):
            w = Window(parse(['--backend', 'cpu']))
        self.addCleanup(w.root.destroy)
        self.assertEqual(tuple(w.widgets['speech']['values']), ('CPU',))
        self.assertEqual(w.setting('llm'), 'cpu')
        w.widgets['llm'].current(1)
        w.set_language('en')
        self.assertEqual(w.setting('llm'), 'qnn')
        self.assertEqual(w.setting('voice'), 'cpu')
        w.widgets['llm'].current(0)
        self.assertEqual(w.setting('llm'), 'cpu')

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
