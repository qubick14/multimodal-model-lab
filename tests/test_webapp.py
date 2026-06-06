import unittest
import tempfile
from pathlib import Path

from multimodal_tester.webapp import (
    GenerationRecordStore,
    JobStore,
    PresetStore,
    WorkflowStore,
    apply_model_params,
    default_model_registry,
    masked_settings,
    normalize_registry,
    updated_config,
    delete_named_file,
)


class WebAppConfigTests(unittest.TestCase):
    def test_default_registry_contains_agnes_models(self):
        registry = default_model_registry()
        ids = {model["id"] for model in registry["models"]}

        self.assertIn("agnes-image", ids)
        self.assertIn("agnes-video", ids)
        self.assertTrue(all(model.get("category") for model in registry["models"]))
        self.assertTrue(all(model.get("provider") for model in registry["models"]))

    def test_normalize_registry_adds_missing_provider_and_category(self):
        registry = normalize_registry({"models": [{"id": "m1", "name": "M1", "capability": "text"}]})

        self.assertEqual(registry["models"][0]["provider"], "Default")
        self.assertEqual(registry["models"][0]["category"], "Text")

    def test_apply_model_params_writes_payload_and_extra_body(self):
        model = {
            "task": {
                "endpoint": "/videos",
                "model": "agnes-video-v2.0",
                "payload": {"num_frames": 121},
            },
            "parameters": [
                {"name": "frame_rate", "type": "number", "target": "payload"},
                {"name": "mode", "type": "string", "target": "extra_body"},
                {"name": "seed", "type": "integer", "target": "payload"},
            ],
        }

        task = apply_model_params(
            model,
            {"frame_rate": "24", "mode": "keyframes", "seed": "42"},
        )

        self.assertEqual(task["payload"]["frame_rate"], 24.0)
        self.assertEqual(task["payload"]["seed"], 42)
        self.assertEqual(task["payload"]["extra_body"]["mode"], "keyframes")

    def test_masked_settings_hides_api_key(self):
        settings = masked_settings({"provider": "Agnes", "base_url": "https://api.example.com/v1", "api_key": "secret"})

        self.assertEqual(settings["provider"], "Agnes")
        self.assertEqual(settings["api_key"], "")
        self.assertTrue(settings["has_api_key"])

    def test_updated_config_keeps_existing_key_when_blank(self):
        config = updated_config(
            {"api_key": "old", "base_url": "https://old.example.com/v1"},
            {"api_key": "", "base_url": "https://new.example.com/v1", "provider": "Agnes"},
        )

        self.assertEqual(config["api_key"], "old")
        self.assertEqual(config["base_url"], "https://new.example.com/v1")
        self.assertEqual(config["provider"], "Agnes")


class JobStoreTests(unittest.TestCase):
    def test_job_store_tracks_progress_and_result(self):
        store = JobStore()
        job_id = store.create("agnes-video", "video")

        store.update(job_id, status="running", progress={"status": "queued", "progress": 0})
        store.update(job_id, status="completed", result={"files": ["outputs/video.mp4"]})

        job = store.get(job_id)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["progress"]["progress"], 0)
        self.assertEqual(job["result"]["files"], ["outputs/video.mp4"])

    def test_job_store_persists_jobs_to_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.json"
            store = JobStore(path)
            job_id = store.create("agnes-video", "video")
            store.update(job_id, status="completed", result={"files": ["outputs/video.mp4"]})

            restored = JobStore(path)

            self.assertEqual(restored.get(job_id)["status"], "completed")


class GenerationRecordStoreTests(unittest.TestCase):
    def test_record_store_persists_generation_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generation_records.json"
            store = GenerationRecordStore(path)

            record = store.add(
                {
                    "job_id": "job-1",
                    "model_id": "agnes-image",
                    "prompt": "make an image",
                    "params": {"size": "1024x768"},
                    "inputs": ["input/a.png"],
                    "result": {"media": ["outputs/a.png"]},
                }
            )
            restored = GenerationRecordStore(path)

            self.assertEqual(restored.list()[0]["id"], record["id"])
            self.assertEqual(restored.get(record["id"])["prompt"], "make an image")


class PresetStoreTests(unittest.TestCase):
    def test_preset_store_saves_and_deletes_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "presets.json"
            store = PresetStore(path)

            preset = store.save(
                {
                    "name": "Fast Video",
                    "model_id": "agnes-video",
                    "prompt": "animate",
                    "params": {"num_frames": "121"},
                }
            )
            store.delete(preset["id"])

            self.assertEqual(store.list(), [])


class WorkflowStoreTests(unittest.TestCase):
    def test_workflow_store_saves_steps_and_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workflows.json"
            store = WorkflowStore(path)

            workflow = store.save(
                {
                    "name": "Image to Video",
                    "adapter": "openai-compatible",
                    "steps": [
                        {
                            "model_id": "agnes-image-edit",
                            "prompt": "enhance image",
                            "params": {"size": "1024x768"},
                        },
                        {
                            "model_id": "agnes-video",
                            "prompt": "animate image",
                            "params": {"num_frames": "121"},
                        },
                    ],
                }
            )
            restored = WorkflowStore(path)

            self.assertEqual(restored.get(workflow["id"])["steps"][1]["model_id"], "agnes-video")
            self.assertEqual(restored.get(workflow["id"])["adapter"], "openai-compatible")

    def test_workflow_store_deletes_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workflows.json"
            store = WorkflowStore(path)
            workflow = store.save({"name": "Delete me", "steps": []})

            store.delete(workflow["id"])

            self.assertEqual(store.list(), [])


class FileAssetTests(unittest.TestCase):
    def test_delete_named_file_only_removes_allowed_child_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "input"
            directory.mkdir()
            path = directory / "image.png"
            path.write_bytes(b"image")

            delete_named_file(directory, "image.png")

            self.assertFalse(path.exists())

    def test_delete_named_file_rejects_path_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "input"
            directory.mkdir()

            with self.assertRaises(ValueError):
                delete_named_file(directory, "../secret.txt")


if __name__ == "__main__":
    unittest.main()
