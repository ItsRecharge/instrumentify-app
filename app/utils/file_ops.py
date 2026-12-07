import csv
import os
import tempfile
import threading
from contextlib import contextmanager

try:
    import fcntl
    _HAVE_FCNTL = True
except ImportError:
    _HAVE_FCNTL = False  # windows



_PATH_LOCKS = {}
_PATH_LOCKS_GUARD = threading.Lock()
_FLOCK_DEPTH = threading.local()  # per thread so nested locks on the same file dont deadlock



def _normalize_path(path):
    return os.path.abspath(path)


def get_path_lock(path):
    norm = _normalize_path(path)
    with _PATH_LOCKS_GUARD:
        lk = _PATH_LOCKS.get(norm)
        if lk is None:
            lk = threading.RLock()
            _PATH_LOCKS[norm] = lk
        return lk



def _flock_lockfile_path(path):
    norm = _normalize_path(path)
    folder = os.path.dirname(norm) or '.'
    base = os.path.basename(norm)
    return os.path.join(folder, f'.{base}.lock')


@contextmanager
def locked_file_path(path):
    lk = get_path_lock(path)
    lk.acquire()

    if not hasattr(_FLOCK_DEPTH, 'counts'):
        _FLOCK_DEPTH.counts = {}
    cnts = _FLOCK_DEPTH.counts
    norm = _normalize_path(path)
    fd = None

    try:
        if _HAVE_FCNTL and cnts.get(norm, 0) == 0:  # only the outermost lock takes the flock
            lpath = _flock_lockfile_path(path)
            try:
                fd = os.open(lpath, os.O_CREAT | os.O_RDWR, 0o644)
                fcntl.flock(fd, fcntl.LOCK_EX)  #cross process, gunicorn runs more than one worker
                cnts[norm] = 1
            except OSError:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    fd = None
        elif _HAVE_FCNTL:
            cnts[norm] = cnts.get(norm, 0) + 1

        yield
    finally:
        if _HAVE_FCNTL and fd is not None:
            cnts[norm] = max(0, cnts.get(norm, 0) - 1)
            if cnts[norm] == 0:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
        elif _HAVE_FCNTL:
            cnts[norm] = max(0, cnts.get(norm, 0) - 1)
        lk.release()


def atomic_write_csv(path, fieldnames, rows, encoding='utf-8'):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)


    fd, tmp = tempfile.mkstemp(prefix='.tmp_', suffix='.csv', dir=folder or None, text=True)  # atomic so a crash mid write cant wreck the csv
    os.close(fd)
    try:
        with open(tmp, 'w', newline='', encoding=encoding) as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def atomic_write_lines(path, lines, encoding='utf-8'):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)

    fd, tmp = tempfile.mkstemp(prefix='.tmp_', suffix='.txt', dir=folder or None, text=True)
    os.close(fd)
    try:
        with open(tmp, 'w', encoding=encoding) as fh:
            fh.writelines(lines)  # lines need their own newlines
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def atomic_write_text(path, text, encoding='utf-8'):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)

    fd, tmp = tempfile.mkstemp(prefix='.tmp_', suffix='.txt', dir=folder or None, text=True)
    os.close(fd)
    try:
        with open(tmp, 'w', encoding=encoding) as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
