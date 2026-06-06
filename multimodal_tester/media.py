import base64
import json
import mimetypes
import urllib.request
from pathlib import Path
from typing import Any, Iterable, List


def save_json(response: dict, output_dir: Path, stem: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{stem}.json"
    path.write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def save_text(text: str, output_dir: Path, stem: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{stem}.txt"
    path.write_text(text, encoding="utf-8")
    return path


def file_to_data_url(path: Path) -> str:
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def save_media_from_response(response: dict, output_dir: Path, stem: str, extension: str) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []

    for index, item in enumerate(_walk(response)):
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("b64_json"), str):
            path = output_dir / f"{stem}-{index}{extension}"
            path.write_bytes(base64.b64decode(item["b64_json"]))
            saved.append(path)
        else:
            url = _media_url(item)
            if url:
                path = output_dir / f"{stem}-{index}{extension}"
                with urllib.request.urlopen(url) as response_file:
                    path.write_bytes(response_file.read())
                saved.append(path)

    return saved


def _media_url(item: dict) -> str:
    for key in (
        "url",
        "image_url",
        "video_url",
        "file_url",
        "download_url",
        "asset_url",
        "content_url",
        "output_url",
    ):
        value = item.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    return ""


def _walk(value: Any) -> Iterable[Any]:
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)
