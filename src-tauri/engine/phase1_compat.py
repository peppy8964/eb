"""Temporary Phase 1 compatibility adapter for the legacy orchestration globals.

This deliberately preserves live runtime state during extraction. Replace with
explicit dependency injection when session orchestration is modularized.
"""
from types import FunctionType

def bind_function(fn, runtime_globals):
    bound = FunctionType(fn.__code__, runtime_globals, fn.__name__, fn.__defaults__, fn.__closure__)
    bound.__kwdefaults__ = fn.__kwdefaults__
    bound.__annotations__ = fn.__annotations__
    bound.__doc__ = fn.__doc__
    bound.__qualname__ = fn.__qualname__
    return bound
