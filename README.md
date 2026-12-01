# MBID Tally

A terminal UI that scans a music library for MP3 files, tallies every **Artist MBID** (MusicBrainz artist ID) found in their tags, and optionally resolves each MBID to an artist name.

## Features

- Recursively scans the directory it is run in for `.mp3` files
- Skips any folder containing a `.ndignore` file (and everything beneath it)
- Reads the Artist MBID from each file's ID3 tags and keeps a running tally
- Handles files with multiple MBIDs (e.g. `id1; id2`) by adding one tally per MBID
- Live-updating table sorted by track count, with scan statistics
- Notifies you when the scan finishes and offers to match every MBID to an artist name via [MusicBrainz](https://musicbrainz.org/)
- Reuses names from a previous `mbid_tally.csv` instead of hitting the API, if you prefer
- Random artist pop-up: picks a random artist with at most N tracks, where you choose N
- Generates an Obsidian-style folder of markdown notes: one note per song and one per artist, optionally with a graph view color group per artist
- Exports results to CSV

## Requirements

- Python 3.10 or newer
- [`mutagen`](https://mutagen.readthedocs.io/), [`textual`](https://textual.textualize.io/), [`musicbrainzngs`](https://python-musicbrainzngs.readthedocs.io/)

```bash
pip install mutagen textual musicbrainzngs
```

If you use [uv](https://docs.astral.sh/uv/), you can skip this and run `uv run --script mbid_tally.py` instead; dependencies are installed automatically.

## Usage

Run the script from the directory you want to scan:

```bash
cd /path/to/music
python /path/to/mbid_tally.py
```

### Keys

| Key | Action |
| --- | ------ |
| `r` | Open the random artist pop-up (after the scan has finished) |
| `g` | Generate markdown notes into a folder (after the scan, with names matched) |
| `m` | Match MBIDs to artist names (after the scan has finished) |
| `s` | Save results to `mbid_tally.csv` in the scanned directory |
| `y` / `n` | Answer Yes / No in dialogs |
| `q` | Quit |

## Install on Windows with the installer (recommended)

`install.bat` automates everything in the manual steps below, so you can run `mbid_tally` from any folder. It needs no administrator rights.

1. Download `install.bat` and `mbid_tally.py` into the **same folder**.
2. Double-click `install.bat`, or run it from a terminal:

   ```bat
   install.bat
   ```

   To install the script somewhere other than the default `C:\Tools\mbid-tally`, pass a folder:

   ```bat
   install.bat "D:\Apps\mbid-tally"
   ```

3. Wait for it to report `Done!`, then **close all open terminal and editor windows**.
4. Open a new terminal in the music folder you want to scan and run:

   ```bat
   mbid_tally
   ```

### What the installer does

1. Checks that `mbid_tally.py` is next to `install.bat`.
2. Installs [uv](https://docs.astral.sh/uv/) if it isn't already installed.
3. Copies `mbid_tally.py` to `C:\Tools\mbid-tally` (or the folder you passed).
4. Pre-downloads the dependencies (`mutagen`, `textual`, `musicbrainzngs`) so the first run starts quickly.
5. Creates the wrapper `%USERPROFILE%\bin\mbid_tally.cmd`.
6. Adds `%USERPROFILE%\bin` to your user `Path`, unless it is already there. Existing `Path` entries are left untouched.

The installer is safe to re-run. To update to a new version of the script, replace `mbid_tally.py` next to `install.bat` and run the installer again.

### Troubleshooting

- **`mbid_tally` is not recognized:** close every terminal and editor window and open a new one. If it still isn't found, sign out and back in so Windows reloads the environment.
- **Could not create `C:\Tools`:** run the installer with another folder, for example `install.bat "%USERPROFILE%\Tools\mbid-tally"`.
- **uv was installed but isn't found:** open a new terminal and run `install.bat` again.
- **Avoid parentheses in the install folder path.** Folders like `C:\Program Files (x86)` can break batch scripts.

### Uninstall

Delete `%USERPROFILE%\bin\mbid_tally.cmd` and the install folder (`C:\Tools\mbid-tally` by default). If you no longer need it, also remove `%USERPROFILE%\bin` from your user `Path` in **Edit environment variables for your account**.

## Manual setup on Windows (optional)

Prefer to do it by hand, or want to see what the installer does? These are the equivalent manual steps.

With [uv](https://docs.astral.sh/uv/) you can install a `mbid_tally` command that works from any folder. The script declares its own dependencies (inline script metadata), so `uv` installs `mutagen`, `textual` and `musicbrainzngs` automatically on first run. No `pip install` needed.

1. **Install uv** if you don't have it (PowerShell):

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

2. **Put the script somewhere permanent**, for example `C:\Tools\mbid-tally\mbid_tally.py`.

3. **Create the wrapper** (`%USERPROFILE%\bin\mbid_tally.cmd`):
   - Create the folder if it doesn't exist: run `mkdir %USERPROFILE%\bin` in Command Prompt.
   - Open Notepad (`Win + R` → `notepad`) and paste these two lines:

     ```bat
     @echo off
     uv run --script "C:\Tools\mbid-tally\mbid_tally.py" %*
     ```

   - Save it with **Save as type: All Files (`*.*`)** and the name `mbid_tally.cmd` inside `%USERPROFILE%\bin`. Adjust the path to wherever you put the script. If you saved it under a different name (for example `main.py`), use that name instead.

4. **Add the folder to your `PATH`:**
   - Press Win, search `env`, and open **Edit environment variables for your account**.
   - Select the user `Path` variable, click **Edit**, then **New**, and add `%USERPROFILE%\bin`.
   - Click **OK** twice.

5. **Restart and run:** close all open terminal and editor windows, open a new terminal in your music folder, and run:

   ```bat
   mbid_tally
   ```

Because the tool scans the directory it is run in, `cd` into the library you want to scan first. The `%*` in the wrapper passes any extra arguments through to the script.

## Random artist picker

Press `r` once the scan has finished to open a pop-up that picks a random artist from your tally, limited to artists with few tracks in your library. It is handy for rediscovering artists you barely own.

1. Type the maximum number of tracks in the input box (a whole number of 1 or more; the default is 5). Only digits are accepted.
2. Press `Enter` (or click **Pick**) to pick an artist who has **that many tracks or fewer**.
3. The pop-up shows the artist's name, MBID, and track count, plus how many artists matched your limit.
4. Press `Enter` again to re-roll. If more than one artist matches, you won't get the same artist twice in a row.
5. Press `Esc` (or click **Close**) to go back to the table.

If you haven't matched names yet (see below), the name shows as `(name not matched yet, press m)`. Names are also taken from an existing `mbid_tally.csv` when available. The pop-up remembers your last limit for the rest of the session.

## Generate Obsidian notes

Press `g` once the scan has finished and artist names are matched to fill a folder with markdown notes, ready to open as an [Obsidian](https://obsidian.md/) vault.

1. Press `g`. If some artists have no name yet, you are asked whether to match names first. Press `g` again when matching finishes. Names already loaded from `mbid_tally.csv` count as matched.
2. Type the destination folder (default: `mbid_vault` inside the scanned folder; relative paths are relative to the scanned folder).
3. Optionally tick **Name folders and artist notes after the artist** (`F2` toggles it, or `Tab` to the checkbox and press `Space`). By default folders and artist notes are named by MBID.
4. Optionally tick **Also write .obsidian/graph.json with a color per artist** (`F3` toggles it). See [Graph colors](#graph-colors).
5. Press `Enter` or click **Generate**. A summary shows how many notes and folders were created or skipped. The dialog remembers your folder and checkbox choices for the rest of the session.

### Folder layout

```
<destination>/
├── <artist-mbid>/
│   ├── <artist-mbid>.md          artist note
│   └── <song name>.md            song note (one artist)
└── <artist1-mbid>,<artist2-mbid>/
    └── <song name>.md            song note (several artists)
```

- Each artist gets a folder named by MBID containing an artist note named by MBID.
- Songs with one artist go in that artist's folder. Songs with several artists go in a folder named by all their MBIDs joined with commas, in tag order. Artist notes for those artists still live in their own single-artist folders.
- Song notes are named after the MP3 file name, without the extension.

With **Name folders and artist notes after the artist** ticked, every `<artist-mbid>` above becomes the artist's name instead, for example:

```
<destination>/
├── Artist One/
│   ├── Artist One.md
│   └── Song A.md
└── Artist One,Artist Two/
    └── Song B.md
```

The front matter still lists both `artist-mbid` and `artist-name`, and the artist note still shows the MBID, so no information is lost. In the song notes, the MBID links point at the artist note and display the MBID, for example `[[Artist One|id1]]`.

### Note format

Song note (MBID mode):

```markdown
---
artist-mbid:
  - id1
  - id2
artist-name:
  - Artist One
  - Artist Two
---
Artist MBID(s): [[id1]]; [[id2]]
Artist Name(s): [[id1|Artist One]]; [[id2|Artist Two]]
```

Artist note:

```markdown
---
artist-mbid:
  - id1
artist-name:
  - Artist One
---
Artist Name: Artist One
Artist MBID: id1
## Songs:
* [[Song file name]]
```

### Graph colors

With **Also write .obsidian/graph.json** ticked, the generator creates `<destination>/.obsidian/graph.json` so Obsidian's graph view colors every artist's notes differently. Each artist gets one color group with a random color; hues are spread around the color wheel so groups stay distinguishable.

```json
{
  "colorGroups": [
    {
      "query": "[\"artist-name\":Beartooth]",
      "color": { "a": 1, "rgb": 14701138 }
    }
  ]
}
```

A new file also contains the usual graph settings (filters, forces, display options), taken from the `GRAPH_DEFAULTS` constant in `mbid_tally.py`. Edit that constant to change them.

- **Existing graph.json:** the file's `colorGroups` are replaced with the new per-artist groups, so any groups you added by hand are lost. All other settings in the file are kept. Re-running picks fresh random colors. If the existing file isn't valid JSON, it is left alone and the summary says so.
- **Closed brackets:** queries are written as `["artist-name":Name]` with the closing `]`. Names with spaces or punctuation are quoted, for example `["artist-name":"Two Words"]`.
- **MBID fallback:** if an artist's name contains a double quote, or two artists share a name, that artist's group matches on `["artist-mbid":...]` instead, so groups never collapse into each other.
- **Group order:** Obsidian colors a node with the first group it matches, and property searches match substrings. Groups are therefore listed with longer names first, so `Beartooth` notes aren't colored as `Bear`.
- **Which notes are colored:** every song and artist note whose front matter lists the artist. A song with several artists takes the color of the first matching group.
- Obsidian reads `graph.json` when it opens the vault. If the vault is already open, close and reopen it to see the colors.

### Details

- **Existing notes are never overwritten**, so it is safe to point it at a vault you already edit. Re-running fills in only what is missing. Notes already on disk are not updated, for example when you add songs later. The one file that can change is `.obsidian/graph.json`, and only when you tick the graph option, which replaces its color groups.
- **Unresolved artists:** if MusicBrainz couldn't find some artists, you are offered the choice to use their MBID as the name. Choose No and press `m` to retry matching instead.
- **Unique note names:** note names are unique across the whole vault so plain `[[links]]` resolve. If two songs share a file name (for example `01 Intro.mp3` in different albums), the later ones become `01 Intro (2)`, `01 Intro (3)` and so on.
- **Artists with the same name:** in name mode, if two artists share a name (after cleaning), each gets the first 8 characters of its MBID appended, for example `Artist One (b16c0872)`, so their folders and notes stay separate.
- **Safe file names:** characters that are invalid in file names or Obsidian links (`\ / : * ? " < > | # ^ [ ]`) are replaced with `_`, including in artist names used as folder names. Special characters in artist names are quoted in the YAML front matter automatically.
- **Very long folder names:** a song with many artists could exceed the 255-character path-component limit. Past about 200 characters the folder name keeps only as many MBIDs as fit. The note's front matter still lists every artist.

## How it works

### Scanning

The script walks the current directory. If a folder contains a file named `.ndignore`, that folder and all of its subfolders are skipped (matching how Navidrome treats the file). The status bar shows MP3s scanned, files with and without an MBID, read errors, ignored folders, and unique MBIDs found.

### Tag reading

MBIDs are read from the ID3 `TXXX` frame called `MusicBrainz Artist Id`, which is what MusicBrainz Picard, Mp3tag and Navidrome use. These alternate names are also accepted (case-insensitive): `MUSICBRAINZ_ARTISTID`, `MusicBrainz ArtistId`, `Artist MBID`, `ARTIST_MBID`.

MBIDs are extracted with a UUID pattern rather than by splitting on a specific separator, so values separated by `;`, `/`, `,` or null bytes all work. If the same MBID appears more than once in a single file, it is counted once for that file.

If your files store the MBID under a different frame name, add it to `MBID_DESCS` near the top of the script.

### Matching names

When the scan completes you are asked whether to match every MBID to an artist name.

- **MusicBrainz API:** Each MBID is looked up with `musicbrainzngs`, starting with the most frequent artists. Lookups are rate-limited to 1 request per second (MusicBrainz's limit), so expect roughly one second per unique MBID. Network errors are retried up to 3 times. Results show as the artist name (with disambiguation in parentheses when available), `(not found)` for a 404, or `(error: ...)` for other failures.
- **Existing CSV:** If `mbid_tally.csv` exists in the scanned directory, its names are loaded at startup. When matching, you are asked whether to use the CSV instead of the API. If some MBIDs are missing from the CSV, you are then asked whether to look up just those on MusicBrainz.

Blank names and failed lookups (anything starting with `(`) in an existing CSV are ignored, so they will be retried through the API.

### CSV format

Pressing `s` writes `mbid_tally.csv`:

```csv
artist_mbid,artist_name,tracks
b16c0872-31a7-4db9-8569-0e3146fcecfc,Example Artist,12
```

Saving before matching does not wipe names from an existing CSV; known names are carried over.

## Configuration

Settings are constants near the top of `mbid_tally.py`:

| Constant | Purpose |
| -------- | ------- |
| `IGNORE_FILE` | Name of the file that marks a folder to skip (default `.ndignore`) |
| `MBID_DESCS` | ID3 `TXXX` descriptions treated as the Artist MBID |
| `APP_NAME`, `APP_VERSION`, `APP_CONTACT` | User agent sent to MusicBrainz. Set `APP_CONTACT` to your own email or URL, as MusicBrainz requests |

## Limitations

- Only `.mp3` files with ID3 tags are scanned. FLAC, M4A, Ogg and other formats are not supported.
- Only the MBID tags listed above are read. Track, album and release MBIDs are ignored.
- Name matching needs an internet connection unless every MBID is already in the CSV.