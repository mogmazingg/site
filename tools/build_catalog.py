#!/usr/bin/env python3
"""Build the web catalogue (tracks.json) and the game-server import (audio-library.tsv).

The game server (gamemode gomazing) imports audio-library.tsv from its root:
    id|title|artist|duration_ms|url
Rules mirror AudioCatalogLine / AudioSafeURL from gomazing_audio.inc:
  * id is a positive integer, unique;
  * title is 5..96 UTF-8 bytes, artist is 0..96 UTF-8 bytes;
  * duration_ms >= 1 (read from the MP3 with mutagen);
  * url is a direct HTTPS link, 15..384 ASCII characters, no spaces or | \\ " '.

Usage:
    python tools/build_catalog.py --base-url https://<owner>.github.io/<repo>
If --base-url is omitted, tracks.json is still written and audio-library.tsv is skipped.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

try:
    from mutagen.mp3 import MP3
except ImportError:  # pragma: no cover
    print("Не установлен mutagen: python -m pip install mutagen", file=sys.stderr)
    raise SystemExit(2)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "tools" / "catalog.json"
MAX_TSV_LINE_BYTES = 1090  # server reads audio-library.tsv into a 1100-byte line buffer
BAD_URL_CHARS = set("|\\\"'")


def utf8_len(value: str) -> int:
    return len(value.encode("utf-8"))


def check_url(url: str) -> str | None:
    """Return an error string when the URL would be rejected by AudioSafeURL()."""
    if not (15 <= len(url) <= 384):
        return "длина URL должна быть 15..384 символов"
    if not url.startswith("https://"):
        return "URL должен начинаться с https://"
    for ch in url:
        code = ord(ch)
        if code <= 32 or code >= 127 or ch in BAD_URL_CHARS:
            return "URL содержит недопустимый символ (пробел, кириллица, | \\ \" ')"
    return None


def check_text(name: str, value: str, minimum: int, maximum: int) -> str | None:
    if "|" in value or "\n" in value or "\r" in value:
        return f"{name}: символ | и переводы строк запрещены"
    size = utf8_len(value)
    if size < minimum:
        return f"{name}: минимум {minimum} байт (сейчас {size})"
    if size > maximum:
        return f"{name}: максимум {maximum} байт (сейчас {size})"
    return None


def check_src(src: str) -> str | None:
    if not src or src.startswith("/") or "\\" in src or ".." in src.split("/"):
        return "путь к файлу должен быть относительным внутри репозитория"
    if not src.lower().endswith(".mp3"):
        return "поддерживаются только файлы .mp3"
    for ch in src:
        if ord(ch) >= 127 or ord(ch) <= 32:
            return "в пути файла допустимы только латиница, цифры и дефис/подчёркивание"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Сборка каталога GOMAZING Music")
    parser.add_argument("--base-url", default=os.environ.get("SITE_BASE_URL", ""),
                        help="публичный адрес сайта, например https://user.github.io/gomazing-music")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="путь к catalog.json")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"Не найден манифест: {manifest_path}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"Ошибка JSON в {manifest_path}: {exc}", file=sys.stderr)
        return 1

    entries = manifest.get("tracks") if isinstance(manifest, dict) else None
    if not isinstance(entries, list):
        print("В catalog.json ожидается объект с массивом \"tracks\".", file=sys.stderr)
        return 1

    base_url = args.base_url.strip().rstrip("/")
    errors: list[str] = []
    seen_ids: set[int] = set()
    seen_files: set[str] = set()
    tracks: list[dict] = []

    for position, entry in enumerate(entries, start=1):
        label = f"строка {position}"
        if not isinstance(entry, dict):
            errors.append(f"{label}: ожидается объект")
            continue

        raw_id = entry.get("id")
        try:
            track_id = int(raw_id)
        except (TypeError, ValueError):
            errors.append(f"{label}: id должен быть целым числом")
            continue
        if track_id < 1:
            errors.append(f"{label}: id должен быть больше нуля")
            continue
        if track_id in seen_ids:
            errors.append(f"{label}: id {track_id} уже используется")
            continue

        src = str(entry.get("file", "")).replace("\\", "/").strip()
        src_error = check_src(src)
        if src_error:
            errors.append(f"{label} ({src or '?'}): {src_error}")
            continue
        if src in seen_files:
            errors.append(f"{label}: файл {src} уже добавлен")
            continue
        file_path = (ROOT / src).resolve()
        try:
            file_path.relative_to(ROOT)
        except ValueError:
            errors.append(f"{label} ({src}): путь выходит за пределы репозитория")
            continue
        if not file_path.is_file():
            errors.append(f"{label}: файл {src} не найден")
            continue

        title = str(entry.get("title", "")).strip()
        artist = str(entry.get("artist", "")).strip()
        for field_name, value, minimum, maximum in (("title", title, 5, 96), ("artist", artist, 0, 96)):
            text_error = check_text(field_name, value, minimum, maximum)
            if text_error:
                errors.append(f"{label} ({src}): {text_error}")

        try:
            info = MP3(str(file_path))
            duration_ms = int(round(info.info.length * 1000))
        except Exception as exc:  # mutagen raises several different exception types
            errors.append(f"{label} ({src}): не удалось прочитать MP3 ({exc})")
            continue
        if duration_ms < 1:
            errors.append(f"{label} ({src}): длительность меньше 1 мс")
            continue

        stat = file_path.stat()
        tracks.append({
            "id": track_id,
            "title": title,
            "artist": artist,
            "duration_ms": duration_ms,
            "src": src,
            "rev": f"{int(stat.st_mtime)}-{stat.st_size}",
            "bytes": stat.st_size,
        })
        seen_ids.add(track_id)
        seen_files.add(src)

    if errors:
        print("Каталог не собран — исправьте ошибки:", file=sys.stderr)
        for error in errors:
            print("  - " + error, file=sys.stderr)
        return 1

    tracks.sort(key=lambda item: item["id"])

    web_tracks = [
        {key: track[key] for key in ("id", "title", "artist", "duration_ms", "src", "rev")}
        for track in tracks
    ]
    web_payload = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tracks": web_tracks,
    }
    (ROOT / "tracks.json").write_text(
        json.dumps(web_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"tracks.json: {len(web_tracks)} трек(ов)")

    if not base_url:
        print("audio-library.tsv пропущен: не передан --base-url.")
        return 0

    if check_url(base_url + "/"):
        print(f"Некорректный base-url: {base_url}", file=sys.stderr)
        return 1

    lines: list[str] = []
    tsv_errors: list[str] = []
    for track in tracks:
        url = f"{base_url}/{track['src']}"
        url_error = check_url(url)
        if url_error:
            tsv_errors.append(f"id {track['id']} ({track['src']}): {url_error}")
            continue
        line = f"{track['id']}|{track['title']}|{track['artist']}|{track['duration_ms']}|{url}"
        if utf8_len(line) >= MAX_TSV_LINE_BYTES:
            tsv_errors.append(f"id {track['id']}: строка длиннее {MAX_TSV_LINE_BYTES} байт — сократите название")
            continue
        lines.append(line)

    if tsv_errors:
        print("audio-library.tsv не создан:", file=sys.stderr)
        for error in tsv_errors:
            print("  - " + error, file=sys.stderr)
        return 1

    (ROOT / "audio-library.tsv").write_text(
        "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8", newline="\n"
    )
    print(f"audio-library.tsv: {len(lines)} трек(ов), base {base_url}")
    for line in lines:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
