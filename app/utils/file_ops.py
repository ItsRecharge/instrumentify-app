"""File operation helpers for thread-safe and atomic persistence."""

import csv
import os
import tempfile
import threading
from contextlib import contextmanager


_PATH_LOCKS = {}
_PATH_LOCKS_GUARD = threading.Lock()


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


@contextmanager
def locked_file_path(path):
    """Context manager that serializes access to a file path within the process."""
    lock = get_path_lock(path)
    lock.acquire()
    try:
        yield
    finally:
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
