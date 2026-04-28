"""File operation helpers for thread-safe and atomic persistence."""

import csv
import os
import tempfile
import threading
from contextlib import contextmanager

try:
    import fcntl  # POSIX only; Windows falls back to in-process locking only.
    _HAVE_FCNTL = True
except ImportError:
    _HAVE_FCNTL = False


_PATH_LOCKS = {}
_PATH_LOCKS_GUARD = threading.Lock()
# Tracks recursion depth per (thread, path) so the cross-process flock is only
# acquired once per outer entry, mirroring the RLock semantics.
_FLOCK_DEPTH = threading.local()


def _normalize_path(path):
    return os.path.abspath(path)


def get_path_lock(path):
    """Return a process-wide re-entrant lock for the given file path."""
    normalized = _normalize_path(path)
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(normalized)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[normalized] = lock
        return lock


def _flock_lockfile_path(path):
    """Path to the sidecar lock file used for cross-process advisory locking."""
    normalized = _normalize_path(path)
    directory = os.path.dirname(normalized) or '.'
    base = os.path.basename(normalized)
    return os.path.join(directory, f'.{base}.lock')


@contextmanager
def locked_file_path(path):
    """Serialize access to a file path across threads AND across processes.

    Threads in one process synchronize via an RLock; multiple processes (e.g.
    Gunicorn workers) coordinate via an `fcntl.flock` advisory lock on a sidecar
    file. The flock is acquired only at the outermost call per thread, so
    re-entrant nesting (e.g. try_transition_to → save_status) doesn't deadlock.
    """
    lock = get_path_lock(path)
    lock.acquire()

    if not hasattr(_FLOCK_DEPTH, 'counts'):
        _FLOCK_DEPTH.counts = {}
    counts = _FLOCK_DEPTH.counts
    normalized = _normalize_path(path)
    flock_fd = None

    try:
        if _HAVE_FCNTL and counts.get(normalized, 0) == 0:
            lock_path = _flock_lockfile_path(path)
            try:
                flock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
                fcntl.flock(flock_fd, fcntl.LOCK_EX)
                counts[normalized] = 1
            except OSError:
                # If we can't take the file lock (filesystem doesn't support it,
                # e.g. some network mounts), fall back to in-process serialization.
                if flock_fd is not None:
                    try:
                        os.close(flock_fd)
                    except OSError:
                        pass
                    flock_fd = None
        elif _HAVE_FCNTL:
            counts[normalized] = counts.get(normalized, 0) + 1

        yield
    finally:
        if _HAVE_FCNTL and flock_fd is not None:
            counts[normalized] = max(0, counts.get(normalized, 0) - 1)
            if counts[normalized] == 0:
                try:
                    fcntl.flock(flock_fd, fcntl.LOCK_UN)
                finally:
                    try:
                        os.close(flock_fd)
                    except OSError:
                        pass
        elif _HAVE_FCNTL:
            counts[normalized] = max(0, counts.get(normalized, 0) - 1)
        lock.release()


def atomic_write_csv(path, fieldnames, rows, encoding='utf-8'):
    """Atomically write a CSV file by writing to a temp file and replacing."""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    fd, temp_path = tempfile.mkstemp(prefix='.tmp_', suffix='.csv', dir=directory or None, text=True)
    os.close(fd)
    try:
        with open(temp_path, 'w', newline='', encoding=encoding) as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def atomic_write_lines(path, lines, encoding='utf-8'):
    """Atomically write text lines to a file."""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    fd, temp_path = tempfile.mkstemp(prefix='.tmp_', suffix='.txt', dir=directory or None, text=True)
    os.close(fd)
    try:
        with open(temp_path, 'w', encoding=encoding) as handle:
            handle.writelines(lines)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def atomic_write_text(path, text, encoding='utf-8'):
    """Atomically write a full text payload to a file."""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    fd, temp_path = tempfile.mkstemp(prefix='.tmp_', suffix='.txt', dir=directory or None, text=True)
    os.close(fd)
    try:
        with open(temp_path, 'w', encoding=encoding) as handle:
            handle.write(text)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
