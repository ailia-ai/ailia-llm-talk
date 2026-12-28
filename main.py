"""ailia LLM Talk — offline voice and multimodal chat."""
import argparse
import sys

from agent.models import BACKENDS, configure_backends


def raise_fd_limit():
    """Allow room for the DMA buffers held by concurrent Neuron models."""
    if sys.platform != 'linux':
        return
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 4096 if hard == resource.RLIM_INFINITY else min(4096, hard)
    if soft != resource.RLIM_INFINITY and soft < target:
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        except (OSError, ValueError) as exc:
            print(f'Could not raise open file limit from {soft} to {target}: {exc}', file=sys.stderr)


def parse(argv=None):
    from agent.modes import MODES

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=MODES, default='voiceagent')
    parser.add_argument('--voice-mode', choices=('talk', 'agent'), default='talk',
                        help='Voice Agent conversation style (default: talk)')
    parser.add_argument('--input', help='Local image (VLM) or PCM16 WAV (ALM / Speech2Text)')
    parser.add_argument('--mic', action='store_true', help='Record ALM input from the microphone')
    parser.add_argument('--models', default='models')
    parser.add_argument('--assets', default='assets')
    parser.add_argument('--backend', choices=BACKENDS)
    for name in ['speech', 'llm', 'voice']:
        parser.add_argument('--' + name, choices=BACKENDS)
    parser.add_argument('--neuron-soc')
    parser.add_argument('--qnn-soc')
    parser.add_argument('--whisper', choices=['tiny', 'base', 'small', 'medium', 'large-v3', 'large-v3-turbo'], default='medium')
    parser.add_argument('--gemma', choices=['e2b', 'e4b'], default='e2b')
    parser.add_argument('--language', choices=['ja', 'auto', 'en'])
    parser.add_argument('--mtp', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--switching', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--speak', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--query', action='append', help='Prompt or Voice Agent test phrase (repeatable)')
    parser.add_argument('--sink', help='Speaker name or device index')
    parser.add_argument('--source', help='Microphone name or device index')
    parser.add_argument('--camera', help='Camera index or Linux /dev/video path')
    parser.add_argument('--mute', action='store_true', help='Skip audio output, still synthesize')
    parser.add_argument('--offline', action='store_true', help='Never download missing models or assets')
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--start', action='store_true', help='Skip setup screen')
    cfg = parser.parse_args(argv)
    cfg.language_explicit = cfg.language is not None
    cfg.language = cfg.language or 'ja'
    if cfg.input and cfg.mode not in ('vlm', 'alm', 'speech2text'):
        parser.error('--input requires vlm, alm or speech2text')
    if cfg.mic and (cfg.mode != 'alm' or cfg.input):
        parser.error('--mic requires alm without --input')
    if cfg.mode == 'vlm' and cfg.camera and cfg.input:
        parser.error('choose either --camera or --input')
    if cfg.mode == 'speech2text' and cfg.query:
        parser.error('use --input with a WAV file for speech2text')
    configure_backends(cfg)
    if cfg.query and any(not s.strip() for s in cfg.query):
        parser.error('--query requires non-empty text')
    if cfg.llm == 'qnn' and cfg.gemma == 'e4b':
        cfg.speak = False
    return cfg


if __name__ == '__main__':
    raise_fd_limit()
    cfg = parse()
    if cfg.headless:
        from agent.session import Session

        def log(key, value):
            if key not in ('levels', 'photo', 'ready', 'turn_done') and value:
                print(key, value, flush=True)

        session = Session(cfg, log)
        try:
            session.run()
        except KeyboardInterrupt:
            session.closed.set()
    else:
        from agent.ui import Window
        Window(cfg).run()
