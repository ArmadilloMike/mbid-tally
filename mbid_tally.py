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
* If a previous mbid_tally.csv exists, its names are loaded at startup and you
  are offered the choice to use them instead of calling the API. Only MBIDs
  missing from the CSV need an API lookup.

Install:  pip install mutagen textual musicbrainzngs   (or run with: uv run --script mbid_tally.py)
Keys:     r = random artist   m = match names   s = save to mbid_tally.csv   q = quit
"""

import csv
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
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Static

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


class MBIDTally(App):
    TITLE = "Artist MBID Tally"
    BINDINGS = [
        ("r", "random", "Random artist"),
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
        todo = [m for m, _ in self.counts.most_common() if m not in self.names]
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