"""One playback stream per session, shared by successive turns."""
import ctypes as C
import sys

import numpy as np


class SampleSpec(C.Structure):
    _fields_ = [('format', C.c_int), ('rate', C.c_uint32), ('channels', C.c_uint8)]


class BufferAttr(C.Structure):
    _fields_ = [(name, C.c_uint32) for name in
                ('maxlength', 'tlength', 'prebuf', 'minreq', 'fragsize')]


def pulse():
    lib = C.CDLL('libpulse-simple.so.0')
    ptr, string, error = C.c_void_p, C.c_char_p, C.POINTER(C.c_int)
    lib.pa_simple_new.argtypes = [string, string, C.c_int, string, string,
                                   C.POINTER(SampleSpec), ptr, C.POINTER(BufferAttr), error]
    lib.pa_simple_new.restype = ptr
    lib.pa_simple_free.argtypes = [ptr]
    lib.pa_simple_free.restype = None
    lib.pa_simple_write.argtypes = [ptr, ptr, C.c_size_t, error]
    lib.pa_simple_drain.argtypes = [ptr, error]
    lib.pa_simple_flush.argtypes = [ptr, error]
    return lib


class Playback:
    """Only one writer at a time. Join the playback worker before ending a turn."""
    def __init__(self, muted, *, sink=None, portable=None):
        self.portable = sys.platform != "linux" if portable is None else portable
        self.muted = muted
        self.sink = sink
        self.lib = None
        self.stream = None
        self.rate = None

    def open(self, rate):
        if self.muted:
            return
        if self.stream:
            if self.rate == rate:
                return
            self.drain()
            self.close()
        if self.portable:
            import sounddevice as sd
            device = int(self.sink) if self.sink and self.sink.isdecimal() else self.sink
            self.stream = sd.OutputStream(device=device, samplerate=rate, channels=1, dtype='float32')
            self.rate = rate
            return
        if self.lib is None:
            self.lib = pulse()
        # PA_SAMPLE_FLOAT32LE, mono. Request 50 ms of buffering in bytes.
        spec = SampleSpec(5, rate, 1)
        attr = BufferAttr(-1, rate * 4 // 20, -1, -1, -1)
        error = C.c_int()
        device = self.sink.encode() if self.sink else None
        self.stream = self.lib.pa_simple_new(None, b'ailia-llm-talk', 1, device, b'Voice',
                                             spec, None, attr, error)
        if not self.stream:
            raise RuntimeError(f'PulseAudio open failed ({error.value})')
        self.rate = rate

    def play(self, audio, check, meter):
        if self.muted:
            return
        samples, rate = audio
        check()
        self.open(rate)
        # Short writes keep cancellation responsive during playback.
        pcm = np.ascontiguousarray(samples, dtype='<f4')
        step = max(1, rate // 50)
        error = C.c_int()
        if self.portable and not self.stream.active:
            self.stream.start()
        for pos in range(0, len(pcm), step):
            check()
            chunk = pcm[pos:pos + step]
            if self.portable:
                self.stream.write(chunk)
            elif self.lib.pa_simple_write(self.stream, chunk.ctypes.data, chunk.nbytes, error) < 0:
                raise RuntimeError(f'PulseAudio write failed ({error.value})')
            meter(chunk)

    def drain(self):
        if self.stream:
            if self.portable:
                self.stream.stop()
                return
            error = C.c_int()
            if self.lib.pa_simple_drain(self.stream, error) < 0:
                raise RuntimeError(f'PulseAudio drain failed ({error.value})')

    def flush(self):
        """Discard an interrupted reply without releasing the device."""
        if not self.stream:
            return
        if self.portable:
            if self.stream.active:
                self.stream.abort()
            return
        error = C.c_int()
        if self.lib.pa_simple_flush(self.stream, error) < 0:
            raise RuntimeError(f'PulseAudio flush failed ({error.value})')

    def close(self):
        if self.stream:
            if self.portable:
                self.stream.close()
            else:
                self.lib.pa_simple_free(self.stream)
            self.stream = None
