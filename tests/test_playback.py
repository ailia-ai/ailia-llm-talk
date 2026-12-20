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
