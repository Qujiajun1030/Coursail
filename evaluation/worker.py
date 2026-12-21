"""Run one trusted candidate in a clean interpreter with loopback-only Python sockets."""
from pathlib import Path
import runpy
import sys
from urllib.parse import urlsplit


start = urlsplit(sys.argv[1])
endpoint = ('127.0.0.1', start.port)


def local_only(event, args):
    if event == 'socket.getaddrinfo' and args[0] != endpoint[0]:
        raise PermissionError('Only fixture addresses are permitted')
    # Windows asyncio and Twisted open additional loopback wakeup channels.
    if event in ('socket.connect', 'socket.sendto') and args[1][0] != endpoint[0]:
        raise PermissionError('Only fixture requests are permitted')


sys.addaudithook(local_only)
# Prefer the checkout when evaluating work in progress. Never import another solution.
root = Path(__file__).resolve().parents[1]
if (root / 'coursail' / '__init__.py').is_file():
    sys.path.insert(0, str(root))
runpy.run_path('solution.py', run_name='__main__')
