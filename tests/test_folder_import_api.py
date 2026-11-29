"""
The folder import as the page uses it: the files of a folder go up together, each under its path in the
folder, and what they hold comes back as a preview. What is chosen on the preview is then imported by
the same route as pasted notes. Each case goes through the real routes with a temporary database; the
model and TikTok are never contacted.
"""

import io
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import app as app_module  # noqa: E402
import db  # noqa: E402
import folder_reader  # noqa: E402
import limits  # noqa: E402
from folder_reader import NO_NOTE_FILES, NOTHING_IN_FOLDER  # noqa: E402

REEL = "https://www.instagram.com/reel/DQ6rx2JDxFR/"
POST = "https://www.instagram.com/p/fA9uwTtkSN/"
TIKTOK = "https://www.tiktok.com/@chef/video/7123456789"
RECIPE = (
    "Garlic noodles\n\n"
    "Ingredients: 200g noodles, 4 cloves garlic, 2 tbsp soy sauce, 2 tbsp butter\n"
    "Boil the noodles. Fry the garlic in the butter, add the soy sauce and toss it all together."
)
OTHER_RECIPE = RECIPE.replace("Garlic noodles", "Chili noodles")


@pytest.fixture
def client(monkeypatch):
    for name in ("WRITE_LIMIT_PER_MINUTE", "AUTH_LIMIT_PER_15_MIN", "DAILY_SIGNUP_LIMIT", "DAILY_AI_LIMIT", "MAX_BULK_LINKS"):
        monkeypatch.delenv(name, raising=False)
    limits._recent_requests.clear()
    limits._recent_auth_attempts.clear()
    contacted = []

    def tiktok(url):
        contacted.append(url)
        raise app_module.TikTokFetchError("not reachable in tests")

    monkeypatch.setattr(app_module, "fetch_tiktok_data", tiktok)

    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(db, "DB_PATH", Path(tmpdir) / "test.db")
        db.init_db()
        app_module.app.config["TESTING"] = True
        test_client = app_module.app.test_client()
        test_client.post("/signup", data={"email": "cook@example.com", "password": "correct-horse"})
        test_client.tiktok_contacted = contacted
        yield test_client


@pytest.fixture
def other_client(client):
    other = app_module.app.test_client()
    other.post("/signup", data={"email": "other@example.com", "password": "correct-horse"})
    return other


@pytest.fixture
def reading(monkeypatch):
    """A stand-in for the model. It records what it was given, and reads every recipe as Pancakes."""
    given = []

    def read(text, kind):
        given.append((text, kind))
        return {"title": "Pancakes", "ingredients": ["flour", "eggs"], "directions": ["Mix", "Fry"]}

    monkeypatch.setattr(app_module, "extract_recipe", read)
    return given


def word_file(*paragraphs, links=None):
    """A .docx with these paragraphs, laid out like a real one. links is {id: address} for its hyperlinks."""
    body = "".join(paragraphs)
    rels = "".join(f'<Relationship Id="{i}" Type="x" Target="{target}" TargetMode="External" />' for i, target in (links or {}).items())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="w" xmlns:r="r"><w:body>' + body + "</w:body></w:document>",
        )
        archive.writestr("word/_rels/document.xml.rels", "<Relationships>" + rels + "</Relationships>")
    return buffer.getvalue()


def line(text):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def link(link_id, text):
    return f'<w:p><w:hyperlink r:id="{link_id}"><w:r><w:t>{text}</w:t></w:r></w:hyperlink></w:p>'


def preview_folder(client, *files):
    """Sends the folder's files, each as (path in the folder, content), the way the page does."""
    sent = [(io.BytesIO(content.encode() if isinstance(content, str) else content), name) for name, content in files]
    return client.post("/api/recipes/folder-preview", data={"files": sent}, content_type="multipart/form-data")


def all_recipes(client):
    return sorted(client.get("/api/recipes").get_json(), key=lambda r: r["id"])


# ---------- the preview ----------

def test_the_preview_lists_what_the_notes_in_the_folder_hold_in_the_order_of_the_file_names(client):
    response = preview_folder(client, ("Recipes/links.txt", f"{REEL}\n{TIKTOK}"), ("Recipes/garlic.md", RECIPE))
    body = response.get_json()

    assert response.status_code == 200
    assert [(item.get("kind"), item["url"], item["platform"]) for item in body["links"]] == [
        ("note", "", "notes"), (None, REEL, "instagram"), (None, TIKTOK, "tiktok"),
    ]
    assert body["links"][0]["title"] == "Garlic noodles"
    assert body["links"][0]["text"] == RECIPE
    assert [item["already_saved"] for item in body["links"]] == [False, False, False]
    assert (body["files_read"], body["files_skipped"], body["skipped"]) == (2, 0, 0)


def test_the_preview_saves_nothing_and_contacts_nobody(client, reading):
    preview_folder(client, ("a.md", RECIPE), ("b.txt", f"{REEL}\n{TIKTOK}"))
    assert all_recipes(client) == []
    assert client.tiktok_contacted == []
    assert reading == []


def test_the_preview_says_how_many_can_be_imported_at_once_and_still_lists_them_all(client, monkeypatch):
    monkeypatch.setenv("MAX_BULK_LINKS", "2")
    body = preview_folder(client, ("a.txt", f"{REEL}\n{POST}\n{TIKTOK}")).get_json()
    assert body["limit"] == 2
    assert len(body["links"]) == 3


def test_the_preview_has_a_limit_of_zero_when_no_limit_is_set(client):
    assert preview_folder(client, ("a.txt", REEL)).get_json()["limit"] == 0


def test_files_that_are_not_notes_are_skipped_and_counted(client):
    body = preview_folder(
        client,
        ("Recipes/pasta.txt", REEL),
        ("Recipes/photo.jpg", b"\xff\xd8\xff"),
        ("Recipes/saved_posts.json", f'["{POST}"]'),
        ("Recipes/.DS_Store", b"junk"),
        ("Recipes/.obsidian/notes.md", POST),
        ("Recipes/~$pasta.docx", b"lock"),
        ("__MACOSX/Recipes/._pasta.txt", b"fork"),
    ).get_json()
    assert [item["url"] for item in body["links"]] == [REEL]
    assert (body["files_read"], body["files_skipped"]) == (1, 6)


def test_a_file_too_big_to_be_a_note_is_skipped_and_counted(client, monkeypatch):
    monkeypatch.setattr(folder_reader, "MAX_NOTE_FILE_BYTES", 200)
    body = preview_folder(client, ("small.txt", REEL), ("big.txt", POST + "\n" + "x" * 500)).get_json()
    assert [item["url"] for item in body["links"]] == [REEL]
    assert (body["files_read"], body["files_skipped"]) == (1, 1)


def test_a_file_without_a_name_is_skipped_and_counted(client):
    # What a browser sends for a file chooser that has nothing chosen: a file with no name and nothing in it.
    body = preview_folder(client, ("", b""), ("pasta.txt", REEL)).get_json()
    assert [item["url"] for item in body["links"]] == [REEL]
    assert (body["files_read"], body["files_skipped"]) == (1, 1)


def test_a_file_that_cannot_be_opened_is_skipped_and_the_others_are_still_listed(client):
    body = preview_folder(client, ("broken.docx", b"not a zip"), ("pasta.txt", REEL)).get_json()
    assert [item["url"] for item in body["links"]] == [REEL]
    assert (body["files_read"], body["files_skipped"]) == (1, 1)


def test_the_notes_left_out_of_the_files_are_counted(client):
    body = preview_folder(client, ("a.md", "buy butter\n---\n" + RECIPE + "\n---\nbuy milk"), ("b.txt", "only shopping")).get_json()
    assert len(body["links"]) == 1
    assert (body["files_read"], body["skipped"]) == (2, 3)


def test_word_html_markdown_and_text_files_in_folders_inside_the_folder_are_all_read(client):
    body = preview_folder(
        client,
        ("Notes/Dinners/noodles.docx", word_file(line(RECIPE.replace("\n", " ")))),
        ("Notes/Dinners/Lunch/cake.html", f'<p>Cake</p><p><a href="{REEL}">the reel</a></p>'),
        ("Notes/links.md", f"[the post]({POST})"),
        ("Notes/tiktok.txt", TIKTOK),
    ).get_json()
    assert body["files_read"] == 4
    assert sorted(item["url"] for item in body["links"]) == sorted(["", REEL, POST, TIKTOK])


def test_the_links_in_a_word_file_are_found_by_their_hyperlinks(client):
    document = word_file(line("Garlic noodles"), link("rId1", "the reel"), line("Boil the noodles and toss them in the garlic fried in butter with soy sauce."), links={"rId1": REEL})
    body = preview_folder(client, ("noodles.docx", document)).get_json()
    assert [(item.get("kind"), item["url"]) for item in body["links"]] == [("note", REEL)]


def test_a_horizontal_line_in_a_word_file_separates_two_notes(client):
    rule = '<w:p><w:pPr><w:pBdr><w:bottom w:val="single"/></w:pBdr></w:pPr></w:p>'
    body = preview_folder(client, ("all.docx", word_file(link("rId1", "first"), rule, link("rId2", "second"), links={"rId1": REEL, "rId2": POST}))).get_json()
    assert [item["url"] for item in body["links"]] == [REEL, POST]


# ---------- what is saved already ----------

def test_the_preview_marks_the_posts_and_the_notes_already_saved(client, reading):
    client.post("/api/recipes", json={"url": REEL})
    client.post("/api/recipes/bulk-import", json={"notes": [RECIPE]})
    body = preview_folder(client, ("a.md", RECIPE.upper()), ("b.txt", f"{REEL}\n{POST}")).get_json()
    assert [(item["url"], item["already_saved"]) for item in body["links"]] == [("", True), (REEL, True), (POST, False)]


def test_the_preview_does_not_mark_what_only_someone_else_saved(client, other_client, reading):
    other_client.post("/api/recipes", json={"url": REEL})
    other_client.post("/api/recipes/bulk-import", json={"notes": [RECIPE]})
    body = preview_folder(client, ("a.md", RECIPE), ("b.txt", REEL)).get_json()
    assert [item["already_saved"] for item in body["links"]] == [False, False]


# ---------- importing what the preview listed ----------

def test_what_the_preview_lists_is_imported_by_the_same_route_as_pasted_notes(client, reading):
    listed = preview_folder(client, ("a.md", RECIPE), ("b.txt", f"{POST}\n{TIKTOK}"), ("c.md", OTHER_RECIPE)).get_json()["links"]
    chosen_notes = [item["text"] for item in listed if item.get("kind") == "note"]
    chosen_links = [item["url"] for item in listed if "kind" not in item]

    response = client.post("/api/recipes/bulk-import", json={"links": chosen_links, "notes": chosen_notes})
    summary = response.get_json()

    assert response.status_code == 200
    assert (summary["total_found"], len(summary["recipe_ids"])) == (4, 4)
    assert [(r["source_url"], r["platform"]) for r in all_recipes(client)] == [
        (POST, "instagram"), (TIKTOK, "tiktok"), ("", "notes"), ("", "notes"),
    ]
    assert [(text, kind) for text, kind in reading] == [(RECIPE, "note"), (OTHER_RECIPE, "note")]
    assert client.tiktok_contacted == [TIKTOK]


def test_every_note_the_preview_lists_from_a_word_or_html_file_can_be_imported(client, reading):
    spaced = RECIPE.replace("\n", "\n\n")
    listed = preview_folder(
        client,
        ("a.docx", word_file(link("rId1", "Garlic noodles"), line(spaced.splitlines()[2] + " " + spaced.splitlines()[4]), links={"rId1": REEL})),
        ("b.html", f'<h1>Chili noodles</h1><ul><li>200g noodles</li><li>4 chilies</li></ul><p>{OTHER_RECIPE.splitlines()[-1]}</p><a href="{POST}">source</a>'),
    ).get_json()["links"]
    notes = [item["text"] for item in listed if item.get("kind") == "note"]
    assert len(notes) == 2

    response = client.post("/api/recipes/bulk-import", json={"notes": notes})
    assert response.status_code == 200
    assert len(response.get_json()["recipe_ids"]) == 2


def test_importing_the_same_folder_again_saves_nothing_new(client, reading):
    files = [("a.md", RECIPE), ("b.txt", f"{REEL}\n{POST}")]

    def import_all():
        listed = preview_folder(client, *files).get_json()["links"]
        return client.post("/api/recipes/bulk-import", json={
            "links": [item["url"] for item in listed if "kind" not in item],
            "notes": [item["text"] for item in listed if item.get("kind") == "note"],
        }).get_json()

    assert len(import_all()["recipe_ids"]) == 3
    assert import_all()["recipe_ids"] == []
    assert len(all_recipes(client)) == 3


# ---------- what is refused ----------

def test_a_request_without_files_is_refused(client):
    assert client.post("/api/recipes/folder-preview", data={}, content_type="multipart/form-data").status_code == 400
    response = client.post("/api/recipes/folder-preview", data={"files": "not a file"}, content_type="multipart/form-data")
    assert response.status_code == 400
    assert response.get_json() == {"error": "No folder uploaded"}


def test_a_request_that_is_not_a_form_is_refused(client):
    assert client.post("/api/recipes/folder-preview", json={"files": []}).status_code == 400


def test_a_folder_with_no_notes_in_it_is_explained(client):
    response = preview_folder(client, ("photo.jpg", b"x"), ("data.json", "{}"), (".hidden.txt", REEL))
    assert response.status_code == 422
    assert response.get_json() == {"error": NO_NOTE_FILES}


def test_a_folder_where_no_note_can_be_opened_is_explained(client):
    response = preview_folder(client, ("a.docx", b"not a zip"))
    assert (response.status_code, response.get_json()) == (422, {"error": NO_NOTE_FILES})


def test_a_folder_of_notes_with_nothing_to_import_is_explained(client):
    response = preview_folder(client, ("a.txt", "buy butter"), ("b.md", ""))
    assert (response.status_code, response.get_json()) == (422, {"error": NOTHING_IN_FOLDER})


def test_a_folder_with_too_many_notes_is_refused_before_anything_is_read(client, monkeypatch):
    monkeypatch.setattr(folder_reader, "MAX_FOLDER_FILES", 2)
    response = preview_folder(client, ("a.txt", REEL), ("b.txt", POST), ("c.txt", TIKTOK))
    assert response.status_code == 422
    assert "3 notes" in response.get_json()["error"]
    assert preview_folder(client, ("a.txt", REEL), ("b.txt", POST), ("c.jpg", b"x")).status_code == 200


def test_a_folder_over_the_size_limit_is_refused_and_says_it_is_the_folder_that_is_too_big(client, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "MAX_CONTENT_LENGTH", 2000)
    response = preview_folder(client, ("a.txt", REEL + " " * 5000))
    assert response.status_code == 413
    assert response.get_json() == {"error": "That folder is too big to import (the limit is 50 MB)"}


def test_a_file_over_the_size_limit_still_says_it_is_the_file_that_is_too_big(client, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "MAX_CONTENT_LENGTH", 2000)
    response = client.post("/api/recipes/import-preview", data={"file": (io.BytesIO(b" " * 5000), "saved_posts.json")}, content_type="multipart/form-data")
    assert response.status_code == 413
    assert response.get_json() == {"error": "That file is too big to import (the limit is 50 MB)"}


def test_the_preview_is_for_people_who_are_logged_in(client):
    stranger = app_module.app.test_client()
    response = stranger.post(
        "/api/recipes/folder-preview", data={"files": [(io.BytesIO(REEL.encode()), "a.txt")]}, content_type="multipart/form-data",
    )
    assert (response.status_code, response.get_json()) == (401, {"error": "Please log in"})
