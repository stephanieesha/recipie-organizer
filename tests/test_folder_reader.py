"""
Reading a folder of notes: which files are read, what is in an .html, .docx, .md or .txt file, and what
a whole folder gives. The Word files here are laid out the way Word, LibreOffice and pandoc lay theirs out.
"""

import io
import lzma
import sys
import zipfile
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import folder_reader  # noqa: E402
from folder_reader import (  # noqa: E402
    MAX_FOLDER_FILES, MAX_NOTE_FILE_BYTES, NO_NOTE_FILES, NOTHING_IN_FOLDER, UnreadableFile,
    is_note_file, note_file_text, read_folder,
)
from import_parser import ImportFileError  # noqa: E402

REEL = "https://www.instagram.com/reel/DQ6rx2JDxFR/"
POST = "https://www.instagram.com/p/fA9uwTtkSN/"
TIKTOK = "https://www.tiktok.com/@chef/video/7123456789"

RECIPE = (
    "Garlic noodles\n\n"
    "Ingredients: 200g noodles, 4 cloves garlic, 2 tbsp soy sauce, 2 tbsp butter\n"
    "Boil the noodles. Fry the garlic in the butter, add the soy sauce and toss it all together."
)


def file(name, content):
    return (name, content.encode() if isinstance(content, str) else content)


# ---------- Word files, built like the real ones ----------

WORD_START = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"><w:body>'
)
WORD_END = "<w:sectPr/></w:body></w:document>"


def run(text):
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def para(*parts, properties=""):
    return f"<w:p>{properties}{''.join(parts)}</w:p>"


def hyperlink(link_id, text):
    return f'<w:hyperlink r:id="{link_id}"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr><w:t>{text}</w:t></w:r></w:hyperlink>'


def relations(**targets):
    items = "".join(
        f'<Relationship Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        f'Id="{link_id}" Target="{target}" TargetMode="External" />'
        for link_id, target in targets.items()
    )
    return '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + items + "</Relationships>"


def docx(*body, rels=None, document=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if document is not False:
            archive.writestr("word/document.xml", document or WORD_START + "".join(body) + WORD_END)
        if rels is not None:
            archive.writestr("word/_rels/document.xml.rels", rels)
    return buffer.getvalue()


HORIZONTAL_LINE_BORDER = '<w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr></w:pPr>'
HORIZONTAL_LINE_RULE = '<w:r><w:pict><v:rect style="width:0;height:1.5pt" o:hralign="center" o:hrstd="t" o:hr="t" /></w:pict></w:r>'


# ---------- which files are read ----------

@pytest.mark.parametrize("name", [
    "pasta.txt", "pasta.md", "pasta.markdown", "pasta.html", "pasta.htm", "pasta.docx",
    "PASTA.TXT", "Pasta.Docx", "Recipes/Dinners/pasta.md", "many.dots.in.name.txt",
])
def test_notes_in_the_supported_kinds_of_file_are_read(name):
    assert is_note_file(name, 100)


@pytest.mark.parametrize("name", [
    "photo.jpg", "scan.pdf", "export.json", "sheet.xlsx", "old.doc", "notes.rtf", "no-extension", "notes.txt.bak", "txt", "", "/",
])
def test_other_files_are_not_read(name):
    assert not is_note_file(name, 100)


@pytest.mark.parametrize("name", [
    ".DS_Store", ".hidden.txt", "Recipes/.hidden.md", "Recipes/.obsidian/notes.md", ".trash/old.md",
    "~$notes.docx", "Recipes/~$notes.docx", "__MACOSX/Recipes/._notes.txt", "Recipes/._notes.txt",
])
def test_hidden_files_and_lock_files_are_not_read(name):
    assert not is_note_file(name, 100)


@pytest.mark.parametrize("name", ["__MACOSX/Recipes/notes.txt", "__MACOSX/notes.md", "Recipes/__MACOSX/notes.docx"])
def test_what_a_mac_adds_to_a_zipped_folder_is_not_read_even_when_it_is_named_like_a_note(name):
    assert not is_note_file(name, 100)


def test_a_file_or_folder_that_only_has_macosx_in_its_name_is_read():
    assert is_note_file("Recipes/__MACOSX.md", 100)
    assert is_note_file("Recipes/old__MACOSX/notes.md", 100)


def test_a_file_is_read_up_to_the_most_a_note_file_can_hold():
    assert is_note_file("pasta.txt", MAX_NOTE_FILE_BYTES)
    assert not is_note_file("pasta.txt", MAX_NOTE_FILE_BYTES + 1)


def test_an_empty_file_is_still_a_file_to_read():
    assert is_note_file("pasta.txt", 0)


# ---------- plain text and Markdown ----------

def test_a_text_file_is_its_text_as_it_is():
    assert note_file_text("pasta.txt", RECIPE.encode()) == RECIPE
    assert note_file_text("pasta.md", RECIPE.encode()) == RECIPE


def test_the_byte_order_mark_google_docs_puts_in_front_of_its_text_is_dropped():
    assert note_file_text("pasta.txt", b"\xef\xbb\xbf" + RECIPE.encode()) == RECIPE


def test_a_text_file_saved_as_utf16_by_notepad_is_read():
    assert note_file_text("pasta.txt", RECIPE.encode("utf-16")) == RECIPE
    assert note_file_text("pasta.txt", "﻿".encode("utf-16-be") + RECIPE.encode("utf-16-be")) == RECIPE


def test_bytes_that_are_not_text_are_dropped_and_the_rest_is_read():
    assert note_file_text("pasta.txt", b"caf\xe9 noodles") == "caf noodles"


def test_a_utf16_file_with_a_stray_byte_or_a_broken_pair_is_read_without_them():
    assert note_file_text("pasta.txt", RECIPE.encode("utf-16") + b"\x00") == RECIPE
    broken_pair = b"\xff\xfe" + "ab".encode("utf-16-le") + b"\x00\xd8" + "cd".encode("utf-16-le")
    assert note_file_text("pasta.txt", broken_pair) == "abcd"


@pytest.mark.parametrize("name", ["PASTA.HTML", "Pasta.Htm"])
def test_an_html_file_is_known_by_its_ending_in_any_case(name):
    assert note_file_text(name, b"<p>Pancakes</p><p>Fry them.</p>") == "Pancakes\n\nFry them."


def test_a_word_file_is_known_by_its_ending_in_any_case():
    assert note_file_text("PASTA.DOCX", docx(para(run("Pancakes")))) == "Pancakes"


def test_accented_letters_are_kept():
    assert note_file_text("pasta.md", "Crème brûlée".encode()) == "Crème brûlée"


# ---------- HTML ----------

def html(body):
    return note_file_text("note.html", ("<html><head><title>Ignored</title></head><body>" + body + "</body></html>").encode())


def test_html_paragraphs_headings_and_lists_come_out_as_lines():
    body = "<h1>Pancakes</h1><p>Mix the batter.</p><ul><li>2 eggs</li><li>1 cup flour</li></ul><p>Fry it.</p>"
    assert html(body) == "Pancakes\n\nMix the batter.\n\n2 eggs\n1 cup flour\n\nFry it."


def test_notes_apps_write_a_line_as_a_div_and_an_empty_line_as_a_div_with_a_break():
    body = "<div><b>Pasta</b></div><div><br></div><div>Boil it.</div><div>Eat it.</div>"
    assert html(body) == "Pasta\n\nBoil it.\nEat it."


def test_the_spacing_of_the_html_source_does_not_matter():
    assert html("<p>\n   Mix   the\n  batter.\n</p>\n\n\n<p>  Fry it. </p>") == "Mix the batter.\n\nFry it."


def test_a_line_break_in_a_paragraph_is_a_line_break():
    assert html("<p>one<br>two<br/>three</p>") == "one\ntwo\nthree"


def test_words_in_bold_and_italic_stay_in_their_line():
    assert html("<p>Add <b>2 tbsp</b> of <i>soy</i> sauce.</p>") == "Add 2 tbsp of soy sauce."


def test_the_cells_of_a_table_row_are_apart_and_the_rows_are_lines():
    assert html("<table><tr><td>flour</td><td>200g</td></tr><tr><td>eggs</td><td>3</td></tr></table>") == "flour 200g\neggs 3"


def test_a_preformatted_block_keeps_its_lines():
    assert html("<pre>line one\n  line two</pre>") == "line one\nline two"


def test_entities_are_turned_into_the_letters_they_stand_for():
    assert html("<p>Salt &amp; pepper &lt;to taste&gt; &#233;t&eacute;&nbsp;now</p>") == "Salt & pepper <to taste> été now"


def test_the_title_the_style_and_the_scripts_are_not_words_of_the_note():
    page = (
        "<html><head><title>Name of the page</title><style>p { color: red }</style></head>"
        "<body><script>var x = '<p>not a note</p>';</script><p>The note</p><noscript>enable it</noscript></body></html>"
    )
    assert note_file_text("a.html", page.encode()) == "The note"


def test_an_html_fragment_without_a_head_or_a_body_is_read():
    assert note_file_text("a.htm", b"<p>Just a fragment</p>") == "Just a fragment"


def test_html_that_is_not_closed_properly_still_gives_its_words():
    assert html("<div><p>Open <b>bold and <i>italic<p>next") == "Open bold and italic\n\nnext"


def test_a_horizontal_line_is_the_line_between_two_notes():
    assert html(f"<p>Garlic noodles</p><hr><p>{TIKTOK}</p>") == "Garlic noodles\n\n---\n\n" + TIKTOK
    assert html(f"<div>Garlic noodles</div><hr/><div>{TIKTOK}</div>") == "Garlic noodles\n---\n" + TIKTOK


def test_the_address_of_a_link_is_written_after_its_words():
    assert html(f'<p>Saw <a href="{REEL}">this reel</a> today</p>') == f"Saw this reel {REEL} today"


def test_a_link_whose_words_are_its_address_is_not_written_twice():
    assert html(f'<a href="{REEL}">{REEL}</a>') == REEL


def test_a_link_whose_words_are_its_address_without_the_https_is_not_written_twice():
    assert html(f'<a href="{REEL}">www.instagram.com/reel/DQ6rx2JDxFR</a>') == "www.instagram.com/reel/DQ6rx2JDxFR"


def test_a_link_from_google_docs_goes_to_the_post_and_not_through_google():
    wrapped = f"https://www.google.com/url?q={REEL}&amp;sa=D&amp;source=editors&amp;ust=1700000000000000&amp;usg=AOvVaw0x"
    assert html(f'<p><a href="{wrapped}">Garlic noodles reel</a></p>') == f"Garlic noodles reel {REEL}"
    assert html(f'<p><a href="{wrapped}">{REEL}</a></p>') == REEL


def test_a_google_link_that_does_not_say_where_it_goes_is_left_alone():
    assert html('<a href="https://www.google.com/url?sa=D">words</a>') == "words"
    assert html('<a href="https://www.google.com/search?q=https://www.instagram.com/reel/DQ6rx2JDxFR/">words</a>') == "words"


@pytest.mark.parametrize("href", [
    "https://example.com/recipes/1", "https://www.instagram.com/chef_one/", "https://www.tiktok.com/@chef",
    "mailto:me@example.com", "#top", "", "http://[::1",
])
def test_the_address_of_a_link_that_does_not_go_to_a_post_is_not_added(href):
    assert html(f'<p>See <a href="{href}">this</a></p>') == "See this"


def test_an_anchor_without_an_address_is_just_its_words():
    assert html('<p>See <a name="top">this</a> and <a>that</a></p>') == "See this and that"


def test_the_links_of_a_table_row_and_a_list_are_each_written_after_their_own_words():
    body = f'<ul><li><a href="{REEL}">one</a></li><li><a href="{POST}">two</a></li></ul>'
    assert html(body) == f"one {REEL}\ntwo {POST}"


@pytest.mark.parametrize("tag", ["p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl", "table", "blockquote", "pre", "figure"])
def test_a_block_of_words_is_set_apart_from_the_words_around_it_by_an_empty_line(tag):
    assert html(f"before<{tag}>inside</{tag}>after") == "before\n\ninside\n\nafter"


@pytest.mark.parametrize("tag", ["div", "li", "tr", "dt", "dd", "section", "article", "header", "footer", "main", "aside", "nav", "figcaption"])
def test_a_line_of_words_is_set_apart_from_the_words_around_it_by_a_line_break(tag):
    assert html(f"before<{tag}>inside</{tag}>after") == "before\ninside\nafter"


def test_a_horizontal_line_between_words_on_one_line_is_on_a_line_of_its_own():
    assert html("one<hr>two") == "one\n---\ntwo"


def test_html_written_over_several_lines_has_no_empty_lines_between_its_lines():
    body = "<div>\n  <div>Pasta</div>\n  <div>Boil it.</div>\n</div>\n<ul>\n  <li>2 eggs</li>\n  <li>1 cup flour</li>\n</ul>"
    assert html(body) == "Pasta\nBoil it.\n\n2 eggs\n1 cup flour"


def test_the_style_in_the_body_a_template_and_a_picture_are_not_words_of_the_note():
    body = (
        "<style>p { color: red }</style><p>one</p>"
        "<template><p>from a template</p></template><p>two</p>"
        "<svg><title>An icon</title><text>words in a picture</text></svg><p>three</p>"
    )
    assert html(body) == "one\n\ntwo\n\nthree"


def test_a_hidden_part_inside_a_hidden_part_stays_hidden_until_the_outer_one_closes():
    assert html("<noscript><template>one</template>two</noscript><p>three</p>") == "three"


def test_a_link_in_a_hidden_part_does_not_become_the_link_of_the_words_after_it():
    body = f'<template><a href="{POST}">hidden</a></template><p><a href="{REEL}">shown</a></p>'
    assert html(body) == f"shown {REEL}"


def test_a_preformatted_block_in_a_hidden_part_does_not_keep_the_line_breaks_of_the_words_after_it():
    assert html("<noscript><pre>hidden</pre></noscript><p>one\ntwo</p>") == "one two"


def test_a_preformatted_block_inside_another_keeps_its_lines_until_the_outer_one_closes():
    assert html("<pre>one<pre>two</pre>three\nfour</pre>") == "one\n\ntwo\n\nthree\nfour"


def test_a_closing_link_tag_that_was_never_opened_is_ignored():
    assert html("<p>one</a> two</p>") == "one two"


def test_a_link_inside_a_link_is_written_once_after_the_outer_words_with_the_outer_address():
    body = f'<p><a href="{REEL}">outer <a href="{POST}">inner</a> rest</a></p>'
    assert html(body) == f"outer inner {REEL} rest"


def test_a_link_is_written_after_its_words_even_when_the_same_address_was_written_before_it():
    assert html(f'<p>{REEL}</p><p><a href="{REEL}">same reel again</a></p>') == f"{REEL}\n\nsame reel again {REEL}"


def test_a_link_from_google_docs_by_way_of_google_com_without_www_is_unwrapped_too():
    wrapped = f"https://google.com/url?q={REEL}&amp;sa=D"
    assert html(f'<p><a href="{wrapped}">Garlic noodles reel</a></p>') == f"Garlic noodles reel {REEL}"


def test_the_address_of_a_link_may_have_spaces_tabs_and_line_breaks_around_it():
    assert html(f'<p><a href="  {REEL}  ">the reel</a></p>') == f"the reel {REEL}"
    assert html(f'<p><a href="\n  {REEL}\n">the reel</a></p>') == f"the reel {REEL}"
    assert html(f'<p><a href="\t{REEL}\t">the reel</a></p>') == f"the reel {REEL}"
    wrapped = f"https://www.google.com/url?q={REEL}&amp;sa=D"
    assert html(f'<p><a href="\n{wrapped}\n">the reel</a></p>') == f"the reel {REEL}"


def test_the_last_words_of_a_page_are_kept_when_they_end_in_the_middle_of_an_ampersand():
    assert note_file_text("a.html", b"<p>Mix salt&pepper") == "Mix salt&pepper"


# ---------- Word ----------

def test_the_paragraphs_of_a_word_file_come_out_as_lines():
    data = docx(para(run("Pancakes")), para(run("Mix the "), run("batter.")), para(), para(run("Fry it.")))
    assert note_file_text("a.docx", data) == "Pancakes\nMix the batter.\n\nFry it."


def test_a_self_closing_empty_paragraph_is_an_empty_line():
    data = docx(para(run("one")), '<w:p w:rsidR="00A1"/>', para(run("two")))
    assert note_file_text("a.docx", data) == "one\n\ntwo"


def test_a_tab_and_a_line_break_in_a_paragraph_are_kept():
    data = docx(para(run("flour"), "<w:r><w:tab/></w:r>", run("200g"), '<w:r><w:br/></w:r>', run("eggs"), '<w:r><w:br w:type="page"/></w:r>', run("3")))
    assert note_file_text("a.docx", data) == "flour\t200g\neggs\n3"


def test_the_letters_xml_writes_as_entities_are_turned_back():
    data = docx(para(run("Salt &amp; pepper &lt;to taste&gt; &quot;fresh&quot; &#233;")))
    assert note_file_text("a.docx", data) == 'Salt & pepper <to taste> "fresh" é'


def test_a_word_file_keeps_only_what_the_note_says_and_not_what_was_deleted_from_it():
    data = docx(para(run("kept"), '<w:del><w:r><w:delText>deleted</w:delText></w:r></w:del>'))
    assert note_file_text("a.docx", data) == "kept"


def test_the_address_of_a_hyperlink_in_a_word_file_is_written_after_its_words():
    data = docx(para(run("Saw "), hyperlink("rId5", "this reel"), run(" today")), rels=relations(rId5=REEL))
    assert note_file_text("a.docx", data) == f"Saw this reel {REEL} today"


def test_a_hyperlink_whose_words_are_its_address_is_not_written_twice():
    data = docx(para(hyperlink("rId5", REEL)), rels=relations(rId5=REEL))
    assert note_file_text("a.docx", data) == REEL


def test_the_address_in_the_relations_may_have_an_ampersand_and_other_attributes_first():
    target = "https://www.instagram.com/reel/DQ6rx2JDxFR/?igsh=abc&amp;utm_source=qr"
    data = docx(para(hyperlink("rId5", "the reel")), rels=relations(rId5=target))
    assert note_file_text("a.docx", data) == "the reel https://www.instagram.com/reel/DQ6rx2JDxFR/?igsh=abc&utm_source=qr"


def test_a_hyperlink_to_something_that_is_not_a_post_adds_nothing():
    data = docx(para(hyperlink("rId5", "my blog"), run(" and "), hyperlink("rId6", "bad id")), rels=relations(rId5="https://example.com/blog"))
    assert note_file_text("a.docx", data) == "my blog and bad id"


def test_a_word_file_without_relations_is_still_read():
    data = docx(para(run("Pancakes")), para(hyperlink("rId5", "a link")))
    assert note_file_text("a.docx", data) == "Pancakes\na link"


@pytest.mark.parametrize("line", [
    para(properties=HORIZONTAL_LINE_BORDER),
    para(HORIZONTAL_LINE_RULE),
])
def test_a_horizontal_line_in_a_word_file_is_the_line_between_two_notes(line):
    data = docx(para(run("one")), line, para(run("two")))
    assert note_file_text("a.docx", data) == "one\n---\ntwo"


def test_a_paragraph_with_words_and_a_border_is_not_a_line_between_notes():
    data = docx(para(run("boxed"), properties=HORIZONTAL_LINE_BORDER), para(run("next")))
    assert note_file_text("a.docx", data) == "boxed\nnext"


def test_the_paragraph_after_a_horizontal_line_does_not_inherit_it():
    data = docx(para(properties=HORIZONTAL_LINE_BORDER), para(), para(run("words")))
    assert note_file_text("a.docx", data) == "---\n\nwords"


@pytest.mark.parametrize("data", [
    b"", b"not a zip file at all", b"PK\x03\x04 and then nothing", b"PK" + b"\x00" * 60,
    docx(document=False), docx(document="<w:document/>")[:40],
])
def test_a_word_file_that_cannot_be_opened_is_unreadable(data):
    with pytest.raises(UnreadableFile):
        note_file_text("a.docx", data)


def test_a_word_file_whose_text_is_too_big_to_unpack_is_unreadable(monkeypatch):
    monkeypatch.setattr(folder_reader, "MAX_DOCX_TEXT_BYTES", 100)
    with pytest.raises(UnreadableFile):
        note_file_text("a.docx", docx(para(run("x" * 500))))
    monkeypatch.setattr(folder_reader, "MAX_DOCX_TEXT_BYTES", 100000)
    assert note_file_text("a.docx", docx(para(run("x" * 500)))) == "x" * 500


def test_a_word_file_whose_text_is_exactly_the_most_that_is_unpacked_is_read(monkeypatch):
    data = docx(para(run("x" * 500)))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        size = archive.getinfo("word/document.xml").file_size
    monkeypatch.setattr(folder_reader, "MAX_DOCX_TEXT_BYTES", size)
    assert note_file_text("a.docx", data) == "x" * 500
    monkeypatch.setattr(folder_reader, "MAX_DOCX_TEXT_BYTES", size - 1)
    with pytest.raises(UnreadableFile):
        note_file_text("a.docx", data)


def test_a_word_file_with_no_words_in_it_is_empty_not_unreadable():
    assert note_file_text("a.docx", docx()) == ""


def test_many_empty_paragraphs_in_a_row_are_one_empty_line():
    data = docx(para(run("one")), para(), para(), para(), para(run("two")))
    assert note_file_text("a.docx", data) == "one\n\ntwo"


def test_a_carriage_return_in_a_paragraph_is_a_line_break():
    data = docx(para(run("one"), "<w:r><w:cr/></w:r>", run("two")))
    assert note_file_text("a.docx", data) == "one\ntwo"


def test_a_horizontal_line_with_only_spaces_in_it_is_still_a_line_between_notes():
    data = docx(para(run("one")), para(run("  "), properties=HORIZONTAL_LINE_BORDER), para(run("two")))
    assert note_file_text("a.docx", data) == "one\n---\ntwo"


def test_a_relation_that_does_not_say_where_it_goes_or_what_it_is_called_is_ignored():
    rels = '<Relationships><Relationship Id="rId5" Type="x"/><Relationship Target="https://example.com/orphan"/></Relationships>'
    data = docx(para(hyperlink("rId5", "words")), rels=rels)
    assert note_file_text("a.docx", data) == "words"


def test_the_end_of_a_hyperlink_that_was_never_opened_is_ignored():
    data = docx(para(run("one"), "</w:hyperlink>", run(" two")))
    assert note_file_text("a.docx", data) == "one two"


def test_a_hyperlink_is_written_after_its_words_even_when_the_same_address_was_written_before_it():
    data = docx(para(run(REEL)), para(hyperlink("rId5", "same reel again")), rels=relations(rId5=REEL))
    assert note_file_text("a.docx", data) == f"{REEL}\nsame reel again {REEL}"


def test_bytes_that_are_not_text_in_a_word_file_are_dropped_and_the_rest_is_read():
    xml = (WORD_START + "<w:p><w:r><w:t>caf").encode() + b"\xe9" + ("</w:t></w:r></w:p>" + WORD_END).encode()
    assert note_file_text("a.docx", docx(document=xml)) == "caf"


# ---------- Word files that are damaged ----------
# A damaged zip file fails in a different way for each way it is damaged. Every one of them has to end as a
# file that is skipped, and not as an error that stops the whole folder.

def set_field(data, at, size, value):
    data[at:at + size] = value.to_bytes(size, "little")


def entries(data):
    """Where each file has its entry in the list at the end of a zip file."""
    found, at = [], data.find(b"PK\x01\x02")
    while at != -1:
        found.append(at)
        at = data.find(b"PK\x01\x02", at + 4)
    return found


def where_the_words_start(data):
    """Where the words of the first file start: after its header, which says how long its name is."""
    return 30 + int.from_bytes(data[26:28], "little") + int.from_bytes(data[28:30], "little")


def a_way_of_squeezing_it_that_nobody_knows(data, first, second):
    set_field(data, first + 10, 2, 99)


def a_password_on_it(data, first, second):
    set_field(data, first + 8, 2, 1)


def squeezed_another_way_and_broken(data, first, second):
    set_field(data, first + 10, 2, 12)  # bzip2, but what is in it is not


def a_broken_stream(data, first, second):
    data[where_the_words_start(data)] = 0x07  # a kind of block that does not exist


def a_stream_that_stops_too_soon(data, first, second):
    set_field(data, 28, 2, 5000)  # more before the words of the first file than the file has
    set_field(data, second + 42, 4, 0x7FFFFFFF)  # and the second file is far away, so the two do not overlap


def a_list_that_starts_before_the_file(data, first, second):
    at = data.rindex(b"PK\x05\x06") + 16
    set_field(data, at, 4, int.from_bytes(data[at:at + 4], "little") + 32)


def a_name_that_is_not_text(data, first, second):
    set_field(data, first + 8, 2, 0x0800)  # the name is said to be UTF-8
    data[first + 46] = 0xFF  # and its first byte cannot be


def lzma_that_is_broken(data, first, second):
    start = where_the_words_start(data)
    data[start + 9:start + 17] = b"\xff" * 8


# what is done to the file, how the file was squeezed, and the error the zip module gives for it
DAMAGED_WORD_FILES = {
    "a way of squeezing it that nobody knows": (a_way_of_squeezing_it_that_nobody_knows, zipfile.ZIP_DEFLATED, NotImplementedError),
    "a password on it": (a_password_on_it, zipfile.ZIP_DEFLATED, RuntimeError),
    "squeezed another way and broken": (squeezed_another_way_and_broken, zipfile.ZIP_DEFLATED, OSError),
    "a broken stream": (a_broken_stream, zipfile.ZIP_DEFLATED, zlib.error),
    "a stream that stops too soon": (a_stream_that_stops_too_soon, zipfile.ZIP_DEFLATED, EOFError),
    "a list that starts before the file": (a_list_that_starts_before_the_file, zipfile.ZIP_DEFLATED, ValueError),
    "a name that is not text": (a_name_that_is_not_text, zipfile.ZIP_DEFLATED, UnicodeDecodeError),
    "lzma that is broken": (lzma_that_is_broken, zipfile.ZIP_LZMA, lzma.LZMAError),
}


def damaged(name):
    damage, method, _ = DAMAGED_WORD_FILES[name]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        archive.writestr("word/document.xml", WORD_START + para(run("Garlic noodles ")) * 20 + WORD_END)
        archive.writestr("word/_rels/document.xml.rels", relations(rId1=REEL))
    data = bytearray(buffer.getvalue())
    first, second = entries(data)
    damage(data, first, second)
    return bytes(data)


@pytest.mark.parametrize("name", DAMAGED_WORD_FILES)
def test_a_word_file_that_is_damaged_in_this_way_is_unreadable(name):
    with pytest.raises(UnreadableFile):
        note_file_text("a.docx", damaged(name))


@pytest.mark.parametrize("name", DAMAGED_WORD_FILES)
def test_a_file_damaged_in_this_way_fails_the_way_it_is_meant_to_when_it_is_opened_as_a_zip_file(name):
    # So that each case above is known to reach the part of the reader that is meant for it.
    with pytest.raises(DAMAGED_WORD_FILES[name][2]):
        with zipfile.ZipFile(io.BytesIO(damaged(name))) as archive:
            archive.read("word/document.xml")


def test_damaged_word_files_are_skipped_and_counted_and_the_rest_of_the_folder_is_read():
    files = [file(f"damaged{i}.docx", damaged(name)) for i, name in enumerate(DAMAGED_WORD_FILES)] + [file("pasta.txt", REEL)]
    found = read_folder(files)
    assert [item["url"] for item in found.items] == [REEL]
    assert (found.files_read, found.files_skipped) == (1, len(DAMAGED_WORD_FILES))


# ---------- a whole folder ----------

def test_every_recipe_in_every_file_is_listed_in_the_order_of_the_file_names():
    found = read_folder([
        file("Recipes/b-link.txt", POST),
        file("Recipes/a-recipe.md", RECIPE),
        file("Recipes/C-link.txt", TIKTOK),
    ])
    assert [(item["url"], item.get("kind")) for item in found.items] == [("", "note"), (POST, None), (TIKTOK, None)]
    assert found.items[0]["title"] == "Garlic noodles"
    assert found.items[0]["platform"] == "notes"


def test_the_same_folder_in_another_order_gives_the_same_list():
    files = [file("c.txt", TIKTOK), file("a.md", RECIPE), file("b.txt", POST)]
    assert read_folder(files) == read_folder(list(reversed(files)))


def test_a_file_can_hold_several_notes_apart_by_a_line_of_dashes():
    found = read_folder([file("all.md", RECIPE + "\n---\n" + REEL + "\n\n***\n" + TIKTOK)])
    assert [item["url"] for item in found.items] == ["", REEL, TIKTOK]
    assert found.files_read == 1


def test_front_matter_between_dashes_is_a_note_that_is_left_out_and_the_recipe_after_it_is_read():
    found = read_folder([file("pasta.md", "---\ntitle: Pasta\ntags: dinner\n---\n" + RECIPE)])
    assert [item.get("kind") for item in found.items] == ["note"]
    assert found.left_out == 1


def test_a_recipe_found_in_two_files_is_listed_once():
    found = read_folder([file("a.txt", REEL), file("b.txt", REEL + "\n" + POST), file("c.md", RECIPE), file("d.md", RECIPE.upper().lower())])
    assert [item["url"] for item in found.items] == [REEL, POST, ""]


def test_a_recipe_written_out_is_listed_instead_of_a_bare_link_to_its_post_in_another_file():
    written = RECIPE + "\n" + REEL
    found = read_folder([file("a.txt", REEL + "\n" + POST), file("b.txt", written)])
    assert [item["url"] for item in found.items] == [REEL, POST]
    assert found.items[0]["kind"] == "note"
    assert found.items[0]["text"] == written


def test_the_files_the_notes_are_in_are_counted_and_so_are_the_notes_left_out():
    found = read_folder([
        file("a.txt", RECIPE),
        file("b.txt", "buy butter\n---\nbuy milk\n---\n" + REEL),
        file("c.txt", "only shopping"),
        file("photo.jpg", b"\xff\xd8"),
        file("sub/.hidden.txt", REEL),
    ])
    assert (found.files_read, found.files_skipped, found.left_out) == (3, 2, 3)
    assert len(found.items) == 2


def test_an_empty_file_is_read_and_has_nothing_in_it():
    found = read_folder([file("empty.txt", ""), file("a.txt", REEL)])
    assert (found.files_read, found.files_skipped, found.left_out) == (2, 0, 0)


def test_a_file_that_cannot_be_read_is_skipped_and_the_others_are_still_read():
    found = read_folder([file("broken.docx", b"not a zip"), file("fine.txt", REEL), file("fine.docx", docx(para(run(POST))))])
    assert [item["url"] for item in found.items] == [POST, REEL]
    assert (found.files_read, found.files_skipped) == (2, 1)


def test_text_html_and_word_files_in_one_folder_are_all_read():
    found = read_folder([
        file("a/one.md", REEL),
        file("a/two.html", f"<p>{POST}</p>"),
        file("b/three.docx", docx(para(run(TIKTOK)))),
        file("b/four.txt", "https://www.instagram.com/reel/C0000000000/"),
    ])
    assert len(found.items) == 4
    assert found.files_read == 4


def test_a_folder_with_no_notes_in_it_is_explained():
    with pytest.raises(ImportFileError) as error:
        read_folder([file("photo.jpg", b"x"), file("data.json", "{}"), file(".hidden.txt", REEL)])
    assert str(error.value) == NO_NOTE_FILES


def test_a_folder_with_nothing_in_it_is_explained():
    with pytest.raises(ImportFileError) as error:
        read_folder([])
    assert str(error.value) == NO_NOTE_FILES


def test_a_folder_where_no_note_can_be_opened_is_explained_like_one_with_no_notes():
    with pytest.raises(ImportFileError) as error:
        read_folder([file("a.docx", b"not a zip"), file("b.docx", b"")])
    assert str(error.value) == NO_NOTE_FILES


def test_a_folder_of_notes_with_nothing_to_import_says_what_a_note_needs():
    with pytest.raises(ImportFileError) as error:
        read_folder([file("a.txt", "buy butter"), file("b.md", "x" * 6000), file("c.txt", "")])
    assert str(error.value) == NOTHING_IN_FOLDER
    assert "80 to 5,000 characters" in NOTHING_IN_FOLDER
    assert "---" in NOTHING_IN_FOLDER


def test_a_folder_with_more_notes_than_can_be_read_at_once_is_refused_and_says_how_many():
    # The files that are not notes are not counted: only the notes are too many.
    files = [file(f"note{i}.txt", REEL) for i in range(MAX_FOLDER_FILES + 1)] + [file(f"photo{i}.jpg", b"x") for i in range(3)]
    with pytest.raises(ImportFileError) as error:
        read_folder(files)
    assert f"{MAX_FOLDER_FILES + 1} notes" in str(error.value)
    assert f"{MAX_FOLDER_FILES}," in str(error.value)


def test_a_folder_with_exactly_the_most_notes_is_read():
    files = [file(f"note{i}.txt", f"https://www.instagram.com/reel/C{i:010d}/") for i in range(MAX_FOLDER_FILES)]
    assert len(read_folder(files).items) == MAX_FOLDER_FILES


def test_files_that_are_not_notes_do_not_count_toward_the_most_notes():
    files = [file(f"note{i}.txt", REEL) for i in range(MAX_FOLDER_FILES)] + [file(f"p{i}.jpg", b"x") for i in range(50)]
    found = read_folder(files)
    assert found.files_skipped == 50


def test_the_most_notes_a_folder_can_have_is_five_hundred_and_the_most_a_file_can_be_is_ten_megabytes():
    assert MAX_FOLDER_FILES == 500
    assert MAX_NOTE_FILE_BYTES == 10 * 1024 * 1024


def test_the_most_the_words_of_a_word_file_can_be_once_unpacked_is_twenty_megabytes():
    assert folder_reader.MAX_DOCX_TEXT_BYTES == 20 * 1024 * 1024
