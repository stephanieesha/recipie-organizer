# Recipe Organizer

Saves recipes from Instagram/TikTok links, extracting ingredients and
directions automatically where the platform allows it. Each person signs
up with an email and password and sees only their own recipes and
categories. A backlog of saved posts can be imported in bulk from a data
download, from notes pasted in, or from a folder of notes (see
"Importing many recipes at once" below). Built to help me access recipies easily
so I don't save recipes I never try.

## Important: how Instagram and TikTok are actually handled differs

This isn't a stylistic choice - it reflects two hard, real constraints
I found by checking Meta's and TikTok's current API documentation
before building this, not general knowledge:

**TikTok**: fully automatic. TikTok's public oEmbed endpoint
(`tiktok.com/oembed`) returns the video's actual caption text in a
`title` field, no authentication needed, and this is a documented,
sanctioned use case. Paste a TikTok link and the caption is fetched and
extracted automatically.

**Instagram**: cannot be automatic, for two independent reasons, either
one alone would block it:
1. Instagram's oEmbed response does not include caption text at all -
   it only returns an embeddable HTML widget (author name, thumbnail,
   etc.), not the post's description.
2. Even if it did, Meta's oEmbed terms explicitly prohibit using that
   data for anything beyond displaying the post - they specifically
   call out "extracting, or persisting the metadata and content" as
   forbidden.

So for Instagram links, you paste the link, then copy the caption text
from the app yourself and paste it in - the AI extraction still does the
work of pulling out ingredients and steps, it just can't fetch the
caption on its own. This was confirmed with you directly before
building rather than assumed.

## Setup

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
# add a line ANTHROPIC_API_KEY=your-key to .env - without it there's no
# automatic extraction (manual entry always still works)
python3 src/app.py      # localhost:5050
```

## Running the tests

```bash
python3 -m pytest tests
```

Around 1,150 tests, in about half a minute. No API key or network is
needed: Instagram, TikTok and the AI model are replaced by stand-ins in
every test (the suite was run with every network connection blocked,
and none was attempted). About 130 of the tests run the pages' scripts
under Node.js and are skipped if Node.js isn't installed.

They cover URL/platform detection, TikTok oEmbed parsing (caption and
thumbnail), AI extraction response parsing, recipe storage lifecycle,
category storage (including the safety behavior: deleting a category
unassigns its recipes rather than deleting them, and category names must
be unique), accounts and the safety limits, and upgrading a database
made by an older version (SQLite and PostgreSQL). For the import they
cover the readers for files, pasted notes and folders (including
damaged, oversized and hidden files), the preview and import routes,
the import box on the home page, and whole runs of all three ways in,
from preview to saved recipes. A live simulation also confirmed
the schema migration preserves existing recipes when the new
category/thumbnail columns are added to a database created before this
update.

### Running them on PostgreSQL

The same tests run against PostgreSQL when `DATABASE_URL` is set (the few
tests that only apply to one database are skipped on the other):

```bash
DATABASE_URL=postgresql://user:password@localhost:5432/recipes_test python3 -m pytest tests
```

**This empties the database.** Before every test, all the tables in the
database `DATABASE_URL` points at are emptied (users, recipes,
categories and the daily counters). Use a new, empty database made for
testing, never the one the deployed site uses. A `DATABASE_URL` line in
`.env` counts too, because the app reads `.env` when it starts, so
remove it from `.env` (or point it at the test database) before running
the tests.

**Confirmed working end-to-end** against the real running server: adding
links, submitting captions, listing, viewing, manually editing a failed
extraction, deleting, and bulk import all verified with real HTTP
requests, not just unit tests in isolation. The three ways of importing
(a file, pasted notes, a folder) were also run against a real server
with real HTTP requests, from preview to the saved recipes, with the AI
model not available (see below).

## What I could not verify from here

- **TikTok's live oEmbed response** - tiktok.com isn't reachable from my
  sandbox (confirmed with a real request, got blocked). The parsing
  logic is tested against a fixture matching a real oEmbed response
  shape (confirmed via a third-party TikTok API wrapper's documented
  output), and the error-handling path is confirmed working against a
  real HTTP failure - but the actual live fetch needs you to test it.
- **AI extraction accuracy** - no ANTHROPIC_API_KEY is set in my
  sandbox, so I confirmed the graceful-failure path (clear error, link
  preserved) but not what a real extraction actually produces for a
  real caption. The parsing logic itself is thoroughly tested against
  realistic response fixtures.
- **Importing with the live services** - each TikTok link in an import
  needs a live lookup, and each pasted or folder note is read by the AI,
  so the successful path of both ran only with stand-ins. What was run
  for real is the failure path: with TikTok unreachable and no
  ANTHROPIC_API_KEY, the imported recipes were saved for manual entry
  and nothing was lost. How well the AI reads long or messy notes was
  not measured.
- **Real data downloads** - no real Instagram or TikTok data download
  was available. The readers are tested against files built to match the
  layout those downloads have as far as it is documented publicly
  (`saved_posts.json`, and `user_data.json` with its favorites), and the
  steps for requesting a download that the import box shows were not
  tried in the apps, whose menus change.
- **Other browsers** - the import box was tried in Chrome only. Choosing
  a folder relies on the browser's folder picker (the `webkitdirectory`
  attribute), which the current desktop browsers have, but older
  browsers and some phone browsers don't offer one. A file or pasted
  notes work everywhere.

If any of these behaves differently than expected on your first real
try, tell me the exact error and I'll fix it against real data.

## What it does

1. Add a recipe: paste a link, optionally pick a category. TikTok
   auto-fetches the caption and cover image and extracts. Instagram asks
   you to paste the caption, then extracts from that (no auto-thumbnail
   for Instagram - there's no sanctioned way to fetch one, same
   constraint as the caption).
2. Bulk import: a data download file, pasted notes or a folder of notes,
   with a preview before anything is saved (see the next section).
3. No recipe found: the recipe is saved (not discarded) with a clear
   message, and you can fill in ingredients/directions by hand.
4. Recipe detail page: shows the cover image (when available) at the
   top, ingredients, directions, original caption, edit anything
   manually.
5. Categories: create named categories from the Categories page. Assign
   a category when adding a recipe (from the home page or directly from
   a category's own page). Each category page shows its recipes in a
   full-width 6-column thumbnail grid. Deleting a category unassigns its
   recipes rather than deleting them.

## Importing many recipes at once

On the home page, under "Add a recipe", press **Have a backlog? Bulk
import from your data export or your notes**. There are three ways in,
and they all work the same afterwards: press the preview button for that
way in, look at what was found, untick anything you don't want, then
press **Import**. Nothing is saved until Import. Recipes you have
already saved are marked and left unticked, so importing the same thing
twice saves nothing new.

**A file** (Preview)

- `saved_posts.json` from an Instagram data download (request it with
  JSON as the format).
- `user_data.json` from a TikTok data download (request it with JSON as
  the file format). Only the favorites, the videos saved with the
  bookmark button, are read, not likes or watch history.
- Any `.txt`, `.json` or `.html` file with links in it, such as a text
  file with one link per line. Only links to one post, reel or video are
  kept, not profile, hashtag or sound links.
- Files up to 50 MB.

**Pasted notes** (Preview notes)

Paste notes from a notes app or a document, with a line that only says
`---` (or `***` or `___`) between one note and the next. Each note is
one of these:

- a link to a TikTok or Instagram post with fewer than 80 characters of
  other words, imported as that link;
- a recipe written out (at least 80 characters of words besides its
  link, in a note of at most 5,000 characters), with or without the link
  to the post it came from: it is saved as written, and the AI reads out
  the ingredients and steps;
- several links, read as a list of links;
- anything else, which is left out. The preview says how many notes were
  left out.

**A folder of notes** (Preview folder)

Choose the folder an export of notes is in. Text, Markdown (`.txt`,
`.md`, `.markdown`), HTML (`.html`, `.htm`) and Word (`.docx`) files are
read, including the ones in folders inside it. Every other file is
skipped and counted in the preview. Each file is read like pasted notes,
so one file can hold several notes, with a line of `---` (or a
horizontal line, in an HTML or Word file) between them. In HTML and Word
files the links behind linked words are found too, including the
`google.com/url?q=` links a Google Docs export uses, so a note whose
words only name the post still brings its link.

Also skipped: hidden files and folders (names that start with a dot,
`~$` lock files, `__MACOSX`), files over 10 MB, and files that can't be
opened, such as a damaged `.docx`. A folder can have up to 500 note
files and 50 MB in all. The files are read in the order of their names.
The browser may ask you to confirm before it lets the page read the
folder.

**What Import does**

- TikTok links: the caption and cover image are fetched and the recipe is
  extracted, as when adding a single link. If TikTok can't be reached,
  the recipe is saved for manual entry.
- Instagram links: saved without a caption (see the top of this file for
  why). Paste each caption in afterwards with the Add caption button in
  the list.
- Notes: the AI reads the text. If the extraction fails or the daily
  limit is used up, the recipe is still saved, with the note's title and
  text, for manual entry.
- Afterwards the page opens a review page for the recipes that were
  saved, to put them in categories.

**Where an imported recipe came from**

Each imported recipe gets a small tag naming its source:
`File: saved_posts.json` (the file's name), `Pasted notes`,
`Folder: Recipes` (the folder's name), or `Chosen files` when files were
chosen without a folder. The tag shows in the recipe list on the home
page and as "Imported from ..." on the recipe page. Recipes added one at a time have
no tag, and a recipe that was saved earlier keeps its first tag if it
turns up in a later import. The list can't be filtered by source yet.

**Limits**

Both are environment variables (see `.env.example`) and both are off
when they aren't set:

- `MAX_BULK_LINKS`: the most recipes one import can save, links and
  notes together. When it is set, the preview ticks the first ones up to
  the limit, and Import stays off while more are ticked. `render.yaml`
  sets it to 25.
- `DAILY_AI_LIMIT`: the most automatic extractions a day, across all
  visitors. Once it is used up, imported recipes are saved for manual
  entry.

## About the thumbnail

TikTok's oEmbed response includes a `thumbnail_url` - the video's own
cover image, which TikTok itself generates (not necessarily literally
frame zero, but the designated cover). This is what's shown, since
actually downloading and processing the video file to extract a
specific frame would be both a much bigger technical lift and murkier
ToS territory than using a field TikTok already provides for exactly
this purpose. Instagram recipes have no thumbnail, for the same reason
they have no auto-fetched caption.

## Roadmap

- A downloadable/printable format for a single recipe (mirroring the
  Meal Planner's screenshot/print view)
- Search/filter across saved recipes
- Tagging or categorizing recipes (cuisine, meal type)
