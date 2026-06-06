import argparse
from datetime import datetime
from pathlib import Path
from typing import Optional

from .client import OpenAICompatibleClient, VideoTimeoutError, format_video_progress, load_config
from .media import file_to_data_url, save_json, save_media_from_response, save_text


def main() -> int:
    parser = argparse.ArgumentParser(description="Test OpenAI-compatible multimodal model APIs.")
    parser.add_argument("--config", default="config.json", help="Path to config JSON.")
    parser.add_argument("--output-dir", default="outputs", help="Directory for saved results.")

    subparsers = parser.add_subparsers(dest="command", required=True)

    text_parser = subparsers.add_parser("text", help="Run text-to-text test.")
    text_parser.add_argument("prompt", help="Prompt to send.")

    image_parser = subparsers.add_parser("image", help="Run text-to-image test.")
    image_parser.add_argument("prompt", help="Prompt to send.")

    video_parser = subparsers.add_parser("video", help="Run text-to-video test.")
    video_parser.add_argument("prompt", help="Prompt to send.")
    video_parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Reference image filename under the input directory. Can be repeated.",
    )
    video_parser.add_argument("--input-dir", default="input", help="Directory containing local input images.")
    video_parser.add_argument(
        "--image-url",
        action="append",
        default=[],
        help="Reference image URL for image-to-video APIs. Can be repeated.",
    )

    status_parser = subparsers.add_parser("video-status", help="Check an existing video generation task.")
    status_parser.add_argument("task_id", help="Video task id returned by the API.")

    edit_parser = subparsers.add_parser("image-edit", help="Run image-to-image test.")
    edit_parser.add_argument("prompt", help="Prompt to send.")
    edit_parser.add_argument("--input", help="Image filename under the input directory.")
    edit_parser.add_argument("--input-dir", default="input", help="Directory containing local input images.")
    edit_parser.add_argument("--image", help="Input image path for multipart image edit APIs.")
    edit_parser.add_argument(
        "--image-url",
        action="append",
        default=[],
        help="Input image URL for JSON image-to-image APIs. Can be repeated.",
    )

    args = parser.parse_args()
    config = load_config(Path(args.config))
    client = OpenAICompatibleClient(
        base_url=config["base_url"],
        api_key=config["api_key"],
        timeout_seconds=int(config.get("timeout_seconds", 120)),
    )

    output_dir = Path(args.output_dir)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    if args.command == "text":
        return _run_text(client, config, args.prompt, output_dir, stamp)
    if args.command == "image":
        return _run_image(client, config, args.prompt, output_dir, stamp)
    if args.command == "video":
        input_paths = [_resolve_input_path(Path(args.input_dir), name) for name in args.input]
        return _run_video(client, config, args.prompt, input_paths, args.image_url, output_dir, stamp)
    if args.command == "video-status":
        return _run_video_status(client, config, args.task_id, output_dir, stamp)
    if args.command == "image-edit":
        image_path = Path(args.image) if args.image else None
        input_path = _resolve_input_path(Path(args.input_dir), args.input) if args.input else None
        return _run_image_edit(
            client,
            config,
            args.prompt,
            input_path,
            image_path,
            args.image_url,
            output_dir,
            stamp,
        )

    parser.error(f"Unknown command: {args.command}")
    return 2


def _task(config: dict, name: str) -> dict:
    try:
        return config["tasks"][name]
    except KeyError as exc:
        raise SystemExit(f"Missing config task: {name}") from exc


def _resolve_input_path(input_dir: Path, input_name: str) -> Path:
    path = input_dir / input_name
    if not path.exists():
        raise SystemExit(f"Input image does not exist: {path}")
    if not path.is_file():
        raise SystemExit(f"Input image is not a file: {path}")
    return path


def _run_text(
    client: OpenAICompatibleClient,
    config: dict,
    prompt: str,
    output_dir: Path,
    stamp: str,
) -> int:
    response = client.run_text_to_text(_task(config, "text_to_text"), prompt)
    save_json(response, output_dir, f"{stamp}-text-response")
    text = client.extract_text(response)
    path = save_text(text, output_dir, f"{stamp}-text")
    print(text)
    print(f"\nSaved text: {path}")
    return 0


def _run_image(
    client: OpenAICompatibleClient,
    config: dict,
    prompt: str,
    output_dir: Path,
    stamp: str,
) -> int:
    response = client.run_text_to_image(_task(config, "text_to_image"), prompt)
    save_json(response, output_dir, f"{stamp}-image-response")
    saved = save_media_from_response(response, output_dir, f"{stamp}-image", ".png")
    _print_saved(saved, "image")
    return 0


def _run_video(
    client: OpenAICompatibleClient,
    config: dict,
    prompt: str,
    input_paths: list[Path],
    image_urls: list[str],
    output_dir: Path,
    stamp: str,
) -> int:
    refs = list(image_urls)
    for input_path in input_paths:
        refs.append(file_to_data_url(input_path))
    start_time = datetime.now()

    def print_progress(event: dict) -> None:
        waited = int((datetime.now() - start_time).total_seconds())
        print(format_video_progress(event, waited), flush=True)

    task = _task(config, "text_to_video")
    try:
        response = client.run_text_to_video(
            task,
            prompt,
            image_urls=refs,
            progress_callback=print_progress,
        )
    except VideoTimeoutError as exc:
        path = save_json(exc.last_response, output_dir, f"{stamp}-video-timeout-response")
        print(f"Video task timed out: {exc.job_id}")
        print(f"Saved latest status: {path}")
        print(f"Continue checking with: python3 llm_tester.py video-status {exc.job_id}")
        return 1
    save_json(response, output_dir, f"{stamp}-video-response")
    saved = save_media_from_response(response, output_dir, f"{stamp}-video", ".mp4")
    _print_saved(saved, "video")
    return 0


def _run_video_status(
    client: OpenAICompatibleClient,
    config: dict,
    task_id: str,
    output_dir: Path,
    stamp: str,
) -> int:
    response = client.get_video_status(_task(config, "text_to_video"), task_id)
    print(format_video_progress(response, 0))
    save_json(response, output_dir, f"{stamp}-video-status-response")
    saved = save_media_from_response(response, output_dir, f"{stamp}-video", ".mp4")
    _print_saved(saved, "video")
    return 0


def _run_image_edit(
    client: OpenAICompatibleClient,
    config: dict,
    prompt: str,
    input_path: Optional[Path],
    image_path: Optional[Path],
    image_urls: list[str],
    output_dir: Path,
    stamp: str,
) -> int:
    if image_path is not None and not image_path.exists():
        raise SystemExit(f"Input image does not exist: {image_path}")
    task = _task(config, "image_to_image")
    input_mode = task.get("input_mode", "multipart")
    local_path = input_path or image_path
    refs = list(image_urls)

    if input_mode == "json_url":
        if local_path is not None:
            refs.append(file_to_data_url(local_path))
        if not refs:
            raise SystemExit("Provide --input, --image, or --image-url for image-to-image.")
        image_path_for_request = None
    else:
        if local_path is None:
            raise SystemExit("Provide --input or --image for multipart image-to-image.")
        image_path_for_request = local_path

    response = client.run_image_to_image(
        task,
        prompt,
        image_path=image_path_for_request,
        image_urls=refs,
    )
    save_json(response, output_dir, f"{stamp}-image-edit-response")
    extension = local_path.suffix if local_path and local_path.suffix else ".png"
    saved = save_media_from_response(response, output_dir, f"{stamp}-image-edit", extension)
    _print_saved(saved, "edited image")
    return 0


def _print_saved(paths: list[Path], label: str) -> None:
    if not paths:
        print(f"No {label} file found in response. Raw JSON response was saved.")
        return
    for path in paths:
        print(f"Saved {label}: {path}")


if __name__ == "__main__":
    raise SystemExit(main())
