import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from agent.audio import Stream
from agent.dialogue import (Cancelled, Dialogue, Phrases, PROMPT, QUOTE,
                            SPEAK, preview)
from agent.sdk import Voice, package, reading, switching
from main import parse


class FakeGemma:
    context = 4096

    def __init__(self):
        self.responses = iter([('set_air_conditioner_temperature', {'temperature': 20}),
                               ('speak', {'text': '変更しました。'}), ('speak', {'text': 'はい。'})])
        self.prompts = []

    def set_tools(self, tools):
        pass

    def set_thinking(self, enabled):
        pass

    def stream(self, messages):
        self.prompts.append(messages)
        return iter(())

    def context_full(self):
        return False

    def get_response_json(self):
        name, args = next(self.responses)
        return dict(role='assistant', content='', tool_calls=[
            dict(id='call_0', type='function', function=dict(name=name, arguments=json.dumps(args)))])


class Tests(unittest.TestCase):
    def test_names(self):
        for backend, soc in [('qnn', 'sm7635'), ('neuron', 'mt8391')]:
            cfg = parse(['--backend', backend, '--' + backend + '-soc', soc])
            self.assertTrue(cfg.mtp)
            self.assertEqual(package(cfg, 'speech').name, f'whisper-medium-{soc}-int16.{backend}')
            self.assertEqual(package(cfg, 'llm', 'mtp').name, f'gemma4-e2b-{soc}-int16-mtp.{backend}')
            self.assertEqual(package(cfg, 'voice').name, f'gpt_sovits_v2_pro_{soc}_int16.{backend}')
            calls = []
            for product in ('llm', 'voice', 'speech'):
                switching(SimpleNamespace(set_qnn_graph_switching=calls.append), cfg, product)
            self.assertEqual(calls, [True] * (3 if backend == 'qnn' else 0))
            cfg = parse(['--backend', backend, '--gemma', 'e4b'])
            self.assertTrue(cfg.mtp)
            self.assertFalse(parse(['--backend', backend, '--gemma', 'e4b', '--no-mtp']).mtp)
            self.assertEqual(cfg.speak, backend == 'neuron')

    def test_query_sampling_is_scoped(self):
        changes = []
        def fail(text):
            self.assertEqual(text, '一足す一はいくつですか。')
            raise RuntimeError('TTS failed')
        voice = SimpleNamespace(set_sampling_parameters=lambda *args: changes.append(args), synthesize=fail)
        with self.assertRaisesRegex(RuntimeError, 'TTS failed'):
            Voice.synthesize_query(voice, '一足す一はいくつですか。')
        self.assertEqual(changes, [(1, 1, 1, 1.35), ()])

    def test_stream(self):
        raw = '  <|tool_call>call:take_photo{}<tool_call|>' + SPEAK + '今日は25.5度です。' + QUOTE
        raw += '}<tool_call|>' + SPEAK + '「はい！」次です' + QUOTE + '}<tool_call|>'
        audio = []
        q = Phrases(audio.append)
        for i in range(len(raw)+1):
            text = preview(raw[:i])
            self.assertNotIn('<', text)
            q.update(text)
        q.update(preview(raw), True)
        self.assertEqual(audio, ['今日は25.5度です。', '「はい！」', '次です'])
        self.assertEqual(reading('Google DeepMindです'), ('グーグルディープマインドです', 2))
        self.assertEqual(reading('Hello!'), ('Hello!', 1))
        self.assertEqual(reading('123'), ('123', 2))

    def test_history(self):
        m = FakeGemma()
        events = []
        d = Dialogue(m, lambda *a: events.append(a), None, mode='agent')
        d.answer('20度にして', lambda: None, Phrases(lambda s: None))
        self.assertIn(('temperature', 20), events)
        self.assertEqual(m.prompts[0][0]['content'], PROMPT)
        self.assertEqual(m.prompts[1][-1]['role'], 'tool')
        d.answer('できた？', lambda: None, Phrases(lambda s: None))
        self.assertEqual([t['role'] for t in m.prompts[2]],
                         ['system','user','assistant','tool','assistant','tool','user'])

    def test_cancel_rolls_back(self):
        d = Dialogue(FakeGemma(), lambda *_: None, None)
        def stop():
            raise Cancelled()
        with self.assertRaises(Cancelled):
            d.answer('test', stop, Phrases(print))
        self.assertFalse(d.history)

    def test_stream_workers(self):
        main = threading.get_ident()
        spoken = []
        ready = threading.Event()
        with ThreadPoolExecutor(1) as worker:
            def say(text):
                return text, threading.get_ident()

            def play(clip, check):
                check()
                spoken.append((*clip, threading.get_ident()))
                ready.set()

            s = Stream(SimpleNamespace(worker=worker, voice=SimpleNamespace(synthesize=say)), play, lambda: None)
            try:
                for text in 'abcd':
                    s.phrases.put(text)
                self.assertTrue(ready.wait(2))  # no generation-end signal needed
            finally:
                s.finish(False)
            self.assertEqual([x[0] for x in spoken], list('abcd'))
            self.assertTrue(all(len({main, a, b}) == 3 for _, a, b in spoken))

    def test_cancel_with_full_pcm_queue(self):
        started = threading.Event()
        def play(clip, check):
            started.set()
            while True:
                check()
                time.sleep(.01)
        with ThreadPoolExecutor(1) as worker:
            s = Stream(SimpleNamespace(worker=worker, voice=SimpleNamespace(synthesize=str)), play, lambda: None)
            for i in range(20):
                s.phrases.put(i)
            self.assertTrue(started.wait(2))
            s.finish(True)
            self.assertFalse(s.player.is_alive())
            self.assertTrue(s.future.done())

    def test_failed_synthesis(self):
        def fail(_):
            raise RuntimeError('TTS failed')
        with ThreadPoolExecutor(1) as worker:
            s = Stream(SimpleNamespace(worker=worker, voice=SimpleNamespace(synthesize=fail)), None, lambda: None)
            s.phrases.put('x')
            with self.assertRaisesRegex(RuntimeError, 'TTS failed'):
                s.finish(False)
            self.assertFalse(s.player.is_alive())

    def test_camera_result_is_bounded_to_turn(self):
        m = FakeGemma()
        m.responses = iter([('take_photo', {}), ('speak', {'text': '写真です。'})])
        d = Dialogue(m, lambda *_: None, lambda: b'photo', mode='agent')
        d.answer('撮影して', lambda: None, Phrases(lambda _: None))
        self.assertEqual(m.prompts[1][-2]['role'], 'tool')
        self.assertEqual(m.prompts[1][-1]['content'][-1], {'type': 'image', 'data': 'cGhvdG8='})

    def test_recorder_stops_after_interruption(self):
        from unittest.mock import patch
        from agent.audio import Recorder
        import numpy as np

        stopped = threading.Event()

        def capture(source, check):
            try:
                while True:
                    check()
                    yield np.zeros(800, dtype='f')
                    time.sleep(.01)
            finally:
                stopped.set()

        with patch('agent.audio.microphone', capture):
            recorder = Recorder(None)
            try:
                timestamp, samples = next(recorder.frames(lambda: None))
                self.assertEqual(samples.size, 800)
                self.assertGreater(timestamp, 0)
            finally:
                recorder.close()
            self.assertTrue(stopped.is_set())
