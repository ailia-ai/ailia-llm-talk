import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from agent.audio import Recorder
from agent.sdk import Speech, ailia_speech
from agent.session import Session
from main import parse


class LiveTest(unittest.TestCase):
    def test_live_flags_and_finalization(self):
        with patch('agent.sdk.ailia_speech.AiliaSpeechModel') as model:
            with Speech(live=True) as speech:
                self.assertEqual(model.call_args.kwargs['flags'], ailia_speech.AILIA_SPEECH_FLAG_LIVE)
                speech.call = Mock()
                speech.number = Mock(side_effect=[1, 0, 0, 1])
                line = SimpleNamespace(text='日本語'.encode(), time_stamp_begin=2.4, time_stamp_end=65.1)
                speech.transcribe = Mock(side_effect=[[line], []])
                self.assertEqual(list(speech.live_lines(Mock())), ['[00:02 - 01:05] 日本語'])
                speech.call.assert_not_called()
                self.assertEqual(list(speech.live_lines(Mock(), final=True)), [])
                self.assertEqual([c.args[0] for c in speech.number.call_args_list],
                                 ['Buffered', 'Buffered', 'Complete', 'Complete'])
                self.assertEqual([c.args[0] for c in speech.call.call_args_list],
                                 ['FinalizeInputData', 'ResetTranscribeState'])
            with Speech():
                self.assertEqual(model.call_args.kwargs['flags'], ailia_speech.AILIA_SPEECH_FLAG_NONE)

    def test_inference_backlog_is_one_batch(self):
        audio = np.arange(24053, dtype='f')
        with patch('agent.audio.microphone', return_value=iter(())):
            recorder = Recorder(None)
            recorder.thread.join()
        recorder.queue.put((0, audio[:1600]))
        batches = recorder.batches(lambda: None)
        np.testing.assert_array_equal(next(batches), audio[:1600])
        # Simulate over a second of microphone audio arriving during inference.
        for pos in range(1600, len(audio), 800):
            recorder.queue.put((0, audio[pos:pos + 800]))
        np.testing.assert_array_equal(next(batches), audio[1600:])
        recorder.queue.put((0, audio[:17]))
        np.testing.assert_array_equal(next(batches), audio[:17])
        self.assertIsNone(next(batches, None))

    def test_stop_drains_queue_and_restart_keeps_model(self):
        events = []
        session = Session(parse(['--offline', '--mode', 'speech2text']), lambda *e: events.append(e))
        for item in ('start', 'start', None):
            session.requests.put(item)
        samples = np.arange(2371, dtype='f')

        def mic(source, check):
            self.assertFalse(session.send.is_set())
            yield samples[:800]
            yield samples[800:1600]
            yield samples[1600:]
            session.send.set()
            check()

        def lines(check, final=False):
            return ['end'] if final else ['live']

        with patch('agent.session.Speech') as speech, patch('agent.audio.microphone', side_effect=mic) as source:
            model = speech.return_value.__enter__.return_value
            model.live_lines.side_effect = lines
            session.run()
        speech.assert_called_once_with(live=True)
        model.open.assert_called_once()
        self.assertEqual(source.call_count, 2)
        chunks = [c.args[0] for c in model.push.call_args_list]
        np.testing.assert_array_equal(np.concatenate(chunks), np.tile(samples, 2))
        self.assertTrue(all(c.args[1] == 16000 for c in model.push.call_args_list))
        self.assertEqual([v for k, v in events if k == 'transcript'].count('end'), 2)
        self.assertLess(events.index(('transcript', 'live')), events.index(('transcript', 'end')))

    @unittest.skipUnless(sys.platform in ('darwin', 'win32') or os.environ.get('DISPLAY'), 'requires a desktop')
    def test_start_stop_and_intermediate_line(self):
        from agent.ui import Window
        w = Window(parse(['--mode', 'speech2text', '--offline']))
        self.addCleanup(w.root.destroy)
        with patch.object(w, 'run_session'):
            w.start()
            w.worker.join()
        panel = w.panel
        panel.event('progress', 'Whisper medium')
        w.state = '入力待ち'
        panel.event('state', w.state)
        self.assertEqual(panel.action['text'], '開始')
        panel.action.invoke()
        self.assertEqual(w.session.requests.get_nowait(), 'start')
        w.state = '録音中'
        panel.event('state', w.state)
        self.assertEqual(panel.action['text'], '停止')
        self.assertEqual(panel.progress['text'], 'Whisper medium')
        panel.event('input', 'こん')
        panel.event('input', 'こんにちは')
        self.assertEqual(panel.log.get('1.0', 'end-1c'), 'こんにちは…')
        panel.event('transcript', '[00:00 - 00:02] こんにちは')
        panel.event('input', '次')
        self.assertEqual(panel.log.get('1.0', 'end-1c'), '[00:00 - 00:02] こんにちは\n次…')
        panel.action.invoke()
        self.assertTrue(w.session.send.is_set())
        panel.event('input', '')
        self.assertEqual(panel.log.get('1.0', 'end-1c'), '[00:00 - 00:02] こんにちは\n')
        w.end()

    @unittest.skipUnless(sys.platform in ('darwin', 'win32') or os.environ.get('DISPLAY'), 'requires a desktop')
    def test_sample_and_file_wait_for_start_and_replace_partial(self):
        from agent.ui import Window
        w = Window(parse(['--mode', 'speech2text', '--offline']))
        self.addCleanup(w.root.destroy)
        w.media.set('sample')
        with patch.object(w, 'run_session'):
            w.start()
            w.worker.join()
        panel = w.panel
        panel.event('progress', 'Whisper medium')
        for path in (w.cfg.input, '/tmp/second.wav'):
            w.state = '入力待ち'
            panel.event('state', w.state)
            if path != w.cfg.input:
                with patch('agent.panel.filedialog.askopenfilename', return_value=path):
                    panel.choose()
                self.assertEqual(panel.info['text'], 'second.wav')
            self.assertTrue(w.session.requests.empty())
            self.assertEqual(panel.action['text'], '開始')
            panel.action.invoke()
            self.assertEqual(w.session.requests.get_nowait(), path)
            panel.event('state', '音声認識中')
            self.assertTrue(panel.action.instate(['disabled']))
            self.assertEqual(panel.progress['text'], 'Whisper medium')
            panel.event('input', '途中')
            panel.event('input', '変更' * 30)
            self.assertTrue(panel.log.get('1.0', 'end-1c').endswith('変更' * 30 + '…'))
            panel.event('transcript', '確定')
        self.assertEqual(panel.log.get('1.0', 'end-1c'), '確定\n確定\n')
        w.end()
