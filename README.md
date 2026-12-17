# family-history-mcp

A local, read-only MCP server that lets Claude answer questions about your family tree from one GEDCOM file (GEDCOM 5.5.1 or GEDCOM 7). Nothing leaves your machine except the tool results Claude reads.

## Tools

Tools marked * default to the **home person** when no `person_id` is given. Tools marked (scope) default to the home person's **direct ancestors** and accept `scope="blood"` (all blood relatives) or `scope="all"` (everyone in the file).

| Tool | What it returns |
|---|---|
| `find_person(name, birth_year_from?, birth_year_to?, scope="all")` | Matching people and their ids, direct ancestors first, then other relatives, then everyone else. People with no usable birth date are listed separately. |
| `get_person(person_id?)` * | Names, sex, FamilySearch ID, dated events with places, temple ordinances, notes, sources, parents, spouses, children, data-quality flags, and relationship to the home person. |
| `relationship(person_id, other_person_id?)` | How two people are related ("2nd cousin once removed", "grandaunt"), with their closest common ancestors. With one id: how that person is related to the home person. |
| `get_ancestors(person_id?, generations, limit)` * | Ancestors by generation with relationship labels. Reports people reached through more than one line (pedigree collapse). |
| `get_descendants(person_id?, generations, limit)` * | Descendants by generation. |
| `on_this_day(month, day, scope?)` (scope) | Births, marriages and deaths recorded on that day in any year, closest relatives first. Only dates recorded to the day can match. Julian-calendar dates are labelled. |
| `people_by_place(place, scope?)` (scope) | People with any event at a place whose text matches (ignores case and accents). |
| `migration_timeline(person_id?, generations)` * | Dated places for the person and their ancestors in order, moves between them, and parent-to-child birthplace changes. Undated events are listed separately. |
| `ancestor_origins(person_id?, generations?)` * | Where direct ancestors were born: counts by country and region, per generation, with earliest and latest birth years, plus map points from coordinates stored in the file. |
| `temple_ordinances(scope?, ordinance?, temple?, missing?)` (scope) | Latter-day Saint ordinances: how many people have each ordinance recorded, counts by temple, and the people who have one (filter by ordinance or temple) or have no record of one (`missing=true`), closest relatives first. |
| `data_quality_report(scope?)` (scope) | Missing data, impossible or implausible dates and ages, conflicting facts, nonstandard dates, duplicate names, broken links, parser warnings, closest relatives first. |

Every list is capped and reports how many results were left out (`*_omitted`), so a large tree never floods a reply.

## Home person and scope

Set `home_person` in the config to the person the tree centers on (usually you). This turns on relationship labels, closeness ordering, and the `direct`/`blood` scopes. Without it, every scope falls back to `all` and results say so.

Relationships are computed only from the parent and child links in the file, and use the naming RootsMagic shows ("10th great-grandfather", "2nd great-grandaunt"). They are computed before privacy filtering, so they stay correct when living people (you, your parents) sit between the home person and their ancestors. Hidden people still never show names or details. If only one shared ancestor is recorded at the closest level, the result is labelled "half-" with a note, because a missing parent in the file looks the same as a true half-relationship.

**Finding your own id:** you are probably marked possibly living, so `find_person` will not return you. Either open the `.ged` file in a text editor, search for your name and read the id on the line above it (for example `0 @I123@ INDI`), or ask Claude to find a deceased grandparent and run `get_descendants` on them. Hidden people still show their ids.

## Maps

`ancestor_origins` returns `map_points` only for places that already carry coordinates in the GEDCOM file (`PLAC` > `MAP` > `LATI`/`LONG`). I have not verified whether RootsMagic's GEDCOM export includes them; the `places_without_coordinates_total` count will tell you. The server never sends place names to a geocoding service. Adding one would mean sending your ancestors' places to an outside company, so it is left out on purpose.

## Temple ordinances

The server reads these ordinance records, which RootsMagic writes when it imports from FamilySearch:

| Key | GEDCOM tag | Where it sits |
|---|---|---|
| `baptism` | `BAPL` | person |
| `confirmation` | `CONL` | person |
| `initiatory` | `WAC` (RootsMagic exports) or `INIL` (GEDCOM 7) | person |
| `endowment` | `ENDL` | person |
| `sealing_to_parents` | `SLGC` | person, with the parents' family when recorded |
| `sealing_to_spouse` | `SLGS` | couple's family |

Each one returns its date (raw and parsed), temple code, temple name, and any place, status (`STAT`), notes and sources in the file. Ordinances are kept apart from life events, so they never show up in `on_this_day`, place searches, timelines or the date checks.

- **Temple names** come from a code list copied from the Gramps project (`data/lds.xml`, GPL-2.0-or-later), bundled as `src/family_history_mcp/temples.py`. A code not in that list is shown as written with `temple_name: null`. The name is never guessed. That list does not cover every code in a large FamilySearch import, and newer temples are the ones most likely to be missing.
- **"Not recorded" is not "not done".** `missing=true` lists people with no record of that ordinance in this file. The export may have left it out, so check FamilySearch before you request temple work.
- **Privacy:** ordinances and the FamilySearch ID are hidden for possibly-living people, and a couple sealing is hidden if either partner may be living.
- **Living rule:** a dated ordinance shows the person was born before that date, so it counts as evidence like any other dated record. An ordinance is never taken as proof of death.

## Guarantees

**Only facts from the file.** Every date and place is returned as written (`raw`), next to its parsed form. Missing values are `null`. The server never fills in an estimated date or place. Dates that do not follow GEDCOM syntax (for example `March 3, 1890`) are returned as-is, marked `"kind": "unparsed"`, and reported by `data_quality_report`. They are never reinterpreted.

**Checks only report what the dates prove.** Each date becomes a range of possible years (`BEF 1900` means "up to 1900", `ABT 1850` is widened to 1845 to 1855). A problem is reported only if every possible reading has it. If a fact is recorded twice with different values, the checks use the full range covered by all of them, and the conflict itself is reported separately.

**Living people are hidden.** The brief's rule is: no death date AND born within the last 110 years. In practice this means:

- A person with a death **date** is never treated as living.
- `1 DEAT Y` with no date does **not** count as a death date, so the person stays hidden if they could have been born within the window. This follows the rule literally and errs toward privacy.
- If there is no birth date, the person is hidden **unless** another dated record proves they were born before the cutoff: any of their own dated events or temple ordinances, a child's birth or christening, or a parent's death. Approximate dates get the same plus or minus 5 years of extra margin.
- People with no dates at all and no dated relatives are therefore hidden. The quality report counts these under `hidden_only_because_no_dates`, so you can add dates if you want them visible.
- Marriages and other family events are hidden if either partner may be living.
- `SSN` and `IDNO` values are withheld for everyone.

Two modes, set in config:
- `mask` (default): possibly-living people appear in relationships as `Living person (details hidden)` with their id only. They never appear in search, place or date results.
- `exclude`: they are removed entirely, as if not in the file.

The cutoff year is `current year minus living_years`. In 2026 with the default of 110, that is 1916. Anyone who could have been born in 1916 or later counts as within the window.

## Parser choice (tested, not assumed)

I tested the three candidate libraries on the same small 5.5.1 and 7.0 files (versions current on PyPI on 2026-12-11; this may have changed since):

| Case | `gedcom7` 1.4.0 | `ged4py` 0.5.5 | `python-gedcom` 1.1.0 |
|---|---|---|---|
| Reads GEDCOM 7 | Yes, spec-strict | Partly | Generic tree only |
| 5.5.1 `CONC` continuation | **Silently dropped text** (`"A note li"` instead of `"A note line"`) | Correct | n/a |
| GEDCOM 7 leading `@@` escape | Correct | Left `@@` in text | n/a |
| `JULIAN 3 FEB 1700` | Raw text kept | Falls back to an unparsed phrase | n/a |
| ANSEL encoding, BOM, `CHAR` | n/a | Correct (`guess_codec`) | n/a |
| Raw `NAME`/`DATE` text | Kept | Replaced by parsed objects | n/a |

What the server does as a result:

- **Encoding:** `ged4py.parser.guess_codec` (handles ANSEL, BOM and `CHAR`). GEDCOM 7 files are always read as UTF-8, as the spec requires. In testing, `guess_codec` fell back to ANSEL for 7.0 files because they have no `CHAR` record, which turned "Kraków" into "Krak©đw". A 5.x file with no `CHAR` is tried as UTF-8 first, with a warning.
- **GEDCOM 7:** parsed with `gedcom7`, and its validator's findings appear in the quality report. If `gedcom7` rejects a file as non-compliant, the server falls back to its own lenient parser and says so in `parser_warnings`, instead of failing.
- **GEDCOM 5.x:** a small built-in line parser that keeps raw text and joins `CONC`/`CONT`. Dates are parsed by the server's own code for both versions, so they behave the same way.

## Quick start (double-click)

1. Install Python 3.11 or newer from python.org if you do not have it. On Windows, tick "Add python.exe to PATH".
2. Get this folder onto your computer (GitHub Desktop: File, Clone repository).
3. Double-click **Install-Mac.command** (Mac) or **Install-Windows.bat** (Windows). It installs everything into a `.venv` folder here, asks for your `.ged` file (you can drag it into the window) and your person id, checks that the file loads, and writes `~/.config/family-history-mcp/config.toml`.
4. Double-click **Start-Mac.command** or **Start-Windows.bat** whenever you want the app. Your browser opens on it; close the window to stop it.

Tested in the build container (Linux): the Mac installer and start script, run end to end on a fresh copy. The Windows `.bat` files have not been run on Windows yet. On a Mac, if you see "cannot be opened because it is from an unidentified developer", right-click the file and choose Open.

## Setup

Requires Python 3.11 or newer.

```bash
git clone <this repo> family-history-mcp
```

```bash
cd family-history-mcp
```

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e .
```

On Windows the last command is `.venv\Scripts\pip install -e .`

### Config

```bash
mkdir -p ~/.config/family-history-mcp
```

```bash
cp config.example.toml ~/.config/family-history-mcp/config.toml
```

Edit `[gedcom] path` to point at your file. See `config.example.toml` for privacy and quality settings. The config file is looked up in this order: `--config PATH`, then the `FAMILY_HISTORY_CONFIG` environment variable, then `~/.config/family-history-mcp/config.toml`. `--gedcom PATH` or `FAMILY_HISTORY_GEDCOM` overrides the GEDCOM path. The file is reloaded automatically when it changes on disk.

Check that it starts. It prints nothing and waits for an MCP client on stdin; press Ctrl+C to stop. An error here means a config or install problem:

```bash
.venv/bin/family-history-mcp --config ~/.config/family-history-mcp/config.toml
```

Set your home person (see "Finding your own id" above) in the config:

```toml
[tree]
home_person = "@I123@"
default_scope = "direct"
```

### Claude Code

Syntax checked against https://code.claude.com/docs/en/mcp on 2026-12-11. Use the absolute path to the script in your virtual environment:

```bash
claude mcp add --scope user --transport stdio family-history -- /ABSOLUTE/PATH/family-history-mcp/.venv/bin/family-history-mcp --config /ABSOLUTE/PATH/.config/family-history-mcp/config.toml
```

- `--scope user` makes it available in all your projects. Leave it out (default `local`) to limit it to the current project. Avoid `--scope project` unless you mean to share it: that writes `.mcp.json` into the repo, including your file paths.
- Everything after `--` is passed to the server unchanged.
- Verify with `claude mcp list`, or `/mcp` inside Claude Code (the server should show a checkmark).

### Claude Desktop

**I could not verify these steps against current documentation** (the docs site was unreachable from the environment this was built in). They match how Claude Desktop has worked, but check the official MCP "connect local servers" guide if anything differs.

1. Open Claude Desktop, go to Settings, then Developer, then Edit Config. This opens `claude_desktop_config.json`, which is usually at:
   - macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
   - Windows: `%APPDATA%\Claude\claude_desktop_config.json`
2. Add the server (use absolute paths; `~` is not expanded here):

```json
{
  "mcpServers": {
    "family-history": {
      "command": "/ABSOLUTE/PATH/family-history-mcp/.venv/bin/family-history-mcp",
      "args": ["--config", "/ABSOLUTE/PATH/.config/family-history-mcp/config.toml"]
    }
  }
}
```

   On Windows the command is `C:\\path\\to\\family-history-mcp\\.venv\\Scripts\\family-history-mcp.exe`.
3. Quit Claude Desktop completely and reopen it. The tools should appear in the tools menu.

If the server is configured but the GEDCOM path is wrong, the tools still load and each call returns a clear "Configuration problem" or "GEDCOM file not found" message.

## Web app (local)

A browser app built on the same code, for the things that are easier to see than to ask about. It runs only on your computer and uses the same config file as the MCP server.

```bash
.venv/bin/family-history-app
```

It loads the file (about 30 to 40 seconds for a 160,000-person file), then opens `http://127.0.0.1:8765/`. Options: `--config`, `--gedcom`, `--home`, `--port`, `--no-browser`. Stop it with Ctrl+C.

| Page | What it shows |
|---|---|
| Home | Counts, who in your direct line was born, married or died on today's date (step through days), where your ancestors were born, how many ordinances are recorded |
| Tree | A fan chart of 3 to 7 generations, father's line in blue and mother's in orange. Click anyone to center the tree on them. The panel shows their events, parents, spouses, children, temple ordinances, data checks and a link to their FamilySearch record |
| Map | Where direct ancestors were born, as bubbles per country (and per US state), with a generation range filter, a table view, and the people behind each bubble |
| Temple | Ordinances recorded vs. not recorded, the temples used most, and lists of people who have, or have no record of, an ordinance |
| Data quality | The quality report as tiles and tables |

**How the map works without sending your data anywhere.** The world outline is bundled (Natural Earth 110m, public domain). Each birthplace is placed by the last part of its text, matched against the country names Natural Earth lists in English and about 25 other languages ("Deutschland" finds Germany), and US state names. A bubble sits at a fixed point inside the country or state, not at the town.

- Nothing is guessed. Abbreviations ("Eng.") and historical names ("Prussia", "Holy Roman Empire", "British Colonial America") are listed under **Not on the map** with their counts. If you want them drawn, say where they go in the config:

  ```toml
  [map.aliases]
  "Eng." = "England"
  "Prussia" = "Germany"
  ```

  Which modern country a historical place belongs to is your call, so the app never decides it for you.
- A name that is both a country and a US state ("Georgia") is left unmatched unless you add an alias.
- "United Kingdom" is drawn as its own bubble inside England, separate from England, Scotland and Wales, because the file says "United Kingdom" and nothing more.
- Rebuild the map data with `python scripts/build_world.py <folder with the Natural Earth files>`.

**Security.** The app only listens on 127.0.0.1 and refuses requests addressed to any other host name, so another device or a web page using a different address cannot read it. It does not send anything to the internet. The only outside link is "FamilySearch" on a person, which opens their record in your browser when you click it.

## Example questions

- "Find Michael Brennan born in the 1840s and show his parents."
- "Who in my tree was born, married or died on March 12?"
- "Show the migration timeline for @I9@ over 4 generations."
- "Run a data quality report and list the impossible dates first."
- "Where were my ancestors born? Group them by country and generation."
- "How is @I4521@ related to me?"
- "Which of my direct ancestors were born on today's date?"
- "Which of my direct ancestors have no endowment recorded?"
- "How many ordinances for my ancestors were done in the Logan temple?"

## Tests

```bash
.venv/bin/pip install -e '.[dev]'
```

```bash
.venv/bin/pytest
```

`tests/data/` holds the same small **fictional** family written in GEDCOM 5.5.1 and in GEDCOM 7. Every tool test runs on both files and must give identical answers. The fixtures include possibly-living people, a `DEAT Y` with no date, an undated ancestor whose age is proved by his child, a Julian date, a nonstandard date, conflicting birth dates, a parent aged 9, a child born after the mother's death, duplicate names, a dangling link, temple ordinances (including an unknown temple code and ordinances of a living person), a FamilySearch ID, `CONC`, `@@` escapes, `SNOTE`, `PHRASE` and `@VOID@`. Web tests cover every API route, the host check, privacy in the pedigree, and place matching (including that nothing is guessed). Further tests cover ANSEL, BOM, missing `CHAR`, non-compliant GEDCOM 7 fallback, and an end-to-end run through the MCP protocol.

Rough performance in the build container (synthetic data; your hardware and data will differ):
- 50,000 people, 7 MB: first load 2.5 s (5.5.1) or 5.0 s (7.0, which includes spec validation), name search about 0.15 s.
- 100,000 people with a home person set, worst case where everyone is a direct ancestor: first load 6.3 s (5.5.1, including relationship maps), quality report 1.8 s, `ancestor_origins` 0.8 s, other tools under 0.6 s.

The file is loaded once and reloaded only when it changes on disk.

## Limitations

- Places are compared as text. "Cork, Ireland" and "Cork, County Cork, Ireland" count as different places. Nothing is geocoded.
- Hebrew and French Republican calendar dates are shown but not used in year comparisons.
- `get_person` returns the first `NAME` as the main name and lists all names.
- FamilySearch Memories (photos, stories, documents) are not read. RootsMagic's FamilySearch import reportedly does not bring them across, and the server ignores media links (`OBJE`).
- Read-only. The server never writes to your GEDCOM file.
