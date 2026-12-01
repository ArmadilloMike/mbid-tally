#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "mutagen",
#     "textual",
#     "musicbrainzngs",
# ]
# ///
"""
mbid_tally.py - Tally Artist MBIDs across every MP3 under the current directory.

* Walks the directory it was run in (recursively).
* Skips any folder containing a file named ".ndignore" (and everything below it).
* Reads each MP3's "MusicBrainz Artist Id" tag and tallies every MBID found.
  Files with several MBIDs (e.g. "id1; id2") add one tally per MBID.
* When the scan finishes you are notified and asked whether to look up the
  artist name for every MBID on MusicBrainz (via musicbrainzngs).
* Press "r" to open a pop-up that picks a random artist with at most N tracks
  (you choose N).
* Press "g" to fill a folder with Obsidian-style markdown notes: one note per
  song and one per artist, laid out as <folder>/<artist-mbid>/<song>.md
  (songs with several artists go in <mbid1>,<mbid2>/). Artist names must be
  matched first. Options name folders and artist notes after the artist's
  name instead of the MBID, and write .obsidian/graph.json with a random
  graph color group per artist.
* If a previous mbid_tally.csv exists, its names are loaded at startup and you
  are offered the choice to use them instead of calling the API. Only MBIDs
  missing from the CSV need an API lookup.

Install:  pip install mutagen textual musicbrainzngs   (or run with: uv run --script mbid_tally.py)
Keys:     r = random artist   g = generate notes   m = match names   s = save CSV   q = quit
"""

import colorsys
import csv
import json
import os
import random
import re
import time
from collections import Counter
from pathlib import Path

import musicbrainzngs
from mutagen.id3 import ID3, ID3NoHeaderError
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Static,
)

IGNORE_FILE = ".ndignore"

# MusicBrainz requires an identifying user agent. Put your own contact
# (email or URL) here to be a good API citizen.
APP_NAME = "mbid-tally"
APP_VERSION = "0.1"
APP_CONTACT = "https://github.com/ArmadilloMike"

# TXXX descriptions that hold the Artist MBID (compared case-insensitively).
# "MusicBrainz Artist Id" is what Picard / Mp3tag / Navidrome use.
MBID_DESCS = {
    "musicbrainz artist id",
    "musicbrainz_artistid",
    "musicbrainz artistid",
    "artist mbid",
    "artist_mbid",
}

UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)


def extract_mbids(path: str) -> list[str]:
    """Return the unique Artist MBIDs found in one MP3 file (order preserved)."""
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        return []

    found: list[str] = []
    for frame in tags.getall("TXXX"):
        if frame.desc.strip().lower() in MBID_DESCS:
            for value in frame.text:
                # Regex handles separators like ";", "/", ",", or null bytes.
                found.extend(m.lower() for m in UUID_RE.findall(str(value)))
    return list(dict.fromkeys(found))


def load_csv_names(path: Path) -> dict[str, str]:
    """Load mbid -> name from a previous mbid_tally.csv (skips blank/failed rows)."""
    names: dict[str, str] = {}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                mbid = (row.get("artist_mbid") or "").strip().lower()
                name = (row.get("artist_name") or "").strip()
                if UUID_RE.fullmatch(mbid) and name and not name.startswith("("):
                    names[mbid] = name
    except (OSError, csv.Error, UnicodeDecodeError):
        pass
    return names


INVALID_NAME_CHARS = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]')
WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {
    f"lpt{i}" for i in range(1, 10)
}
MAX_FOLDER_LEN = 200  # stay well under the 255-char limit for one path component


def safe_name(text: str) -> str:
    """Make text safe as a note/file name on Windows, macOS, Linux and Obsidian."""
    text = INVALID_NAME_CHARS.sub("_", text).strip().rstrip(". ")
    if not text:
        return "untitled"
    if text.lower() in WINDOWS_RESERVED:
        text += "_"
    return text


def yaml_str(value: str) -> str:
    """Quote a YAML scalar only when it needs it."""
    value = " ".join(value.split())
    plain = re.fullmatch(r"[^\W_][\w .()/+&\-]*", value) is not None
    risky = (
        value.lower() in {"true", "false", "null", "yes", "no", "on", "off", "~"}
        or re.fullmatch(r"[\d.+\-eE_]+", value) is not None
        or value != value.strip()
        or value.endswith(":")
    )
    if plain and not risky:
        return value
    return json.dumps(value, ensure_ascii=False)


def yaml_list(key: str, items: list[str]) -> str:
    return f"{key}:\n" + "".join(f"  - {yaml_str(i)}\n" for i in items)


def link_alias(text: str) -> str:
    """Make text safe for use as the alias part of an [[id|alias]] wikilink."""
    return " ".join(re.sub(r"[|\[\]]", " ", text).split())


# Defaults for a new .obsidian/graph.json (colorGroups is filled in per artist).
GRAPH_DEFAULTS = {
    "collapse-filter": True,
    "search": "",
    "showTags": False,
    "showAttachments": False,
    "hideUnresolved": False,
    "showOrphans": True,
    "collapse-color-groups": False,
    "colorGroups": [],
    "collapse-display": True,
    "showArrow": False,
    "textFadeMultiplier": 0,
    "nodeSizeMultiplier": 1,
    "lineSizeMultiplier": 1,
    "collapse-forces": True,
    "centerStrength": 0.344390243902439,
    "repelStrength": 10,
    "linkStrength": 1,
    "linkDistance": 250,
    "scale": 0.04231590268975835,
    "close": False,
}


def graph_query(key: str, value: str) -> str:
    """Obsidian property search, e.g. ["artist-name":Beartooth] or ["artist-name":"Two Words"]."""
    if not re.fullmatch(r"[\w.\-]+", value):
        value = f'"{value}"'
    return f'["{key}":{value}]'


def random_colors(n: int, rng: random.Random) -> list[int]:
    """n vivid, well-separated random colors as Obsidian RGB integers."""
    start = rng.random()
    colors = []
    for i in range(n):
        hue = (start + i * 0.618033988749895) % 1.0  # golden-ratio hue spacing
        r, g, b = colorsys.hsv_to_rgb(hue, rng.uniform(0.55, 0.9), rng.uniform(0.8, 1.0))
        colors.append((round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255))
    return colors


def write_graph_config(dest: Path, artists: dict[str, str], rng=None) -> tuple[str, int]:
    """
    Create or update dest/.obsidian/graph.json with one color group per artist.
    An existing file keeps all its other settings; its colorGroups are replaced
    with the new per-artist groups. Returns (status, group_count) where status is
    "created", "updated" or "invalid" (existing file isn't valid JSON, untouched).
    """
    rng = rng or random.Random()
    clean = {m: " ".join(n.split()) for m, n in artists.items()}
    name_counts = Counter(n.lower() for n in clean.values())

    entries = []  # (name, query, sort length)
    for mbid, name in sorted(clean.items(), key=lambda kv: (kv[1].lower(), kv[0])):
        if not name or '"' in name or name_counts[name.lower()] > 1:
            # Names that can't be quoted safely or aren't unique: match by MBID.
            entries.append((name, graph_query("artist-mbid", mbid), 0))
        else:
            entries.append((name, graph_query("artist-name", name), len(name)))

    colors = random_colors(len(entries), rng)
    groups = [
        {"query": query, "color": {"a": 1, "rgb": rgb}}
        for (_, query, _), rgb in zip(entries, colors)
    ]
    # Obsidian colors a node with the first group it matches and property
    # searches are substring matches, so list longer names first ("Beartooth"
    # before "Bear").
    order = sorted(range(len(entries)), key=lambda i: (-entries[i][2], i))
    groups = [groups[i] for i in order]

    path = dest / ".obsidian" / "graph.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except (ValueError, OSError):
            return "invalid", 0
        data["colorGroups"] = groups
        status, added = "updated", len(groups)
    else:
        data = dict(GRAPH_DEFAULTS)
        data["colorGroups"] = groups
        status, added = "created", len(groups)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return status, added


def artist_labels(mbids, name_of, use_names: bool) -> dict[str, str]:
    """
    Map each MBID to the label used for its folder and artist note: the MBID
    itself, or the (file-name-safe) artist name. If several artists share a
    name, each gets its MBID's first 8 characters appended so they stay distinct.
    """
    mbids = sorted(set(mbids))
    if not use_names:
        return {m: m for m in mbids}
    base = {m: safe_name(safe_name(" ".join(name_of(m).split()))[:100]) for m in mbids}
    groups: dict[str, int] = {}
    for b in base.values():
        groups[b.lower()] = groups.get(b.lower(), 0) + 1
    return {
        m: b if groups[b.lower()] == 1 else f"{b} ({m[:8]})" for m, b in base.items()
    }


def build_vault(
    dest: Path,
    files,
    name_of,
    progress=None,
    use_names: bool = False,
    graph: bool = False,
) -> Counter:
    """
    Write Obsidian notes under dest:
        dest/<label>/<label>.md              artist note
        dest/<label>/<song>.md               song by one artist
        dest/<label1>,<label2>/<song>.md     song by several artists
    where <label> is the artist MBID, or the artist name when use_names is set.
    files: list of (relative mp3 path, [mbids]); name_of: mbid -> artist name.
    Existing files are never overwritten (except that graph=True replaces the color
    groups in an existing .obsidian/graph.json). Returns a Counter of statistics.
    """
    stats: Counter = Counter()
    dest.mkdir(parents=True, exist_ok=True)

    # Note names must be unique across the vault so plain [[links]] resolve.
    labels = artist_labels([m for _, mbids in files for m in mbids], name_of, use_names)
    used = {label.lower() for label in labels.values()}
    artist_songs: dict[str, list[str]] = {}
    folders: set[str] = set()

    def write_new(path: Path, text: str, kind: str) -> None:
        if path.exists():
            stats[f"{kind}_skipped"] += 1
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        stats[f"{kind}_created"] += 1

    def wikilink(target: str, shown: str) -> str:
        shown = link_alias(shown)
        return f"[[{target}]]" if shown == target else f"[[{target}|{shown}]]"

    total = len(files)
    for i, (relpath, mbids) in enumerate(files, 1):
        base = safe_name(Path(relpath).stem)
        note = base
        n = 2
        while note.lower() in used:
            note = f"{base} ({n})"
            n += 1
        used.add(note.lower())

        # Folder name: the song's MBIDs joined by commas (trimmed if too long).
        keep: list[str] = []
        for m in mbids:
            if keep and len(",".join(keep + [labels[m]])) > MAX_FOLDER_LEN:
                break
            keep.append(labels[m])
        if len(keep) < len(mbids):
            stats["folders_trimmed"] += 1
        folder = ",".join(keep)
        folders.add(folder)

        names = [name_of(m) for m in mbids]
        text = (
            "---\n"
            + yaml_list("artist-mbid", mbids)
            + yaml_list("artist-name", names)
            + "---\n"
            + "Artist MBID(s): "
            + "; ".join(wikilink(labels[m], m) for m in mbids)
            + "\n"
            + "Artist Name(s): "
            + "; ".join(wikilink(labels[m], nm) for m, nm in zip(mbids, names))
            + "\n"
        )
        write_new(dest / folder / f"{note}.md", text, "songs")
        for m in mbids:
            artist_songs.setdefault(m, []).append(note)
        if progress and (i % 100 == 0 or i == total):
            progress(i, total)

    for mbid, songs in artist_songs.items():
        name = name_of(mbid)
        text = (
            "---\n"
            + yaml_list("artist-mbid", [mbid])
            + yaml_list("artist-name", [name])
            + "---\n"
            + f"Artist Name: {' '.join(name.split())}\n"
            + f"Artist MBID: {mbid}\n"
            + "## Songs:\n"
            + "".join(f"* [[{s}]]\n" for s in sorted(songs, key=str.lower))
        )
        label = labels[mbid]
        folders.add(label)
        write_new(dest / label / f"{label}.md", text, "artists")

    if graph:
        status, added = write_graph_config(dest, {m: name_of(m) for m in labels})
        stats[f"graph_{status}"] = 1
        stats["graph_groups"] = added

    stats["folders"] = len(folders)
    return stats


def lookup_artist_name(mbid: str) -> str:
    """Look up one artist on MusicBrainz. Returns a display name or a marker."""
    for attempt in range(3):
        try:
            artist = musicbrainzngs.get_artist_by_id(mbid)["artist"]
            name = artist.get("name", "(no name)")
            if artist.get("disambiguation"):
                name += f" ({artist['disambiguation']})"
            return name
        except musicbrainzngs.ResponseError as e:
            if getattr(e.cause, "code", None) == 404:
                return "(not found)"
            return f"(error: {e.cause})"
        except musicbrainzngs.NetworkError:
            time.sleep(2 * (attempt + 1))
        except musicbrainzngs.WebServiceError as e:
            return f"(error: {e})"
    return "(network error)"


class ConfirmScreen(ModalScreen[bool]):
    """Generic Yes/No dialog."""

    CSS = """
    ConfirmScreen { align: center middle; }
    #dialog {
        width: 64;
        height: auto;
        padding: 1 2;
        border: thick $accent;
        background: $surface;
    }
    #dialog Label { width: 100%; margin-bottom: 1; }
    #buttons { height: auto; align-horizontal: center; }
    #buttons Button { margin: 0 2; }
    """
    BINDINGS = [("y", "answer(True)", "Yes"), ("n", "answer(False)", "No")]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.message)
            with Horizontal(id="buttons"):
                yield Button("Yes (y)", variant="success", id="yes")
                yield Button("No (n)", variant="default", id="no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_answer(self, value: bool) -> None:
        self.dismiss(value)


def eta_text(n: int) -> str:
    mins, secs = divmod(max(1, n), 60)  # MusicBrainz allows ~1 request/second
    return f"{mins}m {secs}s" if mins else f"{secs}s"


class RandomArtistScreen(ModalScreen[None]):
    """Pop-up that picks a random artist with at most N tracks."""

    CSS = """
    RandomArtistScreen { align: center middle; }
    #rdialog {
        width: 70;
        height: auto;
        padding: 1 2;
        border: thick $accent;
        background: $surface;
    }
    #rdialog Label { width: 100%; margin-bottom: 1; }
    #rdialog Input { margin-bottom: 1; }
    #result { width: 100%; height: auto; min-height: 5; margin-bottom: 1; }
    #rbuttons { height: auto; align-horizontal: center; }
    #rbuttons Button { margin: 0 2; }
    """
    BINDINGS = [("escape", "close", "Close")]

    def __init__(self) -> None:
        super().__init__()
        self.last: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="rdialog"):
            yield Label("[b]Random artist[/b]\nPick an artist with at most this many tracks:")
            yield Input(
                value=str(self.app.random_limit),
                placeholder="Max tracks",
                type="integer",
                id="limit",
            )
            yield Static("[dim]Press Enter to pick an artist.[/dim]", id="result")
            with Horizontal(id="rbuttons"):
                yield Button("Pick (enter)", variant="success", id="pick")
                yield Button("Close (esc)", id="close")

    def on_mount(self) -> None:
        self.query_one("#limit", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.pick()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "pick":
            self.pick()
        else:
            self.dismiss()

    def action_close(self) -> None:
        self.dismiss()

    def pick(self) -> None:
        result = self.query_one("#result", Static)
        raw = self.query_one("#limit", Input).value.strip()
        if not raw.isdigit() or int(raw) < 1:
            result.update("[red]Enter a whole number of 1 or more.[/red]")
            return
        limit = int(raw)
        self.app.random_limit = limit

        candidates = [m for m, n in self.app.counts.items() if n <= limit]
        if not candidates:
            result.update(f"No artists have {limit} or fewer tracks.")
            return
        if len(candidates) > 1 and self.last in candidates:
            candidates_to_roll = [m for m in candidates if m != self.last]
        else:
            candidates_to_roll = candidates
        mbid = random.choice(candidates_to_roll)
        self.last = mbid

        name = (
            self.app.names.get(mbid)
            or self.app.csv_names.get(mbid)
            or "(name not matched yet, press m)"
        )
        tracks = self.app.counts[mbid]
        result.update(
            f"[b]{name}[/b]\n"
            f"MBID:   {mbid}\n"
            f"Tracks: {tracks}\n"
            f"[dim]{len(candidates)} artists have {limit} or fewer tracks[/dim]"
        )


class GenerateScreen(ModalScreen[None]):
    """Pop-up that fills a folder with Obsidian notes for every song and artist."""

    CSS = """
    GenerateScreen { align: center middle; }
    #gdialog {
        width: 78;
        height: auto;
        padding: 1 2;
        border: thick $accent;
        background: $surface;
    }
    #gdialog Label { width: 100%; margin-bottom: 1; }
    #gdialog Input { margin-bottom: 1; }
    #use_names, #graph { border: none; height: 1; padding: 0; margin-bottom: 1; }
    #gresult { width: 100%; height: auto; min-height: 6; margin-bottom: 1; }
    #gbuttons { height: auto; align-horizontal: center; }
    #gbuttons Button { margin: 0 2; }
    """
    BINDINGS = [
        ("escape", "close", "Close"),
        ("f2", "toggle_names", "Names/MBID"),
        ("f3", "toggle_graph", "Graph colors"),
    ]

    def __init__(self, names: dict[str, str]) -> None:
        super().__init__()
        self.names = names
        self.busy = False

    def compose(self) -> ComposeResult:
        with Vertical(id="gdialog"):
            yield Label(
                "[b]Generate Obsidian notes[/b]\n"
                "One note per song and one per artist, laid out as\n"
                "[dim]<folder>/<artist>/<song>.md[/dim]"
            )
            yield Label("Destination folder:")
            yield Input(
                value=str(self.app.vault_dir),
                placeholder="Folder to fill with notes",
                id="dest",
            )
            yield Checkbox(
                "Name folders and artist notes after the artist (F2)",
                value=self.app.vault_use_names,
                id="use_names",
            )
            yield Checkbox(
                "Also write .obsidian/graph.json with a color per artist (F3)",
                value=self.app.vault_graph,
                id="graph",
            )
            yield Static(
                f"{len(self.app.files)} songs, {len(self.names)} artists.\n"
                "[dim]Existing files are never overwritten.[/dim]",
                id="gresult",
            )
            with Horizontal(id="gbuttons"):
                yield Button("Generate (enter)", variant="success", id="go")
                yield Button("Close (esc)", id="close")

    def on_mount(self) -> None:
        self.query_one("#dest", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.start()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "go":
            self.start()
        else:
            self.dismiss()

    def action_close(self) -> None:
        self.dismiss()

    def action_toggle_names(self) -> None:
        box = self.query_one("#use_names", Checkbox)
        box.value = not box.value

    def action_toggle_graph(self) -> None:
        box = self.query_one("#graph", Checkbox)
        box.value = not box.value

    def start(self) -> None:
        if self.busy:
            return
        result = self.query_one("#gresult", Static)
        raw = self.query_one("#dest", Input).value.strip().strip('"')
        if not raw:
            result.update("[red]Enter a destination folder.[/red]")
            return
        dest = Path(raw).expanduser()
        if not dest.is_absolute():
            dest = self.app.root / dest
        if dest.exists() and not dest.is_dir():
            result.update("[red]That path is a file, not a folder.[/red]")
            return
        self.busy = True
        self.query_one("#go", Button).disabled = True
        result.update("Working...")
        use_names = self.query_one("#use_names", Checkbox).value
        self.app.vault_dir = dest
        self.app.vault_use_names = use_names
        graph = self.query_one("#graph", Checkbox).value
        self.app.vault_graph = graph
        self.run_build(dest, use_names, graph)

    @work(thread=True, exclusive=True, group="vault")
    def run_build(self, dest: Path, use_names: bool, graph: bool) -> None:
        def progress(done: int, total: int) -> None:
            self.app.call_from_thread(
                self.query_one("#gresult", Static).update,
                f"Working... {done}/{total} songs",
            )

        try:
            stats = build_vault(
                dest,
                list(self.app.files),
                self.names.__getitem__,
                progress,
                use_names,
                graph,
            )
        except OSError as e:
            self.app.call_from_thread(self.finish, dest, None, str(e))
            return
        self.app.call_from_thread(self.finish, dest, stats, None)

    def finish(self, dest: Path, stats: Counter | None, error: str | None) -> None:
        self.busy = False
        self.query_one("#go", Button).disabled = False
        result = self.query_one("#gresult", Static)
        if error or stats is None:
            result.update(f"[red]Failed:[/red] {error}")
            return
        lines = [
            "[green]Done.[/green]",
            f"Song notes:   {stats['songs_created']} created, {stats['songs_skipped']} skipped",
            f"Artist notes: {stats['artists_created']} created, {stats['artists_skipped']} skipped",
            f"Folders:      {stats['folders']}",
        ]
        if stats["graph_created"]:
            lines.append(f"graph.json:   created ({stats['graph_groups']} color groups)")
        elif stats["graph_updated"]:
            lines.append(f"graph.json:   updated ({stats['graph_groups']} color groups replaced)")
        elif stats["graph_invalid"]:
            lines.append("[yellow]graph.json isn't valid JSON, so it was left untouched.[/yellow]")
        if stats["folders_trimmed"]:
            lines.append(
                f"[yellow]{stats['folders_trimmed']} multi-artist folder names were "
                f"shortened to fit path limits.[/yellow]"
            )
        lines.append(f"[dim]{dest}[/dim]")
        result.update("\n".join(lines))
        self.app.bell()


class MBIDTally(App):
    TITLE = "Artist MBID Tally"
    BINDINGS = [
        ("r", "random", "Random artist"),
        ("g", "generate", "Generate notes"),
        ("m", "match", "Match names"),
        ("s", "save", "Save CSV"),
        ("q", "quit", "Quit"),
    ]
    CSS = """
    #status { padding: 0 1; height: 3; content-align: left middle; }
    DataTable { height: 1fr; }
    """

    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.counts: Counter[str] = Counter()
        self.names: dict[str, str] = {}
        self._pending_names: dict[str, str] = {}
        self.stats = {
            "scanned": 0,
            "with_mbid": 0,
            "without_mbid": 0,
            "errors": 0,
            "ignored_dirs": 0,
        }
        self.current = ""
        self.done = False
        self.started = time.monotonic()
        self.elapsed = 0.0
        self.lookup_running = False
        self.lookup_done = 0
        self.lookup_total = 0
        self._rendered_version = -1
        self._version = 0
        self._col_layout: tuple[int, int, int] | None = None
        self.csv_path = root / "mbid_tally.csv"
        self.csv_names: dict[str, str] = {}
        self.random_limit = 5
        self.files: list[tuple[str, list[str]]] = []
        self.vault_dir = root / "mbid_vault"
        self.vault_use_names = False
        self.vault_graph = False

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="status")
        yield DataTable(id="table", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        musicbrainzngs.set_useragent(APP_NAME, APP_VERSION, APP_CONTACT)
        musicbrainzngs.set_rate_limit(1.0, 1)
        table = self.query_one(DataTable)
        table.cursor_type = "row"
        self.fit_columns()
        if self.csv_path.is_file():
            self.csv_names = load_csv_names(self.csv_path)
            if self.csv_names:
                self.notify(
                    f"Found {self.csv_path.name} with {len(self.csv_names)} saved "
                    f"artist names.",
                    timeout=8,
                )
        self.set_interval(0.25, self.refresh_view)
        self.scan()

    def on_resize(self, event: events.Resize) -> None:
        self.fit_columns(event.size.width)

    def fit_columns(self, width: int | None = None) -> None:
        """(Re)build the table columns so they span the full terminal width."""
        try:
            table = self.query_one(DataTable)
        except Exception:
            return  # not mounted yet
        mbid_w, count_w = 36, 8
        # 3 columns x 2 cells of padding, 2 for the scrollbar, 1 spare
        name_w = max(12, (width or self.size.width) - mbid_w - count_w - 9)
        layout = (mbid_w, name_w, count_w)
        if layout == self._col_layout:
            return
        self._col_layout = layout
        table.clear(columns=True)
        table.add_column("Artist MBID", width=mbid_w, key="mbid")
        table.add_column("Artist name", width=name_w, key="name")
        table.add_column("Tracks", width=count_w, key="count")
        self._rendered_version = -1  # force rows to be redrawn
        self._pending_names.clear()

    # ---- background scan -------------------------------------------------
    @work(thread=True, exclusive=True, group="scan")
    def scan(self) -> None:
        for dirpath, dirnames, filenames in os.walk(self.root):
            if IGNORE_FILE in filenames:
                dirnames[:] = []  # don't descend into subfolders either
                self.stats["ignored_dirs"] += 1
                continue
            dirnames.sort()
            for name in sorted(filenames):
                if not name.lower().endswith(".mp3"):
                    continue
                path = os.path.join(dirpath, name)
                self.current = os.path.relpath(path, self.root)
                self.stats["scanned"] += 1
                try:
                    mbids = extract_mbids(path)
                except Exception:
                    self.stats["errors"] += 1
                    continue
                if mbids:
                    self.files.append((self.current, mbids))
                    self.stats["with_mbid"] += 1
                    for mbid in mbids:
                        self.counts[mbid] += 1
                    self._version += 1
                else:
                    self.stats["without_mbid"] += 1
        self.elapsed = time.monotonic() - self.started
        self.done = True
        self._version += 1
        self.call_from_thread(self.scan_finished)

    def scan_finished(self) -> None:
        self.refresh_view()  # make sure the final table is drawn
        self.bell()
        if not self.counts:
            self.notify("Scan complete: no Artist MBIDs found.", title="Done",
                        severity="warning", timeout=10)
            return
        self.notify(
            f"Scan complete: {len(self.counts)} unique MBIDs in "
            f"{self.stats['with_mbid']} files.",
            title="Done",
            timeout=10,
        )
        if self.csv_names:
            hint = (
                f"[dim]{self.csv_path.name} has {len(self.csv_names)} saved names; "
                f"you'll be asked whether to use it instead of the API.[/dim]"
            )
        else:
            hint = (
                f"[dim]Rate-limited to 1 request/sec, roughly "
                f"{eta_text(len(self.counts))}.[/dim]"
            )
        self.push_screen(
            ConfirmScreen(
                f"[b]Scan complete.[/b]\n\n"
                f"Found {len(self.counts)} unique artist MBIDs.\n"
                f"Match every MBID to an artist name?\n{hint}"
            ),
            self.on_match_answer,
        )

    def on_match_answer(self, answer: bool | None) -> None:
        if answer:
            self.start_lookup()

    # ---- names -------------------------------------------------------------
    def api_name(self, mbid: str) -> str | None:
        """A real name from a MusicBrainz lookup (not a '(not found)' marker)."""
        name = self.names.get(mbid)
        return name if name and not name.startswith("(") else None

    def best_name(self, mbid: str) -> str | None:
        return self.api_name(mbid) or self.csv_names.get(mbid)

    # ---- generate notes ----------------------------------------------------
    def action_generate(self) -> None:
        if not self.done:
            self.notify("Wait for the scan to finish first.", severity="warning")
            return
        if self.lookup_running:
            self.notify("Name matching is still running.", severity="warning")
            return
        if not self.files:
            self.notify("No MBIDs to write notes for.", severity="warning")
            return

        mbids = list(self.counts)
        missing = [m for m in mbids if not self.best_name(m)]
        if not missing:
            self.open_generate({m: self.best_name(m) for m in mbids})
            return

        unattempted = [m for m in missing if m not in self.names]
        if unattempted:
            self.push_screen(
                ConfirmScreen(
                    f"[b]{len(unattempted)}[/b] of {len(mbids)} artists don't have names yet.\n\n"
                    f"Match names first?\n"
                    f"[dim]Press g again when matching finishes.[/dim]"
                ),
                lambda yes: self.start_lookup() if yes else None,
            )
            return

        # Everything was tried but some artists could not be resolved.
        self.push_screen(
            ConfirmScreen(
                f"{len(missing)} artists couldn't be resolved on MusicBrainz "
                f"(not found or network error).\n\n"
                f"Use their MBID as the name for those?\n"
                f"[dim]Choose No, then press m to retry matching.[/dim]"
            ),
            lambda yes: self.open_generate(
                {m: self.best_name(m) or m for m in mbids}
            )
            if yes
            else None,
        )

    def open_generate(self, names: dict[str, str]) -> None:
        self.push_screen(GenerateScreen(names))

    # ---- random artist ---------------------------------------------------
    def action_random(self) -> None:
        if not self.done:
            self.notify("Wait for the scan to finish first.", severity="warning")
        elif not self.counts:
            self.notify("No MBIDs to pick from.", severity="warning")
        else:
            self.push_screen(RandomArtistScreen())

    # ---- MusicBrainz lookup ----------------------------------------------
    def action_match(self) -> None:
        if not self.done:
            self.notify("Wait for the scan to finish first.", severity="warning")
        elif self.lookup_running:
            self.notify("Name lookup already running.", severity="warning")
        elif not self.counts:
            self.notify("No MBIDs to look up.", severity="warning")
        else:
            self.start_lookup()

    def start_lookup(self) -> None:
        todo = [m for m, _ in self.counts.most_common() if not self.api_name(m)]
        if not todo:
            self.notify("All names already matched.")
            return
        cached = [m for m in todo if m in self.csv_names]
        if cached:
            self.push_screen(
                ConfirmScreen(
                    f"[b]{self.csv_path.name}[/b] has names for {len(cached)} of "
                    f"{len(todo)} MBIDs.\n\n"
                    f"Use the CSV instead of the MusicBrainz API?"
                ),
                lambda use_csv: self.on_csv_answer(use_csv, todo),
            )
        else:
            self.run_api_lookup(todo)

    def on_csv_answer(self, use_csv: bool | None, todo: list[str]) -> None:
        if not use_csv:
            self.run_api_lookup(todo)
            return
        for mbid in todo:
            if mbid in self.csv_names:
                self.names[mbid] = self.csv_names[mbid]
                self._pending_names[mbid] = self.csv_names[mbid]
        remaining = [m for m in todo if m not in self.csv_names]
        self.notify(f"Applied {len(todo) - len(remaining)} names from the CSV.")
        if not remaining:
            self.bell()
            return
        self.push_screen(
            ConfirmScreen(
                f"{len(remaining)} MBIDs aren't in the CSV.\n\n"
                f"Look those up on MusicBrainz?\n"
                f"[dim]Roughly {eta_text(len(remaining))}.[/dim]"
            ),
            lambda yes: self.run_api_lookup(remaining) if yes else None,
        )

    def run_api_lookup(self, todo: list[str]) -> None:
        self.lookup_running = True
        self.lookup_done = 0
        self.lookup_total = len(todo)
        self.lookup_names(todo)

    @work(thread=True, exclusive=True, group="lookup")
    def lookup_names(self, mbids: list[str]) -> None:
        for mbid in mbids:
            name = lookup_artist_name(mbid)
            self.names[mbid] = name
            self._pending_names[mbid] = name
            self.lookup_done += 1
        self.lookup_running = False
        self.call_from_thread(self.lookup_finished)

    def lookup_finished(self) -> None:
        self.refresh_view()
        self.bell()
        failed = sum(1 for n in self.names.values() if n.startswith("("))
        msg = f"Matched {len(self.names) - failed} of {len(self.counts)} artists."
        if failed:
            msg += f" {failed} could not be resolved."
        self.notify(msg, title="Name matching done", timeout=10)

    # ---- UI refresh ------------------------------------------------------
    def refresh_view(self) -> None:
        s = self.stats
        if not self.done:
            self.elapsed = time.monotonic() - self.started

        if not self.done:
            state = "[yellow]Scanning...[/]"
            line2 = f"[dim]{self.current}[/]"
        elif self.lookup_running:
            state = "[cyan]Matching names...[/]"
            line2 = f"[dim]MusicBrainz lookup: {self.lookup_done}/{self.lookup_total}[/]"
        else:
            state = "[green]Done[/]"
            line2 = f"[dim]{self.root}[/]"

        self.query_one("#status", Static).update(
            f"{state}  MP3s: [b]{s['scanned']}[/]  "
            f"with MBID: [b]{s['with_mbid']}[/]  "
            f"without: [b]{s['without_mbid']}[/]  "
            f"errors: [b]{s['errors']}[/]  "
            f"ignored folders: [b]{s['ignored_dirs']}[/]  "
            f"unique MBIDs: [b]{len(self.counts)}[/]  "
            f"({self.elapsed:.1f}s)\n{line2}"
        )

        table = self.query_one(DataTable)
        if self._version != self._rendered_version:
            self._rendered_version = self._version
            table.clear()
            for mbid, n in sorted(self.counts.items(), key=lambda kv: (-kv[1], kv[0])):
                table.add_row(
                    mbid,
                    self.names.get(mbid, ""),
                    Text(str(n), justify="right"),
                    key=mbid,
                )
            self._pending_names.clear()  # names already included in the rebuild
        elif self._pending_names:
            # Update name cells in place so the cursor/scroll position survives.
            for mbid in list(self._pending_names):
                name = self._pending_names.pop(mbid)
                try:
                    table.update_cell(mbid, "name", name)
                except Exception:
                    pass

    # ---- actions ---------------------------------------------------------
    def action_save(self) -> None:
        out = self.root / "mbid_tally.csv"
        try:
            with open(out, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["artist_mbid", "artist_name", "tracks"])
                for mbid, n in sorted(self.counts.items(), key=lambda kv: (-kv[1], kv[0])):
                    name = self.names.get(mbid) or self.csv_names.get(mbid, "")
                    writer.writerow([mbid, name, n])
            self.notify(f"Saved {len(self.counts)} rows to {out.name}")
        except OSError as e:
            self.notify(f"Could not save: {e}", severity="error")


if __name__ == "__main__":
    MBIDTally(Path.cwd()).run()