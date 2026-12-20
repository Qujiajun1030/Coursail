"""Coursail: import the native engine on first use so doctor can diagnose it."""
from .report import write_report

__version__ = '0.3.1'
__all__ = ['Runtime', 'write_report']


def __getattr__(name):
    if name == 'Runtime':
        try:
            from .runtime import Runtime
        except ImportError as exc:
            raise ImportError('Coursail runtime unavailable. Run python -m coursail doctor. '
                              'In a source checkout, install requirements and run python build.py.') from exc
        globals()['Runtime'] = Runtime
        return Runtime
    raise AttributeError(name)
