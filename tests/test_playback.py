import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from agent.audio import Stream
from agent.playback import Playback


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        self.lib = Mock()
        self.lib.pa_simple_new.side_effect = [10, 11]
        self.lib.pa_simple_write.return_value = 0
        self.lib.pa_simple_drain.return_value = 0
        self.lib.pa_simple_flush.return_value = 0
        load = patch('agent.playback.pulse', return_value=self.lib)
        self.load = load.start()
        self.addCleanup(load.stop)
        self.player = Playback(False, portable=False)
        self.addCleanup(self.player.close)

    def play(self, rate=32000):
        self.player.play((np.zeros(650, 'f'), rate), lambda: None, lambda x: None)

    def test_reuse_across_phrases_and_turns(self):
        self.play()
        self.play()
        self.lib.pa_simple_drain.assert_not_called()
        self.player.drain()
        self.play()
        self.lib.pa_simple_new.assert_called_once()
        self.lib.pa_simple_drain.assert_called_once()
        sizes = [c.args[2] for c in self.lib.pa_simple_write.call_args_list]
        self.assertEqual(sizes, [640 * 4, 10 * 4] * 3)
        self.player.close()
        self.player.close()
        self.lib.pa_simple_free.assert_called_once_with(10)

    def test_flush_keeps_preopened_stream(self):
        self.player.open(32000)
        self.lib.pa_simple_new.assert_called_once()
        self.play()
        self.player.flush()
        self.lib.pa_simple_flush.assert_called_once()
        self.play()
        self.lib.pa_simple_new.assert_called_once()
        self.lib.pa_simple_free.assert_not_called()

    def test_selected_sink(self):
        self.player.sink = 'usb.out'
        self.play()
        self.assertEqual(self.lib.pa_simple_new.call_args.args[3], b'usb.out')

    def test_rate_change_drains_and_reopens(self):
        self.play()
        self.play(24000)
        self.lib.pa_simple_drain.assert_called_once()
        self.lib.pa_simple_free.assert_called_once_with(10)
        self.assertEqual(self.player.stream, 11)

    def test_mute_never_loads_pulse(self):
        self.player.muted = True
        self.play()
        self.player.drain()
        self.load.assert_not_called()

    def test_failed_write_discards_stream(self):
        self.lib.pa_simple_write.return_value = -1
        with self.assertRaisesRegex(RuntimeError, 'write'):
            self.play()
        self.player.close()
        self.lib.pa_simple_drain.assert_not_called()
        self.lib.pa_simple_free.assert_called_once_with(10)

    def test_interrupt_during_finish_waits_for_writer(self):
        writing = threading.Event()
        left = threading.Event()

        def output(clip, check):
            writing.set()
            try:
                while not stream.abort.wait(.01):
                    check()
            finally:
                left.set()

        with ThreadPoolExecutor(1) as worker:
            synth = SimpleNamespace(worker=worker, voice=SimpleNamespace(synthesize=str))
            stream = Stream(synth, output, lambda: None)
            stream.phrases.put('first')
            self.assertTrue(writing.wait(2))
            with patch.object(stream.future, 'result', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    stream.finish(False)
            self.assertTrue(left.is_set())
            self.assertFalse(stream.player.is_alive())


class TurnBoundaryTest(unittest.TestCase):
    def test_first_frame_after_drain(self):
        from agent.session import Session
        from main import parse

        session = Session(parse(['--backend', 'cpu']), Mock())
        session.player = Mock()
        session.chat = Mock()
        session.speech = Mock()
        session.speech.number.return_value = True
        playback_frame = threading.Event()
        resume = threading.Event()
        first = np.arange(800, dtype='f')

        def mic(source, check):
            yield -first
            playback_frame.set()
            while not resume.wait(.01):
                check()
            yield first
            while True:
                check()
                yield np.zeros_like(first)
                threading.Event().wait(.01)

        def play(*args):
            session.output((first, 16000), session.check)

        def drain():
            self.assertTrue(playback_frame.wait(2))
            self.assertIsNone(session.mic.queue)

        session.player.drain.side_effect = drain
        session.chat.answer.side_effect = play
        session.synth = Mock()
        with patch('agent.audio.microphone', side_effect=mic) as opened, patch('agent.session.Stream'):
            from agent.audio import Recorder
            session.mic = Recorder(None, paused=True)
            self.addCleanup(session.mic.close)
            session.respond('test')
            self.assertIsNotNone(session.mic.queue)
            resume.set()
            session.capture(None)
            opened.assert_called_once()
            session.speech.push.assert_called_once_with(first, 16000)

    def test_devices_span_model_loading_and_two_turns(self):
        from agent.session import Session
        from main import parse

        session = Session(parse(['--backend', 'cpu', '--offline']), Mock())
        session.player = Mock()
        first, second = np.ones(800, 'f'), np.zeros(800, 'f')

        def load(cfg):
            session.player.open.assert_called_once_with(32000)
            self.assertIs(session.mic, recorder.return_value)

        def answer(text):
            if text == 'first':
                session.interrupt()
                session.check()
            session.closed.set()

        with patch('agent.session.Recorder') as recorder, patch('agent.session.Gemma') as model, \
                patch('agent.session.Synth'), patch('agent.session.Speech') as speech:
            model.return_value.__enter__.return_value.load.side_effect = load
            mic = recorder.return_value
            mic.frames.side_effect = [iter([(0, first)]), iter([(1, second)])]
            api = speech.return_value.__enter__.return_value
            api.number.return_value = True
            api.finish.side_effect = ['first', 'second']
            session.respond = answer
            session.run()
            recorder.assert_called_once_with(session.cfg.source, paused=True)
            self.assertEqual(mic.pause.call_count, 2)
            self.assertEqual(api.push.call_count, 2)
            session.player.flush.assert_called_once()
            session.player.close.assert_called_once()
            mic.close.assert_called_once()

    def test_loading_failure_releases_devices(self):
        from agent.session import Session
        from main import parse

        session = Session(parse(['--backend', 'cpu']), Mock())
        session.player = Mock()
        with patch('agent.session.Recorder') as recorder, \
                patch('agent.session.prepare_models', side_effect=RuntimeError('download')):
            with self.assertRaisesRegex(RuntimeError, 'download'):
                session.run()
            recorder.return_value.close.assert_called_once()
            session.player.close.assert_called_once()
