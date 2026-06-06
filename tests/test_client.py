import base64
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from multimodal_tester.cli import _resolve_input_path
from multimodal_tester.client import (
    OpenAICompatibleClient,
    VideoTimeoutError,
    format_video_progress,
    resolve_env_refs,
)
from multimodal_tester.media import _media_url, file_to_data_url, save_media_from_response


class ConfigTests(unittest.TestCase):
    def test_resolve_env_refs_replaces_environment_placeholder(self):
        value = resolve_env_refs({"api_key": "${TEST_API_KEY}"}, {"TEST_API_KEY": "abc123"})

        self.assertEqual(value, {"api_key": "abc123"})


class ClientTests(unittest.TestCase):
    def test_build_url_accepts_absolute_and_relative_endpoints(self):
        client = OpenAICompatibleClient(base_url="https://api.example.com/v1", api_key="key")

        self.assertEqual(
            client.build_url("/chat/completions"),
            "https://api.example.com/v1/chat/completions",
        )
        self.assertEqual(
            client.build_url("https://other.example.com/v1/chat/completions"),
            "https://other.example.com/v1/chat/completions",
        )

    def test_extract_text_reads_chat_completion_shape(self):
        client = OpenAICompatibleClient(base_url="https://api.example.com/v1", api_key="key")
        response = {"choices": [{"message": {"content": "hello"}}]}

        self.assertEqual(client.extract_text(response), "hello")

    def test_extract_text_reads_plain_output_text_shape(self):
        client = OpenAICompatibleClient(base_url="https://api.example.com/v1", api_key="key")

        self.assertEqual(client.extract_text({"output_text": "hello"}), "hello")

    def test_build_image_to_image_json_payload_for_url_images(self):
        client = OpenAICompatibleClient(base_url="https://api.example.com/v1", api_key="key")
        task = {
            "endpoint": "/images/generations",
            "model": "agnes-image-2.1-flash",
            "input_mode": "json_url",
            "payload": {
                "size": "1024x768",
                "extra_body": {"response_format": "url"},
            },
        }

        payload = client.build_image_to_image_json_payload(
            task,
            "make it rainy",
            ["https://example.com/input-image.png"],
        )

        self.assertEqual(
            payload,
            {
                "model": "agnes-image-2.1-flash",
                "prompt": "make it rainy",
                "size": "1024x768",
                "extra_body": {
                    "response_format": "url",
                    "image": ["https://example.com/input-image.png"],
                },
            },
        )

    def test_build_text_to_video_payload_omits_images_when_not_provided(self):
        client = OpenAICompatibleClient(base_url="https://api.example.com/v1", api_key="key")
        task = {
            "model": "agnes-video-v2.0",
            "payload": {
                "num_frames": 121,
                "frame_rate": 24,
            },
        }

        payload = client.build_text_to_video_payload(task, "make a video")

        self.assertEqual(
            payload,
            {
                "model": "agnes-video-v2.0",
                "prompt": "make a video",
                "num_frames": 121,
                "frame_rate": 24,
            },
        )

    def test_build_text_to_video_payload_includes_multiple_reference_images(self):
        client = OpenAICompatibleClient(base_url="https://api.example.com/v1", api_key="key")
        task = {
            "model": "agnes-video-v2.0",
            "payload": {
                "num_frames": 121,
                "frame_rate": 24,
            },
        }

        payload = client.build_text_to_video_payload(
            task,
            "animate this",
            ["data:image/png;base64,abc", "data:image/png;base64,def"],
        )

        self.assertEqual(
            payload,
            {
                "model": "agnes-video-v2.0",
                "prompt": "animate this",
                "num_frames": 121,
                "frame_rate": 24,
                "extra_body": {
                    "image": ["data:image/png;base64,abc", "data:image/png;base64,def"],
                },
            },
        )

    def test_run_text_to_video_polls_default_status_endpoint_for_queued_task(self):
        class RecordingClient(OpenAICompatibleClient):
            def __init__(self):
                super().__init__(base_url="https://api.example.com/v1", api_key="key")
                self.calls = []

            def json_request(self, endpoint, payload, method="POST"):
                self.calls.append((endpoint, payload, method))
                if len(self.calls) == 1:
                    return {"id": "task_123", "status": "queued"}
                return {"id": "task_123", "status": "completed", "data": [{"url": "https://example.com/out.mp4"}]}

        client = RecordingClient()
        response = client.run_text_to_video(
            {
                "endpoint": "/videos",
                "model": "agnes-video-v2.0",
                "poll_interval_seconds": 0,
                "max_wait_seconds": 1,
                "payload": {"num_frames": 121, "frame_rate": 24},
            },
            "animate",
        )

        self.assertEqual(response["status"], "completed")
        self.assertEqual(client.calls[1], ("/videos/task_123", {}, "GET"))

    def test_run_text_to_video_emits_progress_updates(self):
        class RecordingClient(OpenAICompatibleClient):
            def __init__(self):
                super().__init__(base_url="https://api.example.com/v1", api_key="key")
                self.calls = 0

            def json_request(self, endpoint, payload, method="POST"):
                self.calls += 1
                if self.calls == 1:
                    return {"id": "task_123", "status": "queued", "progress": 0}
                if self.calls == 2:
                    return {"id": "task_123", "status": "in_progress", "progress": 42}
                return {"id": "task_123", "status": "completed", "progress": 100, "data": [{"url": "https://example.com/out.mp4"}]}

        events = []
        client = RecordingClient()
        client.run_text_to_video(
            {
                "endpoint": "/videos",
                "model": "agnes-video-v2.0",
                "poll_interval_seconds": 0,
                "max_wait_seconds": 1,
                "payload": {"num_frames": 121, "frame_rate": 24},
            },
            "animate",
            progress_callback=events.append,
        )

        self.assertEqual(
            [(event["status"], event["progress"]) for event in events],
            [("queued", 0), ("in_progress", 42), ("completed", 100)],
        )

    def test_run_text_to_video_retries_transient_poll_errors(self):
        class FlakyClient(OpenAICompatibleClient):
            def __init__(self):
                super().__init__(base_url="https://api.example.com/v1", api_key="key")
                self.calls = 0

            def json_request(self, endpoint, payload, method="POST"):
                self.calls += 1
                if self.calls == 1:
                    return {"id": "task_123", "status": "queued", "progress": 0}
                if self.calls == 2:
                    raise urllib.error.URLError(ConnectionResetError(54, "Connection reset by peer"))
                return {"id": "task_123", "status": "completed", "progress": 100, "data": [{"url": "https://example.com/out.mp4"}]}

        events = []
        client = FlakyClient()
        response = client.run_text_to_video(
            {
                "endpoint": "/videos",
                "model": "agnes-video-v2.0",
                "poll_interval_seconds": 0,
                "max_wait_seconds": 1,
                "max_poll_errors": 2,
                "payload": {"num_frames": 121, "frame_rate": 24},
            },
            "animate",
            progress_callback=events.append,
        )

        self.assertEqual(response["status"], "completed")
        self.assertEqual(events[1]["status"], "poll_error")
        self.assertEqual(events[1]["attempt"], 1)

    def test_run_text_to_video_timeout_includes_last_response(self):
        class SlowClient(OpenAICompatibleClient):
            def __init__(self):
                super().__init__(base_url="https://api.example.com/v1", api_key="key")
                self.calls = 0

            def json_request(self, endpoint, payload, method="POST"):
                self.calls += 1
                return {"id": "task_123", "status": "queued", "progress": 0}

        client = SlowClient()
        with self.assertRaises(VideoTimeoutError) as caught:
            client.run_text_to_video(
                {
                    "endpoint": "/videos",
                    "model": "agnes-video-v2.0",
                    "poll_interval_seconds": 0,
                    "max_wait_seconds": 0,
                    "payload": {"num_frames": 121, "frame_rate": 24},
                },
                "animate",
            )

        self.assertEqual(caught.exception.job_id, "task_123")
        self.assertEqual(caught.exception.last_response["status"], "queued")

    def test_get_video_status_uses_configured_status_endpoint(self):
        class RecordingClient(OpenAICompatibleClient):
            def __init__(self):
                super().__init__(base_url="https://api.example.com/v1", api_key="key")
                self.calls = []

            def json_request(self, endpoint, payload, method="POST"):
                self.calls.append((endpoint, payload, method))
                return {"id": "task_123", "status": "completed"}

        client = RecordingClient()
        response = client.get_video_status(
            {"status_endpoint": "/videos/{id}"},
            "task_123",
        )

        self.assertEqual(response["status"], "completed")
        self.assertEqual(client.calls[0], ("/videos/task_123", {}, "GET"))

    def test_format_video_progress_with_percent(self):
        self.assertEqual(
            format_video_progress({"id": "task_123", "status": "in_progress", "progress": 42}, 10),
            "Video task task_123 | status=in_progress | progress=42% | waited=10s",
        )

    def test_format_video_progress_without_percent(self):
        self.assertEqual(
            format_video_progress({"id": "task_123", "status": "queued"}, 5),
            "Video task task_123 | status=queued | waited=5s",
        )

    def test_format_video_progress_poll_error(self):
        self.assertEqual(
            format_video_progress(
                {"id": "task_123", "status": "poll_error", "attempt": 1, "error": "reset"},
                15,
            ),
            "Video task task_123 | status=poll_error | attempt=1 | error=reset | waited=15s",
        )


class MediaTests(unittest.TestCase):
    def test_resolve_input_path_reads_named_file_from_input_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            input_dir = Path(tmp) / "input"
            input_dir.mkdir()
            image_path = input_dir / "scene.png"
            image_path.write_bytes(b"png-bytes")

            resolved = _resolve_input_path(input_dir, "scene.png")

            self.assertEqual(resolved, image_path)

    def test_file_to_data_url_encodes_local_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "scene.png"
            image_path.write_bytes(b"png-bytes")

            data_url = file_to_data_url(image_path)

            self.assertEqual(data_url, "data:image/png;base64,cG5nLWJ5dGVz")

    def test_save_media_from_b64_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = base64.b64encode(b"image-bytes").decode("ascii")
            response = {"data": [{"b64_json": payload}]}

            saved = save_media_from_response(response, Path(tmp), "sample", ".png")

            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_bytes(), b"image-bytes")

    def test_save_media_from_nested_base64_json_string(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = base64.b64encode(b"video-bytes").decode("ascii")
            response = {"output": [{"content": [{"type": "video", "b64_json": payload}]}]}

            saved = save_media_from_response(response, Path(tmp), "clip", ".mp4")

            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_bytes(), b"video-bytes")

    def test_save_media_detects_additional_video_url_keys(self):
        self.assertEqual(
            _media_url({"download_url": "https://example.com/video.mp4"}),
            "https://example.com/video.mp4",
        )


if __name__ == "__main__":
    unittest.main()
