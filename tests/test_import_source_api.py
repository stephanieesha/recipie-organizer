"""
The source tag as the page uses it: each preview names where its recipes came from, the page hands that
name back with what was ticked, and every recipe the import saves carries it. Each case goes through the
real routes with a temporary database; the model and TikTok are never contacted.
"""

import io
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import app as app_module  # noqa: E402
import db  # noqa: E402
import limits  # noqa: E402
from import_source import MAX_SOURCE_CHARS  # noqa: E402

REEL = "https://www.instagram.com/reel/DQ6rx2JDxFR/"
POST = "https://www.instagram.com/p/fA9uwTtkSN/"
TIKTOK = "https://www.tiktok.com/@chef/video/7123456789"
RECIPE = (
    "Garlic noodles\n\n"
    "Ingredients: 200g noodles, 4 cloves garlic, 2 tbsp soy sauce, 2 tbsp butter\n"
    "Boil the noodles. Fry the garlic in the butter, add the soy sauce and toss it all together."
)
OTHER_RECIPE = RECIPE.replace("Garlic noodles", "Chili noodles")

IMPORT = "/api/recipes/bulk-import"
NOT_NAMED = object()


@pytest.fixture
def client(monkeypatch):
    for name in ("WRITE_LIMIT_PER_MINUTE", "AUTH_LIMIT_PER_15_MIN", "DAILY_SIGNUP_LIMIT", "DAILY_AI_LIMIT", "MAX_BULK_LINKS"):
        monkeypatch.delenv(name, raising=False)
    limits._recent_requests.clear()
    limits._recent_auth_attempts.clear()

    def tiktok(url):
        raise app_module.TikTokFetchError("not reachable in tests")

    monkeypatch.setattr(app_module, "fetch_tiktok_data", tiktok)

    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(db, "DB_PATH", Path(tmpdir) / "test.db")
        db.init_db()
        app_module.app.config["TESTING"] = True
        test_client = app_module.app.test_client()
        test_client.post("/signup", data={"email": "cook@example.com", "password": "correct-horse"})
        yield test_client


@pytest.fixture
def other_client(client):
    other = app_module.app.test_client()
    other.post("/signup", data={"email": "other@example.com", "password": "correct-horse"})
    return other


@pytest.fixture
def reading(monkeypatch):
    """A stand-in for the model, which reads every recipe as Pancakes."""
    monkeypatch.setattr(
        app_module, "extract_recipe",
        lambda text, kind: {"title": "Pancakes", "ingredients": ["flour", "eggs"], "directions": ["Mix", "Fry"]},
    )


def preview_file(client, content, name="saved_posts.txt"):
    return client.post("/api/recipes/import-preview", data={"file": (io.BytesIO(content.encode()), name)},
                       content_type="multipart/form-data")


def preview_folder(client, *files):
    """Sends the folder's files, each as (path in the folder, content), the way the page does."""
    sent = [(io.BytesIO(content.encode()), name) for name, content in files]
    return client.post("/api/recipes/folder-preview", data={"files": sent}, content_type="multipart/form-data")


def import_chosen(client, links=(), notes=(), source=NOT_NAMED):
    body = {"links": list(links)}
    if notes:
        body["notes"] = list(notes)
    if source is not NOT_NAMED:
        body["source"] = source
    return client.post(IMPORT, json=body)


def tags(client):
    """The tag of every recipe the person has, in the order they were saved."""
    recipes = sorted(client.get("/api/recipes").get_json(), key=lambda r: r["id"])
    return [recipe["import_source"] for recipe in recipes]


# ---------- each preview names where its recipes come from ----------

def test_the_preview_of_a_file_names_the_file(client):
    assert preview_file(client, f"{REEL}\n{POST}", "saved_posts.txt").get_json()["source"] == "File: saved_posts.txt"


def test_the_preview_of_a_file_leaves_out_the_folders_the_file_was_in(client):
    assert preview_file(client, REEL, "exports/2026/links.txt").get_json()["source"] == "File: links.txt"


def test_the_preview_of_pasted_notes_names_them(client):
    response = client.post("/api/recipes/notes-preview", json={"text": RECIPE})
    assert response.get_json()["source"] == "Pasted notes"


def test_the_preview_of_a_folder_names_the_folder_that_was_chosen(client):
    response = preview_folder(client, ("Recipes/links.txt", REEL), ("Recipes/Dinners/garlic.md", RECIPE))
    assert response.get_json()["source"] == "Folder: Recipes"


def test_the_preview_of_files_chosen_one_by_one_calls_them_chosen_files(client):
    response = preview_folder(client, ("links.txt", REEL), ("garlic.md", RECIPE))
    assert response.get_json()["source"] == "Chosen files"


def test_a_folder_with_a_very_long_name_is_named_by_a_tag_that_still_fits(client):
    source = preview_folder(client, ("x" * 300 + "/links.txt", REEL)).get_json()["source"]
    assert len(source) == MAX_SOURCE_CHARS
    assert source.startswith("Folder: xxx") and source.endswith("...")


def test_a_preview_that_fails_names_no_source(client):
    assert "source" not in preview_file(client, "no links in here", "notes.txt").get_json()
    assert "source" not in client.post("/api/recipes/notes-preview", json={"text": "hello"}).get_json()
    assert "source" not in preview_folder(client, ("Recipes/photo.jpg", "x")).get_json()


def test_the_preview_does_not_save_anything_or_tag_anything(client):
    preview_file(client, REEL, "links.txt")
    client.post("/api/recipes/notes-preview", json={"text": RECIPE})
    preview_folder(client, ("Recipes/links.txt", REEL))
    assert tags(client) == []


# ---------- the import tags what it saves ----------

def test_every_recipe_the_import_saves_has_the_source_it_was_given(client):
    summary = import_chosen(client, [REEL, POST, TIKTOK], source="File: saved_posts.json").get_json()
    assert len(summary["recipe_ids"]) == 3
    assert tags(client) == ["File: saved_posts.json"] * 3


def test_every_note_the_import_saves_has_the_source_it_was_given(client, reading):
    summary = import_chosen(client, notes=[RECIPE, OTHER_RECIPE], source="Folder: Recipes").get_json()
    assert len(summary["recipe_ids"]) == 2
    recipes = client.get("/api/recipes").get_json()
    assert sorted(r["title"] for r in recipes) == ["Pancakes", "Pancakes"]
    assert tags(client) == ["Folder: Recipes"] * 2


def test_links_and_notes_imported_together_all_have_the_same_source(client, reading):
    import_chosen(client, [REEL], notes=[RECIPE], source="Folder: Recipes")
    assert tags(client) == ["Folder: Recipes", "Folder: Recipes"]


def test_a_note_that_could_not_be_read_still_has_its_source(client, monkeypatch):
    def cannot_read(text, kind):
        raise app_module.NoRecipeFoundError("no recipe in here")

    monkeypatch.setattr(app_module, "extract_recipe", cannot_read)
    import_chosen(client, notes=[RECIPE], source="Pasted notes")
    recipe = client.get("/api/recipes").get_json()[0]
    assert (recipe["status"], recipe["import_source"]) == ("needs_manual", "Pasted notes")


def test_a_tiktok_video_has_its_source_whether_or_not_it_could_be_looked_up(client, monkeypatch, reading):
    import_chosen(client, [TIKTOK], source="File: user_data.json")
    assert client.get("/api/recipes").get_json()[0]["status"] == "needs_manual"

    monkeypatch.setattr(app_module, "fetch_tiktok_data", lambda url: {"caption": "pancakes", "thumbnail_url": None})
    other_video = "https://www.tiktok.com/@chef/video/7999999999"
    import_chosen(client, [other_video], source="File: user_data.json")

    recipes = sorted(client.get("/api/recipes").get_json(), key=lambda r: r["id"])
    assert [(r["status"], r["import_source"]) for r in recipes] == [
        ("needs_manual", "File: user_data.json"), ("extracted", "File: user_data.json"),
    ]


def test_an_import_that_names_no_source_saves_recipes_with_none(client):
    import_chosen(client, [REEL])
    assert tags(client) == [None]


@pytest.mark.parametrize("source", [None, "", "   ", "\n"])
def test_an_import_whose_source_is_empty_saves_recipes_with_none(client, source):
    import_chosen(client, [REEL], source=source)
    assert tags(client) == [None]


def test_spaces_in_the_source_are_tidied_before_it_is_saved(client):
    import_chosen(client, [REEL], source="  Pasted   notes \n")
    assert tags(client) == ["Pasted notes"]


def test_a_source_with_markup_is_saved_as_the_text_it_is(client):
    import_chosen(client, [REEL], source="Folder: <b>Mum's</b> & \"Dad's\"")
    assert tags(client) == ["Folder: <b>Mum's</b> & \"Dad's\""]


def test_a_source_of_exactly_the_most_characters_is_saved(client):
    import_chosen(client, [REEL], source="x" * MAX_SOURCE_CHARS)
    assert tags(client) == ["x" * MAX_SOURCE_CHARS]


@pytest.mark.parametrize("source", ["x" * (MAX_SOURCE_CHARS + 1), "x" * 5000, 5, True, ["Pasted notes"], {"name": "x"}])
def test_a_source_that_is_too_long_or_not_text_refuses_the_whole_import(client, source):
    response = import_chosen(client, [REEL, POST], notes=[RECIPE], source=source)
    assert response.status_code == 400
    assert response.get_json() == {"error": "The source of this import is not valid"}
    assert tags(client) == []


def test_importing_again_does_not_change_the_source_of_a_recipe_that_is_already_saved(client):
    import_chosen(client, [REEL], source="File: first.txt")
    again = import_chosen(client, [REEL, POST], source="File: second.txt").get_json()

    assert (len(again["recipe_ids"]), again["already_saved"]) == (1, 1)
    assert tags(client) == ["File: first.txt", "File: second.txt"]


def test_a_note_that_is_already_saved_keeps_its_first_source(client, reading):
    import_chosen(client, notes=[RECIPE], source="Pasted notes")
    again = import_chosen(client, notes=[RECIPE], source="Folder: Recipes").get_json()

    assert (len(again["recipe_ids"]), again["already_saved"]) == (0, 1)
    assert tags(client) == ["Pasted notes"]


def test_a_file_sent_straight_to_the_import_gives_its_recipes_the_name_of_the_file(client):
    response = client.post(IMPORT, data={"file": (io.BytesIO(f"{REEL}\n{POST}".encode()), "exports/links.txt")},
                           content_type="multipart/form-data")
    assert len(response.get_json()["recipe_ids"]) == 2
    assert tags(client) == ["File: links.txt", "File: links.txt"]


# ---------- recipes added any other way have no source ----------

def test_a_recipe_added_by_pasting_a_link_has_no_source(client):
    response = client.post("/api/recipes", json={"url": REEL})
    assert response.status_code == 201
    assert response.get_json()["import_source"] is None
    assert tags(client) == [None]


def test_a_recipe_added_with_a_caption_has_no_source(client, reading):
    response = client.post("/api/recipes", json={"url": REEL, "caption": "Pancakes: flour, eggs. Mix and fry."})
    assert response.get_json()["import_source"] is None


def test_a_request_to_add_one_recipe_cannot_name_a_source(client):
    response = client.post("/api/recipes", json={"url": REEL, "source": "File: x", "import_source": "File: x"})
    assert response.get_json()["import_source"] is None


# ---------- the tag stays with the recipe ----------

def test_the_tag_is_in_what_the_recipe_routes_give_back(client):
    import_chosen(client, [REEL], source="File: saved_posts.json")
    recipe_id = client.get("/api/recipes").get_json()[0]["id"]

    assert client.get(f"/api/recipes/{recipe_id}").get_json()["import_source"] == "File: saved_posts.json"
    assert client.get("/api/recipes").get_json()[0]["import_source"] == "File: saved_posts.json"


def test_the_tag_is_in_the_recipes_of_a_category(client):
    import_chosen(client, [REEL], source="File: saved_posts.json")
    recipe_id = client.get("/api/recipes").get_json()[0]["id"]
    category_id = client.post("/api/categories", json={"name": "Dinner"}).get_json()["id"]

    assigned = client.patch(f"/api/recipes/{recipe_id}/category", json={"category_id": category_id})
    assert assigned.get_json()["import_source"] == "File: saved_posts.json"
    listed = client.get(f"/api/categories/{category_id}/recipes").get_json()
    assert [r["import_source"] for r in listed] == ["File: saved_posts.json"]


def test_the_tag_stays_when_the_recipe_is_edited_by_hand(client):
    import_chosen(client, [REEL], source="File: saved_posts.json")
    recipe_id = client.get("/api/recipes").get_json()[0]["id"]

    edited = client.put(f"/api/recipes/{recipe_id}", json={"title": "Pancakes", "ingredients": ["flour"], "directions": ["Fry"]})
    assert (edited.get_json()["title"], edited.get_json()["import_source"]) == ("Pancakes", "File: saved_posts.json")


def test_the_tag_stays_when_a_caption_is_added_and_read(client, reading):
    import_chosen(client, [REEL], source="File: saved_posts.json")
    recipe_id = client.get("/api/recipes").get_json()[0]["id"]

    read = client.patch(f"/api/recipes/{recipe_id}/caption", json={"caption": "Pancakes: flour, eggs. Mix and fry."})
    assert (read.get_json()["status"], read.get_json()["import_source"]) == ("extracted", "File: saved_posts.json")


def test_a_removed_recipe_takes_its_tag_with_it(client):
    import_chosen(client, [REEL, POST], source="File: saved_posts.json")
    recipe_id = client.get("/api/recipes").get_json()[0]["id"]
    client.delete(f"/api/recipes/{recipe_id}")
    assert tags(client) == ["File: saved_posts.json"]


# ---------- each person has their own ----------

def test_one_persons_import_does_not_tag_anything_of_anyone_elses(client, other_client):
    import_chosen(client, [REEL], source="File: mine.txt")
    import_chosen(other_client, [REEL, POST], source="Folder: Theirs")

    assert tags(client) == ["File: mine.txt"]
    assert tags(other_client) == ["Folder: Theirs", "Folder: Theirs"]


def test_a_post_someone_else_saved_does_not_stop_this_person_saving_it_with_their_own_source(client, other_client):
    import_chosen(other_client, [REEL], source="Folder: Theirs")
    summary = import_chosen(client, [REEL], source="File: mine.txt").get_json()

    assert (len(summary["recipe_ids"]), summary["already_saved"]) == (1, 0)
    assert tags(client) == ["File: mine.txt"]
    assert tags(other_client) == ["Folder: Theirs"]


def test_someone_else_cannot_read_the_recipe_or_its_tag(client, other_client):
    import_chosen(client, [REEL], source="File: mine.txt")
    recipe_id = client.get("/api/recipes").get_json()[0]["id"]
    assert other_client.get(f"/api/recipes/{recipe_id}").status_code == 404
