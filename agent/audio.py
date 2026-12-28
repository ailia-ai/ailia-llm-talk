"""Microphone capture and interruptible streamed synthesis."""
import queue
import select
import sys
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
    if sys.platform != 'linux':
        import sounddevice as sd
        device = int(source) if source and source.isdecimal() else source
        with sd.InputStream(device=device, samplerate=16000, channels=1, dtype='float32') as stream:
            while True:
                check()
                samples, _ = stream.read(800)
                yield samples[:, 0].copy()
    cmd = ['parec', '--raw', '--format=float32le', '--channels=1', '--rate=16000', '--latency-msec=50']
    if source:
        cmd.append('--device=' + source)
    else:
        devices = subprocess.check_output(['pactl', 'list', 'short', 'sources'], text=True)
        if not any('.monitor' not in row for row in devices.splitlines()):
            raise RuntimeError('マイクがありません。USBマイクを接続するかテスト入力を選んでください。')
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            # Neuron can leave the microphone pipe above select()'s FD_SETSIZE.
            poller = select.poll()
            poller.register(proc.stdout, select.POLLIN)
            data = b''
            while True:
                check()
                if not poller.poll(50):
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
    def __init__(self, source, *, paused=False, stop=None, meter=None, block_size=0):
        self.block_size = block_size
        self.meter = meter
        self.stop = stop if stop is not None else threading.Event()
        self.queue = None if paused else queue.SimpleQueue()
        self.error = None
        self.thread = threading.Thread(target=self.record, args=(source,), name='Microphone')
        self.thread.start()

    def pause(self):
        # Detach the old queue so even an in-flight write stays in the old turn.
        self.queue = None

    def resume(self):
        if self.queue is None:
            self.queue = queue.SimpleQueue()

    def record(self, source):
        def check():
            if self.stop.is_set():
                raise Cancelled()
        def enqueue(x):
            target = self.queue
            if target is not None:
                if self.meter:
                    self.meter(x)
                target.put((time.monotonic(), x))

        pending = []
        size = 0
        try:
            for x in microphone(source, check):
                if not self.block_size:
                    enqueue(x)
                    continue
                while x.size:
                    count = min(self.block_size - size, x.size)
                    pending.append(x[:count])
                    size += count
                    x = x[count:]
                    if size == self.block_size:
                        enqueue(np.concatenate(pending))
                        pending.clear()
                        size = 0
        except Cancelled:
            pass
        except Exception as exc:
            self.error = exc
        finally:
            if pending:
                enqueue(np.concatenate(pending))

    def frames(self, check):
        while True:
            check()
            try:
                item = self.queue.get(timeout=.05)
            except queue.Empty:
                if not self.thread.is_alive() and self.queue.empty():
                    if self.error is not None:
                        raise self.error
                    return
                continue
            yield item

    def batches(self, check):
        # One consumer, like Kotlin's MicAudioBuffer.take(): snapshot the entire backlog.
        for _, first in self.frames(check):
            count = self.queue.qsize()
            if count:
                rest = [self.queue.get_nowait()[1] for _ in range(count)]
                yield np.concatenate([first, *rest])
            else:
                yield first

    def close(self):
        self.stop.set()
        self.thread.join()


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
        self.voice.load(cfg)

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
        self.playback_done = threading.Event()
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
        try:
            while (clip := self.get(self.pcm)) is not None:
                self.check()
                self.playback(clip, self.check)
        finally:
            self.playback_done.set()

    def finish(self, failed):
        if failed:
            self.abort.set()
        self.phrases.put(None)
        try:
            self.future.result()
            self.playback_done.wait()
        finally:
            # Ctrl+C can interrupt a join while the worker is inside pa_simple_write.
            # Never let session cleanup free its stream until the writer has left.
            if not self.playback_done.is_set():
                self.abort.set()
                self.playback_done.wait()
            self.player.join()
        if not failed:
            self.check()
