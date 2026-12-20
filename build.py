"""Build the native kernel with rustc, without downloading crates."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
rustc = shutil.which('rustc') or str(Path.home() / '.cargo/bin' / ('rustc.exe' if os.name == 'nt' else 'rustc'))
ext = {'win32': 'dll', 'darwin': 'dylib'}.get(sys.platform, 'so')
cmd = [rustc, '--edition=2021', '--crate-type=cdylib', '-O', '-Cpanic=abort',
       str(root/'kernel.rs'), '-o', str(root/'coursail'/('kernel.'+ext))]
if os.name == 'nt':
    cmd += ['-Clinker=rust-lld', '-Clink-arg=/NOENTRY', '-Clink-arg=/NODEFAULTLIB', '-Clink-arg=/NOIMPLIB']
subprocess.run(cmd, check=True)
