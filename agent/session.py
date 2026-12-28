import io
from pathlib import Path
import queue
import subprocess
import threading
import time
import wave
from contextlib import closing, ExitStack

import numpy as np
from PIL import Image, ImageOps

from .download import prepare_models
from .audio import Recorder, Stream, Synth
from .playback import Playback
from .dialogue import Cancelled, Dialogue, Phrases
from .sdk import Speech, Gemma
from .modes import Chat, PROMPTS, media_path


def jpeg(source):
    image = ImageOps.exif_transpose(source).convert('RGB')
    image.thumbnail((1024, 1024))
    buf = io.BytesIO()
    image.save(buf, 'JPEG', quality=85)
    return buf.getvalue()


class Session:
    def __init__(self, cfg, emit):
        self.cfg = cfg
        self.emit = emit
        self.closed = threading.Event()
        self.cancel = threading.Event()
        self.send = threading.Event()
        self.new_chat = threading.Event()
        self.mic = None
        self.lock = threading.Lock()
        self.requests = queue.SimpleQueue()
        self.player = Playback(cfg.mute, sink=cfg.sink)

    def check(self):
        if self.closed.is_set() or self.cancel.is_set():
            raise Cancelled()

    def interrupt(self):
        with self.lock:
            self.cancel.set()
            if self.mic and not self.closed.is_set():
                # Buffer speech while an interrupted synthesis finishes.
                self.mic.resume()

    def partial(self, text):
        if self.closed.is_set() or self.cancel.is_set():
            return 1
        self.emit('input', text)
        return 0

    def photo(self):
        if not self.cfg.camera:
            raise RuntimeError('カメラが許可されていません')
        if self.cfg.camera.isdecimal():
            import cv2
            camera = cv2.VideoCapture(int(self.cfg.camera))
            try:
                ok, frame = camera.read()
                if not ok:
                    raise RuntimeError('Camera capture failed')
                self.check()
                return jpeg(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            finally:
                camera.release()
        data = subprocess.check_output([
            'gst-launch-1.0', '-q', 'v4l2src', 'device=' + self.cfg.camera,
            'num-buffers=1', '!', 'videoconvert', '!', 'jpegenc', '!', 'fdsink', 'fd=1'
        ], timeout=10)
        self.check()
        with Image.open(io.BytesIO(data)) as source:
            return jpeg(source)

    def output(self, audio, check):
        with self.lock:
            if not self.speaking:
                self.emit('state', '発話中')
                self.speaking = True
        self.player.play(audio, check, self.meter)

    def meter(self, x):
        if x.size >= 12:
            bands = x[:x.size // 12 * 12].reshape(12, -1)
            self.emit('levels', np.sqrt((bands ** 2).mean(axis=1)).tolist())

    def capture(self, query):
        self.speech.call('ResetTranscribeState')
        self.send.clear()
        if query:
            self.emit('state', 'テスト音声を合成中')
            x, rate = self.synth.query(query)
            self.check()
            step = rate // 10
            self.emit('state', '次のテスト音声を待機中')
            silence = np.zeros(step, 'f')
            for _ in range(12):
                self.check()
                self.speech.push(silence, rate)
                if self.speech.number('VadBuffered'):
                    raise RuntimeError('無音区間でVADが作動しました')
                time.sleep(.1)
            self.emit('state', 'テスト音声を再生中')
            self.player.play((x, rate), self.check, self.meter)
            self.player.drain()
            padded = np.pad(x, (0, 2 * rate))
            for pos in range(0, len(padded), step):
                self.check()
                self.speech.push(padded[pos:pos + step], rate)
                if self.speech.number('VadBuffered'):
                    break
            else:
                raise RuntimeError('Silero VADがテスト音声の終了を検出できませんでした')
        else:
            recorder = self.mic
            with self.lock:
                recorder.resume()
            try:
                for i, (_, x) in enumerate(recorder.frames(self.check)):
                    if i == 0:
                        self.emit('state', '音声待機中')
                        self.emit('ready', True)
                    self.meter(x)
                    self.speech.push(x, 16000)
                    if self.send.is_set() or self.speech.number('VadBuffered'):
                        break
            finally:
                with self.lock:
                    recorder.pause()
                    if self.cancel.is_set() and not self.new_chat.is_set():
                        recorder.resume()
        self.emit('state', '音声認識中')
        self.emit('answer', '')
        self.emit('input', '')
        return self.speech.finish(self.check)

    def respond(self, text):
        self.emit('input', text)
        self.emit('state', '考え中')
        self.speaking = False
        stream = Stream(self.synth, self.output, self.check) if self.cfg.speak else None
        failed = True
        try:
            phrases = Phrases(stream.phrases.put if stream else lambda _: None)
            self.chat.answer(text, stream.check if stream else self.check, phrases)
            failed = False
            with self.lock:
                if stream and not self.speaking:
                    self.emit('state', '音声合成中')
        finally:
            if stream:
                stream.finish(failed)
                if not failed and self.speaking:
                    self.player.drain()
            if self.mic and not failed:
                with self.lock:
                    self.mic.resume()

    def record_audio(self):
        self.send.clear()
        self.emit('state', '録音中')
        samples = []
        count = 0
        with closing(Recorder(self.cfg.source)) as recorder:
            for _, x in recorder.frames(self.check):
                self.meter(x)
                samples.append(x)
                count += len(x)
                self.emit("remaining", 15 - count / 16000)
                if count >= 16000 * 15 or self.send.is_set():
                    break
        out = io.BytesIO()
        with wave.open(out, 'wb') as wav:
            wav.setparams((1, 2, 16000, 0, 'NONE', ''))
            wav.writeframes((np.clip(np.concatenate(samples), -1, 1) * 32767).astype('<i2').tobytes())
        return out.getvalue()

    def read_media(self, path=None):
        cfg = self.cfg
        if cfg.mode == 'vlm':
            if not path and cfg.camera:
                image = self.photo()
            else:
                with Image.open(path or media_path(cfg)) as source:
                    image = jpeg(source)
            self.emit('photo', image)
            return image
        if cfg.mode == 'alm':
            if not path and cfg.mic:
                data = self.record_audio()
            else:
                data = Path(path or media_path(cfg)).read_bytes()
            with wave.open(io.BytesIO(data), 'rb') as wav:
                if wav.getsampwidth() != 2 or wav.getnchannels() not in (1, 2) or not wav.getnframes():
                    raise ValueError('16ビットPCMのモノラルまたはステレオWAVを選択してください')
            return data

    def listen(self, data):
        with wave.open(io.BytesIO(data), 'rb') as wav:
            rate = wav.getframerate()
            with closing(Playback(self.cfg.mute, sink=self.cfg.sink)) as player:
                while chunk := wav.readframes(rate):
                    pcm = np.frombuffer(chunk, '<i2').reshape(-1, wav.getnchannels())
                    player.play((pcm.mean(axis=1, dtype=np.float32) / 32768, rate), self.check, self.meter)
                player.drain()

    def transcribe_file(self, path):
        self.emit('state', '音声認識中')
        with wave.open(str(path), 'rb') as wav:
            if wav.getsampwidth() != 2 or wav.getnchannels() not in (1, 2):
                raise ValueError('16ビットPCMのモノラルまたはステレオWAVを選択してください')
            rate = wav.getframerate()
            self.speech.call('ResetTranscribeState')
            while data := wav.readframes(rate):
                self.check()
                x = np.frombuffer(data, '<i2').reshape(-1, wav.getnchannels())
                self.speech.push(x.mean(axis=1, dtype=np.float32) / 32768, rate)
            self.emit('transcript', self.speech.finish(self.check))

    def live_transcription(self):
        self.check()
        self.send.clear()
        # Kotlin reads 100 ms at 16 kHz while recognition runs on a separate thread.
        with closing(Recorder(self.cfg.source, stop=self.send, meter=self.meter, block_size=1600)) as recorder:
            self.emit('state', '録音中')
            for x in recorder.batches(self.check):
                self.speech.push(x, 16000)
                for line in self.speech.live_lines(self.check):
                    self.emit('transcript', line)
        self.emit('state', '音声認識中')
        for line in self.speech.live_lines(self.check, final=True):
            self.emit('transcript', line)
        self.emit('input', '')

    def standalone(self):
        cfg = self.cfg
        try:
            if cfg.mode == 'speech2text':
                self.emit('progress', 'Whisper ' + cfg.whisper)
                with Speech(live=not cfg.input) as self.speech:
                    self.speech.open(cfg, self.partial)
                    while not self.closed.is_set():
                        path = cfg.input
                        if not cfg.headless:
                            self.emit('state', '入力待ち')
                            request = self.requests.get()
                            if request is None:
                                return
                            if cfg.input:
                                path = request
                        if path:
                            try:
                                self.transcribe_file(path)
                            except (OSError, wave.Error, EOFError, ValueError) as exc:
                                if cfg.headless:
                                    raise
                                self.emit('input', '')
                                self.emit('warning', str(exc) or 'WAVを読み込めません')
                        else:
                            self.live_transcription()
                        if cfg.headless:
                            break
            else:
                manual = not cfg.headless and (cfg.mic or (cfg.mode == 'vlm' and cfg.camera))
                try:
                    media = None if manual else self.read_media()
                except (OSError, EOFError, wave.Error, ValueError) as exc:
                    if cfg.headless:
                        raise
                    manual, media = True, None
                    self.emit('warning', str(exc) or '入力を確認してください')
                self.check()
                self.emit('progress', 'Gemma 4 ' + cfg.gemma.upper())
                with Gemma() as model:
                    model.load(cfg)
                    self.check()
                    self.emit('progress', '')
                    chat = Chat(model, cfg.mode, self.emit, media)
                    queries = iter(cfg.query or [PROMPTS[cfg.mode]])
                    while not self.closed.is_set():
                        if cfg.headless:
                            text = next(queries, None)
                            if text is None:
                                break
                        else:
                            self.emit('state', '入力待ち' if not manual or media else '入力準備')
                            text = self.requests.get()
                            if text is None or self.closed.is_set():
                                break
                        if isinstance(text, tuple):
                            action, path = text
                            try:
                                if action == 'play':
                                    self.emit('state', '再生中')
                                    self.listen(media)
                                    self.cancel.clear()
                                    continue
                                if action == 'replace':
                                    self.emit('state', '準備中')
                                    media = self.read_media(path)
                                    self.emit('source', Path(path).name if path else cfg.camera or 'マイク')
                                chat = Chat(model, cfg.mode, self.emit, media)
                                self.emit('reset', None)
                            except Cancelled:
                                self.cancel.clear()
                            except (OSError, EOFError, wave.Error, ValueError, RuntimeError,
                                    subprocess.SubprocessError) as exc:
                                self.emit('warning', str(exc) or '入力を確認してください')
                            continue
                        self.emit('question', text)
                        self.emit('state', '考え中')
                        try:
                            chat.answer(text, self.check)
                        except Cancelled:
                            if self.closed.is_set():
                                return
                            self.cancel.clear()
                            self.emit('state', '中止しました')
                        self.cancel.clear()
                        self.emit('turn_done', True)
            self.emit('state', 'テスト完了')
        except Cancelled:
            if not self.closed.is_set():
                raise

    def load_gemma(self, stack):
        self.check()
        self.emit('progress', 'Gemma 4 ' + self.cfg.gemma.upper())
        model = stack.enter_context(Gemma())
        model.load(self.cfg)
        return model

    def run(self):
        self.emit('state', '準備中')
        with ExitStack() as stack:
            if self.cfg.mode == 'voiceagent':
                if not self.cfg.query:
                    self.mic = stack.enter_context(closing(Recorder(self.cfg.source, paused=True)))
                stack.callback(self.player.close)
                if self.cfg.speak or self.cfg.query:
                    self.player.open(32000)  # GPT-SoVITS V2 Pro
            if not self.cfg.offline:
                prepare_models(self.cfg, lambda message: self.emit('progress', message), self.check)
            if self.cfg.mode != 'voiceagent':
                return self.standalone()
            # Map E4B's large shared weights before smaller models fragment the NPU address space.
            model = self.load_gemma(stack) if self.cfg.gemma == 'e4b' else None
            self.check()
            if self.cfg.speak or self.cfg.query:
                self.emit('progress', 'GPT-SoVITS V2 Pro')
                self.synth = stack.enter_context(closing(Synth(self.cfg)))
            self.check()
            self.emit('progress', 'Whisper ' + self.cfg.whisper)
            self.speech = stack.enter_context(Speech())
            self.speech.open(self.cfg, self.partial)
            self.check()
            if model is None:
                model = self.load_gemma(stack)
            self.chat = Dialogue(model, self.emit, self.photo, mode=self.cfg.voice_mode)
            self.emit('progress', '')
            queries = iter(self.cfg.query or [])
            while not self.closed.is_set():
                query = next(queries, None)
                if self.cfg.query and query is None:
                    self.emit('state', 'テスト完了')
                    return
                try:
                    if self.new_chat.is_set():
                        self.chat = Dialogue(model, self.emit, self.photo, mode=self.cfg.voice_mode)
                        self.new_chat.clear()
                        self.emit('reset', None)
                    text = self.capture(query)
                    self.check()
                    if text:
                        self.respond(text)
                    elif query:
                        raise RuntimeError('テスト音声を認識できませんでした')
                except Exception as exc:
                    if not (isinstance(exc, Cancelled) or self.closed.is_set() or self.cancel.is_set()):
                        raise
                    self.player.flush()
                    if query:
                        self.emit('state', 'テスト完了')
                        return
                finally:
                    self.cancel.clear()
