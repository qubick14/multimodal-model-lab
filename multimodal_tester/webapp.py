import cgi
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, unquote, urlparse

from .client import OpenAICompatibleClient, VideoTimeoutError, format_video_progress, load_config
from .media import file_to_data_url, save_json, save_media_from_response, save_text


JsonObject = Dict[str, Any]


def default_model_registry() -> JsonObject:
    return {
        "models": [
            {
                "id": "agnes-text",
                "name": "Agnes 1.5 Flash",
                "provider": "Agnes",
                "category": "Text",
                "capability": "text",
                "description": "Text generation and reasoning.",
                "task": {
                    "endpoint": "/chat/completions",
                    "model": "agnes-1.5-flash",
                    "payload": {"temperature": 0.5, "max_tokens": 1024},
                },
                "parameters": [
                    {"name": "temperature", "label": "Temperature", "type": "number", "default": 0.5, "min": 0, "max": 2, "step": 0.1, "target": "payload"},
                    {"name": "top_p", "label": "Top P", "type": "number", "default": "", "min": 0, "max": 1, "step": 0.05, "target": "payload"},
                    {"name": "max_tokens", "label": "Max Tokens", "type": "integer", "default": 1024, "min": 1, "max": 65536, "step": 1, "target": "payload"},
                    {"name": "seed", "label": "Seed", "type": "integer", "default": "", "target": "payload"},
                ],
            },
            {
                "id": "agnes-image",
                "name": "Agnes Image",
                "provider": "Agnes",
                "category": "Image",
                "capability": "image",
                "description": "Text-to-image generation.",
                "task": {
                    "endpoint": "/images/generations",
                    "model": "agnes-image-1.2",
                    "payload": {"size": "1024x768"},
                },
                "parameters": [
                    {"name": "size", "label": "Size", "type": "select", "default": "1024x768", "options": ["1024x768", "1024x1024", "768x1024"], "target": "payload"},
                    {"name": "seed", "label": "Seed", "type": "integer", "default": "", "target": "payload"},
                ],
            },
            {
                "id": "agnes-image-edit",
                "name": "Agnes Image Edit",
                "provider": "Agnes",
                "category": "Image",
                "capability": "image_edit",
                "description": "Image-to-image and multi-image composition.",
                "task": {
                    "endpoint": "/images/generations",
                    "model": "agnes-image-1.2",
                    "input_mode": "json_url",
                    "payload": {
                        "size": "1024x768",
                        "tags": ["img2img"],
                        "extra_body": {"response_format": "url"},
                    },
                },
                "parameters": [
                    {"name": "size", "label": "Size", "type": "select", "default": "1024x768", "options": ["1024x768", "1024x1024", "768x1024"], "target": "payload"},
                    {"name": "seed", "label": "Seed", "type": "integer", "default": "", "target": "payload"},
                    {"name": "response_format", "label": "Response Format", "type": "select", "default": "url", "options": ["url"], "target": "extra_body"},
                ],
            },
            {
                "id": "agnes-video",
                "name": "Agnes Video",
                "provider": "Agnes",
                "category": "Video",
                "capability": "video",
                "description": "Text, image, and multi-image video generation.",
                "task": {
                    "endpoint": "/videos",
                    "model": "agnes-video-v2.0",
                    "status_endpoint": "/videos/{id}",
                    "poll_interval_seconds": 5,
                    "max_wait_seconds": 1800,
                    "max_poll_errors": 5,
                    "payload": {"num_frames": 121, "frame_rate": 24},
                },
                "parameters": [
                    {"name": "width", "label": "Width", "type": "integer", "default": "", "min": 256, "max": 2048, "step": 8, "target": "payload"},
                    {"name": "height", "label": "Height", "type": "integer", "default": "", "min": 256, "max": 2048, "step": 8, "target": "payload"},
                    {"name": "num_frames", "label": "Frames", "type": "integer", "default": 121, "min": 9, "max": 441, "step": 8, "target": "payload"},
                    {"name": "frame_rate", "label": "Frame Rate", "type": "number", "default": 24, "min": 1, "max": 60, "step": 1, "target": "payload"},
                    {"name": "seed", "label": "Seed", "type": "integer", "default": "", "target": "payload"},
                    {"name": "negative_prompt", "label": "Negative Prompt", "type": "text", "default": "", "target": "payload"},
                    {"name": "mode", "label": "Mode", "type": "select", "default": "", "options": ["", "ti2vid", "keyframes"], "target": "extra_body"},
                ],
            },
        ]
    }


def load_model_registry(path: Path) -> JsonObject:
    if not path.exists():
        registry = default_model_registry()
        save_model_registry(path, registry)
        return registry
    return normalize_registry(json.loads(path.read_text(encoding="utf-8")))


def save_model_registry(path: Path, registry: JsonObject) -> None:
    path.write_text(json.dumps(normalize_registry(registry), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_registry(registry: JsonObject) -> JsonObject:
    normalized = {"models": []}
    for model in registry.get("models", []):
        item = dict(model)
        item.setdefault("provider", "Default")
        item.setdefault("category", _category_for_capability(item.get("capability", "")))
        item.setdefault("description", "")
        item.setdefault("parameters", [])
        normalized["models"].append(item)
    return normalized


def _category_for_capability(capability: str) -> str:
    if capability in {"image", "image_edit"}:
        return "Image"
    if capability == "video":
        return "Video"
    if capability == "text":
        return "Text"
    return "Other"


def masked_settings(config: JsonObject) -> JsonObject:
    return {
        "provider": config.get("provider", "Agnes"),
        "base_url": config.get("base_url", ""),
        "api_key": "",
        "has_api_key": bool(config.get("api_key")),
        "timeout_seconds": config.get("timeout_seconds", 120),
    }


def updated_config(existing: JsonObject, settings: JsonObject) -> JsonObject:
    config = dict(existing)
    for key in ("provider", "base_url", "timeout_seconds"):
        if key in settings and settings[key] != "":
            config[key] = settings[key]
    if settings.get("api_key"):
        config["api_key"] = settings["api_key"]
    return config


def apply_model_params(model: JsonObject, params: JsonObject) -> JsonObject:
    task = json.loads(json.dumps(model["task"]))
    payload = dict(task.get("payload", {}))
    task["payload"] = payload
    schema = {item["name"]: item for item in model.get("parameters", [])}

    for name, raw_value in params.items():
        if raw_value is None or raw_value == "":
            continue
        spec = schema.get(name, {"type": "string", "target": "payload"})
        value = _coerce_param(raw_value, spec.get("type", "string"))
        target = spec.get("target", "payload")
        if target == "extra_body":
            extra_body = dict(payload.get("extra_body", {}))
            extra_body[name] = value
            payload["extra_body"] = extra_body
        else:
            payload[name] = value
    return task


def _coerce_param(value: Any, param_type: str) -> Any:
    if param_type == "integer":
        return int(value)
    if param_type == "number":
        return float(value)
    if param_type == "boolean":
        return bool(value)
    if param_type == "array":
        return value if isinstance(value, list) else [item.strip() for item in str(value).split(",") if item.strip()]
    return value


class JsonListStore:
    def __init__(self, path: Path, key: str):
        self.path = path
        self.key = key
        self._lock = threading.Lock()

    def _read(self) -> list[JsonObject]:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8")).get(self.key, [])

    def _write(self, items: list[JsonObject]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({self.key: items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class JobStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path
        self._jobs: Dict[str, JsonObject] = self._load()
        self._lock = threading.Lock()

    def _load(self) -> Dict[str, JsonObject]:
        if not self.path or not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8")).get("jobs", {})

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"jobs": self._jobs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def create(self, model_id: str, capability: str) -> str:
        job_id = uuid.uuid4().hex
        with self._lock:
            self._jobs[job_id] = {
                "id": job_id,
                "model_id": model_id,
                "capability": capability,
                "status": "queued",
                "progress": None,
                "result": None,
                "error": None,
                "created_at": time.time(),
                "updated_at": time.time(),
            }
            self._save()
        return job_id

    def update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.update(changes)
            job["updated_at"] = time.time()
            self._save()

    def get(self, job_id: str) -> JsonObject:
        with self._lock:
            return json.loads(json.dumps(self._jobs[job_id]))

    def list(self) -> list[JsonObject]:
        with self._lock:
            return sorted(
                [json.loads(json.dumps(job)) for job in self._jobs.values()],
                key=lambda item: item.get("updated_at", 0),
                reverse=True,
            )


class GenerationRecordStore(JsonListStore):
    def __init__(self, path: Path):
        super().__init__(path, "records")

    def add(self, record: JsonObject) -> JsonObject:
        with self._lock:
            records = self._read()
            item = dict(record)
            item.setdefault("id", uuid.uuid4().hex)
            item.setdefault("created_at", time.time())
            records.insert(0, item)
            self._write(records)
            return item

    def list(self) -> list[JsonObject]:
        with self._lock:
            return self._read()

    def get(self, record_id: str) -> JsonObject:
        for record in self.list():
            if record["id"] == record_id:
                return record
        raise KeyError(record_id)


class PresetStore(JsonListStore):
    def __init__(self, path: Path):
        super().__init__(path, "presets")

    def save(self, preset: JsonObject) -> JsonObject:
        with self._lock:
            presets = self._read()
            item = dict(preset)
            item.setdefault("id", uuid.uuid4().hex)
            item["updated_at"] = time.time()
            presets = [existing for existing in presets if existing.get("id") != item["id"]]
            presets.insert(0, item)
            self._write(presets)
            return item

    def list(self) -> list[JsonObject]:
        with self._lock:
            return self._read()

    def delete(self, preset_id: str) -> None:
        with self._lock:
            self._write([preset for preset in self._read() if preset.get("id") != preset_id])


class WorkflowStore(JsonListStore):
    def __init__(self, path: Path):
        super().__init__(path, "workflows")

    def save(self, workflow: JsonObject) -> JsonObject:
        with self._lock:
            workflows = self._read()
            item = dict(workflow)
            item.setdefault("id", uuid.uuid4().hex)
            item.setdefault("adapter", "openai-compatible")
            item.setdefault("steps", [])
            item["updated_at"] = time.time()
            workflows = [existing for existing in workflows if existing.get("id") != item["id"]]
            workflows.insert(0, item)
            self._write(workflows)
            return item

    def list(self) -> list[JsonObject]:
        with self._lock:
            return self._read()

    def get(self, workflow_id: str) -> JsonObject:
        for workflow in self.list():
            if workflow.get("id") == workflow_id:
                return workflow
        raise KeyError(workflow_id)

    def delete(self, workflow_id: str) -> None:
        with self._lock:
            self._write([workflow for workflow in self._read() if workflow.get("id") != workflow_id])


class WebApp:
    def __init__(self, root: Path):
        self.root = root
        self.config_path = root / "config.json"
        self.registry_path = root / "ui_models.json"
        self.input_dir = root / "input"
        self.output_dir = root / "outputs"
        self.static_dir = root / "web"
        self.jobs = JobStore(root / "jobs.json")
        self.records = GenerationRecordStore(root / "generation_records.json")
        self.presets = PresetStore(root / "presets.json")
        self.workflows = WorkflowStore(root / "workflows.json")

    def config(self) -> JsonObject:
        return load_config(self.config_path)

    def save_config(self, settings: JsonObject) -> JsonObject:
        config = updated_config(self.config(), settings)
        self.config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return masked_settings(config)

    def verify_connection(self) -> JsonObject:
        config = self.config()
        url = f"{config['base_url'].rstrip('/')}/models"
        request = urllib.request.Request(
            url,
            method="GET",
            headers={"Authorization": f"Bearer {config.get('api_key', '')}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=int(config.get("timeout_seconds", 120))) as response:
                body = response.read().decode("utf-8", errors="replace")
            return {"ok": True, "status": "connected", "url": url, "preview": body[:500]}
        except Exception as exc:
            return {"ok": False, "status": "failed", "url": url, "error": str(exc)}

    def client(self) -> OpenAICompatibleClient:
        config = self.config()
        return OpenAICompatibleClient(
            base_url=config["base_url"],
            api_key=config["api_key"],
            timeout_seconds=int(config.get("timeout_seconds", 120)),
        )

    def registry(self) -> JsonObject:
        return load_model_registry(self.registry_path)

    def save_registry(self, registry: JsonObject) -> None:
        save_model_registry(self.registry_path, registry)

    def find_model(self, model_id: str) -> JsonObject:
        for model in self.registry().get("models", []):
            if model.get("id") == model_id:
                return model
        raise KeyError(model_id)

    def create_job(self, request_data: JsonObject) -> str:
        model = self.find_model(request_data["model_id"])
        capability = model["capability"]
        job_id = self.jobs.create(model["id"], capability)
        thread = threading.Thread(target=self._run_job, args=(job_id, model, request_data), daemon=True)
        thread.start()
        return job_id

    def create_workflow_job(self, workflow_id: str, request_data: JsonObject) -> str:
        workflow = self.workflows.get(workflow_id)
        job_id = self.jobs.create(workflow.get("id", workflow_id), "workflow")
        thread = threading.Thread(target=self._run_workflow_job, args=(job_id, workflow, request_data), daemon=True)
        thread.start()
        return job_id

    def _run_job(self, job_id: str, model: JsonObject, request_data: JsonObject) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        client = self.client()
        prompt = request_data.get("prompt", "")
        task = apply_model_params(model, request_data.get("params", {}))
        refs = self._image_refs(request_data)
        try:
            self.jobs.update(job_id, status="running")
            capability = model["capability"]
            if capability == "text":
                response = client.run_text_to_text(task, prompt)
                response_path = save_json(response, self.output_dir, f"{stamp}-{job_id}-text-response")
                text = client.extract_text(response)
                text_path = save_text(text, self.output_dir, f"{stamp}-{job_id}-text")
                result = {"text": text, "files": [_rel(text_path), _rel(response_path)]}
                self.jobs.update(job_id, status="completed", result=result)
                self._record_generation(job_id, model, request_data, result)
            elif capability == "image":
                response = client.run_text_to_image(task, prompt)
                result = self._save_media_result(response, stamp, job_id, "image", ".png")
                self.jobs.update(job_id, status="completed", result=result)
                self._record_generation(job_id, model, request_data, result)
            elif capability == "image_edit":
                response = client.run_image_to_image(task, prompt, image_urls=refs)
                result = self._save_media_result(response, stamp, job_id, "image-edit", ".png")
                self.jobs.update(job_id, status="completed", result=result)
                self._record_generation(job_id, model, request_data, result)
            elif capability == "video":
                start = time.time()

                def on_progress(event: JsonObject) -> None:
                    waited = int(time.time() - start)
                    self.jobs.update(
                        job_id,
                        progress={**event, "message": format_video_progress(event, waited), "waited": waited},
                    )

                response = client.run_text_to_video(task, prompt, image_urls=refs, progress_callback=on_progress)
                result = self._save_media_result(response, stamp, job_id, "video", ".mp4")
                self.jobs.update(job_id, status="completed", result=result)
                self._record_generation(job_id, model, request_data, result)
            else:
                raise ValueError(f"Unsupported capability: {capability}")
        except VideoTimeoutError as exc:
            path = save_json(exc.last_response, self.output_dir, f"{stamp}-{job_id}-video-timeout-response")
            self.jobs.update(
                job_id,
                status="timeout",
                error=str(exc),
                result={"task_id": exc.job_id, "files": [_rel(path)]},
            )
        except Exception as exc:
            self.jobs.update(job_id, status="failed", error=str(exc))

    def _run_workflow_job(self, job_id: str, workflow: JsonObject, request_data: JsonObject) -> None:
        steps = workflow.get("steps", [])
        if not steps:
            self.jobs.update(job_id, status="failed", error="Workflow has no steps.")
            return

        results = []
        refs = self._image_refs(request_data)
        try:
            self.jobs.update(job_id, status="running")
            for index, step in enumerate(steps, start=1):
                model = self.find_model(step["model_id"])
                step_request = {
                    "prompt": step.get("prompt") or request_data.get("prompt", ""),
                    "params": step.get("params", {}),
                    "inputs": [],
                    "image_urls": refs,
                }
                self.jobs.update(
                    job_id,
                    progress={
                        "status": "running",
                        "progress": int(((index - 1) / len(steps)) * 100),
                        "message": f"Step {index}/{len(steps)} · {model.get('name', model.get('id'))}",
                        "waited": 0,
                    },
                )
                result = self._execute_model(model, step_request, f"{job_id}-step{index}")
                results.append({"step": index, "model_id": model.get("id"), "result": result})
                if step.get("use_previous_media", True):
                    media_refs = self._result_media_data_urls(result)
                    if media_refs:
                        refs = media_refs

            workflow_result = {
                "workflow": workflow,
                "steps": results,
                "files": _flatten_step_files(results),
                "media": _flatten_step_media(results),
            }
            self.jobs.update(
                job_id,
                status="completed",
                progress={"status": "completed", "progress": 100, "message": "Workflow completed", "waited": 0},
                result=workflow_result,
            )
            self.records.add(
                {
                    "job_id": job_id,
                    "model_id": workflow.get("id"),
                    "model_name": workflow.get("name"),
                    "capability": "workflow",
                    "prompt": request_data.get("prompt", ""),
                    "params": {"adapter": workflow.get("adapter"), "steps": steps},
                    "inputs": request_data.get("inputs", []),
                    "image_urls": request_data.get("image_urls", []),
                    "result": workflow_result,
                }
            )
        except Exception as exc:
            self.jobs.update(job_id, status="failed", error=str(exc))

    def _execute_model(self, model: JsonObject, request_data: JsonObject, job_suffix: str) -> JsonObject:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        client = self.client()
        prompt = request_data.get("prompt", "")
        task = apply_model_params(model, request_data.get("params", {}))
        refs = self._image_refs(request_data)
        capability = model["capability"]
        if capability == "text":
            response = client.run_text_to_text(task, prompt)
            response_path = save_json(response, self.output_dir, f"{stamp}-{job_suffix}-text-response")
            text = client.extract_text(response)
            text_path = save_text(text, self.output_dir, f"{stamp}-{job_suffix}-text")
            return {"text": text, "files": [_rel(text_path), _rel(response_path)]}
        if capability == "image":
            response = client.run_text_to_image(task, prompt)
            return self._save_media_result(response, stamp, job_suffix, "image", ".png")
        if capability == "image_edit":
            response = client.run_image_to_image(task, prompt, image_urls=refs)
            return self._save_media_result(response, stamp, job_suffix, "image-edit", ".png")
        if capability == "video":
            response = client.run_text_to_video(task, prompt, image_urls=refs)
            return self._save_media_result(response, stamp, job_suffix, "video", ".mp4")
        raise ValueError(f"Unsupported workflow capability: {capability}")

    def _result_media_data_urls(self, result: JsonObject) -> list[str]:
        refs = []
        for file in result.get("media", []):
            refs.append(file_to_data_url(Path(file)))
        return refs

    def _save_media_result(self, response: JsonObject, stamp: str, job_id: str, kind: str, extension: str) -> JsonObject:
        response_path = save_json(response, self.output_dir, f"{stamp}-{job_id}-{kind}-response")
        media_paths = save_media_from_response(response, self.output_dir, f"{stamp}-{job_id}-{kind}", extension)
        return {
            "response": response,
            "files": [_rel(path) for path in [response_path, *media_paths]],
            "media": [_rel(path) for path in media_paths],
        }

    def _record_generation(self, job_id: str, model: JsonObject, request_data: JsonObject, result: JsonObject) -> None:
        self.records.add(
            {
                "job_id": job_id,
                "model_id": model.get("id"),
                "model_name": model.get("name"),
                "capability": model.get("capability"),
                "prompt": request_data.get("prompt", ""),
                "params": request_data.get("params", {}),
                "inputs": request_data.get("inputs", []),
                "image_urls": request_data.get("image_urls", []),
                "result": result,
            }
        )

    def _image_refs(self, request_data: JsonObject) -> list[str]:
        refs = list(request_data.get("image_urls", []))
        for name in request_data.get("inputs", []):
            path = safe_child(self.input_dir, name)
            refs.append(file_to_data_url(path))
        return refs


def _rel(path: Path) -> str:
    return str(path)


def safe_child(directory: Path, name: str) -> Path:
    path = (directory / name).resolve()
    root = directory.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError("Path escapes allowed directory.")
    if not path.exists():
        raise FileNotFoundError(path)
    return path


def _flatten_step_files(results: list[JsonObject]) -> list[str]:
    files = []
    for item in results:
        files.extend(item.get("result", {}).get("files", []))
    return files


def _flatten_step_media(results: list[JsonObject]) -> list[str]:
    media = []
    for item in results:
        media.extend(item.get("result", {}).get("media", []))
    return media


def delete_named_file(directory: Path, name: str) -> None:
    path = safe_child(directory, name)
    if not path.is_file():
        raise ValueError("Only files can be deleted.")
    path.unlink()


def make_handler(app: WebApp):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_file(app.static_dir / "index.html", "text/html; charset=utf-8")
            elif parsed.path == "/app.js":
                self._send_file(app.static_dir / "app.js", "application/javascript; charset=utf-8")
            elif parsed.path == "/styles.css":
                self._send_file(app.static_dir / "styles.css", "text/css; charset=utf-8")
            elif parsed.path == "/api/models":
                self._json(app.registry())
            elif parsed.path == "/api/settings":
                self._json(masked_settings(app.config()))
            elif parsed.path == "/api/files":
                self._json({"input": list_files(app.input_dir), "outputs": list_files(app.output_dir)})
            elif parsed.path == "/api/jobs":
                self._json({"jobs": app.jobs.list()})
            elif parsed.path.startswith("/api/jobs/"):
                self._json(app.jobs.get(parsed.path.rsplit("/", 1)[-1]))
            elif parsed.path == "/api/records":
                self._json({"records": app.records.list()})
            elif parsed.path.startswith("/api/records/"):
                self._json(app.records.get(parsed.path.rsplit("/", 1)[-1]))
            elif parsed.path == "/api/presets":
                self._json({"presets": app.presets.list()})
            elif parsed.path == "/api/workflows":
                self._json({"workflows": app.workflows.list()})
            elif parsed.path.startswith("/api/workflows/"):
                self._json(app.workflows.get(parsed.path.rsplit("/", 1)[-1]))
            elif parsed.path.startswith("/media/input/"):
                self._send_file(safe_child(app.input_dir, unquote(parsed.path.split("/media/input/", 1)[1])), None)
            elif parsed.path.startswith("/media/outputs/"):
                self._send_file(safe_child(app.output_dir, unquote(parsed.path.split("/media/outputs/", 1)[1])), None)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/models":
                registry = self._read_json()
                app.save_registry(registry)
                self._json({"ok": True})
            elif parsed.path == "/api/settings":
                self._json(app.save_config(self._read_json()))
            elif parsed.path == "/api/verify":
                self._json(app.verify_connection())
            elif parsed.path == "/api/jobs":
                job_id = app.create_job(self._read_json())
                self._json({"job_id": job_id}, HTTPStatus.ACCEPTED)
            elif parsed.path == "/api/presets":
                self._json(app.presets.save(self._read_json()))
            elif parsed.path == "/api/workflows":
                self._json(app.workflows.save(self._read_json()))
            elif parsed.path.startswith("/api/workflows/") and parsed.path.endswith("/run"):
                workflow_id = parsed.path.split("/api/workflows/", 1)[1].rsplit("/run", 1)[0]
                job_id = app.create_workflow_job(workflow_id, self._read_json())
                self._json({"job_id": job_id}, HTTPStatus.ACCEPTED)
            elif parsed.path == "/api/upload":
                self._handle_upload()
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/presets/"):
                app.presets.delete(parsed.path.rsplit("/", 1)[-1])
                self._json({"ok": True})
            elif parsed.path.startswith("/api/workflows/"):
                app.workflows.delete(parsed.path.rsplit("/", 1)[-1])
                self._json({"ok": True})
            elif parsed.path.startswith("/api/files/input/"):
                delete_named_file(app.input_dir, unquote(parsed.path.split("/api/files/input/", 1)[1]))
                self._json({"ok": True})
            elif parsed.path.startswith("/api/files/output/"):
                delete_named_file(app.output_dir, unquote(parsed.path.split("/api/files/output/", 1)[1]))
                self._json({"ok": True})
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def _handle_upload(self) -> None:
            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={
                    "REQUEST_METHOD": "POST",
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                    "CONTENT_LENGTH": self.headers.get("Content-Length", "0"),
                },
            )
            files = []
            fields = form["files"] if "files" in form else []
            if not isinstance(fields, list):
                fields = [fields]
            app.input_dir.mkdir(exist_ok=True)
            for field in fields:
                if not field.filename:
                    continue
                name = Path(field.filename).name
                path = app.input_dir / name
                path.write_bytes(field.file.read())
                files.append(name)
            self._json({"files": files})

        def _read_json(self) -> JsonObject:
            length = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _json(self, payload: JsonObject, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path, content_type: Optional[str]) -> None:
            if not path.exists() or not path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type or guess_content_type(path))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return Handler


def guess_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        return f"image/{'jpeg' if suffix in {'.jpg', '.jpeg'} else suffix[1:]}"
    if suffix == ".mp4":
        return "video/mp4"
    if suffix == ".json":
        return "application/json; charset=utf-8"
    if suffix == ".txt":
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def list_files(directory: Path) -> list[JsonObject]:
    directory.mkdir(exist_ok=True)
    files = []
    for path in sorted(directory.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if path.is_file() and not path.name.startswith("."):
            files.append({"name": path.name, "size": path.stat().st_size, "mtime": path.stat().st_mtime})
    return files


def run_server(root: Path, host: str = "127.0.0.1", port: int = 7860) -> None:
    app = WebApp(root)
    server = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"Web UI running at http://{host}:{port}")
    server.serve_forever()
