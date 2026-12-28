"""Exercise the GUI/worker protocol without requiring a display or model files."""
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from agent.session import Session
from main import parse


class Interaction(unittest.TestCase):
    def test_media_failure_reset_and_replacement(self):
        emit = MagicMock()
        session = Session(parse(['--offline', '--mode', 'vlm']), emit)
        for request in ('first', ('replace', 'bad'), 'follow-up', ('replace', 'new'),
                        'second', ('reset', None), 'third', None):
            session.requests.put(request)
        with patch('agent.session.Gemma') as gemma, patch('agent.session.Chat') as chat, \
                patch.object(session, 'read_media', side_effect=[b'old', OSError('bad file'), b'new']):
            chat.side_effect = [MagicMock() for _ in range(3)]
            session.run()
        gemma.return_value.__enter__.return_value.load.assert_called_once()
        self.assertEqual([call.args[-1] for call in chat.call_args_list], [b'old', b'new', b'new'])
        emit.assert_any_call('warning', 'bad file')
        self.assertEqual(sum(c.args[0] == 'reset' for c in emit.call_args_list), 2)

    def test_manual_input_waits_for_explicit_request(self):
        for args in (['--mode', 'alm', '--mic'], ['--mode', 'vlm', '--camera', '/dev/video0']):
            events = []
            session = Session(parse(['--offline', *args]), lambda k, v: events.append((k, v)))
            session.requests.put(('replace', None))
            session.requests.put(None)
            with patch('agent.session.Gemma'), patch.object(session, 'read_media', return_value=b'data') as read:
                session.run()
            read.assert_called_once_with(None)
            states = [value for key, value in events if key == 'state']
            self.assertLess(states.index('入力準備'), states.index('入力待ち'))

    def test_speech_model_visible_while_waiting_for_start(self):
        for args in ([], ['--input', 'demo.wav'], ['--input', 'custom.wav']):
            with self.subTest(args=args), patch('agent.session.Speech'):
                events = []
                cfg = parse(['--mode', 'speech2text', '--offline', '--whisper', 'large-v3-turbo', *args])
                session = Session(cfg, lambda *event: events.append(event))
                session.requests.put(None)
                session.run()
                self.assertIn(('state', '入力待ち'), events)
                self.assertNotIn(('state', '音声認識中'), events)
                self.assertEqual([v for k, v in events if k == 'progress'], ['Whisper large-v3-turbo'])

    def test_transcribe_again_without_reopening_whisper(self):
        path = str(Path(__file__).parents[1] / 'reference_audio_captured_by_ax.wav')
        session = Session(parse(['--offline', '--mode', 'speech2text', '--input', path]), MagicMock())
        session.requests.put(path)
        session.requests.put(path)
        session.requests.put(None)
        with patch('agent.session.Speech') as speech:
            session.run()
        handle = speech.return_value.__enter__.return_value
        handle.open.assert_called_once()
        self.assertEqual(handle.finish.call_count, 2)
        self.assertEqual([c.args for c in handle.call.call_args_list], [('ResetTranscribeState',)] * 2)
