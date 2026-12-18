"""PulseAudio/PipeWire PCM and interruptible streamed synthesis."""
import os
import queue
import select
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .dialogue import Cancelled
from .sdk import Voice


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def microphone(source, check):
    cmd = ['parec', '--raw', '--format=float32le', '--channels=1', '--rate=16000', '--latency-msec=50']
    if source:
        cmd.append('--device=' + source)
    else:
        devices = subprocess.check_output(['pactl', 'list', 'short', 'sources'], text=True)
        if not any('.monitor' not in row for row in devices.splitlines()):
            raise RuntimeError('マイクがありません。USBマイクを接続するかテスト入力を選んでください。')
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            data = b''
            while True:
                check()
                if not select.select([proc.stdout], [], [], .05)[0]:
                    continue
                chunk = proc.stdout.read(3200)
                if not chunk:
                    raise RuntimeError('マイク入力が停止しました')
                data += chunk
                n = len(data) // 4 * 4
                if n:
                    yield np.frombuffer(data[:n], '<f4')
                    data = data[n:]
        finally:
            stop(proc)


class Recorder:
    def __init__(self, source, ready_at):
        self.stop = threading.Event()
        self.queue = queue.SimpleQueue()
        self.thread = threading.Thread(target=self.record, args=(source, ready_at), name='Microphone')
        self.thread.start()

    def record(self, source, ready_at):
        def check():
            if self.stop.is_set():
                raise Cancelled()
        try:
            for x in microphone(source, check):
                now = time.monotonic()
                if now >= ready_at:
                    self.queue.put((now, x))
        except Exception as exc:
            self.queue.put(exc)

    def frames(self, check):
        while True:
            check()
            try:
                item = self.queue.get(timeout=.05)
            except queue.Empty:
                continue
            if isinstance(item, Exception):
                raise item
            yield item

    def close(self):
        self.stop.set()
        self.thread.join()


def play(audio, check, meter, muted):
    samples, rate = audio
    if muted:
        return
    cmd = ['pacat', '--playback', '--raw', '--format=float32le', '--channels=1',
           f'--rate={rate}', '--latency-msec=50']
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, bufsize=0) as proc:
        try:
            start = time.monotonic()
            written = 0
            data = memoryview(np.asarray(samples, '<f4')).cast('B')
            while proc.poll() is None:
                check()
                elapsed = time.monotonic() - start
                pos = max(0, int((elapsed - .05) * rate))
                meter(samples[pos:pos + rate // 40])
                if written == len(data) or written > (elapsed + .08) * rate * 4:
                    time.sleep(.015)
                elif select.select([], [proc.stdin], [], .03)[1]:
                    written += os.write(proc.stdin.fileno(), data[written:written + 2048])
                    if written == len(data):
                        proc.stdin.close()
            if proc.returncode or written < len(data):
                raise RuntimeError('音声を再生できません')
        finally:
            stop(proc)


class Synth:
    """The native model stays on the same worker from construction to release."""
    def __init__(self, cfg):
        self.worker = ThreadPoolExecutor(1, thread_name_prefix='GPT-SoVITS')
        self.voice = None
        try:
            self.worker.submit(self._open, cfg).result()
        except BaseException:
            self.close()
            raise

    def _open(self, cfg):
        self.voice = Voice()
        self.voice.open(cfg)

    def query(self, text):
        return self.worker.submit(self.voice.synthesize_query, text).result()

    def close(self):
        try:
            if self.voice:
                self.worker.submit(self.voice.close).result()
        finally:
            self.worker.shutdown()


class Stream:
    """Unbounded text input so generation never blocks on the two-clip PCM queue."""
    def __init__(self, synth, playback, check):
        self.synth = synth
        self.playback = playback
        self.active = check
        self.phrases = queue.Queue()
        self.pcm = queue.Queue(2)
        self.abort = threading.Event()
        self.error = None
        self.player = threading.Thread(target=self.guard, args=(self.listen,), name='Playback')
        self.player.start()
        self.future = synth.worker.submit(self.guard, self.process)

    def check(self):
        if self.error:
            raise self.error
        self.active()
        if self.abort.is_set():
            raise Cancelled()

    def guard(self, task):
        try:
            task()
        except Cancelled:
            self.abort.set()
        except Exception as exc:
            self.error = exc
            self.abort.set()

    def get(self, channel):
        while True:
            self.check()
            try:
                return channel.get(timeout=.05)
            except queue.Empty:
                pass

    def process(self):
        while True:
            text = self.get(self.phrases)
            self.check()
            clip = None if text is None else self.synth.voice.synthesize(text)
            while True:
                self.check()
                try:
                    self.pcm.put(clip, timeout=.05)
                    break
                except queue.Full:
                    pass
            if clip is None:
                return

    def listen(self):
        while (clip := self.get(self.pcm)) is not None:
            self.check()
            self.playback(clip, self.check)

    def finish(self, failed):
        if failed:
            self.abort.set()
        self.phrases.put(None)
        self.future.result()
        self.player.join()
        if not failed:
            self.check()
