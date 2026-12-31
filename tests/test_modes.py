import base64
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from agent.dialogue import Cancelled
from agent.modes import Chat, MODES, AC
from agent.sdk import Gemma
from agent.session import Session
from main import parse


class Modes(unittest.TestCase):
    def test_default_and_model_dependencies(self):
        self.assertEqual(parse([]).mode, 'voiceagent')
        for mode in MODES:
            if mode == 'speech2text':
                continue
            model = MagicMock()
            with self.subTest(mode=mode), patch('agent.sdk.ailia_llm.dll.ailiaLLMGetContextSize'):
                Gemma.load(model, parse(['--backend', 'neuron', '--neuron-soc', 'mt8391', '--mode', mode, '--no-mtp']))
                self.assertEqual(model.open_multimodal_projector.called, mode in ('vlm', 'alm'))
                model.open_mtp_model.assert_not_called()

    def test_voice_sampling_and_projector(self):
        for args, kwargs in [([], {}), (['--voice-mode', 'agent'], {'temp': 0})]:
            cfg = parse(['--backend', 'neuron', '--neuron-soc', 'mt8391', *args])
            model = MagicMock()
            with self.subTest(args=args), patch('agent.sdk.ailia_llm.dll.ailiaLLMGetContextSize'):
                Gemma.load(model, cfg)
                Gemma.stream(model, [])
                model.generate_json.assert_called_once_with([], **kwargs)
                self.assertEqual(model.open_multimodal_projector.called, cfg.voice_mode == 'agent')

    def test_talk_streams_plain_text_and_keeps_history(self):
        from agent.dialogue import Dialogue, Phrases, TALK_PROMPT
        model = MagicMock(context=4096)
        model.prompt_token_count.return_value = 20
        model.generated_token_count.return_value = 5
        model.context_full.return_value = False
        model.stream.side_effect = [iter(['こんにちは。', '元気ですか？']), iter(['はい。'])]
        model.get_response_json.side_effect = [
            dict(role='assistant', content='こんにちは。元気ですか？'), dict(role='assistant', content='はい。')]
        lines = []
        chat = Dialogue(model, MagicMock(), MagicMock())
        for question in ('こんにちは', '聞こえる？'):
            chat.answer(question, lambda: None, Phrases(lines.append))
        self.assertEqual(lines, ['こんにちは。', '元気ですか？', 'はい。'])
        model.set_tools.assert_called_with(None)
        messages = model.stream.call_args.args[0]
        self.assertEqual(messages[0]['content'], TALK_PROMPT)
        self.assertEqual([m['role'] for m in messages], ['system', 'user', 'assistant', 'user'])
        chat.photo.assert_not_called()

    def test_voice_agent_load_order(self):
        for size, expected in [('e4b', ['llm', 'voice', 'speech']), ('e2b', ['voice', 'speech', 'llm'])]:
            cfg = parse(['--offline', '--gemma', size, '--query', 'hello', '--mute'])
            session = Session(cfg, MagicMock())
            order = []
            with self.subTest(size=size), patch('agent.session.Gemma') as gemma, \
                    patch('agent.session.Speech') as speech, patch('agent.session.Synth') as synth, \
                    patch.object(session, 'capture', return_value='hello'), patch.object(session, 'respond'):
                gemma.return_value.__enter__.return_value.load.side_effect = lambda cfg: order.append('llm')
                synth.side_effect = lambda cfg: order.append('voice') or MagicMock()
                speech.return_value.__enter__.return_value.open.side_effect = lambda *_: order.append('speech')
                session.run()
                self.assertEqual(order, expected)
                gemma.return_value.__exit__.assert_called_once()

    def test_standalone_sessions(self):
        for mode in ('speech2text', 'llm', 'vlm', 'alm', 'tooluse'):
            with self.subTest(mode=mode), patch('agent.session.Speech') as speech, \
                    patch('agent.session.Gemma') as gemma, patch('agent.session.Synth') as synth, \
                    patch('agent.session.Chat') as chat, patch.object(Session, 'read_media'):
                args = ['--mode', mode, '--headless']
                if mode == 'speech2text':
                    args += ['--input', str(Path(__file__).parents[1] / 'reference_audio_captured_by_ax.wav')]
                Session(parse(['--offline', *args]), MagicMock()).run()
                synth.assert_not_called()
                self.assertEqual(speech.called, mode == 'speech2text')
                self.assertEqual(gemma.called, mode != 'speech2text')
                self.assertEqual(chat.return_value.answer.called, mode != 'speech2text')

    def test_media_order_and_followup(self):
        for mode, kinds in [('vlm', ['image', 'text']), ('alm', ['text', 'audio'])]:
            model = MagicMock()
            model.context_full.return_value = False
            model.get_response_json.return_value = dict(role='assistant', content='OK')
            chat = Chat(model, mode, MagicMock(), b'media')
            chat.answer('first', lambda: None)
            chat.answer('again', lambda: None)
            content = chat.history[0]['content']
            self.assertEqual([p['type'] for p in content], kinds)
            self.assertEqual(base64.b64decode(next(p['data'] for p in content if 'data' in p)), b'media')
            self.assertEqual(chat.history[2]['content'], 'again')
            self.assertEqual(model.stream.call_args.args[0], chat.history[:-1])

    def test_tool_result_and_rollback(self):
        model, emit = MagicMock(), MagicMock()
        call = dict(id='a', type='function', function=dict(name=AC, arguments='{"temperature":20}'))
        model.context_full.return_value = False
        model.get_response_json.side_effect = [dict(role='assistant', tool_calls=[call]),
                                               dict(role='assistant', content='OK')]
        chat = Chat(model, 'tooluse', emit)
        chat.answer('20°C', lambda: None)
        emit.assert_any_call('temperature', 20)
        self.assertEqual(chat.history[2]['tool_call_id'], 'a')
        self.assertEqual(json.loads(chat.history[2]['content'])['temperature'], 20)
        with self.assertRaises(Cancelled):
            chat.answer('stop', MagicMock(side_effect=Cancelled))
        self.assertEqual(len(chat.history), 4)


@unittest.skipUnless(sys.platform in ('darwin', 'win32') or os.environ.get('DISPLAY'), 'requires a desktop')
class ModeWindow(unittest.TestCase):
    def test_voice_answer_scroll_and_stop(self):
        from agent.ui import Window
        w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        with patch.object(w, 'run_session'):
            w.start()
            w.worker.join()
        w.root.update()
        txt = w.transcript

        def deliver(*events):
            for event in events:
                w.events.put(event)
            w.root.after_cancel(w.tick_id)
            w.tick()
            w.root.update_idletasks()

        answer = ''.join(f'Line {i}\n' for i in range(60))
        deliver(('state', '考え中'), ('input', 'Hello'), ('answer', answer))
        self.assertEqual(txt.yview()[1], 1.0)
        txt.event_generate('<MouseWheel>', delta=120)
        w.root.update()
        self.assertLess(txt.yview()[1], 1.0)
        top = txt.index('@0,0')
        deliver(('answer', answer + 'More\n'))
        self.assertEqual(txt.index('@0,0'), top)
        txt.yview_moveto(1)
        bottom = txt.index('@0,0')
        deliver(('answer', answer + 'More\nAnd more\n'))
        self.assertEqual(txt.index('@0,0'), bottom)

        shown = txt.get('1.0', 'end-1c')
        w.click(MagicMock(x=w.canvas.winfo_width() // 2, y=w.canvas.winfo_height() - 56))
        self.assertTrue(w.session.cancel.is_set())
        deliver(('answer', 'late token'), ('answer', ''), ('state', '音声待機中'), ('ready', True))
        self.assertEqual(txt.get('1.0', 'end-1c'), shown)
        self.assertEqual(txt.index('@0,0'), bottom)
        deliver(('state', '音声認識中'), ('answer', ''), ('input', 'Next'))
        deliver(('answer', answer))
        self.assertEqual(txt.yview()[1], 1.0)
        self.assertEqual(txt.get('1.0', 'end-1c'), 'Next\n' + answer)

    def test_voice_mode_selector(self):
        from agent.ui import Window
        w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        w.root.update()
        self.assertEqual(w.voice_mode.get(), 'talk')
        self.assertTrue(w.sources['agent'].winfo_ismapped())
        w.details.invoke()
        w.root.update()
        self.assertFalse(w.widgets['camera'].winfo_ismapped())
        w.sources['agent'].invoke()
        w.root.update()
        self.assertTrue(w.widgets['camera'].winfo_ismapped())
        w.cards['speech2text'].invoke()
        w.root.update()
        self.assertFalse(w.sources['talk'].winfo_ismapped())
        self.assertEqual(w.media.get(), 'mic')
        w.cards['voiceagent'].invoke()
        w.set_language('en')
        self.assertEqual(w.source_label['text'], 'Conversation mode')
        with patch.object(w, 'run_session'):
            w.start()
            w.worker.join()
        self.assertEqual(w.cfg.voice_mode, 'agent')
        w.end()

    def test_button_colors(self):
        from tkinter import ttk
        from agent import theme
        from agent.ui import Window
        w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        style = ttk.Style(w.root)

        def check(button, bg, fg, *states):
            self.assertIsInstance(button, (ttk.Button, ttk.Radiobutton))
            for key, expected in [('background', bg), ('foreground', fg)]:
                self.assertEqual(style.lookup(button['style'], key, states), expected)

        check(w.details, theme.SURFACE, theme.TEXT)
        check(w.details, theme.HOVER, theme.TEXT, 'active')
        w.root.update()
        self.assertGreater(w.start_button.winfo_rooty(), w.details.winfo_rooty() + w.details.winfo_height())
        self.assertLess(w.start_button.winfo_width(), w.details.winfo_width())
        check(w.start_button, theme.ACCENT, theme.INK)
        check(w.start_button, theme.FIELD, theme.DISABLED, 'disabled', 'active')
        check(w.languages[w.language], theme.SELECTED, theme.ACCENT)
        card = w.cards['voiceagent']
        self.assertTrue(card.instate(['selected']))
        check(card, theme.SELECTED, theme.TEXT, 'selected')
        check(card, theme.SELECTED_HOVER, theme.TEXT, 'selected', 'pressed')
        w.cards['llm'].invoke()
        self.assertFalse(card.instate(['selected']))
        check(card, theme.SURFACE, theme.TEXT)

    def test_audio_device_selection(self):
        from agent.ui import Window
        options = {'source': {'usb.mic': 'PowerConf Mono'}, 'sink': {'usb.out': 'PowerConf Stereo'}}
        with patch('agent.ui.devices', side_effect=options.get):
            w = Window(parse(['--backend', 'cpu']))
            self.addCleanup(w.root.destroy)
            w.root.update()
            for key in options:
                self.assertTrue(w.widgets[key].winfo_ismapped())
                self.assertEqual(w.widgets[key].current(), 0)
                w.widgets[key].current(1)
            w.set_language('ja')
            w.set_language('en')
            with patch.object(w, 'run_session'):
                w.start()
                w.worker.join()
            self.assertEqual(w.cfg.source, 'usb.mic')
            self.assertEqual(w.session.player.sink, 'usb.out')
            w.end()
            self.assertEqual(w.widgets['source'].get(), 'PowerConf Mono')
            options['source'].clear()
            w.refresh_audio('source')
            self.assertEqual(w.widgets['source'].current(), 0)

    def test_each_mode_can_open_and_return(self):
        from agent.ui import Window
        w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        for mode in MODES:
            w.cards[mode].invoke()
            w.root.update()
            self.assertFalse(w.hint.winfo_ismapped())
            self.assertFalse(w.widgets['gemma'].winfo_ismapped())
            w.details.invoke()
            w.root.update()
            self.assertEqual(bool(w.widgets['voice'].winfo_ismapped()), mode == 'voiceagent')
            self.assertEqual(bool(w.widgets['whisper'].winfo_ismapped()), mode in ('voiceagent', 'speech2text'))
            self.assertEqual(bool(w.widgets['gemma'].winfo_ismapped()), mode != 'speech2text')
            with patch.object(w, 'run_session'):
                w.start()
                w.worker.join()
            self.assertEqual(w.cfg.mode, mode)
            w.root.update()
            w.end()
            self.assertIsNone(w.session)

    def test_manual_recording_and_localized_examples(self):
        from agent.ui import Window
        w = Window(parse(['--mode', 'alm', '--mic']))
        self.addCleanup(w.root.destroy)
        w.set_language('en')
        with patch.object(w, 'run_session'):
            w.start()
            w.worker.join()
        panel = w.panel
        panel.event('state', '入力準備')
        self.assertEqual(panel.entry.get(), '')
        self.assertTrue(all(b.instate(['disabled']) for b in panel.presets))
        self.assertTrue(panel.play.instate(['disabled']))
        panel.capture.invoke()
        self.assertEqual(w.session.requests.get_nowait(), ('replace', None))
        panel.event('state', '録音中')
        panel.event('levels', [.03] * 12)
        panel.event('remaining', 6.5)
        self.assertIn('6.5', panel.status['text'])
        panel.event('source', 'マイク')
        panel.event('reset', None)
        panel.event('state', '入力待ち')
        self.assertEqual(panel.capture['text'], 'Record again')
        self.assertTrue(panel.play.instate(['!disabled']))
        w.end()

    def test_camera_error_is_visible_only_when_needed(self):
        from agent.ui import Window
        w = Window(parse(['--mode', 'vlm']))
        self.addCleanup(w.root.destroy)
        w.sources['camera'].invoke()
        w.start()
        w.root.update()
        self.assertTrue(w.hint.winfo_ismapped())
        w.set_language('en')
        self.assertEqual(w.hint['text'], 'Camera access is disabled.')
        w.sources['sample'].invoke()
        w.root.update()
        self.assertFalse(w.hint.winfo_ismapped())

    def test_one_click_presets_keep_drafts_and_prevent_double_submission(self):
        from agent.ui import Window
        from tkinter import ttk
        from agent.presets import presets
        from agent import theme
        w = Window(parse([]))
        self.addCleanup(w.root.destroy)
        style = ttk.Style(w.root)
        for mode in ('llm', 'vlm', 'alm', 'tooluse'):
            for lang in ('ja', 'en'):
                w.set_language(lang)
                w.cards[mode].invoke()
                with patch.object(w, 'run_session'):
                    w.start()
                    w.worker.join()
                panel = w.panel
                panel.event('state', '入力待ち')
                self.assertTrue(panel.action.instate(['disabled']))
                panel.entry.insert(0, 'draft')
                self.assertTrue(panel.action.instate(['!disabled']))
                self.assertEqual(len(panel.presets), 4)
                for button, (caption, prompt) in zip(panel.presets, presets(mode, lang)):
                    panel.event('state', '入力待ち')
                    self.assertEqual(style.lookup(panel.action['style'], 'background'), theme.ACCENT)
                    self.assertIn(caption, button['text'])
                    button.invoke()
                    button.invoke()
                    self.assertEqual(w.session.requests.get_nowait(), prompt)
                    self.assertTrue(w.session.requests.empty())
                    self.assertEqual(panel.entry.get(), 'draft')
                    panel.event('state', '考え中')
                    self.assertEqual(style.lookup(panel.action['style'], 'background'), theme.STOP)
                w.end()
