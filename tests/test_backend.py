import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock
import urllib.request

from app import radio
from app import studio


class BackendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = pathlib.Path(tmp.name)
        self.addCleanup(setattr, studio, "COMFY", studio.COMFY)

    def test_configured_backend_uses_its_base_path(self):
        with mock.patch.dict(
            "os.environ", {"RADIO42_COMFY_URL": "https://example.org/studio"}
        ):
            with radio.make_server(self.data, 0) as server:
                self.assertIsNone(server.radio.online)
                result = io.BytesIO(json.dumps(["model"]).encode())
                with mock.patch.object(
                    urllib.request, "urlopen", return_value=result
                ) as fetch:
                    self.assertEqual(studio.api("models/checkpoints"), ["model"])
                self.assertEqual(
                    fetch.call_args.args[0].full_url,
                    "https://example.org/studio/models/checkpoints",
                )

    def test_busy_backend_does_not_submit(self):
        with mock.patch.object(
            studio, "api", return_value={"exec_info": {"queue_remaining": 1}}
        ) as api:
            with self.assertRaises(BlockingIOError):
                studio.generate("rock", "998", self.data)
            api.assert_called_once_with("prompt")

    def test_invalid_job_id_is_rejected_before_fetching_audio(self):
        replies = [{"exec_info": {"queue_remaining": 0}}, {"prompt_id": "../invalid"}]
        with mock.patch.object(studio, "api", side_effect=replies) as api:
            with self.assertRaises(ValueError):
                studio.generate("rock", "998", self.data)
            self.assertEqual(api.call_count, 2)
        self.assertEqual(list(self.data.iterdir()), [])
