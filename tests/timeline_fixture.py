"""Build the same per-root timeline filename as Drift for disposable fixtures."""


def timeline_file(directory, root):
    key = 14695981039346656037
    for byte in bytes(root):
        key = ((key ^ byte) * 1099511628211) % (1 << 64)
    return directory / f"history-{key}.json"
