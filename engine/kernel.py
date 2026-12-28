"""Small text snapshots from Linux procfs and sysfs."""


def read_text(path):
    # These files are reopened for every reading. Read through EOF without
    # allocating a text wrapper and a buffered reader for each counter.
    try:
        with open(path, "rb", buffering=0) as stream:
            return stream.read().decode(errors="replace").strip()
    except OSError:
        return ""
