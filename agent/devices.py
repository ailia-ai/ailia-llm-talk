"""Audio routes for the setup screen. None follows the system default."""
import json
import subprocess
import sys


def devices(key):
    capture = key == 'source'
    if sys.platform == 'linux':
        kind = 'sources' if capture else 'sinks'
        try:
            data = subprocess.check_output(['pactl', '-f', 'json', 'list', kind],
                                           text=True, timeout=1, stderr=subprocess.DEVNULL)
            return {d['name']: d.get('description') or d['name'] for d in json.loads(data)
                    if not d['name'].endswith('.monitor')}
        except (OSError, subprocess.SubprocessError, ValueError):
            return {}
    try:
        import sounddevice as sd
    except (ImportError, OSError):
        return {}
    try:
        channels = 'max_input_channels' if capture else 'max_output_channels'
        return {str(i): d['name'] for i, d in enumerate(sd.query_devices()) if d[channels]}
    except (sd.PortAudioError, RuntimeError):
        return {}
