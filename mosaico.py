#!/usr/bin/env python3
"""Slideshow em mosaico: várias fotos e vídeos na tela ao mesmo tempo, encaixados sem cortes."""

from __future__ import annotations

import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")

from gi.repository import (  # noqa: E402
    Adw, Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk, Pango,
)

APP_ID = "io.github.shovelcheco2.Mosaico"
APP_NAME = "Mosaico"
VERSION = "1.0.0"

CONFIG_DIR = Path(GLib.get_user_config_dir()) / "mosaico"
CONFIG_FILE = CONFIG_DIR / "config.json"

IMAGE_EXT = {
    ".jpg", ".jpeg", ".jpe", ".png", ".webp", ".bmp", ".tif", ".tiff",
    ".avif", ".heic", ".heif", ".jxl", ".svg", ".ico", ".pnm", ".ppm",
    ".pgm", ".tga", ".qoi",
}
VIDEO_EXT = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".wmv", ".flv", ".m4v",
    ".mpg", ".mpeg", ".mts", ".m2ts", ".ts", ".3gp", ".ogv", ".vob",
    ".divx", ".asf", ".mxf", ".gif",
}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT

DEFAULTS = {
    "image_duration": 6.0,
    "tiles": 0,            # 0 = automático
    "mosaic": False,
    "shuffle": False,
    "recursive": True,
    "muted": False,
    "loop": True,
    "gap": 6,
    "sort": "name",        # name | mtime | size
    "transition": True,
    "show_names": True,
    "show_progress": True,
    "last_folder": "",
}

EXECUTOR = ThreadPoolExecutor(max_workers=4)

CSS = """
.stage { background-color: #000; }
.tile { background-color: transparent; border-radius: 6px; }
.tile.focused { outline: 2px solid @accent_bg_color; outline-offset: -2px; }
.tile-info {
    background: linear-gradient(to top, rgba(0,0,0,0.72), rgba(0,0,0,0));
    padding: 22px 10px 6px 10px;
    border-radius: 0 0 6px 6px;
}
.tile-name {
    color: #fff;
    font-size: 0.82em;
    text-shadow: 0 1px 3px rgba(0,0,0,0.9);
}
.tile-speaker {
    color: #fff;
    -gtk-icon-size: 15px;
    filter: drop-shadow(0 1px 2px rgba(0,0,0,0.9));
}
.tile-info.compact { background: none; padding-top: 6px; }
.tile-progress { min-height: 3px; }
.tile-progress trough, .tile-progress progress { min-height: 3px; border-radius: 2px; }
.osd-bar {
    background-color: rgba(28,28,30,0.82);
    border-radius: 14px;
    padding: 6px;
    margin: 12px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.5);
}
.osd-bar button { border-radius: 10px; }
.big-icon { -gtk-icon-size: 22px; }
.counter-label { font-variant-numeric: tabular-nums; opacity: 0.75; padding: 0 8px; }
"""


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text()))
    except Exception:
        pass
    for key in list(cfg):
        if key not in DEFAULTS:
            del cfg[key]
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
    except Exception:
        pass


def texture_from_pixbuf(pixbuf: GdkPixbuf.Pixbuf) -> Gdk.Texture:
    fmt = (Gdk.MemoryFormat.R8G8B8A8 if pixbuf.get_has_alpha()
           else Gdk.MemoryFormat.R8G8B8)
    return Gdk.MemoryTexture.new(
        pixbuf.get_width(), pixbuf.get_height(), fmt,
        pixbuf.read_pixel_bytes(), pixbuf.get_rowstride())


def is_image(path: str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXT


def scan_folder(folder: str, recursive: bool, sort: str) -> list[str]:
    found: list[str] = []
    if recursive:
        for root, dirs, files in os.walk(folder, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in files:
                if Path(name).suffix.lower() in MEDIA_EXT and not name.startswith("."):
                    found.append(os.path.join(root, name))
    else:
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    if (entry.is_file(follow_symlinks=True)
                            and Path(entry.name).suffix.lower() in MEDIA_EXT
                            and not entry.name.startswith(".")):
                        found.append(entry.path)
        except OSError:
            return []

    def stat_key(func):
        def key(p):
            try:
                return func(os.stat(p))
            except OSError:
                return 0
        return key

    if sort == "mtime":
        found.sort(key=stat_key(lambda s: s.st_mtime), reverse=True)
    elif sort == "size":
        found.sort(key=stat_key(lambda s: s.st_size), reverse=True)
    else:
        found.sort(key=lambda p: (os.path.dirname(p).lower(), os.path.basename(p).lower()))
    return found


def _rows_metrics(aspects, rows, W, H, gap):
    n_rows = len(rows)
    heights = []
    content_area = 0.0
    for row in rows:
        avail_w = W - gap * (len(row) - 1)
        if avail_w <= 0:
            return -1.0, 0.0, []
        ar_sum = sum(aspects[i] for i in row)
        h = avail_w / ar_sum
        heights.append(h)
        content_area += h * avail_w
    total_h = sum(heights)
    avail_h = H - gap * (n_rows - 1)
    if avail_h <= 0:
        return -1.0, 0.0, []
    scale = min(1.0, avail_h / total_h)
    coverage = (scale * scale * content_area) / (W * H)
    return coverage, scale, heights


def _partitions(n: int):
    for mask in range(1 << max(0, n - 1)):
        rows = []
        current = [0]
        for i in range(1, n):
            if (mask >> (i - 1)) & 1:
                rows.append(current)
                current = []
            current.append(i)
        rows.append(current)
        yield rows


def _heuristic_partitions(n: int):
    for n_rows in range(1, n + 1):
        base, extra = divmod(n, n_rows)
        rows, idx = [], 0
        for r in range(n_rows):
            count = base + (1 if r < extra else 0)
            if count == 0:
                continue
            rows.append(list(range(idx, idx + count)))
            idx += count
        yield rows


def _orderings(aspects):
    n = len(aspects)
    indices = list(range(n))
    seen = set()
    candidates = [
        indices,
        sorted(indices, key=lambda i: -aspects[i]),
        sorted(indices, key=lambda i: aspects[i]),
    ]
    if 2 < n <= 10:
        rng = random.Random(hash(tuple(round(a, 3) for a in aspects)) & 0xFFFF)
        for _ in range(20):
            shuffled = indices[:]
            rng.shuffle(shuffled)
            candidates.append(shuffled)
    for order in candidates:
        key = tuple(order)
        if key not in seen:
            seen.add(key)
            yield order


@lru_cache(maxsize=512)
def best_layout(aspects: tuple[float, ...], W: int, H: int, gap: int):
    n = len(aspects)
    if n == 0 or W <= 1 or H <= 1:
        return (), 0.0

    best = None
    for order in _orderings(aspects):
        ordered = [aspects[i] for i in order]
        gen = _partitions(n) if n <= 12 else _heuristic_partitions(n)
        for rows in gen:
            coverage, scale, heights = _rows_metrics(ordered, rows, W, H, gap)
            if coverage > 0 and (best is None or coverage > best[0]):
                best = (coverage, order, ordered, rows, scale, heights)
    if best is None:
        return (), 0.0

    coverage, order, ordered, rows, scale, heights = best
    total_h = sum(h * scale for h in heights) + gap * (len(rows) - 1)
    y = (H - total_h) / 2.0
    rects = [None] * n
    for row, h in zip(rows, heights):
        rh = h * scale
        row_w = sum(ordered[i] * rh for i in row) + gap * (len(row) - 1)
        x = (W - row_w) / 2.0
        for i in row:
            w = ordered[i] * rh
            rects[order[i]] = (x, y, w, rh)
            x += w + gap
        y += rh + gap
    return tuple(rects), coverage


class MosaicLayout(Gtk.Widget):
    __gtype_name__ = "MosaicLayout"

    def __init__(self, gap: int = 6):
        super().__init__()
        self.gap = gap
        self.tiles: list[Gtk.Widget] = []
        self.on_resize = None
        self._last_size = (0, 0)
        self.add_css_class("stage")
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def set_tiles(self, tiles: list[Gtk.Widget]) -> None:
        for tile in self.tiles:
            if tile not in tiles:
                tile.unparent()
        for tile in tiles:
            if tile.get_parent() is not self:
                tile.set_parent(self)
        self.tiles = list(tiles)
        self.queue_allocate()

    def set_gap(self, gap: int) -> None:
        self.gap = gap
        self.queue_allocate()

    def do_measure(self, orientation, for_size):
        return (0, 0, -1, -1)

    def do_size_allocate(self, width, height, baseline):
        if (width, height) != self._last_size:
            self._last_size = (width, height)
            if self.on_resize:
                self.on_resize()
        if not self.tiles:
            return
        aspects = tuple(max(0.05, min(20.0, t.aspect)) for t in self.tiles)
        rects, _ = best_layout(aspects, width, height, self.gap)
        for tile, rect in zip(self.tiles, rects):
            if rect is None:
                continue
            x, y, w, h = rect
            transform = Gsk.Transform().translate(Graphene.Point().init(round(x), round(y)))
            tile.allocate(max(1, round(w)), max(1, round(h)), -1, transform)

    def clear_tiles(self) -> None:
        for tile in self.tiles:
            tile.unparent()
        self.tiles = []


def auto_tile_count(aspects_pool, W, H, gap, max_tiles=9):
    if not aspects_pool or W <= 1 or H <= 1:
        return 1
    min_h = 0.28 * H
    min_w = 0.20 * W
    best_n, best_score = 1, -1.0
    for n in range(1, min(max_tiles, len(aspects_pool)) + 1):
        aspects = tuple(aspects_pool[:n])
        rects, coverage = best_layout(aspects, W, H, gap)
        if not rects or any(r is None for r in rects):
            continue
        if n > 1 and any(r[2] < min_w or r[3] < min_h for r in rects):
            continue
        score = coverage + n * 0.004
        if score > best_score:
            best_n, best_score = n, score
    return best_n


class Tile(Gtk.Overlay):
    __gtype_name__ = "MosaicoTile"

    def __init__(self, player: "Player", index: int):
        super().__init__()
        self.player = player
        self.index = index
        self.aspect = 16 / 9
        self.path: str | None = None
        self.kind = "image"
        self.stream: Gtk.MediaStream | None = None
        self.elapsed = 0.0
        self.duration = 0.0
        self.finished = False
        self.generation = 0
        self.focused = False
        self.audio_active = False

        self.add_css_class("tile")
        self.set_overflow(Gtk.Overflow.HIDDEN)

        self.stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=260,
            hhomogeneous=True,
            vhomogeneous=True,
        )
        self.set_child(self.stack)

        self.info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                            valign=Gtk.Align.END)
        self.info.add_css_class("tile-info")
        self.name_label = Gtk.Label(xalign=0.0, single_line_mode=True,
                                    ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.name_label.add_css_class("tile-name")
        self.speaker = Gtk.Image(icon_name="audio-volume-high-symbolic", visible=False)
        self.speaker.add_css_class("tile-speaker")
        self.speaker.set_tooltip_text("Áudio tocando neste item")
        self.name_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.name_label.set_hexpand(True)
        self.speaker.set_hexpand(True)
        self.speaker.set_halign(Gtk.Align.END)
        self.name_row.append(self.name_label)
        self.name_row.append(self.speaker)
        self.progress = Gtk.ProgressBar()
        self.progress.add_css_class("tile-progress")
        self.progress.add_css_class("osd")
        self.info.append(self.name_row)
        self.info.append(self.progress)
        self.info_revealer = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.CROSSFADE,
            valign=Gtk.Align.END, child=self.info, reveal_child=True,
        )
        self.add_overlay(self.info_revealer)

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_click)
        self.add_controller(click)

    def _on_click(self, gesture, n_press, x, y):
        if n_press >= 2:
            self.player.zoom_into(self)
        else:
            self.player.focus_tile(self, manual=True)

    def set_focused(self, focused: bool) -> None:
        self.focused = focused
        if focused:
            self.add_css_class("focused")
        else:
            self.remove_css_class("focused")

    def has_audio(self) -> bool:
        return (self.stream is not None
                and not self.finished
                and self.stream.is_prepared()
                and self.stream.get_property("has-audio"))

    def set_audio_active(self, active: bool) -> None:
        self.audio_active = active
        self.speaker.set_visible(active)
        self._update_info()
        if self.stream is None:
            return
        self.stream.set_muted(not active)
        if active:
            self.stream.set_volume(1.0)

    def show_names(self, show: bool) -> None:
        self.name_label.set_visible(show)
        self._update_info()

    def show_progress(self, show: bool) -> None:
        self.progress.set_visible(show)
        self._update_info()

    def _update_info(self) -> None:
        has_name = self.name_label.get_visible()
        has_row = has_name or self.speaker.get_visible()
        self.name_row.set_visible(has_row)
        self.info_revealer.set_reveal_child(has_row or self.progress.get_visible())
        if has_name:
            self.info.remove_css_class("compact")
        else:
            self.info.add_css_class("compact")

    def clear(self) -> None:
        self.generation += 1
        if self.audio_active:
            self.audio_active = False
            self.speaker.set_visible(False)
            self._update_info()
        if self.player.audio_tile is self:
            self.player.audio_tile = None
        if self.player.preferred_tile is self:
            self.player.preferred_tile = None
            self.set_focused(False)
        if self.stream is not None:
            try:
                self.stream.set_playing(False)
            except Exception:
                pass
            self.stream = None

    def load(self, path: str) -> None:
        self.clear()
        generation = self.generation
        self.path = path
        self.elapsed = 0.0
        self.finished = False
        self.name_label.set_text(os.path.basename(path))
        self.progress.set_fraction(0.0)

        cached = self.player.aspect_cache.get(path)
        if cached:
            self._set_aspect(cached)

        if is_image(path):
            self.kind = "image"
            self.duration = self.player.image_duration
            EXECUTOR.submit(self._load_texture, path, generation)
        else:
            self.kind = "video"
            self.duration = 0.0
            self._load_video(path, generation)
        self.player.update_audio_owner()

    def _load_texture(self, path: str, generation: int) -> None:
        texture = None
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
            pixbuf = pixbuf.apply_embedded_orientation() or pixbuf
            texture = texture_from_pixbuf(pixbuf)
        except Exception:
            try:
                texture = Gdk.Texture.new_from_filename(path)
            except Exception:
                texture = None
        GLib.idle_add(self._apply_texture, texture, generation, priority=GLib.PRIORITY_DEFAULT)

    def _apply_texture(self, texture, generation: int) -> bool:
        if generation != self.generation:
            return False
        if texture is None:
            self.player.report_failure(self)
            return False
        picture = Gtk.Picture.new_for_paintable(texture)
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._swap_picture(picture)
        if texture.get_height() > 0:
            self._set_aspect(texture.get_width() / texture.get_height())
        return False

    def _load_video(self, path: str, generation: int) -> None:
        try:
            stream = Gtk.MediaFile.new_for_filename(path)
        except Exception:
            self.player.report_failure(self)
            return
        self.stream = stream
        stream.set_loop(False)
        stream.set_muted(True)
        picture = Gtk.Picture.new_for_paintable(stream)
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._swap_picture(picture)

        stream.connect("notify::prepared", self._on_prepared, generation)
        stream.connect("notify::has-audio", self._on_audio_known, generation)
        stream.connect("notify::ended", self._on_ended, generation)
        stream.connect("notify::error", self._on_error, generation)
        stream.play()
        if self.player.paused:
            stream.pause()

    def _on_prepared(self, stream, _pspec, generation):
        if generation != self.generation or not stream.is_prepared():
            return
        ratio = stream.get_intrinsic_aspect_ratio()
        if ratio and ratio > 0:
            self._set_aspect(ratio)
        self.duration = stream.get_duration() / 1_000_000
        self.player.update_audio_owner()

    def _on_audio_known(self, stream, _pspec, generation):
        if generation == self.generation:
            self.player.update_audio_owner()

    def _on_ended(self, stream, _pspec, generation):
        if generation == self.generation and stream.get_property("ended"):
            self.finished = True
            self.player.tile_finished(self)

    def _on_error(self, stream, _pspec, generation):
        if generation == self.generation and stream.get_error() is not None:
            self.player.report_failure(self)

    def _swap_picture(self, picture: Gtk.Picture) -> None:
        old = self.stack.get_visible_child()
        self.stack.add_child(picture)
        if old is None or not self.player.transition:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.stack.set_visible_child(picture)
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        else:
            self.stack.set_visible_child(picture)
        for child in list(self.stack):
            if child is not picture:
                GLib.timeout_add(320, self._drop_child, child)

    def _drop_child(self, child) -> bool:
        if child.get_parent() is self.stack and self.stack.get_visible_child() is not child:
            self.stack.remove(child)
        return False

    def _set_aspect(self, aspect: float) -> None:
        aspect = max(0.05, min(20.0, float(aspect)))
        if self.path:
            self.player.aspect_cache[self.path] = aspect
        if abs(aspect - self.aspect) > 0.005:
            self.aspect = aspect
            parent = self.get_parent()
            if parent:
                parent.queue_allocate()
            self.player.request_rebuild_soon()

    def tick(self, dt: float) -> None:
        if self.path is None or self.finished:
            return
        if self.kind == "image":
            if not self.player.paused:
                self.elapsed += dt
            total = max(0.2, self.player.image_duration)
            self.progress.set_fraction(min(1.0, self.elapsed / total))
            if self.elapsed >= total:
                self.finished = True
                self.player.tile_finished(self)
        elif self.stream is not None:
            duration = self.stream.get_duration()
            if duration > 0:
                self.progress.set_fraction(
                    min(1.0, self.stream.get_timestamp() / duration))

    def set_paused(self, paused: bool) -> None:
        if self.stream is not None:
            if paused:
                self.stream.pause()
            elif not self.finished:
                self.stream.play()


class Player:
    def __init__(self, window: "MosaicoWindow", stage: MosaicLayout):
        self.window = window
        self.stage = stage
        self.files: list[str] = []
        self.order: list[int] = []
        self.cursor = 0
        self.tiles: list[Tile] = []
        self.aspect_cache: dict[str, float] = {}
        self.paused = False
        self.muted = False
        self.transition = True
        self.image_duration = 6.0
        self.loop = True
        self.show_names_flag = True
        self.show_progress_flag = True
        self.mosaic = False
        self.tiles_setting = 0
        self.audio_tile: Tile | None = None
        self.preferred_tile: Tile | None = None
        self._pending_rebuild = 0
        self._last_tick = time.monotonic()
        self._failures = 0
        self._audio_check = 0.0
        self._shutting_down = False
        self._tick_source = GLib.timeout_add(100, self._tick)

    def set_files(self, files: list[str], shuffle: bool) -> None:
        self.files = files
        self.order = list(range(len(files)))
        if shuffle:
            random.shuffle(self.order)
        self.cursor = 0
        self._failures = 0
        self.rebuild()

    def reshuffle(self, shuffle: bool) -> None:
        self.order = list(range(len(self.files)))
        if shuffle:
            random.shuffle(self.order)
        self.cursor = 0
        self.rebuild()

    def _take(self) -> str | None:
        if not self.order:
            return None
        if self.cursor >= len(self.order):
            if not self.loop:
                return None
            self.cursor = 0
        path = self.files[self.order[self.cursor]]
        self.cursor += 1
        return path

    def tile_count(self) -> int:
        return len(self.tiles)

    def current_position(self) -> tuple[int, int]:
        return (min(self.cursor, len(self.order)), len(self.order))

    def desired_tile_count(self) -> int:
        if not self.mosaic:
            return 1
        if not self.order:
            return 1
        if self.tiles_setting > 0:
            return min(self.tiles_setting, len(self.order))
        width = self.stage.get_width() or 1280
        height = self.stage.get_height() or 720
        pool = [t.aspect for t in self.tiles if t.path is not None]
        for offset in range(min(12, len(self.order))):
            idx = self.order[(self.cursor + offset) % len(self.order)]
            pool.append(self.aspect_cache.get(self.files[idx], 16 / 9))
        count = auto_tile_count(pool[:12], width, height, self.stage.gap)
        return min(max(2, count), len(self.order))

    def rebuild(self) -> None:
        count = max(1, self.desired_tile_count())
        for tile in self.tiles:
            tile.clear()
        while len(self.tiles) < count:
            self.tiles.append(Tile(self, len(self.tiles)))
        self.tiles = self.tiles[:count]
        self.stage.set_tiles(self.tiles)
        for tile in self.tiles:
            tile.show_names(self.show_names_flag)
            tile.show_progress(self.show_progress_flag)
            path = self._take()
            if path:
                tile.load(path)
        if self.tiles:
            self.preferred_tile = None
            self.focus_tile(self.tiles[0])
        self.window.sync_status()

    def request_rebuild_soon(self) -> None:
        if self._pending_rebuild:
            GLib.source_remove(self._pending_rebuild)
        self._pending_rebuild = GLib.timeout_add(350, self._do_pending_rebuild)

    def _do_pending_rebuild(self) -> bool:
        self._pending_rebuild = 0
        if self.mosaic and self.tiles_setting == 0:
            self.adjust_count()
        return False

    def adjust_count(self) -> None:
        wanted = max(1, self.desired_tile_count())
        current = len(self.tiles)
        if wanted == current:
            return
        if wanted < current:
            for tile in self.tiles[wanted:]:
                tile.clear()
            self.tiles = self.tiles[:wanted]
        else:
            while len(self.tiles) < wanted:
                tile = Tile(self, len(self.tiles))
                tile.show_names(self.show_names_flag)
                tile.show_progress(self.show_progress_flag)
                self.tiles.append(tile)
                path = self._take()
                if path:
                    tile.load(path)
        self.stage.set_tiles(self.tiles)
        if self.tiles and not any(t.focused for t in self.tiles):
            self.focus_tile(self.tiles[0])
        self.window.sync_status()

    def tile_finished(self, tile: Tile) -> None:
        path = self._take()
        if path is None:
            self.set_paused(True)
            self.window.toast("Fim da pasta")
            return
        tile.load(path)
        self.window.sync_status()

    def report_failure(self, tile: Tile) -> None:
        self._failures += 1
        if self._failures == 1:
            self.window.toast("Arquivo não pôde ser aberto — pulando")
        GLib.timeout_add(200, self._skip_failed, tile, tile.generation)

    def _skip_failed(self, tile: Tile, generation: int) -> bool:
        if tile in self.tiles and tile.generation == generation:
            self.tile_finished(tile)
        return False

    def next_group(self) -> None:
        if not self.order:
            return
        loaded = 0
        for tile in self.tiles:
            path = self._take()
            if path:
                tile.load(path)
                loaded += 1
        if loaded == 0:
            self.set_paused(True)
            self.window.toast("Fim da pasta")
        self.window.sync_status()

    def prev_group(self) -> None:
        if not self.order:
            return
        step = 2 * len(self.tiles)
        self.cursor = (self.cursor - step) % len(self.order)
        for tile in self.tiles:
            path = self._take()
            if path:
                tile.load(path)
        self.window.sync_status()

    def zoom_into(self, tile: Tile) -> None:
        path = tile.path
        if path is None:
            return
        try:
            position = self.files.index(path)
            self.cursor = self.order.index(position)
        except ValueError:
            pass
        self.mosaic = False
        self.window.sync_mosaic_button()
        self.rebuild()

    def focus_tile(self, tile: Tile, manual: bool = False) -> None:
        multiple = len(self.tiles) > 1
        for other in self.tiles:
            other.set_focused(multiple and other is tile)
        if manual:
            self.preferred_tile = tile
        self.update_audio_owner()

    def update_audio_owner(self) -> None:
        if self._shutting_down:
            return
        candidates = [t for t in self.tiles if t.has_audio()]
        chosen = None
        if not self.muted and candidates:
            if self.preferred_tile in candidates:
                chosen = self.preferred_tile
            elif self.audio_tile in candidates:
                chosen = self.audio_tile
            else:
                chosen = candidates[0]
        self.audio_tile = chosen
        for tile in self.tiles:
            tile.set_audio_active(tile is chosen)

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        for tile in self.tiles:
            tile.set_paused(paused)
        self.window.sync_play_button()

    def toggle_paused(self) -> None:
        self.set_paused(not self.paused)

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        self.update_audio_owner()

    def set_show_names(self, show: bool) -> None:
        self.show_names_flag = show
        for tile in self.tiles:
            tile.show_names(show)

    def set_show_progress(self, show: bool) -> None:
        self.show_progress_flag = show
        for tile in self.tiles:
            tile.show_progress(show)

    def shutdown(self) -> None:
        self._shutting_down = True
        if self._tick_source:
            GLib.source_remove(self._tick_source)
            self._tick_source = 0
        if self._pending_rebuild:
            GLib.source_remove(self._pending_rebuild)
            self._pending_rebuild = 0
        for tile in self.tiles:
            tile.clear()
        self.stage.on_resize = None
        self.stage.clear_tiles()
        self.tiles = []

    def _tick(self) -> bool:
        if self._shutting_down:
            return False
        now = time.monotonic()
        dt = min(0.5, now - self._last_tick)
        self._last_tick = now
        for tile in list(self.tiles):
            tile.tick(dt)
        self._audio_check += dt
        if self._audio_check >= 1.0:
            self._audio_check = 0.0
            if not self.muted and self.audio_tile is None:
                if any(t.has_audio() for t in self.tiles):
                    self.update_audio_owner()
        return True


class MosaicoWindow(Adw.ApplicationWindow):
    __gtype_name__ = "MosaicoWindow"

    def __init__(self, app: "MosaicoApp"):
        super().__init__(application=app, title=APP_NAME)
        self.cfg = app.cfg
        self.set_default_size(1180, 720)
        self.folder: str | None = None
        self._hide_source = 0
        self._save_source = 0
        self._pointer: tuple[float, float] | None = None
        self._is_fullscreen = False

        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)

        self.toolbar = Adw.ToolbarView()
        self.toasts.set_child(self.toolbar)

        self.header = Adw.HeaderBar()
        self.window_title = Adw.WindowTitle(title=APP_NAME, subtitle="nenhuma pasta aberta")
        self.header.set_title_widget(self.window_title)
        self.toolbar.add_top_bar(self.header)

        open_btn = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Abrir pasta (O)")
        open_btn.connect("clicked", lambda *_: self.choose_folder())
        self.header.pack_start(open_btn)

        menu = Gio.Menu()
        view = Gio.Menu()
        view.append("Mosaico", "win.mosaic")
        view.append("Aleatório", "win.shuffle")
        view.append("Repetir", "win.loop")
        view.append("Incluir subpastas", "win.recursive")
        view.append("Mostrar nomes", "win.names")
        view.append("Mostrar progresso", "win.progress")
        view.append("Transição suave", "win.transition")
        menu.append_section(None, view)
        other = Gio.Menu()
        other.append("Atalhos de teclado", "win.shortcuts")
        other.append("Sobre o Mosaico", "win.about")
        menu.append_section(None, other)
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                  tooltip_text="Menu")
        self.header.pack_end(menu_btn)

        self.fs_btn = Gtk.Button(icon_name="view-fullscreen-symbolic",
                                 tooltip_text="Tela cheia (F)")
        self.fs_btn.connect("clicked", lambda *_: self.toggle_fullscreen())
        self.header.pack_end(self.fs_btn)

        self.stage = MosaicLayout(gap=int(self.cfg["gap"]))
        self.stage.on_resize = lambda: self.player.request_rebuild_soon()
        self.overlay = Gtk.Overlay()
        self.overlay.set_child(self.stage)

        self.empty = Adw.StatusPage(
            icon_name="image-x-generic-symbolic",
            title="Escolha uma pasta",
            description="Slideshow em mosaico das fotos e vídeos de uma pasta.\n"
                        "Arraste uma pasta para cá ou clique no botão abaixo.",
        )
        empty_btn = Gtk.Button(label="Escolher pasta…", halign=Gtk.Align.CENTER)
        empty_btn.add_css_class("suggested-action")
        empty_btn.add_css_class("pill")
        empty_btn.connect("clicked", lambda *_: self.choose_folder())
        self.empty.set_child(empty_btn)

        self.view_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.view_stack.add_named(self.empty, "empty")
        self.view_stack.add_named(self.overlay, "player")
        self.toolbar.set_content(self.view_stack)

        self.player = Player(self, self.stage)
        self.player.image_duration = float(self.cfg["image_duration"])
        self.player.transition = bool(self.cfg["transition"])
        self.player.muted = bool(self.cfg["muted"])
        self.player.loop = bool(self.cfg["loop"])
        self.player.mosaic = bool(self.cfg["mosaic"])
        self.player.tiles_setting = int(self.cfg["tiles"])
        self.player.show_names_flag = bool(self.cfg["show_names"])
        self.player.show_progress_flag = bool(self.cfg["show_progress"])

        self._build_osd()
        self._build_actions()
        self._build_controllers()
        self.sync_play_button()
        self.sync_mosaic_button()

        last = self.cfg.get("last_folder") or ""
        if last and os.path.isdir(last):
            GLib.idle_add(self.open_folder, last, False)

    def _build_osd(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        bar.add_css_class("osd-bar")
        bar.set_halign(Gtk.Align.CENTER)
        bar.set_valign(Gtk.Align.END)

        def button(icon, tooltip, cb, toggle=False):
            btn = Gtk.ToggleButton() if toggle else Gtk.Button()
            btn.set_icon_name(icon)
            btn.set_tooltip_text(tooltip)
            btn.add_css_class("flat")
            if toggle:
                btn.connect("toggled", cb)
            else:
                btn.connect("clicked", cb)
            bar.append(btn)
            return btn

        button("media-skip-backward-symbolic", "Anterior (←)",
               lambda *_: self.player.prev_group())
        self.play_btn = Gtk.Button(icon_name="media-playback-pause-symbolic",
                                   tooltip_text="Pausar / continuar (Espaço)")
        self.play_btn.add_css_class("flat")
        self.play_btn.add_css_class("big-icon")
        self.play_btn.connect("clicked", lambda *_: self.player.toggle_paused())
        bar.append(self.play_btn)
        button("media-skip-forward-symbolic", "Próximo (→)",
               lambda *_: self.player.next_group())

        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL,
                                 margin_start=4, margin_end=4))

        self.mosaic_btn = Gtk.ToggleButton(icon_name="view-grid-symbolic",
                                           tooltip_text="Modo mosaico (G)")
        self.mosaic_btn.add_css_class("flat")
        self.mosaic_btn.connect("toggled", self._on_mosaic_toggled)
        bar.append(self.mosaic_btn)

        self.tiles_spin = Gtk.SpinButton.new_with_range(0, 16, 1)
        self.tiles_spin.set_value(self.player.tiles_setting)
        self.tiles_spin.set_tooltip_text("Quantidade de mídias na tela (0 = automático)")
        self.tiles_spin.set_width_chars(2)
        self.tiles_spin.connect("value-changed", self._on_tiles_changed)
        bar.append(self.tiles_spin)

        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL,
                                 margin_start=4, margin_end=4))

        bar.append(Gtk.Image(icon_name="preferences-system-time-symbolic"))
        self.dur_spin = Gtk.SpinButton.new_with_range(0.5, 120, 0.5)
        self.dur_spin.set_digits(1)
        self.dur_spin.set_value(self.player.image_duration)
        self.dur_spin.set_tooltip_text("Segundos por imagem (+ / −)")
        self.dur_spin.set_width_chars(4)
        self.dur_spin.connect("value-changed", self._on_duration_changed)
        bar.append(self.dur_spin)

        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL,
                                 margin_start=4, margin_end=4))

        self.shuffle_btn = Gtk.ToggleButton(icon_name="media-playlist-shuffle-symbolic",
                                            tooltip_text="Ordem aleatória (S)")
        self.shuffle_btn.add_css_class("flat")
        self.shuffle_btn.set_active(bool(self.cfg["shuffle"]))
        self.shuffle_btn.connect("toggled", self._on_shuffle_toggled)
        bar.append(self.shuffle_btn)

        self.mute_btn = Gtk.ToggleButton(icon_name="audio-volume-muted-symbolic",
                                         tooltip_text="Mudo (M)")
        self.mute_btn.add_css_class("flat")
        self.mute_btn.set_active(self.player.muted)
        self.mute_btn.connect("toggled", self._on_mute_toggled)
        bar.append(self.mute_btn)

        self.names_btn = Gtk.ToggleButton(icon_name="text-x-generic-symbolic",
                                          tooltip_text="Nomes dos arquivos (I)")
        self.names_btn.add_css_class("flat")
        self.names_btn.set_active(self.player.show_names_flag)
        self.names_btn.connect("toggled", self._on_names_toggled)
        bar.append(self.names_btn)

        self.progress_btn = Gtk.ToggleButton(icon_name="timer-symbolic",
                                             tooltip_text="Barra de progresso (T)")
        self.progress_btn.add_css_class("flat")
        self.progress_btn.set_active(self.player.show_progress_flag)
        self.progress_btn.connect("toggled", self._on_progress_toggled)
        bar.append(self.progress_btn)

        self.counter = Gtk.Label(label="")
        self.counter.add_css_class("counter-label")
        bar.append(self.counter)

        self.osd = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.CROSSFADE,
            valign=Gtk.Align.END, halign=Gtk.Align.CENTER,
            child=bar, reveal_child=True,
        )
        self.overlay.add_overlay(self.osd)

    def _build_actions(self):
        def toggle_action(name, initial, callback):
            action = Gio.SimpleAction.new_stateful(
                name, None, GLib.Variant.new_boolean(initial))

            def activated(act, _param):
                state = not act.get_state().get_boolean()
                act.set_state(GLib.Variant.new_boolean(state))
                callback(state)

            action.connect("activate", activated)
            self.add_action(action)
            return action

        self.act_mosaic = toggle_action("mosaic", self.player.mosaic, self._set_mosaic)
        self.act_shuffle = toggle_action("shuffle", bool(self.cfg["shuffle"]),
                                         lambda v: self.shuffle_btn.set_active(v))
        self.act_loop = toggle_action("loop", self.player.loop, self._set_loop)
        self.act_recursive = toggle_action("recursive", bool(self.cfg["recursive"]),
                                           self._set_recursive)
        self.act_names = toggle_action("names", self.player.show_names_flag,
                                       lambda v: self.names_btn.set_active(v))
        self.act_transition = toggle_action("transition", self.player.transition,
                                            self._set_transition)
        self.act_progress = toggle_action("progress", self.player.show_progress_flag,
                                          lambda v: self.progress_btn.set_active(v))

        for name, cb in (("shortcuts", self.show_shortcuts), ("about", self.show_about)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *_a, cb=cb: cb())
            self.add_action(action)

    def _build_controllers(self):
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        self.add_controller(motion)

        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.stage.add_controller(scroll)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)

        self.connect("notify::fullscreened", self._on_fullscreen_changed)
        self.connect("close-request", self._on_close)

    def _on_motion(self, _controller, x: float, y: float) -> None:
        last = self._pointer
        self._pointer = (x, y)
        if last is None or abs(x - last[0]) >= 1 or abs(y - last[1]) >= 1:
            self._wake_controls()

    def _on_scroll(self, controller, dx, dy) -> bool:
        if dy > 0:
            self.player.next_group()
        elif dy < 0:
            self.player.prev_group()
        self._wake_controls()
        return True

    def _on_close(self, *_args) -> bool:
        if self._hide_source:
            GLib.source_remove(self._hide_source)
            self._hide_source = 0
        self.player.shutdown()
        self._flush_config()
        return False

    def _save_soon(self) -> None:
        if self._save_source:
            GLib.source_remove(self._save_source)
        self._save_source = GLib.timeout_add(500, self._flush_config)

    def _flush_config(self) -> bool:
        if self._save_source:
            GLib.source_remove(self._save_source)
            self._save_source = 0
        save_config(self.cfg)
        return False

    def choose_folder(self):
        dialog = Gtk.FileDialog(title="Escolha a pasta com fotos e vídeos")
        last = self.cfg.get("last_folder")
        if last and os.path.isdir(last):
            dialog.set_initial_folder(Gio.File.new_for_path(last))

        def done(dlg, result):
            try:
                folder = dlg.select_folder_finish(result)
            except GLib.Error:
                return
            if folder:
                self.open_folder(folder.get_path())

        dialog.select_folder(self, None, done)

    def open_folder(self, folder: str, notify: bool = True) -> bool:
        self.folder = folder
        self.window_title.set_subtitle("carregando…")
        recursive = bool(self.cfg["recursive"])
        sort = self.cfg["sort"]

        def work():
            files = scan_folder(folder, recursive, sort)
            GLib.idle_add(self._folder_loaded, folder, files, notify)

        EXECUTOR.submit(work)
        return False

    def _folder_loaded(self, folder, files, notify) -> bool:
        if not files:
            self.window_title.set_subtitle("nenhuma mídia encontrada")
            self.view_stack.set_visible_child_name("empty")
            if notify:
                self.toast("Nenhuma foto ou vídeo nessa pasta")
            return False
        self.cfg["last_folder"] = folder
        self._save_soon()
        self.window_title.set_title(os.path.basename(folder.rstrip("/")) or folder)
        self.view_stack.set_visible_child_name("player")
        self.player.set_files(files, self.shuffle_btn.get_active())
        self.player.set_paused(False)
        self._wake_controls()
        if notify:
            self.toast(f"{len(files)} mídias carregadas")
        return False

    def _on_drop(self, target, value, x, y):
        files = value.get_files()
        if not files:
            return False
        path = files[0].get_path()
        if path and os.path.isdir(path):
            self.open_folder(path)
            return True
        if path and os.path.isfile(path):
            self.open_folder(os.path.dirname(path))
            return True
        return False

    def _set_mosaic(self, value: bool):
        self.player.mosaic = value
        self.cfg["mosaic"] = value
        self.mosaic_btn.set_active(value)
        self.tiles_spin.set_sensitive(value)
        self.player.rebuild()
        self._save_soon()

    def _on_mosaic_toggled(self, btn):
        if self.act_mosaic.get_state().get_boolean() != btn.get_active():
            self.act_mosaic.set_state(GLib.Variant.new_boolean(btn.get_active()))
            self._set_mosaic(btn.get_active())

    def _on_tiles_changed(self, spin):
        value = int(spin.get_value())
        self.player.tiles_setting = value
        self.cfg["tiles"] = value
        if self.player.mosaic:
            self.player.rebuild()
        self._save_soon()

    def _on_duration_changed(self, spin):
        self.player.image_duration = float(spin.get_value())
        self.cfg["image_duration"] = self.player.image_duration
        self._save_soon()

    def _on_shuffle_toggled(self, btn):
        value = btn.get_active()
        self.cfg["shuffle"] = value
        if self.act_shuffle.get_state().get_boolean() != value:
            self.act_shuffle.set_state(GLib.Variant.new_boolean(value))
        self.player.reshuffle(value)
        self._save_soon()

    def _on_mute_toggled(self, btn):
        self.player.set_muted(btn.get_active())
        self.cfg["muted"] = btn.get_active()
        self._save_soon()

    def _set_loop(self, value):
        self.player.loop = value
        self.cfg["loop"] = value
        self._save_soon()

    def _set_recursive(self, value):
        self.cfg["recursive"] = value
        self._save_soon()
        if self.folder:
            self.open_folder(self.folder)

    def _on_progress_toggled(self, btn):
        value = btn.get_active()
        self.player.set_show_progress(value)
        self.cfg["show_progress"] = value
        if self.act_progress.get_state().get_boolean() != value:
            self.act_progress.set_state(GLib.Variant.new_boolean(value))
        self._save_soon()

    def _on_names_toggled(self, btn):
        value = btn.get_active()
        self.player.set_show_names(value)
        self.cfg["show_names"] = value
        if self.act_names.get_state().get_boolean() != value:
            self.act_names.set_state(GLib.Variant.new_boolean(value))
        self._save_soon()

    def _set_transition(self, value):
        self.player.transition = value
        self.cfg["transition"] = value
        self._save_soon()

    def sync_play_button(self):
        icon = ("media-playback-start-symbolic" if self.player.paused
                else "media-playback-pause-symbolic")
        self.play_btn.set_icon_name(icon)

    def sync_mosaic_button(self):
        self.mosaic_btn.set_active(self.player.mosaic)
        self.act_mosaic.set_state(GLib.Variant.new_boolean(self.player.mosaic))
        self.tiles_spin.set_sensitive(self.player.mosaic)

    def sync_status(self):
        position, total = self.player.current_position()
        if total:
            self.counter.set_text(f"{position}/{total}")
            self.window_title.set_subtitle(
                f"{total} mídias · {self.player.tile_count()} na tela")

    def toast(self, text: str):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    def toggle_fullscreen(self):
        if self._is_fullscreen:
            self.unfullscreen()
        else:
            self.fullscreen()

    def _on_fullscreen_changed(self, *_args):
        self._is_fullscreen = self.is_fullscreen()
        self.toolbar.set_reveal_top_bars(not self._is_fullscreen)
        self.fs_btn.set_icon_name(
            "view-restore-symbolic" if self._is_fullscreen
            else "view-fullscreen-symbolic")
        self._wake_controls()

    def _wake_controls(self):
        self.osd.set_reveal_child(True)
        self.set_cursor(None)
        if self._hide_source:
            GLib.source_remove(self._hide_source)
        self._hide_source = GLib.timeout_add_seconds(3, self._hide_controls)

    def _hide_controls(self) -> bool:
        self._hide_source = 0
        if self.view_stack.get_visible_child_name() != "player":
            return False
        self.osd.set_reveal_child(False)
        if self._is_fullscreen:
            self.set_cursor(Gdk.Cursor.new_from_name("none", None))
        return False

    def _on_key(self, controller, keyval, keycode, state):
        key = Gdk.keyval_name(keyval) or ""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        self._wake_controls()

        if key in ("space", "KP_Space", "p", "P"):
            self.player.toggle_paused()
        elif key in ("Right", "Down", "Page_Down", "n", "N"):
            self.player.next_group()
        elif key in ("Left", "Up", "Page_Up", "b", "B"):
            self.player.prev_group()
        elif key in ("f", "F", "F11"):
            self.toggle_fullscreen()
        elif key == "Escape":
            if self._is_fullscreen:
                self.unfullscreen()
            else:
                return False
        elif key in ("m", "M"):
            self.mute_btn.set_active(not self.mute_btn.get_active())
        elif key in ("s", "S"):
            self.shuffle_btn.set_active(not self.shuffle_btn.get_active())
        elif key in ("g", "G"):
            self.act_mosaic.activate(None)
        elif key in ("o", "O"):
            self.choose_folder()
        elif key in ("i", "I"):
            self.names_btn.set_active(not self.names_btn.get_active())
        elif key in ("t", "T"):
            self.progress_btn.set_active(not self.progress_btn.get_active())
        elif key in ("plus", "equal", "KP_Add"):
            self.dur_spin.set_value(self.dur_spin.get_value() + 1)
        elif key in ("minus", "KP_Subtract"):
            self.dur_spin.set_value(self.dur_spin.get_value() - 1)
        elif key in ("q", "Q") or (ctrl and key in ("w", "W")):
            self.close()
        elif key == "question" or (key == "slash" and state & Gdk.ModifierType.SHIFT_MASK):
            self.show_shortcuts()
        elif len(key) == 1 and key.isdigit():
            value = int(key)
            if value > 0 and not self.player.mosaic:
                self.act_mosaic.activate(None)
            self.tiles_spin.set_value(value)
        else:
            return False
        return True

    def show_shortcuts(self):
        rows = [
            ("Espaço", "Pausar / continuar"),
            ("← / →", "Grupo anterior / próximo"),
            ("F, F11", "Tela cheia"),
            ("Esc", "Sair da tela cheia"),
            ("G", "Modo mosaico"),
            ("1 – 9", "Quantidade de mídias na tela"),
            ("0", "Quantidade automática"),
            ("+ / −", "Mais / menos segundos por imagem"),
            ("S", "Ordem aleatória"),
            ("M", "Mudo"),
            ("I", "Mostrar nomes"),
            ("T", "Barra de progresso"),
            ("O", "Abrir pasta"),
            ("Clique", "Focar item (leva o áudio, se tiver)"),
            ("Clique duplo", "Abrir esse item sozinho"),
            ("Q", "Sair"),
        ]
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Atalhos de teclado")
        for keys, desc in rows:
            row = Adw.ActionRow(title=desc)
            label = Gtk.Label(label=keys, valign=Gtk.Align.CENTER)
            label.add_css_class("dim-label")
            label.add_css_class("monospace")
            row.add_suffix(label)
            group.add(row)
        page.add(group)
        dialog = Adw.PreferencesDialog()
        dialog.add(page)
        dialog.present(self)

    def show_about(self):
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            developer_name="shovelcheco2",
            website="https://github.com/shovelcheco2/mosaico",
            comments="Slideshow em mosaico: várias fotos e vídeos na tela ao "
                     "mesmo tempo, encaixados sem cortes.",
            license_type=Gtk.License.MIT_X11,
        )
        about.present(self)


class MosaicoApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.cfg = load_config()
        self.window: MosaicoWindow | None = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _ensure_window(self) -> MosaicoWindow:
        if self.window is None:
            self.window = MosaicoWindow(self)
        return self.window

    def do_activate(self):
        self._ensure_window().present()

    def do_shutdown(self):
        if self.window is not None:
            self.window._on_close()
        EXECUTOR.shutdown(wait=False)
        Adw.Application.do_shutdown(self)

    def do_open(self, files, n_files, hint):
        window = self._ensure_window()
        window.present()
        path = files[0].get_path()
        if path:
            if os.path.isfile(path):
                path = os.path.dirname(path)
            if os.path.isdir(path):
                GLib.idle_add(window.open_folder, path)


def main() -> int:
    return MosaicoApp().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
