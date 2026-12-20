"""Build an in-tree Python extension. Use maturin for a distribution wheel."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
os.environ['PATH'] += os.pathsep + str(Path.home()/'.cargo/bin')
os.environ['PYO3_PYTHON'] = sys.executable
profile = 'debug' if '--debug' in sys.argv else 'release'
subprocess.run(['cargo','build','--locked',*(['--release'] if profile == 'release' else [])], cwd=root, check=True)
lib = {'win32':'_native.dll','darwin':'lib_native.dylib'}.get(sys.platform, 'lib_native.so')
target = root / os.getenv('CARGO_TARGET_DIR','target') / profile / lib
shutil.copyfile(target,root/'coursail'/('_native.pyd' if os.name=='nt' else '_native.so'))
