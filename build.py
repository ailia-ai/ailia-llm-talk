"""Build the Speech/Voice callback bridge against the local ailia SDK."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
sdk = Path(os.environ.get('AILIA_SDK', root / 'sdk')).resolve()
include = Path(os.environ.get('SDK_INCLUDE', sdk)).resolve()
libs = ['ailia_speech', 'ailia_voice', 'ailia_audio', 'ailia_tokenizer', 'ailia']
if sys.platform == 'win32':
    args = ['cl', '/nologo', '/std:c++17', '/EHsc', '/utf-8', '/LD', '/O2', f'/I{include}',
            'bridge.cpp', '/link', '/OUT:bridge.dll', f'/LIBPATH:{sdk}',
            *(name + '.lib' for name in libs)]
else:
    mac = sys.platform == 'darwin'
    args = [os.environ.get('CXX', 'c++'), '-std=c++17', '-O2', '-fPIC', f'-I{include}', 'bridge.cpp',
            '-dynamiclib' if mac else '-shared', f'-L{sdk}', f'-Wl,-rpath,{sdk}']
    if not mac:
        args += ['-Wl,-z,defs', *('-L' + p for p in os.environ.get('LD_LIBRARY_PATH', '').split(':') if p)]
    args += ['-l' + name for name in libs] + ['-o', 'bridge.dylib' if mac else 'bridge.so']
subprocess.run(args, cwd=root / 'agent', check=True)
