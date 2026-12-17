"""A no-follow tree walk that holds one iterator per directory level."""
import os
import stat


def tree_entries(path, root, *, parent=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (root.st_dev, root.st_ino):
            raise OSError("directory changed during scan")
        with os.scandir(fd) as entries:
            for entry in entries:
                st = entry.stat(follow_symlinks=False)
                yield entry, st
                if stat.S_ISDIR(st.st_mode) and st.st_dev == root.st_dev:
                    yield from tree_entries(entry.name, st, parent=fd)
    finally:
        os.close(fd)
