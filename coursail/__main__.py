"""Print the SDK contract without opening a database or contacting the network."""
import json
import shutil
import sys
from importlib.util import find_spec

from . import Runtime


def main():
    run = Runtime('describe')
    with run.registry as registry:
        run.dataset('example')
        print(json.dumps({'protocol': 2, 'python': sys.version.split()[0],
                          'node': bool(shutil.which('node')),
                          'packages': {name: find_spec(name) is not None for name in
                                       ('parsel','jsonpath_ng','openpyxl','pyarrow')},
                          'capabilities': registry.discover()}, indent=2))


if __name__ == '__main__':
    main()
