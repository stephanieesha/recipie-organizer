"""
The source tag an imported recipe carries: how the tag is worded, that a recipe keeps it however it
is changed afterwards, and that a database from before tags existed is upgraded without losing a recipe.
These tests use a temporary database; the same ones run on PostgreSQL when DATABASE_URL is set.
"""

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import db  # noqa: E402
from category_storage import add_category  # noqa: E402
from db import get_connection, init_db  # noqa: E402
from import_source import (  # noqa: E402
    CHOSEN_FILES, MAX_SOURCE_CHARS, PASTED_NOTES, clean_source, file_source, folder_source,
)
from recipe_storage import (  # noqa: E402
    add_recipe, get_recipe, get_recipes, get_recipes_by_category, mark_recipe_needs_manual,
    set_recipe_category, set_recipe_thumbnail, update_recipe_extracted, update_recipe_manual,
)

ON_POSTGRES = bool(os.environ.get("DATABASE_URL"))


# ---------- how a tag is worded ----------

def test_a_file_is_tagged_with_its_name():
    assert file_source("saved_posts.json") == "File: saved_posts.json"


def test_a_file_is_tagged_with_its_name_and_not_the_folders_it_was_in():
    assert file_source("exports/2026/saved_posts.json") == "File: saved_posts.json"


@pytest.mark.parametrize("name", ["", None, "folder/"])
def test_a_file_with_no_name_is_tagged_as_a_file_and_nothing_more(name):
    assert file_source(name) == "File"


def test_spaces_and_line_breaks_in_a_name_become_single_spaces():
    assert file_source("my   recipes\n.txt") == "File: my recipes .txt"


def test_a_folder_is_tagged_with_the_name_of_the_folder_that_was_chosen():
    assert folder_source(["Recipes/pasta.md", "Recipes/Dinners/curry.md"]) == "Folder: Recipes"


def test_a_folder_is_named_by_the_first_file_that_has_a_path():
    assert folder_source(["", "Recipes/pasta.md"]) == "Folder: Recipes"


def test_a_path_that_starts_with_a_slash_still_names_the_folder():
    assert folder_source(["/Recipes/pasta.md"]) == "Folder: Recipes"


@pytest.mark.parametrize("names", [["pasta.md", "curry.md"], [], [""], ["", "/"]])
def test_files_chosen_one_by_one_have_no_folder_and_are_tagged_as_chosen_files(names):
    assert folder_source(names) == CHOSEN_FILES == "Chosen files"


def test_pasted_notes_are_tagged_as_pasted_notes():
    assert PASTED_NOTES == "Pasted notes"


@pytest.mark.parametrize("make", [file_source, lambda name: folder_source([name + "/a.md"])])
def test_a_long_name_is_cut_short_so_the_whole_tag_fits(make):
    tag = make("x" * 500)
    assert len(tag) == MAX_SOURCE_CHARS
    assert tag.endswith("x...")


def test_a_name_that_just_fits_is_not_cut():
    room = MAX_SOURCE_CHARS - len("File: ")
    assert file_source("x" * room) == "File: " + "x" * room
    assert file_source("x" * (room + 1)).endswith("...")


def test_the_tags_are_never_longer_than_the_most_a_request_may_name():
    assert MAX_SOURCE_CHARS == 100


@pytest.mark.parametrize("tag", [
    file_source("saved_posts.json"),
    file_source("x" * 500),
    folder_source(["Recipes/a.md"]),
    folder_source(["x" * 500 + "/a.md"]),
    CHOSEN_FILES,
    PASTED_NOTES,
])
def test_every_tag_the_server_gives_is_one_it_accepts_back_unchanged(tag):
    assert clean_source(tag) == tag


# ---------- the source a request names ----------

@pytest.mark.parametrize("value", [None, "", "   ", "\n\t"])
def test_a_request_that_names_no_source_has_none(value):
    assert clean_source(value) is None


def test_spaces_in_the_source_of_a_request_are_tidied():
    assert clean_source("  Pasted   notes \n") == "Pasted notes"


def test_a_source_of_exactly_the_most_characters_is_accepted():
    assert clean_source("x" * MAX_SOURCE_CHARS) == "x" * MAX_SOURCE_CHARS


def test_a_source_longer_than_the_most_characters_is_refused():
    with pytest.raises(ValueError):
        clean_source("x" * (MAX_SOURCE_CHARS + 1))


def test_the_length_of_a_source_is_counted_after_it_is_tidied():
    assert clean_source("x" * MAX_SOURCE_CHARS + "      ") == "x" * MAX_SOURCE_CHARS


@pytest.mark.parametrize("value", [5, 1.5, True, False, 0, ["Pasted notes"], {"name": "x"}])
def test_a_source_that_is_not_text_is_refused(value):
    with pytest.raises(ValueError):
        clean_source(value)


# ---------- a recipe keeps its tag ----------

@pytest.fixture
def conn():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        init_db(db_path)
        connection = get_connection(db_path)
        yield connection
        connection.close()


LINK = "https://www.instagram.com/reel/AAA/"


def test_a_recipe_added_without_a_source_has_none(conn):
    assert add_recipe(conn, LINK, "instagram")["import_source"] is None


def test_a_recipe_added_with_a_source_has_it(conn):
    recipe = add_recipe(conn, LINK, "instagram", import_source="File: saved_posts.json")
    assert recipe["import_source"] == "File: saved_posts.json"
    assert get_recipe(conn, recipe["id"])["import_source"] == "File: saved_posts.json"


def test_a_recipe_added_with_a_title_and_a_source_has_both(conn):
    recipe = add_recipe(conn, "", "notes", caption_raw="Garlic noodles", title="Garlic noodles", import_source=PASTED_NOTES)
    assert (recipe["title"], recipe["import_source"]) == ("Garlic noodles", "Pasted notes")


def test_the_tag_is_kept_exactly_as_given(conn):
    tag = "Folder: Mum's recipes (2026) & more <b>"
    assert add_recipe(conn, LINK, "instagram", import_source=tag)["import_source"] == tag


def test_the_tag_is_kept_when_the_recipe_is_read(conn):
    recipe = add_recipe(conn, LINK, "instagram", import_source="Pasted notes")
    done = update_recipe_extracted(conn, recipe["id"], "Pancakes", ["flour"], ["Fry"])
    assert (done["status"], done["import_source"]) == ("extracted", "Pasted notes")


def test_the_tag_is_kept_when_the_recipe_could_not_be_read(conn):
    recipe = add_recipe(conn, LINK, "instagram", import_source="Pasted notes")
    stuck = mark_recipe_needs_manual(conn, recipe["id"])
    assert (stuck["status"], stuck["import_source"]) == ("needs_manual", "Pasted notes")


def test_the_tag_is_kept_when_the_recipe_is_edited(conn):
    recipe = add_recipe(conn, LINK, "instagram", import_source="Pasted notes")
    edited = update_recipe_manual(conn, recipe["id"], "Pancakes", ["flour"], ["Fry"])
    assert edited["import_source"] == "Pasted notes"


def test_the_tag_is_kept_when_the_recipe_is_given_a_category_or_a_picture(conn):
    recipe = add_recipe(conn, LINK, "instagram", import_source="Pasted notes")
    category = add_category(conn, "Dinner")
    assert set_recipe_category(conn, recipe["id"], category["id"])["import_source"] == "Pasted notes"
    assert set_recipe_thumbnail(conn, recipe["id"], "https://example.com/a.jpg")["import_source"] == "Pasted notes"


def test_every_listing_of_recipes_has_the_tag(conn):
    category = add_category(conn, "Dinner")
    tagged = add_recipe(conn, LINK, "instagram", category_id=category["id"], import_source="File: a.txt")
    by_hand = add_recipe(conn, "https://www.instagram.com/reel/BBB/", "instagram", category_id=category["id"])

    assert {r["id"]: r["import_source"] for r in get_recipes(conn)} == {tagged["id"]: "File: a.txt", by_hand["id"]: None}
    assert {r["id"]: r["import_source"] for r in get_recipes_by_category(conn, category["id"])} == {
        tagged["id"]: "File: a.txt", by_hand["id"]: None,
    }


# ---------- a database from before tags existed ----------

def recipe_columns(conn):
    if ON_POSTGRES:
        rows = conn.execute("SELECT column_name AS name FROM information_schema.columns WHERE table_name = 'recipes'").fetchall()
    else:
        rows = conn.execute("PRAGMA table_info(recipes)").fetchall()
    return {row["name"] for row in rows}


@pytest.mark.skipif(ON_POSTGRES, reason="the SQLite upgrade path; PostgreSQL has its own test below")
def test_an_old_sqlite_database_gets_the_column_and_keeps_its_recipes():
    before = db.SQLITE_SCHEMA.replace(",\n    import_source TEXT", "")
    assert before != db.SQLITE_SCHEMA, "the schema no longer ends the recipes table with import_source"

    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "old.db"
        old = sqlite3.connect(path)
        old.executescript(before)
        old.execute("INSERT INTO recipes (source_url, platform, title) VALUES ('https://example.com', 'tiktok', 'Jollof')")
        old.commit()
        assert "import_source" not in {row[1] for row in old.execute("PRAGMA table_info(recipes)")}
        old.close()

        init_db(path)
        init_db(path)  # running it again changes nothing

        conn = get_connection(path)
        try:
            row = conn.execute("SELECT title, import_source FROM recipes").fetchone()
            assert (row["title"], row["import_source"]) == ("Jollof", None)
            assert get_recipes(conn)[0]["import_source"] is None
            assert add_recipe(conn, LINK, "instagram", import_source="Pasted notes")["import_source"] == "Pasted notes"

            with tempfile.TemporaryDirectory() as fresh_dir:
                init_db(Path(fresh_dir) / "new.db")
                fresh = get_connection(Path(fresh_dir) / "new.db")
                try:
                    assert recipe_columns(conn) == recipe_columns(fresh)
                finally:
                    fresh.close()
        finally:
            conn.close()


@pytest.mark.skipif(not ON_POSTGRES, reason="the PostgreSQL upgrade path; run with DATABASE_URL set")
def test_an_old_postgresql_database_gets_the_column_and_keeps_its_recipes():
    conn = get_connection()
    try:
        columns = recipe_columns(conn)
        assert "import_source" in columns
        conn.execute("INSERT INTO recipes (source_url, platform, title) VALUES ('https://example.com', 'tiktok', 'Jollof')")
        conn.execute("ALTER TABLE recipes DROP COLUMN import_source")
        conn.commit()
        assert "import_source" not in recipe_columns(conn)
    finally:
        conn.close()

    init_db()
    init_db()  # running it again changes nothing

    conn = get_connection()
    try:
        assert recipe_columns(conn) == columns
        row = conn.execute("SELECT title, import_source FROM recipes").fetchone()
        assert (row["title"], row["import_source"]) == ("Jollof", None)
        assert add_recipe(conn, LINK, "instagram", import_source="Pasted notes")["import_source"] == "Pasted notes"
    finally:
        conn.close()
