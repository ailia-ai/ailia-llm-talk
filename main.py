"""Offline Genio demos. Use --legacy for the original desktop application."""
import argparse
import sys


def parse(argv=None):
    from agent.modes import MODES

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=MODES, default='voiceagent')
    parser.add_argument('--input', help='Local image (VLM) or PCM16 WAV (ALM / Speech2Text)')
    parser.add_argument('--mic', action='store_true', help='Record ALM input from the microphone')
    parser.add_argument('--models', default='models')
    parser.add_argument('--assets', default='assets')
    parser.add_argument('--backend', choices=['neuron', 'qnn'], default='neuron')
    for name in ['speech', 'llm', 'voice']:
        parser.add_argument('--' + name, choices=['neuron', 'qnn'])
    parser.add_argument('--neuron-soc', default='mt8391')
    parser.add_argument('--qnn-soc', default='sm7635')
    parser.add_argument('--whisper', choices=['tiny', 'base', 'small', 'medium', 'large-v3', 'large-v3-turbo'], default='medium')
    parser.add_argument('--gemma', choices=['e2b', 'e4b'], default='e2b')
    parser.add_argument('--language', choices=['ja', 'auto'], default='ja')
    parser.add_argument('--mtp', action=argparse.BooleanOptionalAction)
    parser.add_argument('--switching', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--speak', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--query', action='append', help='Prompt or Voice Agent test phrase (repeatable)')
    parser.add_argument('--source', help='PulseAudio source name')
    parser.add_argument('--camera', help='Allow take_photo with this /dev/video device')
    parser.add_argument('--mute', action='store_true', help='Skip audio output, still synthesize')
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--start', action='store_true', help='Skip setup screen')
    parser.add_argument('--legacy', action='store_true')
    cfg = parser.parse_args(argv)
    if cfg.input and cfg.mode not in ('vlm', 'alm', 'speech2text'):
        parser.error('--input requires vlm, alm or speech2text')
    if cfg.mic and (cfg.mode != 'alm' or cfg.input):
        parser.error('--mic requires alm without --input')
    if cfg.mode == 'vlm' and cfg.camera and cfg.input:
        parser.error('choose either --camera or --input')
    if cfg.mode == 'speech2text' and cfg.query:
        parser.error('use --input with a WAV file for speech2text')
    for name in ['speech', 'llm', 'voice']:
        if not getattr(cfg, name):
            setattr(cfg, name, cfg.backend)
    if cfg.query and any(not s.strip() for s in cfg.query):
        parser.error('--query requires non-empty text')
    if cfg.mtp is None:
        cfg.mtp = cfg.gemma == 'e2b'
    if cfg.llm != 'neuron' and cfg.gemma == 'e4b':
        cfg.speak = False
    return cfg


if __name__ == '__main__':
    if '--legacy' in sys.argv or (sys.platform != 'linux' and len(sys.argv) == 1):
        import runpy
        runpy.run_module('legacy', run_name='__main__')
    else:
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
