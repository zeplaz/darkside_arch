"""Python AP host for the Rust DLL (TCP IPC + item apply).

Deliberately light: ``main`` (and its websockets/psutil dependencies) is only
imported on demand so the host modules stay importable for offline tests and
the replay harness.
"""
