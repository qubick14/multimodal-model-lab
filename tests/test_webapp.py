import unittest

from multimodal_tester.webapp import (
    JobStore,
    apply_model_params,
    default_model_registry,
    masked_settings,
    normalize_registry,
    updated_config,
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


if __name__ == "__main__":
    unittest.main()
