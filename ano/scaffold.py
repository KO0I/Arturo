"""Create a small project that keeps its SDK's native source layout."""

from importlib.resources import files
from pathlib import Path

from ano.exc import Abort


def templates():
    return tuple(sorted(path.name for path in files("ano").joinpath("templates").iterdir()
                        if path.joinpath("ano.yaml").is_file()))


def initialize(destination: Path, template: str):
    source = files("ano").joinpath("templates", template)
    pending = []

    def collect(folder, relative):
        for item in folder.iterdir():
            path = relative / item.name
            if item.is_dir():
                collect(item, path)
            else:
                pending.append((destination / path, item.read_bytes()))

    collect(source, Path())
    # Check every destination before writing so a later conflict cannot leave half a template.
    for path, _ in pending:
        if path.exists() or path.is_symlink():
            raise Abort(f"Refusing to overwrite {path}")
        if any((parent.exists() or parent.is_symlink()) and not parent.is_dir() for parent in path.parents):
            raise Abort(f"A parent of {path} is not a directory")
    for path, contents in pending:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation also catches a file that appeared after the preflight check.
        with path.open("xb") as stream:
            stream.write(contents)
    print(f"Created {template} project in {destination}")
