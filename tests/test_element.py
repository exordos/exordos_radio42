import configparser
import hashlib
import json
import pathlib
import subprocess
import unittest

import jinja2
import yaml


ROOT = pathlib.Path(__file__).resolve().parents[1]
ELEMENT = ROOT / "exordos"


class ElementTests(unittest.TestCase):
    def setUp(self):
        config = yaml.safe_load((ELEMENT / "exordos.yaml").read_text())["build"]
        self.deps = config["deps"]
        (element,) = config["elements"]
        (self.image,) = element["images"]
        template = jinja2.Template(
            (ELEMENT / element["manifest"]).read_text(),
            undefined=jinja2.StrictUndefined,
        )
        self.manifest = yaml.safe_load(
            template.render(
                version="0.0.1", images={self.image["name"]: "image.raw.zst"}
            )
        )
        self.resources = self.manifest["resources"]

    def test_build_inputs(self):
        self.assertEqual(self.manifest["name"], "Radio42")
        self.assertEqual(self.manifest["version"], "0.0.1")
        self.assertEqual(self.image["profile"], "exordos_base")
        self.assertEqual(self.image["format"], "zst")
        files = {d["dst"]: (ELEMENT / d["path"]["src"]).resolve() for d in self.deps}
        for name in ("app", "public", "library", "seed"):
            self.assertEqual(files["/opt/radio42/" + name], ROOT / name)
        self.assertEqual(
            files["/opt/radio42/radio42.service"], ELEMENT / "systemd/radio42.service"
        )
        self.assertEqual(
            files["/opt/radio42/bootstrap.sh"], ELEMENT / "images/bootstrap.sh"
        )
        self.assertEqual(len(files), 6)
        for script in (
            ELEMENT / self.image["script"],
            files["/opt/radio42/bootstrap.sh"],
        ):
            subprocess.run(["bash", "-n", script], check=True)

    def test_address_resolves_via_variable_before_interpolation(self):
        node = self.resources["$core.compute.nodes"]["radio42"]
        root, data = node["disk_spec"]["disks"]
        self.assertEqual(root["image"], "image.raw.zst")
        self.assertEqual(str(root["size"]) + "G", self.image["override"]["disk_size"])
        self.assertEqual(data, {"label": "data", "size": 20})
        values = self.resources["$core.vs.values"]
        self.assertEqual(
            values["radio42_address"]["value"],
            "$core.compute.nodes.$radio42:default_network:ipv4",
        )
        self.assertEqual(
            values["radio42_endpoint"]["value"],
            'f"https://{$core.vs.variables.$radio42_address:value}:18420"',
        )
        self.assertEqual(values["radio42_comfy_url"]["value"], "disabled")
        for key in ("endpoint", "comfy_url", "iam_host"):
            self.assertEqual(
                self.manifest["exports"][key]["link"],
                "$core.vs.variables.$radio42_" + key,
            )

    def test_service_configuration(self):
        secret = self.resources["$core.secret.passwords"]["radio42_oidc_secret"]
        self.assertEqual(secret["method"], "AUTO_HEX")
        self.assertGreaterEqual(secret["default_length"], 32)
        self.assertNotIn("value", secret)
        self.assertEqual(
            set(self.manifest["exports"]), {"endpoint", "comfy_url", "iam_host"}
        )
        provider = self.resources["$core.iam.idp"]["radio42_idp"]
        client = self.resources["$core.iam.clients"]["radio42_oidc"]
        self.assertTrue(provider["nonce_required"])
        self.assertEqual(client["client_id"], "radio42-oidc")
        self.assertEqual(
            client["secret"], "$core.secret.passwords.$radio42_oidc_secret:value"
        )
        self.assertEqual(provider["iam_client"], "$core.iam.clients.$radio42_oidc:uuid")
        self.assertEqual(
            provider["callback"]["callback"],
            'f"{$core.vs.variables.$radio42_endpoint:value}/auth/callback"',
        )
        unit = configparser.ConfigParser(strict=False)
        unit.read(ELEMENT / "systemd/radio42.service")
        service = unit["Service"]
        self.assertEqual(service["User"], "radio42")
        self.assertEqual(service["ProtectSystem"], "strict")
        self.assertEqual(service["ReadWritePaths"], "/var/lib/radio42")
        self.assertEqual(
            unit["Unit"]["ConditionPathIsMountPoint"], service["ReadWritePaths"]
        )
        self.assertIn("-m app.radio", service["ExecStart"])
        configs = self.resources["$core.config.configs"]
        for key, source in (
            ("address", "$core.vs.variables.$radio42_address:value"),
            ("secret", "$core.secret.passwords.$radio42_oidc_secret:value"),
            ("iam-host", "$core.vs.variables.$radio42_iam_host:value"),
            ("client", "$core.iam.clients.$radio42_oidc:uuid"),
            ("provider", "$core.iam.idp.$radio42_idp:uuid"),
            ("comfy-url", "$core.vs.variables.$radio42_comfy_url:value"),
        ):
            cfg = configs["radio42_" + key.replace("-", "_")]
            self.assertEqual(cfg["body"], {"kind": "text", "content": source})
            self.assertEqual(cfg["target"]["node"], "$core.compute.nodes.$radio42:uuid")
            self.assertEqual(cfg["path"], "/etc/radio42/" + key)
            self.assertEqual(
                (cfg["owner"], cfg["group"], cfg["mode"]),
                ("root", service["Group"], "0640"),
            )

    def test_packaged_catalog_and_files(self):
        for entry in json.loads((ROOT / "library/catalog.json").read_text()):
            self.assertTrue(
                (ROOT / "library" / (entry["id"] + ".txt")).read_text().strip()
            )
        files = list((ROOT / "seed").glob("*.mp3"))
        self.assertEqual(len(files), 3)
        for audio in files:
            meta = json.loads(audio.with_suffix(".json").read_text())
            self.assertEqual(meta["id"], audio.stem)
            self.assertEqual(
                audio.stem, hashlib.sha256(audio.read_bytes()).hexdigest()[:32]
            )
            self.assertFalse({"job", "elapsed", "seed"}.intersection(meta))
            seconds = subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=nw=1:nk=1",
                    audio,
                ],
                text=True,
            )
            self.assertAlmostEqual(float(seconds), meta["seconds"], delta=0.1)
