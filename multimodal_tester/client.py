import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional


JsonObject = Dict[str, Any]


class VideoTimeoutError(TimeoutError):
    def __init__(self, job_id: str, last_response: JsonObject):
        super().__init__(f"Video job {job_id} did not finish before timeout.")
        self.job_id = job_id
        self.last_response = last_response


def resolve_env_refs(value: Any, env: Optional[Mapping[str, str]] = None) -> Any:
    env_map = os.environ if env is None else env
    if isinstance(value, dict):
        return {key: resolve_env_refs(item, env_map) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_env_refs(item, env_map) for item in value]
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        name = value[2:-1]
        if name not in env_map:
            raise ValueError(f"Missing environment variable: {name}")
        return env_map[name]
    return value


def load_config(path: Path) -> JsonObject:
    return resolve_env_refs(json.loads(path.read_text(encoding="utf-8")))


def format_video_progress(response: JsonObject, waited_seconds: int) -> str:
    task_id = response.get("id") or response.get("task_id") or response.get("video_id") or "unknown"
    status = response.get("status", "unknown")
    parts = [f"Video task {task_id}", f"status={status}"]
    progress = response.get("progress")
    if progress is not None:
        parts.append(f"progress={progress}%")
    if response.get("attempt") is not None:
        parts.append(f"attempt={response['attempt']}")
    if response.get("error"):
        parts.append(f"error={response['error']}")
    parts.append(f"waited={waited_seconds}s")
    return " | ".join(parts)


class OpenAICompatibleClient:
    def __init__(self, base_url: str, api_key: str, timeout_seconds: int = 120):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def build_url(self, endpoint: str) -> str:
        if endpoint.startswith("http://") or endpoint.startswith("https://"):
            return endpoint
        return f"{self.base_url}/{endpoint.lstrip('/')}"

    def json_request(self, endpoint: str, payload: JsonObject, method: str = "POST") -> JsonObject:
        data = None if method.upper() == "GET" else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.build_url(endpoint),
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        return self._send(request)

    def multipart_request(self, endpoint: str, fields: JsonObject, files: Mapping[str, Path]) -> JsonObject:
        boundary = f"----codex-{uuid.uuid4().hex}"
        body = bytearray()

        for name, value in fields.items():
            if value is None:
                continue
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
            body.extend(str(value).encode("utf-8"))
            body.extend(b"\r\n")

        for name, path in files.items():
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(
                (
                    f'Content-Disposition: form-data; name="{name}"; '
                    f'filename="{path.name}"\r\n'
                    "Content-Type: application/octet-stream\r\n\r\n"
                ).encode("utf-8")
            )
            body.extend(path.read_bytes())
            body.extend(b"\r\n")

        body.extend(f"--{boundary}--\r\n".encode("utf-8"))
        request = urllib.request.Request(
            self.build_url(endpoint),
            data=bytes(body),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        return self._send(request)

    def extract_text(self, response: JsonObject) -> str:
        if isinstance(response.get("output_text"), str):
            return response["output_text"]

        choices = response.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                message = first.get("message")
                if isinstance(message, dict) and isinstance(message.get("content"), str):
                    return message["content"]
                if isinstance(first.get("text"), str):
                    return first["text"]

        raise ValueError("Could not find text in response. Raw response was saved for inspection.")

    def run_text_to_text(self, task: JsonObject, prompt: str) -> JsonObject:
        payload = dict(task.get("payload", {}))
        payload.setdefault("model", task["model"])
        payload.setdefault("messages", [{"role": "user", "content": prompt}])
        return self.json_request(task.get("endpoint", "/chat/completions"), payload)

    def run_text_to_image(self, task: JsonObject, prompt: str) -> JsonObject:
        payload = dict(task.get("payload", {}))
        payload.setdefault("model", task["model"])
        payload.setdefault("prompt", prompt)
        return self.json_request(task.get("endpoint", "/images/generations"), payload)

    def build_image_to_image_json_payload(
        self,
        task: JsonObject,
        prompt: str,
        image_urls: list[str],
    ) -> JsonObject:
        payload = dict(task.get("payload", {}))
        extra_body = dict(payload.get("extra_body", {}))
        extra_body["image"] = image_urls
        payload["extra_body"] = extra_body
        payload.setdefault("model", task["model"])
        payload.setdefault("prompt", prompt)
        return payload

    def run_image_to_image(
        self,
        task: JsonObject,
        prompt: str,
        image_path: Optional[Path] = None,
        image_urls: Optional[list[str]] = None,
    ) -> JsonObject:
        input_mode = task.get("input_mode", "multipart")
        if input_mode == "json_url":
            if not image_urls:
                raise ValueError("image_to_image input_mode=json_url requires at least one image URL.")
            payload = self.build_image_to_image_json_payload(task, prompt, image_urls)
            return self.json_request(task.get("endpoint", "/images/generations"), payload)

        if image_path is None:
            raise ValueError("image_to_image input_mode=multipart requires an image path.")

        fields = dict(task.get("payload", {}))
        fields.setdefault("model", task["model"])
        fields.setdefault("prompt", prompt)
        return self.multipart_request(
            task.get("endpoint", "/images/edits"),
            fields,
            {"image": image_path},
        )

    def build_text_to_video_payload(
        self,
        task: JsonObject,
        prompt: str,
        image_urls: Optional[list[str]] = None,
    ) -> JsonObject:
        payload = dict(task.get("payload", {}))
        if image_urls:
            extra_body = dict(payload.get("extra_body", {}))
            extra_body["image"] = image_urls
            payload["extra_body"] = extra_body
        payload.setdefault("model", task["model"])
        payload.setdefault("prompt", prompt)
        return payload

    def run_text_to_video(
        self,
        task: JsonObject,
        prompt: str,
        image_urls: Optional[list[str]] = None,
        progress_callback: Optional[Callable[[JsonObject], None]] = None,
    ) -> JsonObject:
        payload = self.build_text_to_video_payload(task, prompt, image_urls)
        response = self.json_request(task.get("endpoint", "/videos"), payload)
        if progress_callback:
            progress_callback(response)

        status_endpoint = task.get("status_endpoint", "/videos/{id}")
        job_id = response.get("id") or response.get("task_id") or response.get("video_id")
        if not status_endpoint or not job_id or self._is_terminal_video_response(response):
            return response

        deadline = time.time() + int(task.get("max_wait_seconds", 300))
        interval = float(task.get("poll_interval_seconds", 2))
        max_poll_errors = int(task.get("max_poll_errors", 5))
        poll_errors = 0
        last_response = response
        while time.time() < deadline:
            try:
                status_response = self.get_video_status(task, job_id, response)
            except (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout) as exc:
                poll_errors += 1
                if progress_callback:
                    progress_callback(
                        {
                            "id": job_id,
                            "status": "poll_error",
                            "attempt": poll_errors,
                            "error": str(exc),
                        }
                    )
                if poll_errors > max_poll_errors:
                    raise RuntimeError(
                        f"Video job {job_id} polling failed after {poll_errors} network errors."
                    ) from exc
                time.sleep(interval)
                continue

            poll_errors = 0
            last_response = status_response
            if progress_callback:
                progress_callback(status_response)
            if self._is_terminal_video_response(status_response):
                return status_response
            time.sleep(interval)

        raise VideoTimeoutError(job_id, last_response)

    def get_video_status(
        self,
        task: JsonObject,
        job_id: str,
        initial_response: Optional[JsonObject] = None,
    ) -> JsonObject:
        source = initial_response or {"id": job_id, "task_id": job_id, "video_id": job_id}
        status_endpoint = task.get("status_endpoint", "/videos/{id}")
        return self.json_request(
            status_endpoint.format(
                id=source.get("id", job_id),
                task_id=source.get("task_id", job_id),
                video_id=source.get("video_id", job_id),
            ),
            {},
            method="GET",
        )

    def _send(self, request: urllib.request.Request) -> JsonObject:
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc

        if not raw:
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Expected JSON object response.")
        return parsed

    def _is_terminal_video_response(self, response: JsonObject) -> bool:
        status = str(response.get("status", "")).lower()
        return status in {"completed", "succeeded", "failed", "cancelled"} or bool(response.get("data"))
