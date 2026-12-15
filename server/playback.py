"""Optional local output for a single Sprout reply. No audio hardware needed for tests."""
from contextlib import contextmanager
import threading
import time

RATE = 16000
BUFFER_MS = 20


class ReplyPlayer:
    """One producer publishes immutable PCM snapshots to the audio callback."""

    def __init__(self):
        self._snapshot = (b'', False)
        self._position = 0
        self._drained = threading.Event()
        self._origin = None
        self.started = None
        self.gap_frames = 0

    def submit(self, pcm, origin, *, final):
        # The final buffer includes the first part. Keep the existing read position.
        previous, finished = self._snapshot
        if finished or not pcm or len(pcm) % 2 or not pcm.startswith(previous):
            raise ValueError('Invalid playback sequence')
        self._origin = origin
        self._snapshot = (pcm, final)

    def frames(self):
        count = yield b''
        while True:
            pcm, final = self._snapshot
            size = count * 2
            chunk = pcm[self._position:self._position + size]
            if chunk:
                if self.started is None:
                    self.started = time.monotonic() - self._origin
                self._position += len(chunk)
            if final and not chunk:
                self._drained.set()
            elif not final and self.started is not None:
                self.gap_frames += count - len(chunk) // 2
            count = yield chunk.ljust(size, b'\0')

    def drain(self):
        pcm, final = self._snapshot
        if not final:
            raise ValueError('Incomplete reply')
        if not self._drained.wait(len(pcm) / (2 * RATE) + 3):
            raise TimeoutError('Playback device stopped responding')
        # Let already submitted samples pass through the two device periods.
        time.sleep(2 * BUFFER_MS / 1000)


def add_playback_options(parser):
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--play', dest='playback', action='store_const', const='speaker',
                         help='Play locally. Combine with --parts to start on the first segment')
    options.add_argument('--play-null', dest='playback', action='store_const', const='null',
                         help='Measure the playback callback without using a speaker')


@contextmanager
def playback(mode):
    if mode is None:
        yield None
        return
    try:
        import miniaudio as ma
    except ImportError as exc:
        raise OSError('Install server/requirements-playback.txt to use playback') from exc

    player = ReplyPlayer()
    stream = player.frames()
    next(stream)
    backends = [ma.Backend.NULL] if mode == 'null' else None
    try:
        with ma.PlaybackDevice(nchannels=1, sample_rate=RATE, buffersize_msec=BUFFER_MS,
                               callback_periods=2, backends=backends) as device:
            if mode == 'speaker' and device.backend.lower() == 'null':
                raise OSError('No audio output available. Use --play-null for a silent test')
            device.start(stream)
            yield player
            player.drain()
            print(f'output={device.backend} playback_start={player.started:.3f}s '
                  f'gap={player.gap_frames/RATE:.3f}s', flush=True)
    except ma.MiniaudioError as exc:
        raise OSError(f'Audio device failed: {exc}') from exc
