"""
Every way of importing recipes, from the preview to the saved recipes: an Instagram file, a TikTok data
file, a file of links, pasted notes and a folder of notes. Each case sends what the page sends and
checks what a person ends up with. Everything goes through the real routes with a temporary database;
the model and TikTok are stand-ins that record what they are asked.
"""

import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import app as app_module  # noqa: E402
import db  # noqa: E402
import limits  # noqa: E402

REEL = "https://www.instagram.com/reel/DQ6rx2JDxFR/"
POST = "https://www.instagram.com/p/fA9uwTtkSN/"
PROFILE = "https://www.instagram.com/chef_one/"
TIKTOK = "https://www.tiktok.com/@chef/video/7123456789"
FAVORITES = [f"https://www.tiktokv.com/share/video/{7100000000000000001 + i}/" for i in range(3)]
LIKES = [f"https://www.tiktokv.com/share/video/{7200000000000000001 + i}/" for i in range(2)]
HISTORY = [f"https://www.tiktokv.com/share/video/{7300000000000000001 + i}/" for i in range(4)]

RECIPE = (
    "Garlic noodles\n\n"
    "Ingredients: 200g noodles, 4 cloves garlic, 2 tbsp soy sauce, 2 tbsp butter\n"
    "Boil the noodles. Fry the garlic in the butter, add the soy sauce and toss it all together."
)
PASTA = (
    "Lemon pasta\n"
    "Ingredients: 200g spaghetti, 1 lemon, 2 tbsp butter, a handful of parmesan. "
    "Boil the pasta, melt the butter with the lemon juice and toss it all together."
)
WRAP_HTML = (
    "<html><head><title>Lunch</title><style>p { margin: 0 }</style></head><body>"
    "<p>Chicken wrap</p>"
    "<p>Ingredients: 2 tortillas, 200g chicken, lettuce, yoghurt sauce. Grill the chicken, fill the tortillas and wrap them tight.</p>"
    f'<p><a href="https://www.google.com/url?q={POST}&amp;sa=D">Where I found it</a></p>'
    "</body></html>"
)
CAPTION = "Spicy noodles\nBoil the noodles, then add chili oil."

IMPORT = "/api/recipes/bulk-import"


# ---------- stand-ins and helpers ----------

@pytest.fixture
def client(monkeypatch):
    for name in ("WRITE_LIMIT_PER_MINUTE", "AUTH_LIMIT_PER_15_MIN", "DAILY_SIGNUP_LIMIT", "DAILY_AI_LIMIT", "MAX_BULK_LINKS"):
        monkeypatch.delenv(name, raising=False)
    limits._recent_requests.clear()
    limits._recent_auth_attempts.clear()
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
def model(monkeypatch):
    """
    The AI that reads a recipe out of some words. It titles each recipe with the first line of the words
    and records (what they are, the words). A text that says "no recipe here" has no recipe in it, and one that
    says "model down" cannot be read at all.
    """
    given = []

    def read(text, kind):
        given.append((kind, text))
        if "no recipe here" in text:
            raise app_module.NoRecipeFoundError("No recipe found in this text")
        if "model down" in text:
            raise app_module.ExtractionError("the model could not be reached")
        return {"title": text.strip().split("\n")[0].strip(), "ingredients": ["something"], "directions": ["Cook it"]}

    monkeypatch.setattr(app_module, "extract_recipe", read)
    return given


@pytest.fixture
def tiktok(monkeypatch):
    """TikTok as the app reaches it: the videos given a caption can be looked up and the rest cannot."""

    class Videos:
        def __init__(self):
            self.captions = {}  # video address -> what TikTok says about it
            self.asked = []     # every video looked up, in order

    videos = Videos()

    def fetch(url):
        videos.asked.append(url)
        if url not in videos.captions:
            raise app_module.TikTokFetchError("this video cannot be reached")
        return {"caption": videos.captions[url], "thumbnail_url": f"https://pictures.example.com/{url.strip('/').split('/')[-1]}.jpg"}

    monkeypatch.setattr(app_module, "fetch_tiktok_data", fetch)
    return videos


def saved_posts_json(*hrefs):
    entries = [{"title": f"chef_{i}", "string_map_data": {"Saved on": {"href": href, "timestamp": 1700000000 + i}}} for i, href in enumerate(hrefs)]
    return json.dumps({"saved_saved_media": entries})


def tiktok_data(favorites, likes=(), history=()):
    def entries(links):
        return [{"Date": "2023-05-01 10:00:00", "Link": link} for link in links]

    return json.dumps({"Activity": {
        "Favorite Videos": {"FavoriteVideoList": entries(favorites)},
        "Like List": {"ItemFavoriteList": entries(likes)},
        "Video Browsing History": {"VideoList": entries(history)},
    }})


def word_file(*paragraphs, links=None):
    """A .docx with these paragraphs. links is {id: address} for its hyperlinks."""
    rels = "".join(f'<Relationship Id="{i}" Type="x" Target="{target}" TargetMode="External" />' for i, target in (links or {}).items())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="w" xmlns:r="r"><w:body>' + "".join(paragraphs) + "</w:body></w:document>")
        archive.writestr("word/_rels/document.xml.rels", "<Relationships>" + rels + "</Relationships>")
    return buffer.getvalue()


def line(text):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def link(link_id, text):
    return f'<w:p><w:hyperlink r:id="{link_id}"><w:r><w:t>{text}</w:t></w:r></w:hyperlink></w:p>'


def lines(text):
    return [line(each) for each in text.split("\n") if each.strip()]


def file_preview(client, content, name):
    return client.post("/api/recipes/import-preview", data={"file": (io.BytesIO(content.encode()), name)}, content_type="multipart/form-data")


def notes_preview(client, text):
    return client.post("/api/recipes/notes-preview", json={"text": text})


def folder_preview(client, *files):
    sent = [(io.BytesIO(content.encode() if isinstance(content, str) else content), name) for name, content in files]
    return client.post("/api/recipes/folder-preview", data={"files": sent}, content_type="multipart/form-data")


def import_listed(client, preview, only=None):
    """What the page sends when recipes on the preview are ticked (all the new ones, or these positions): links
    and notes apart, and the source the preview named."""
    listing = preview.get_json() if hasattr(preview, "get_json") else preview
    assert "error" not in listing, listing
    items = [item for item in listing["links"] if not item["already_saved"]]
    if only is not None:
        items = [items[i] for i in only]
    body = {"links": [item["url"] for item in items if item.get("kind") != "note"]}
    notes = [item["text"] for item in items if item.get("kind") == "note"]
    if notes:
        body["notes"] = notes
    if listing.get("source"):
        body["source"] = listing["source"]
    return client.post(IMPORT, json=body)


def recipes(client):
    """What a person has saved, in the order it was saved: (link, platform, status, title, source)."""
    rows = sorted(client.get("/api/recipes").get_json(), key=lambda r: r["id"])
    return [(r["source_url"], r["platform"], r["status"], r["title"], r["import_source"]) for r in rows]


# ---------- the same sample for each way in ----------

def instagram_file(client):
    return file_preview(client, saved_posts_json(REEL, PROFILE, POST), "exports/saved_posts.json")


def tiktok_file(client):
    return file_preview(client, tiktok_data(FAVORITES, LIKES, HISTORY), "user_data.json")


def link_file(client):
    return file_preview(client, f"{REEL}\n{TIKTOK}\n{PROFILE}\n", "links.txt")


PASTED = f"{RECIPE}\n---\n{POST} saved for later\n---\n{TIKTOK}\n---\nremember to buy milk"


def pasted_notes(client):
    return notes_preview(client, PASTED)


def sample_folder():
    return [
        ("Recipes/Dinners/garlic.md", RECIPE),
        ("Recipes/Links/instagram.txt", f"{REEL}\n{POST}"),
        ("Recipes/lunch.html", WRAP_HTML),
        ("Recipes/pasta.docx", word_file(*lines(PASTA))),
        ("Recipes/photo.jpg", b"\xff\xd8\xff"),
        ("Recipes/.hidden.md", RECIPE),
        ("Recipes/~$pasta.docx", b"lock"),
        ("Recipes/__MACOSX/garlic.md", RECIPE),
    ]


def a_folder(client):
    return folder_preview(client, *sample_folder())


WAYS_IN = {
    "an Instagram file": instagram_file,
    "a TikTok file": tiktok_file,
    "a file of links": link_file,
    "pasted notes": pasted_notes,
    "a folder": a_folder,
}
ways_in = pytest.mark.parametrize("way_in", list(WAYS_IN.values()), ids=list(WAYS_IN))


# ---------- each way in, from the preview to the saved recipes ----------

def test_instagram_saved_posts_are_previewed_then_saved_waiting_for_their_captions(client, model):
    listing = instagram_file(client).get_json()
    assert [(item["url"], item["already_saved"]) for item in listing["links"]] == [(REEL, False), (POST, False)]
    assert listing["source"] == "File: saved_posts.json"
    assert recipes(client) == []

    summary = import_listed(client, listing).get_json()
    assert (summary["total_found"], summary["needs_caption"], summary["already_saved"]) == (2, 2, 0)
    assert recipes(client) == [(REEL, "instagram", "pending", None, "File: saved_posts.json"), (POST, "instagram", "pending", None, "File: saved_posts.json")]
    assert model == []

    first = summary["recipe_ids"][0]
    read = client.patch(f"/api/recipes/{first}/caption", json={"caption": CAPTION}).get_json()
    assert (read["status"], read["title"], read["import_source"]) == ("extracted", "Spicy noodles", "File: saved_posts.json")
    assert model == [("caption", CAPTION)]


def test_a_tiktok_file_saves_only_the_favorites_and_reads_each_video(client, tiktok, model):
    tiktok.captions[FAVORITES[0]] = CAPTION
    tiktok.captions[FAVORITES[1]] = "a dance, no recipe here"

    listing = tiktok_file(client).get_json()
    assert [item["url"] for item in listing["links"]] == FAVORITES
    assert tiktok.asked == [] and recipes(client) == []

    summary = import_listed(client, listing).get_json()
    assert (summary["total_found"], summary["extracted"], summary["needs_manual"]) == (3, 1, 2)
    assert tiktok.asked == FAVORITES
    assert recipes(client) == [
        (FAVORITES[0], "tiktok", "extracted", "Spicy noodles", "File: user_data.json"),
        (FAVORITES[1], "tiktok", "needs_manual", None, "File: user_data.json"),
        (FAVORITES[2], "tiktok", "needs_manual", None, "File: user_data.json"),
    ]
    saved = {r["source_url"]: r for r in client.get("/api/recipes").get_json()}
    assert saved[FAVORITES[0]]["caption_raw"] == CAPTION
    assert saved[FAVORITES[0]]["thumbnail_url"] == f"https://pictures.example.com/{FAVORITES[0].strip('/').split('/')[-1]}.jpg"
    assert saved[FAVORITES[1]]["caption_raw"] == "a dance, no recipe here"
    assert saved[FAVORITES[2]]["caption_raw"] is None
    assert model == [("caption", CAPTION), ("caption", "a dance, no recipe here")]


def test_a_file_of_links_saves_instagram_posts_for_captions_and_reads_tiktok_videos(client, tiktok, model):
    tiktok.captions[TIKTOK] = CAPTION

    listing = link_file(client).get_json()
    assert [item["url"] for item in listing["links"]] == [REEL, TIKTOK]

    summary = import_listed(client, listing).get_json()
    assert (summary["total_found"], summary["needs_caption"], summary["extracted"]) == (2, 1, 1)
    assert recipes(client) == [(REEL, "instagram", "pending", None, "File: links.txt"), (TIKTOK, "tiktok", "extracted", "Spicy noodles", "File: links.txt")]


def test_pasted_notes_save_recipes_written_out_and_links_and_count_what_is_neither(client, tiktok, model):
    tiktok.captions[TIKTOK] = CAPTION

    listing = pasted_notes(client).get_json()
    assert [(item.get("kind"), item["platform"], item["already_saved"]) for item in listing["links"]] == [
        ("note", "notes", False), (None, "instagram", False), (None, "tiktok", False),
    ]
    assert (listing["skipped"], listing["source"]) == (1, "Pasted notes")
    assert recipes(client) == []

    summary = import_listed(client, listing).get_json()
    assert (summary["total_found"], summary["extracted"], summary["needs_caption"]) == (3, 2, 1)
    assert recipes(client) == [
        (POST, "instagram", "pending", None, "Pasted notes"),
        (TIKTOK, "tiktok", "extracted", "Spicy noodles", "Pasted notes"),
        ("", "notes", "extracted", "Garlic noodles", "Pasted notes"),
    ]
    assert model == [("caption", CAPTION), ("note", RECIPE)]
    assert [r["caption_raw"] for r in client.get("/api/recipes").get_json() if r["platform"] == "notes"] == [RECIPE]


def test_a_folder_of_notes_saves_what_is_in_every_kind_of_file_and_skips_the_rest(client, tiktok, model):
    listing = a_folder(client).get_json()
    assert [(item.get("kind"), item["url"]) for item in listing["links"]] == [
        ("note", ""), (None, REEL), ("note", POST), ("note", ""),
    ]
    assert [item["title"] for item in listing["links"] if item.get("kind")] == ["Garlic noodles", "Chicken wrap", "Lemon pasta"]
    assert (listing["files_read"], listing["files_skipped"], listing["skipped"], listing["source"]) == (4, 4, 0, "Folder: Recipes")
    assert recipes(client) == []

    summary = import_listed(client, listing).get_json()
    assert (summary["total_found"], summary["extracted"], summary["needs_caption"]) == (4, 3, 1)
    assert recipes(client) == [
        (REEL, "instagram", "pending", None, "Folder: Recipes"),
        ("", "notes", "extracted", "Garlic noodles", "Folder: Recipes"),
        (POST, "instagram", "extracted", "Chicken wrap", "Folder: Recipes"),
        ("", "notes", "extracted", "Lemon pasta", "Folder: Recipes"),
    ]
    assert [kind for kind, _ in model] == ["note", "note", "note"]
    assert "Where I found it " + POST in model[1][1]


def test_only_what_was_ticked_on_the_preview_is_saved(client, model):
    listing = a_folder(client).get_json()
    summary = import_listed(client, listing, only=[1, 3]).get_json()
    assert summary["total_found"] == 2
    assert recipes(client) == [(REEL, "instagram", "pending", None, "Folder: Recipes"), ("", "notes", "extracted", "Lemon pasta", "Folder: Recipes")]

    again = a_folder(client).get_json()
    assert [(item.get("title") or item["url"], item["already_saved"]) for item in again["links"]] == [
        ("Garlic noodles", False), (REEL, True), ("Chicken wrap", False), ("Lemon pasta", True),
    ]


def test_everything_saved_can_be_read_back_by_the_review_page_of_the_person_who_saved_it(client, other_client, model):
    summary = import_listed(client, a_folder(client)).get_json()
    assert client.get("/bulk-review").status_code == 200
    for recipe_id in summary["recipe_ids"]:
        assert client.get(f"/api/recipes/{recipe_id}").status_code == 200
        assert other_client.get(f"/api/recipes/{recipe_id}").status_code == 404


# ---------- the same recipe coming by another way in ----------

def test_a_post_saved_by_one_way_in_is_marked_as_saved_by_every_other_way_in(client, model):
    import_listed(client, file_preview(client, REEL, "links.txt"))

    as_html = file_preview(client, f'<a target="_blank" href="{REEL}">{REEL}</a>', "saved_posts.html")
    as_notes = notes_preview(client, f"my favourite {REEL}")
    as_folder = folder_preview(client, ("Recipes/a.md", f"[the reel]({REEL})"), ("Recipes/b.docx", word_file(link("rId1", "the reel"), links={"rId1": REEL})))

    for response in (as_html, as_notes, as_folder):
        assert [(item["url"], item["already_saved"]) for item in response.get_json()["links"]] == [(REEL, True)]
    assert client.post("/api/recipes", json={"url": REEL}).status_code == 409


def test_a_recipe_written_out_is_known_by_its_words_whichever_way_it_comes(client, model):
    import_listed(client, notes_preview(client, RECIPE))
    spaced = "\n\n".join(RECIPE.split("\n")).upper()

    in_a_word_file = folder_preview(client, ("garlic.docx", word_file(*lines(RECIPE))))
    in_a_web_page = folder_preview(client, ("garlic.html", "<p>" + "</p><p>".join(each for each in RECIPE.split("\n") if each) + "</p>"))
    in_a_text_file = folder_preview(client, ("garlic.txt", spaced))
    pasted_again = notes_preview(client, spaced)

    for response in (in_a_word_file, in_a_web_page, in_a_text_file, pasted_again):
        assert [(item.get("kind"), item["already_saved"]) for item in response.get_json()["links"]] == [("note", True)]


def test_a_recipe_added_by_hand_is_known_to_every_way_of_importing(client, model):
    added = client.post("/api/recipes", json={"url": REEL, "caption": CAPTION})
    assert added.status_code == 201

    assert file_preview(client, f"{REEL}\n{POST}", "links.txt").get_json()["links"][0]["already_saved"] is True
    assert notes_preview(client, f"{REEL}\n---\n{POST}").get_json()["links"][0]["already_saved"] is True
    assert folder_preview(client, ("a.txt", f"{REEL}\n{POST}")).get_json()["links"][0]["already_saved"] is True

    summary = import_listed(client, file_preview(client, f"{REEL}\n{POST}", "links.txt")).get_json()
    assert (summary["total_found"], summary["needs_caption"]) == (1, 1)
    assert recipes(client) == [(REEL, "instagram", "extracted", "Spicy noodles", None), (POST, "instagram", "pending", None, "File: links.txt")]


def test_the_same_recipe_in_two_files_of_a_folder_is_listed_once_and_saved_once(client, model):
    listing = folder_preview(
        client,
        ("Recipes/a.md", f"{RECIPE}\n---\n{REEL}"),
        ("Recipes/b.txt", f"{RECIPE.upper()}\n---\n{REEL} again"),
        ("Recipes/c.docx", word_file(link("rId1", "the reel"), links={"rId1": REEL})),
    ).get_json()
    assert [(item.get("kind"), item["url"]) for item in listing["links"]] == [("note", ""), (None, REEL)]

    import_listed(client, listing)
    assert len(recipes(client)) == 2


@ways_in
def test_importing_everything_a_second_time_saves_nothing_and_changes_nothing(client, tiktok, model, way_in):
    tiktok.captions[TIKTOK] = CAPTION
    first = import_listed(client, way_in(client)).get_json()
    before = recipes(client)
    asked_before, read_before = list(tiktok.asked), list(model)

    second = way_in(client).get_json()
    assert all(item["already_saved"] for item in second["links"])

    # the page would not offer them, but a request that sends them anyway saves nothing either
    body = {"links": [item["url"] for item in second["links"] if item.get("kind") != "note"], "source": "File: another.txt"}
    notes = [item["text"] for item in second["links"] if item.get("kind") == "note"]
    if notes:
        body["notes"] = notes
    summary = client.post(IMPORT, json=body).get_json()

    assert summary["already_saved"] == len(second["links"]) == first["total_found"]
    assert summary["recipe_ids"] == []
    assert recipes(client) == before
    assert (tiktok.asked, model) == (asked_before, read_before)


@ways_in
def test_a_recipe_that_was_removed_can_be_imported_again(client, tiktok, model, way_in):
    first = import_listed(client, way_in(client)).get_json()
    for recipe_id in first["recipe_ids"]:
        assert client.delete(f"/api/recipes/{recipe_id}").status_code == 200
    assert recipes(client) == []

    again = way_in(client).get_json()
    assert not any(item["already_saved"] for item in again["links"])
    assert len(import_listed(client, again).get_json()["recipe_ids"]) == first["total_found"]


# ---------- each person has their own ----------

@ways_in
def test_each_person_saves_their_own_copy_of_what_they_import(client, other_client, tiktok, model, way_in):
    tiktok.captions[TIKTOK] = CAPTION
    first = import_listed(client, way_in(client)).get_json()
    mine = recipes(client)

    others_preview = way_in(other_client).get_json()
    assert not any(item["already_saved"] for item in others_preview["links"])
    second = import_listed(other_client, others_preview).get_json()

    assert second["total_found"] == first["total_found"] and second["already_saved"] == 0
    assert recipes(other_client) == mine
    assert recipes(client) == mine
    assert set(first["recipe_ids"]).isdisjoint(second["recipe_ids"])


def test_what_one_person_imports_is_not_listed_tagged_or_removed_by_another(client, other_client, tiktok, model):
    import_listed(client, a_folder(client))
    import_listed(other_client, notes_preview(other_client, PASTED))

    assert {source for *_, source in recipes(client)} == {"Folder: Recipes"}
    assert {source for *_, source in recipes(other_client)} == {"Pasted notes"}

    for recipe in other_client.get("/api/recipes").get_json():
        client.delete(f"/api/recipes/{recipe['id']}")
    assert len(recipes(other_client)) == 3 and len(recipes(client)) == 4


# ---------- the most that can be imported at once ----------

@ways_in
def test_the_most_that_can_be_imported_at_once_counts_links_and_notes_together(client, tiktok, model, monkeypatch, way_in):
    monkeypatch.setenv("MAX_BULK_LINKS", "1")
    listing = way_in(client).get_json()
    assert listing["limit"] == 1 and len(listing["links"]) >= 2

    refused = import_listed(client, listing)
    assert refused.status_code == 400
    assert refused.get_json() == {"error": "Too many recipes in one import (the limit is 1)"}
    assert recipes(client) == []

    assert import_listed(client, listing, only=[0]).status_code == 200
    assert len(recipes(client)) == 1


# ---------- when there is nothing to import ----------

@pytest.mark.parametrize("way_in,reason", [
    (lambda client: file_preview(client, "no links in here", "notes.txt"), "No Instagram or TikTok links"),
    (lambda client: file_preview(client, saved_posts_json(PROFILE), "saved_posts.json"), "none of them go to a post"),
    (lambda client: notes_preview(client, "remember to buy milk\n---\nand eggs"), "Nothing in these notes can be imported"),
    (lambda client: folder_preview(client, ("Recipes/photo.jpg", b"\xff\xd8\xff"), ("Recipes/.hidden.md", RECIPE)), "no notes in this folder"),
    (lambda client: folder_preview(client, ("Recipes/shopping.txt", "milk, eggs, butter")), "Nothing in this folder can be imported"),
    (lambda client: folder_preview(client, ("Recipes/broken.docx", b"not a zip")), "no notes in this folder"),
], ids=["no links in a file", "only a profile in a file", "notes with nothing in them", "a folder of other files", "a folder with nothing in its notes", "a folder with only a broken file"])
def test_a_way_in_with_nothing_to_import_says_why_and_saves_nothing(client, way_in, reason):
    response = way_in(client)
    assert response.status_code == 422
    assert reason in response.get_json()["error"]
    assert set(response.get_json()) == {"error"}
    assert recipes(client) == []


# ---------- when the model or TikTok cannot help ----------

def test_a_folder_imported_when_the_daily_limit_runs_out_keeps_the_rest_for_filling_in_by_hand(client, monkeypatch, model):
    monkeypatch.setenv("DAILY_AI_LIMIT", "2")
    summary = import_listed(client, a_folder(client)).get_json()

    assert (summary["total_found"], summary["extracted"], summary["needs_manual"], summary["needs_caption"]) == (4, 2, 1, 1)
    assert len(model) == 2
    assert recipes(client) == [
        (REEL, "instagram", "pending", None, "Folder: Recipes"),
        ("", "notes", "extracted", "Garlic noodles", "Folder: Recipes"),
        (POST, "instagram", "extracted", "Chicken wrap", "Folder: Recipes"),
        ("", "notes", "needs_manual", "Lemon pasta", "Folder: Recipes"),
    ]
    kept = [r for r in client.get("/api/recipes").get_json() if r["status"] == "needs_manual"][0]
    assert kept["caption_raw"] == PASTA


def test_notes_the_model_cannot_read_are_still_saved_with_their_words_and_their_source(client, model):
    notes = f"{PASTA} no recipe here, only words to fill up the note.\n---\n{RECIPE} model down"
    summary = import_listed(client, notes_preview(client, notes)).get_json()

    assert (summary["extracted"], summary["needs_manual"]) == (0, 2)
    saved = sorted(client.get("/api/recipes").get_json(), key=lambda r: r["id"])
    assert [(r["status"], r["title"], r["import_source"]) for r in saved] == [
        ("needs_manual", "Lemon pasta", "Pasted notes"), ("needs_manual", "Garlic noodles", "Pasted notes"),
    ]
    assert saved[0]["caption_raw"].startswith("Lemon pasta")
    assert saved[1]["caption_raw"].endswith("model down")


def test_a_tiktok_video_that_cannot_be_reached_is_saved_for_filling_in_by_hand(client, tiktok, model):
    summary = import_listed(client, link_file(client)).get_json()
    assert (summary["needs_caption"], summary["needs_manual"], summary["extracted"]) == (1, 1, 0)
    assert tiktok.asked == [TIKTOK] and model == []
    assert recipes(client) == [(REEL, "instagram", "pending", None, "File: links.txt"), (TIKTOK, "tiktok", "needs_manual", None, "File: links.txt")]


# ---------- a backlog, one way in after another ----------

def test_a_backlog_imported_through_every_way_in_adds_up_with_no_recipe_twice(client, tiktok, model):
    tiktok.captions[TIKTOK] = CAPTION
    category = client.post("/api/categories", json={"name": "Dinner"}).get_json()

    first = import_listed(client, instagram_file(client)).get_json()
    client.patch(f"/api/recipes/{first['recipe_ids'][0]}/category", json={"category_id": category["id"]})
    import_listed(client, link_file(client))        # REEL is saved already, the TikTok video is new
    import_listed(client, pasted_notes(client))     # POST and the TikTok video are saved already, the garlic noodles are new
    import_listed(client, a_folder(client))         # all but the lemon pasta are saved already, even the note that goes to POST

    assert recipes(client) == [
        (REEL, "instagram", "pending", None, "File: saved_posts.json"),
        (POST, "instagram", "pending", None, "File: saved_posts.json"),
        (TIKTOK, "tiktok", "extracted", "Spicy noodles", "File: links.txt"),
        ("", "notes", "extracted", "Garlic noodles", "Pasted notes"),
        ("", "notes", "extracted", "Lemon pasta", "Folder: Recipes"),
    ]
    in_dinner = client.get(f"/api/categories/{category['id']}/recipes").get_json()
    assert [(r["source_url"], r["import_source"]) for r in in_dinner] == [(REEL, "File: saved_posts.json")]
