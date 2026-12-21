"""Coursail: import the native engine on first use so doctor can diagnose it."""
from .report import write_report

__version__ = '0.4.0'
_exports = {'parse': 'formats', 'export_records': 'formats', 'Bridge': 'bridge',
            'Http': 'capabilities', 'Toolkit': 'toolkit', 'Parallel': 'toolkit',
            'Registry': 'inspection', 'Snapshots': 'inspection', 'Runtime': 'runtime'}
__all__ = [*_exports, 'write_report']


def __getattr__(name):
    if name in _exports:
        from importlib import import_module
        try:
            obj = getattr(import_module('.' + _exports[name], __name__), name)
        except ImportError as exc:
            raise ImportError('Coursail runtime unavailable. Run python -m coursail doctor. '
                              'In a source checkout, install requirements and run python build.py.') from exc
        globals()[name] = obj
        return obj
    raise AttributeError(name)
