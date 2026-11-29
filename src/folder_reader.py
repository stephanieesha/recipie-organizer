"""
Reads a folder of notes: what someone gets when they export their notes from a notes app or a
document editor, a folder of .txt, .md, .html and Word (.docx) files, with folders inside it.

Each file is read the way pasted notes are (see notes_parser): a note is a link to a TikTok or
Instagram post, or a recipe written out, and a line that only says --- separates two notes in the
same file. A file of any other kind, a hidden file, a file that is too big and a file that cannot
be read are skipped and counted.
"""

import codecs
import io
import lzma
import re
import zipfile
import zlib
from html import unescape
from html.parser import HTMLParser
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

from import_parser import ImportFileError
from notes_parser import MAX_RECIPE_CHARS, MIN_RECIPE_CHARS, add_item, notes_in
from url_utils import extract_urls_from_text, link_key

NOTE_FILE_TYPES = (".txt", ".md", ".markdown", ".html", ".htm", ".docx")
MAX_FOLDER_FILES = 500
# A note is words, so a file bigger than this is a document with pictures in it or not a note at all.
MAX_NOTE_FILE_BYTES = 10 * 1024 * 1024
# The part of a .docx file that holds its words, once unpacked.
MAX_DOCX_TEXT_BYTES = 20 * 1024 * 1024

NO_NOTE_FILES = "There are no notes in this folder that can be read. Notes are .txt, .md, .html or .docx files."
NOTHING_IN_FOLDER = (
    "Nothing in this folder can be imported. A note needs a link to a TikTok or Instagram post, or a "
    f"whole recipe written out ({MIN_RECIPE_CHARS} to {MAX_RECIPE_CHARS:,} characters). A line that "
    "only says --- separates one note from the next in the same file."
)


class UnreadableFile(Exception):
    """A file that cannot be turned into text, such as a .docx that is damaged."""


class FolderNotes(NamedTuple):
    items: list        # what notes_parser lists: links, and recipes written out
    left_out: int      # notes that were neither
    files_read: int
    files_skipped: int


def is_note_file(name: str, size: int) -> bool:
    """
    Whether a file in the folder is one to read: a kind of file that holds notes, not hidden (a name
    that starts with a dot, in the file or in a folder around it, or a lock file such as ~$notes.docx)
    and not too big. The name is the path inside the folder, with / between the parts.
    """
    parts = [part for part in name.split("/") if part]
    if not parts or any(part.startswith((".", "~$")) or part == "__MACOSX" for part in parts):
        return False
    return parts[-1].lower().endswith(NOTE_FILE_TYPES) and size <= MAX_NOTE_FILE_BYTES


def read_folder(files: list) -> FolderNotes:
    """
    What can be imported from a folder, given its files as [(name, bytes)]. The files are read in the
    order of their names, so the same folder always gives the same list. A recipe found in two files
    is listed once. Raises ImportFileError, with a message for the person, when there are no notes
    to read, too many of them, or nothing to import in them.
    """
    notes = sorted((file for file in files if is_note_file(file[0], len(file[1]))), key=lambda file: file[0].lower())
    skipped = len(files) - len(notes)
    if len(notes) > MAX_FOLDER_FILES:
        raise ImportFileError(
            f"That folder has {len(notes)} notes. The most that can be read at once is {MAX_FOLDER_FILES}, "
            "so choose a smaller folder."
        )

    items = {}
    left_out = 0
    read = 0
    for name, data in notes:
        try:
            text = note_file_text(name, data)
        except UnreadableFile:
            skipped += 1
            continue
        read += 1
        found, left = notes_in(text)
        left_out += left
        for item in found:
            add_item(items, item)

    if not read:
        raise ImportFileError(NO_NOTE_FILES)
    if not items:
        raise ImportFileError(NOTHING_IN_FOLDER)
    return FolderNotes(list(items.values()), left_out, read, skipped)


def note_file_text(name: str, data: bytes) -> str:
    """The words in a file, as plain text. Raises UnreadableFile when the file cannot be read."""
    kind = name.lower()
    if kind.endswith(".docx"):
        return _docx_text(data)
    text = _decoded(data)
    if kind.endswith((".html", ".htm")):
        return _html_text(text)
    return text


def _decoded(data: bytes) -> str:
    # Notepad's "Unicode" files are UTF-16, and Google Docs puts a byte order mark in front of the
    # text it exports.
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="ignore")
    return data.decode("utf-8-sig", errors="ignore")


def _tidy(text: str) -> str:
    """Every line trimmed and without runs of spaces in it, and no more than one empty line in a row."""
    lines = (re.sub(r" {2,}", " ", line.strip()) for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _link_target(href: str) -> str:
    """Where a link goes. Google Docs sends its links by way of google.com/url?q=..., which is undone here."""
    href = href.strip()
    try:
        parts = urlsplit(href)
        wrapped = parse_qs(parts.query).get("q") if parts.hostname in ("google.com", "www.google.com") and parts.path == "/url" else None
    except ValueError:
        return href
    return wrapped[0] if wrapped else href


def _link_to_add(target: str, words: str) -> str:
    """
    The link of a hyperlink, to write after its words, since the words are often a name for the post
    and not its address. Nothing when it is not a link to one post, or the words already hold it.
    """
    key = link_key(target) if target else None
    if key is None or key in {link_key(url) for url in extract_urls_from_text(words)}:
        return ""
    return target


# ---------- HTML ----------

class _HtmlNote(HTMLParser):
    """Collects the words of an HTML note, a line for each block of text, and the links in it."""

    HIDDEN = {"head", "script", "style", "template", "noscript", "svg"}
    PARAGRAPHS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl", "table", "blockquote", "pre", "figure"}
    LINES = {"div", "li", "tr", "dt", "dd", "section", "article", "header", "footer", "main", "aside", "nav", "figcaption"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.tail = "\n\n"  # the last two characters written, so a block does not start with a gap
        self.hidden = 0     # how many hidden elements (a style, a script) the parser is inside
        self.pre = 0
        self.link = None    # (where it goes, how much was written before it) while inside an <a>

    def _write(self, text: str) -> None:
        self.out.append(text)
        self.tail = (self.tail + text)[-2:]

    def _break(self, blank: bool) -> None:
        if not self.tail.endswith("\n"):
            self._write("\n")
        if blank and self.tail != "\n\n":
            self._write("\n")

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
            return
        if self.hidden:
            return
        if tag == "pre":
            self.pre += 1
        if tag == "a" and self.link is None:
            self.link = (_link_target(dict(attrs).get("href") or ""), len(self.out))
        if tag == "br":
            self._write("\n")
        elif tag == "hr":
            self._break(False)
            self._write("---")
            self._break(False)
        elif tag in ("td", "th"):
            if not self.tail.endswith((" ", "\n")):
                self._write(" ")
        elif tag in self.PARAGRAPHS:
            self._break(True)
        elif tag in self.LINES:
            self._break(False)

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag == "pre":
            self.pre = max(0, self.pre - 1)
        if tag == "a" and self.link is not None:
            target, start = self.link
            self.link = None
            extra = _link_to_add(target, "".join(self.out[start:]))
            if extra:
                self._write(f" {extra} ")
        if tag in self.PARAGRAPHS:
            self._break(True)
        elif tag in self.LINES:
            self._break(False)

    def handle_data(self, data):
        if self.hidden:
            return
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
            if self.tail.endswith("\n"):
                data = data.lstrip(" ")
        if data:
            self._write(data)


def _html_text(html: str) -> str:
    parser = _HtmlNote()
    parser.feed(html)
    parser.close()
    return _tidy("".join(parser.out))


# ---------- Word (.docx) ----------

# What matters in the XML of a Word document, in the order it comes: where a paragraph starts and
# ends, where a link starts and ends, a line break, a tab, the words themselves, and what a
# horizontal line is made of: a border around the paragraph, or a rule drawn in it.
_DOCX_PIECE = re.compile(
    r"<w:p(?:\s[^>]*)?/>|<w:p(?:\s[^>]*[^/>])?>|</w:p>"
    r"|<w:hyperlink\b([^>]*)>|</w:hyperlink>"
    r"|<w:br\b[^>]*/>|<w:cr\b[^>]*/>|<w:tab\b[^>]*/>"
    r"|<w:t(?:\s[^>]*)?>([^<]*)</w:t>"
    r"|<w:pBdr\b[^>]*>|<v:rect\b[^>]*\bo:hr=\"t\"[^>]*>"
)


def _docx_part(archive: zipfile.ZipFile, name: str) -> str:
    info = archive.getinfo(name)
    if info.file_size > MAX_DOCX_TEXT_BYTES:
        raise UnreadableFile(name)
    return archive.read(info).decode("utf-8", errors="ignore")


def _docx_text(data: bytes) -> str:
    # The XML is read as text, not parsed: only the words, the line ends and the links are wanted,
    # and a damaged document still gives what can be read of it.
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            document = _docx_part(archive, "word/document.xml")
            try:
                relations = _docx_part(archive, "word/_rels/document.xml.rels")
            except KeyError:
                relations = ""
    except (
        # A damaged zip fails in a different way for each way it is damaged, and all of them mean the same thing here.
        zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError, zlib.error, EOFError, OSError, ValueError, lzma.LZMAError,
    ):
        raise UnreadableFile("not a Word document")

    # Where each link in the document goes: a hyperlink names it by an id.
    targets = {}
    for relation in re.findall(r"<Relationship\b[^>]*>", relations):
        attributes = dict(re.findall(r'(\w+)="([^"]*)"', relation))
        if "Id" in attributes and "Target" in attributes:
            targets[attributes["Id"]] = unescape(attributes["Target"])

    out = []
    link = None  # (where it goes, how much was written before it) while inside a hyperlink
    has_words = has_rule = False  # in the paragraph that is open
    for piece in _DOCX_PIECE.finditer(document):
        tag = piece.group(0)
        if piece.group(2) is not None:
            out.append(unescape(piece.group(2)))
            has_words = has_words or bool(piece.group(2).strip())
        elif tag.startswith(("<w:pBdr", "<v:rect")):
            has_rule = True
        elif tag.startswith("<w:p") and tag[4:5] in (">", " ", "/"):
            if tag.endswith("/>"):
                out.append("\n")
            else:
                has_words = has_rule = False
        elif tag == "</w:p>":
            # A paragraph with a line in it and no words is a horizontal line, which is how a note
            # app or Word shows the --- someone typed between two notes.
            out.append("---\n" if has_rule and not has_words else "\n")
        elif tag.startswith("<w:hyperlink"):
            found = re.search(r'r:id="([^"]*)"', piece.group(1))
            link = (targets.get(found.group(1), "") if found else "", len(out))
        elif tag == "</w:hyperlink>":
            if link:
                extra = _link_to_add(link[0], "".join(out[link[1]:]))
                if extra:
                    out.append(f" {extra} ")
            link = None
        elif tag.startswith("<w:tab"):
            out.append("\t")
        else:
            out.append("\n")  # a line break
    return _tidy("".join(out))
