"""
Where an imported recipe came from, kept with the recipe as a short tag: the file it was read from,
the folder of notes, or notes that were pasted in. A recipe someone adds by hand has no tag.

The preview of an import names its source, the page hands that name back when the person imports
what they ticked, and every recipe saved by that import gets it.
"""

MAX_SOURCE_CHARS = 100

PASTED_NOTES = "Pasted notes"
CHOSEN_FILES = "Chosen files"


def _tag(label: str, name: str) -> str:
    """label and the name after it, with the name cut short if need be so the tag fits."""
    name = " ".join(name.split())
    room = MAX_SOURCE_CHARS - len(label) - 2
    if len(name) > room:
        name = name[:room - 3].rstrip() + "..."
    return f"{label}: {name}" if name else label


def file_source(filename: str) -> str:
    """The tag for recipes read from one uploaded file. Only the name of the file is kept, not the path it had."""
    return _tag("File", (filename or "").split("/")[-1])


def folder_source(names: list) -> str:
    """
    The tag for recipes read from a folder of notes, given the paths of the files that went up
    (Recipes/Dinners/pasta.md): the name of the folder that was chosen. Files chosen one by one
    have no folder, so they are tagged as that.
    """
    first = next((name.strip("/") for name in names if name.strip("/")), "")
    return _tag("Folder", first.split("/")[0]) if "/" in first else CHOSEN_FILES


def clean_source(value):
    """
    The source named in a request to import: None when it names none. Raises ValueError when it is not
    text, or is longer than any tag the preview gives, so a request cannot store anything it likes.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("the source is not text")
    tag = " ".join(value.split())
    if len(tag) > MAX_SOURCE_CHARS:
        raise ValueError("the source is too long")
    return tag or None
