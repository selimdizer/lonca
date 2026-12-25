"""A no-follow tree walk and removal, each step relative to the open directory above it."""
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


def remove_tree(path, root, *, parent=None):
    """shutil.rmtree(dir_fd=) for Python before 3.11. Stops at another device, as tree_entries does."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (root.st_dev, root.st_ino):
            raise OSError("directory changed before removal")
        for name in os.listdir(fd):
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if st.st_dev != root.st_dev:
                raise OSError(f"{name} is on another device")
            if stat.S_ISDIR(st.st_mode):
                remove_tree(name, st, parent=fd)
            else:
                os.unlink(name, dir_fd=fd)
    finally:
        os.close(fd)
    os.rmdir(path, dir_fd=parent)
