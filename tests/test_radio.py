import json
import pathlib
import subprocess
import tempfile
import unittest

from app import radio
from app import studio


class RadioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r = radio.Radio(pathlib.Path(tmp.name))
        self.start = next(
            i for i, t in self.r.tracks.items() if t["song"] in studio.ROCK_TEXTS
        )
        self.r.prefs["heard"].update({i: 1 for i in self.r.tracks})

    def send(self, **args):
        with self.r.lock:
            self.r.update(args)

    def pulse(self, i, live=True):
        self.send(action="pulse", tab="0123456789ab", id=i, live=live)

    def test_order_is_owned_and_cancel_requires_owner(self):
        with self.r.lock:
            self.r.update(dict(action="order", song="998", genre="rock"), "alice")
            self.assertNotIn("owner", self.r.snapshot(uid="bob")["manual"])
            self.assertEqual(self.r.choose()["owner"], "alice")
            with self.assertRaises(ValueError):
                self.r.update(dict(action="cancel"), "bob")
            self.r.update(dict(action="cancel"), "alice")
            self.assertIsNone(self.r.manual)

    def test_old_non_rock_recordings_stay_on_disk(self):
        track = "e" * 32
        audio = self.r.cache / (track + ".mp3")
        audio.touch()
        audio.with_suffix(".json").write_text(
            json.dumps(dict(self.r.tracks[self.start], id=track, genre="jazz"))
        )
        new = radio.Radio(self.r.data)
        self.assertNotIn(track, new.tracks)
        self.assertTrue(audio.exists())
        with self.assertRaises(ValueError):
            self.send(action="order", genre="jazz", song="998")

    def test_idle(self):
        self.assertIsNone(self.r.choose())
        self.pulse(self.start, False)
        self.assertIsNone(self.r.choose())
        self.pulse(self.start)
        self.assertEqual(self.r.choose()["genre"], "rock")
        self.pulse(None)
        self.assertIsNone(self.r.choose())

    def test_queue_limit(self):
        self.pulse(self.start)
        for k in ("temp", "temp2"):
            self.r.tracks[k] = dict(self.r.tracks[self.start], id=k)
        self.assertIsNone(self.r.choose())

    def test_request(self):
        self.pulse(self.start)
        self.send(action="order", song="998", genre="rock")
        self.assertTrue(self.r.choose()["manual"])
        self.assertEqual(self.r.choose()["song"], "998")
        chosen = self.r.choose()
        self.assertEqual(
            chosen["target"],
            studio.plan("rock", "998", chosen["seed"])["2"]["inputs"]["duration"],
        )
        with self.assertRaises(RuntimeError):
            self.send(action="order", song="685", genre="rock")
        with self.assertRaises(ValueError):
            self.send(action="order", song="../bad", genre="rock")

    def test_likes(self):
        self.send(action="like", id=self.start)
        self.assertIn(self.start, radio.Radio(self.r.data).library.liked("local"))
        self.send(action="like", id=self.start)
        self.assertNotIn(self.start, radio.Radio(self.r.data).library.liked("local"))

    def test_catalog(self):
        self.assertEqual(len(studio.SONGS), 70)
        self.assertEqual(len(self.r.seed), 3)
        for g in studio.GENRES:
            self.assertGreaterEqual(
                sum(t["genre"] == g for t in self.r.tracks.values()), 1
            )
            for s in studio.SONGS:
                graph = studio.plan(g, s, 151)
                entry = graph["2"]["inputs"]
                self.assertIn("Russian", entry["caption"])
                self.assertLessEqual(len(entry["caption"] + entry["lyrics"]) + 20, 4096)
                self.assertLessEqual(entry["duration"], 420)
                self.assertGreaterEqual(entry["duration"], 180)
                self.assertTrue(entry["lyrics"].startswith("[Intro]"))
                self.assertTrue(entry["lyrics"].endswith("[Outro]"))
                self.assertIn("[Chorus]", entry["lyrics"])
                self.assertIn("[Instrumental Break]", entry["lyrics"])
                for line in studio.SONGS[s]["text"].splitlines():
                    self.assertIn(line, entry["lyrics"])
                self.assertEqual(graph["5"]["inputs"]["seed"], entry["seed"])
                self.assertEqual(graph["7"]["class_type"], "PreviewAudio")

    def test_random_duration(self):
        goals = {studio.target_seconds(k): k for k in range(5000)}
        self.assertEqual(set(goals), set(range(180, 421)))
        for g in studio.GENRES:
            for song in studio.SONGS:
                for duration in (180, 300, 420):
                    entry = studio.plan(g, song, goals[duration])["2"]["inputs"]
                    self.assertEqual(entry["duration"], duration)
                    self.assertLessEqual(
                        len(entry["caption"] + entry["lyrics"]) + 20, 4096
                    )
                    self.assertTrue(entry["lyrics"].endswith("[Outro]"))

    def test_rock_shuffle(self):
        # Model the next 90 successful recordings, including a restart halfway.
        self.r.prefs["rockStyles"] = []
        self.r.prefs["rotation"]["rock"] = []
        ident = next(i for i, t in self.r.tracks.items() if t["genre"] == "rock")
        self.pulse(ident)
        self.r.prefs["heard"].update({i: 1 for i in self.r.tracks})
        styles = []
        songs = []
        for i in range(90):
            job = self.r.choose()
            self.assertIn(job["song"], studio.ROCK_TEXTS)
            self.assertIn(job["style"], studio.ROCK)
            if styles:
                self.assertNotEqual(job["style"], styles[-1])
            styles.append(job["style"])
            songs.append(job["song"])
            t = dict(job, id=f"{i:032x}", created=1 + i)
            self.r.record_choice(t)
            if i == 44:
                self.r.save()
                self.r = radio.Radio(self.r.data)
                self.pulse(ident)
        for i in range(0, 84, 7):
            self.assertEqual(set(styles[i : i + 7]), set(studio.ROCK))
        for i in range(0, 90, 30):
            self.assertEqual(set(songs[i : i + 30]), studio.ROCK_TEXTS)

    def test_rock_credit_and_styles(self):
        self.assertEqual(len(studio.ROCK), 7)
        self.assertEqual(len(studio.ROCK_TEXTS), 30)
        self.assertEqual(len(studio.CLASSICS), 40)
        self.assertEqual(set(studio.GENRES), {"rock"})
        for sid in studio.ROCK_TEXTS:
            song = studio.SONGS[sid]
            self.assertIn(song["rights"], ("CC BY 4.0", "CC BY-NC-SA 4.0"))
            args = " ".join(studio.credit_args(sid))
            for key in ("artist", "author", "license", "url", "source"):
                self.assertIn(song[key], args)
            for style in studio.ROCK:
                g = studio.plan("rock", sid, 0, style=style)["2"]["inputs"]
                self.assertIn(
                    str(studio.rock_details(0, style)[1]) + " BPM", g["caption"]
                )
                self.assertLessEqual(len(g["caption"] + g["lyrics"]) + 20, 4096)
                self.assertNotIn(song["artist"], g["caption"])
        cap = studio.plan("rock", "dg-moonlight", 3, style="duet")["2"]["inputs"][
            "caption"
        ]
        self.assertIn("male rap", cap)
        self.assertIn("female belting", cap)

    def test_legacy_and_manual(self):
        self.send(action="order", song="dg-moonlight", genre="rock")
        self.assertIn(self.r.choose()["style"], studio.ROCK)
        self.assertIsNone(self.r.snapshot(legacy=True)["manual"])
        self.assertTrue(
            all(
                t["song"] in studio.CLASSICS
                for t in self.r.snapshot(legacy=True)["tracks"]
            )
        )
        self.assertEqual(self.r.snapshot()["manual"]["song"], "dg-moonlight")
        self.send(action="cancel")
        for k in range(10):
            self.pulse(self.start)
            self.assertIn(self.r.choose()["song"], studio.ROCK_TEXTS)

    def test_maximum_length(self):
        k = "c" * 32
        (self.r.cache / (k + ".mp3")).touch()
        (self.r.cache / (k + ".json")).write_text(
            json.dumps(dict(self.r.tracks[self.start], id=k, seconds=420.01))
        )
        self.r.load(self.r.cache, False)
        self.assertNotIn(k, self.r.tracks)
        for t in self.r.tracks.values():
            self.assertLessEqual(t["seconds"], 420)

    def test_minimum_length(self):
        for t in self.r.tracks.values():
            self.assertGreaterEqual(t["seconds"], 180)
        k = "b" * 32
        (self.r.cache / (k + ".mp3")).touch()
        (self.r.cache / (k + ".json")).write_text(
            json.dumps(dict(self.r.tracks[self.start], id=k, seconds=179.99))
        )
        self.r.load(self.r.cache, False)
        self.assertNotIn(k, self.r.tracks)

    def test_truncated_render(self):
        target = self.r.cache / "rejected.mp3"
        fragment = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                self.r.files[self.start],
                "-t",
                "5",
                "-f",
                "flac",
                "pipe:1",
            ]
        )
        with self.assertRaises(studio.TooShort):
            studio.encode(fragment, target)
        self.assertFalse(target.exists())

    def test_cache(self):
        for i in range(20):
            k = f"{i:032x}"
            self.r.tracks[k] = dict(self.r.tracks[self.start], id=k, created=i)
            self.r.files[k] = self.r.cache / (k + ".mp3")
            self.r.files[k].touch()
        self.send(action="like", id="0" * 32)
        self.r.library.comment(("alice", "Alice"), f"{1:032x}", "Great!")
        self.r.library.ordered("bob", f"{2:032x}")
        self.r.prune()
        self.assertEqual(len(self.r.tracks), len(self.r.seed) + 8 + 3)
        for i in range(3):
            self.assertIn(f"{i:032x}", self.r.tracks)
        self.assertTrue(self.r.files["0" * 32].exists())
        self.assertTrue(self.r.seed.issubset(self.r.tracks))


if __name__ == "__main__":
    unittest.main()
