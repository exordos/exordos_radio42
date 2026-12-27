"""Radio42 integration with an operator-configured ComfyUI service."""

import array
import collections
import json
import math
import pathlib
import random
import re
import secrets
import subprocess
import time
import urllib.parse
import urllib.request
import uuid


ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = ROOT / "library"
COMFY = None


def comfy_url(value):
    if value == "disabled":
        return None
    url = urllib.parse.urlsplit(value)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or any(c.isspace() for c in value)
        or url.port == 0
    ):
        raise ValueError(
            "Expected ComfyUI base URL without credentials, query or fragment"
        )
    return value.rstrip("/") + "/"


SONGS = {
    s["id"]: dict(s, text=(LIB / (s["id"] + ".txt")).read_text().strip())
    for s in json.loads((LIB / "catalog.json").read_text())
}
GENRES = {
    "synth": (
        "Синтвейв",
        "Retro cinematic synthwave pop, night drive. Pulsing analog octave bass, sparkling arpeggiators, lush synth pads, gated snare, strong soaring chorus. 110 BPM.",
    ),
    "lofi": (
        "Лоу-фай",
        "Mellow lo-fi soul. Warm Wurlitzer chords, gently detuned guitar, dusty boom bap, soft swinging rim clicks, deep rounded bass, intimate singing. 82 BPM.",
    ),
    "jazz": (
        "Джаз",
        "Acoustic small-club vocal jazz, velvety expressive phrasing. Swinging upright bass, piano, brush drums, short muted trumpet responses, smoky chords. 104 BPM.",
    ),
    "house": (
        "Хаус",
        "Melodic vocal deep house. Bouncy syncopated bass, crisp 4-on-the-floor dance beat, soulful piano stabs, infectious vocal hook, sidechained pads. 124 BPM.",
    ),
    "rock": (
        "Рок",
        "Energetic alternative rock. Expressive rough-edged singing, overdriven electric guitar riffs, punchy live drums, dynamic bass, powerful chorus with wide guitars. 127 BPM.",
    ),
    "ambient": (
        "Эмбиент",
        "Ethereal ambient dream pop ballad. Clear delicate singing over slow evolving glass harmonics, felt piano, cello swells, vast reverb and sparse pulses. 76 BPM.",
    ),
}
# All of these recipes use the same rock station, cover, cache and history.
ROCK = {
    "duet": (
        "Альт-метал",
        98,
        128,
        "Alternative metal duet, syncopated drop-tuned riffs, electronic textures and a halftime breakdown.",
        "Two distinct singers: gritty rhythmic male rap in verses and powerful melodic female belting in choruses, trading lines in the bridge",
    ),
    "hard": (
        "Хард-рок",
        110,
        148,
        "Hard rock, crunchy tube amps, swinging live drums, propulsive bass, bluesy lead guitar solo.",
        None,
    ),
    "alt": (
        "Альт-рок",
        102,
        141,
        "Alternative rock, clean picked guitar in intimate verses, sweeping overdriven choruses, melodic bass.",
        None,
    ),
    "nu": (
        "Ню-метал",
        85,
        115,
        "Nu metal, percussive seven-string riffs, thick bass groove, turntable accents, abrupt stops.",
        "A low rhythmic spoken lead with a contrasting second singer on soaring choruses",
    ),
    "grunge": (
        "Пост-гранж",
        80,
        106,
        "Post-grunge, dark clean chords building to gritty distorted guitars, loose heavy drums, huge melodic refrain.",
        None,
    ),
    "industrial": (
        "Индастриал",
        115,
        147,
        "Industrial rock, pulsing synth bass, metallic percussion, angular distorted guitars, glitchy breakdown.",
        None,
    ),
    "punk": (
        "Панк-рок",
        148,
        178,
        "Melodic punk rock, quick downstrokes, snare-driven live band, call-and-response gang vocals.",
        None,
    ),
}
ROCK_TEXTS = {k for k, s in SONGS.items() if s.get("collection") == "rock"}
CLASSICS = set(SONGS) - ROCK_TEXTS


def rock_details(seed, style=None):
    rng = random.Random(seed ^ 0x4267)
    key = style or rng.choice(tuple(ROCK))
    _, lo, hi, description, singers = ROCK[key]
    bpm = rng.randint(lo, hi)
    return key, bpm, f"{description} {bpm} BPM.", singers or rng.choice(VOICES)


def credit_args(song):
    s = SONGS[song]
    if not s.get("license"):
        return []
    fields = {
        "title": s["title"],
        "artist": "Радио 42 · ACE Music",
        "lyricist": s["author"],
        "copyright": s["rights"] + " " + s["license"],
        "comment": f"Текст — {s['artist']}, {s['title']} ({s['album']}, {s['year']}). "
        f"Авторы — {s['author']}. {s['url']} • {s['source']} • {s['license']} "
        "Новая музыка и вокал — ACE Music. Возможны повторы и изменения текста.",
    }
    return [arg for k, v in fields.items() for arg in ("-metadata", k + "=" + v)]


def song_sections(blocks, duration):
    # Keep the published word order. Mark returning stanzas as choruses.
    def norm(b):
        return re.sub(r"[^а-яa-z0-9]", "", b.lower().replace("ё", "е"))

    counts = collections.Counter(map(norm, blocks))
    hook = max(
        range(len(blocks)),
        key=lambda i: (
            counts[norm(blocks[i])],
            2 <= len(blocks[i].splitlines()) <= 6,
            i,
        ),
    )
    refrain = blocks[hook]
    out = ["[Intro]"]
    middle = len(blocks) // 2
    for i, block in enumerate(blocks):
        if i == middle:
            out.append("[Instrumental Break]")
        label = "Chorus" if norm(block) == norm(refrain) else "Verse"
        out.append(f"[{label}]\n" + block)
    # Longer targets get reprises and solos, never a clipped text.
    lines = sum(b.count("\n") for b in out)
    for i in range(6):
        if lines >= round((duration - 30) / 5) - 3:
            break
        replacement = blocks[i % len(blocks)]
        extra = ["[Instrumental Break]"]
        if replacement != refrain:
            extra.append("[Bridge]\n" + replacement)
        extra.append("[Chorus]\n" + refrain)
        if len("\n\n".join(out + extra)) > 3120:
            break
        out.extend(extra)
        lines += sum(b.count("\n") for b in extra)
    return "\n\n".join(out + ["[Outro]"])


VOICES = [
    "warm female mezzo-soprano",
    "expressive male baritone",
    "clear female alto",
    "gentle male tenor",
]
TEXTURES = [
    "A stripped-down first verse builds to a lush finale.",
    "A short instrumental motif returns between phrases.",
    "An intimate solo lead opens up into soft backing harmonies.",
    "A clear rhythmic opening and a resolved, quiet ending.",
]


def api(path, body=None, raw=False):
    req = urllib.request.Request(
        COMFY + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=40 if raw else 12) as res:
        return res.read() if raw else json.load(res)


MIN_SECONDS = 180
MAX_SECONDS = 420


def target_seconds(seed):
    return random.Random(seed).randint(MIN_SECONDS, MAX_SECONDS)


class TooShort(ValueError):
    """The model reached end-of-song before the radio minimum."""


def arrange(blocks, duration):
    # Keep each line from the source. Build a full song by repeating whole sections.
    verses, chorus = blocks[:-1] or blocks, blocks[-1]
    result = ["[Intro]"]

    def add(kind, words):
        result.append("[" + kind + "]\n" + words)

    def refrain():
        add("Chorus", chorus)

    total = sum(len(b.splitlines()) for b in blocks)
    if total <= 16:
        for i, b in enumerate(verses):
            add("Verse", b)
            if i == 0 or i == len(verses) - 1:
                refrain()
        result.append("[Instrumental Break]")
        for b in verses:
            add("Verse", b)
        refrain()
        if total <= 12:
            result.append("[Instrumental Break]")
            add("Bridge", verses[0])
        refrain()
    elif total <= 32:
        for i, b in enumerate(verses):
            add("Verse", b)
            if i == len(verses) // 2 - 1:
                refrain()
                result.append("[Instrumental Break]")
        refrain()
        result.append("[Instrumental Break]")
        if total <= 24:
            add("Bridge", verses[0])
        refrain()
    else:
        for i, b in enumerate(verses):
            if i == len(verses) // 2:
                result.append("[Instrumental Break]")
            add("Verse", b)
        refrain()
    # For long songs spread out instrumental interludes and bring back whole stanzas.
    # The final chorus is always followed by the instrumental outro.
    result.pop()
    initial = sum(b.count("\n") for b in result) + len(chorus.splitlines())
    wanted = round((duration - 30) / 4.7)
    for i in range(8):
        if initial >= wanted - 3:
            break
        variant = verses[(i + 1) % len(verses)]
        parts = [
            "[Instrumental Break]",
            ("[Verse]" if i % 2 == 0 else "[Bridge]") + "\n" + variant,
            "[Chorus]\n" + chorus,
        ]
        if len("\n\n".join(result + parts + [chorus])) > 3150:
            break
        if i % 2 == 0:
            split = next(
                j
                for j, part in enumerate(result)
                if part.startswith("[Chorus]")
                or part.startswith("[Instrumental Break]")
            )
            result[split + 1 : split + 1] = parts
        else:
            result.extend(parts)
        initial += len(variant.splitlines()) + len(chorus.splitlines())
    if result[-1].startswith("[Chorus]"):
        result.append("[Instrumental Break]")
    refrain()
    result.append("[Outro]")
    return "\n\n".join(result)


def plan(genre, song, seed, style=None):
    s = SONGS[song]
    blocks = []
    for stanza in s["text"].split("\n\n"):
        lines = stanza.splitlines()
        step = 4 if len(lines) > 6 else len(lines)
        blocks.extend(
            "\n".join(lines[i : i + step]) for i in range(0, len(lines), step)
        )
    duration = target_seconds(seed)
    lyrics = (
        song_sections(blocks, duration)
        if song in ROCK_TEXTS
        else arrange(blocks, duration)
    )
    rng = random.Random(seed)
    desc = GENRES[genre][1]
    vocal = rng.choice(VOICES)
    if genre == "rock":
        _, _, desc, vocal = rock_details(seed, style)
    cap = (
        f"{desc} Original full-length song, {duration // 60} minutes {duration % 60} seconds, "
        f"{vocal}. Sing in Russian with clear pronunciation. "
        "Open with a four-bar instrumental theme before vocals. Sing all sections in order. Expressive instrumental breaks, "
        f"returning choruses. {rng.choice(TEXTURES)} Finish the last sung phrase well before the end. Eight-bar instrumental outro bringing back the opening motif, final resolving chord with a long natural decay. Clean stereo."
    )
    if len(lyrics) + len(cap) + 20 > 4096:
        raise ValueError("Song markup exceeds the context limit")
    g = json.loads((ROOT / "app/music.json").read_text())
    g["2"]["inputs"].update(caption=cap, lyrics=lyrics, duration=duration, seed=seed)
    g["5"]["inputs"]["seed"] = seed
    # The server stores only a temporary preview, never a new file in the user's music outputs.
    g["7"] = {"class_type": "PreviewAudio", "inputs": {"audio": ["6", 0]}}
    return g


def encode(track, out, song=None):
    opts = ["ffmpeg", "-nostdin", "-v", "error", "-i", "pipe:0", "-map_metadata", "-1"]
    # Measure actual audio. ACE can produce a shorter file than requested.
    mono = subprocess.run(
        opts + ["-ar", "4000", "-ac", "1", "-f", "s16le", "pipe:1"],
        input=track,
        stdout=subprocess.PIPE,
        check=True,
        timeout=45,
    ).stdout
    samples = array.array("h", mono)
    if not samples or max(samples) < 150:
        raise TooShort("Empty recording")
    # Remove dead air only at the two edges. Keep quiet tails and breath before the downbeat.
    gate = max(12, max(samples) * 0.0015)
    first = next(i for i, v in enumerate(samples) if abs(v) > gate)
    last = next(i for i, v in enumerate(reversed(samples)) if abs(v) > gate)
    begin = max(0, first / 4000 - 0.15)
    end = len(samples) / 4000 - max(0, last / 4000 - 0.45)
    # Reserve room for MP3 encoder delay at the upper bound.
    end = min(end, begin + MAX_SECONDS - 0.09)
    seconds = end - begin
    if seconds < MIN_SECONDS:
        raise TooShort(f"Recording lasts {seconds:.2f}s (minimum {MIN_SECONDS}s)")
    filters = (
        f"atrim=start={begin}:end={end},asetpts=PTS-STARTPTS,"
        "loudnorm=I=-16:LRA=10:TP=-2.0,"
        f"afade=t=in:st=0:d=1.8:curve=qsin,afade=t=out:st={seconds - 7.5:.4f}:d=7.5:curve=qsin"
    )
    tags = credit_args(song) if song else []
    mp3 = subprocess.run(
        opts
        + tags
        + [
            "-af",
            filters,
            "-ar",
            "48000",
            "-ac",
            "2",
            "-codec:a",
            "libmp3lame",
            "-b:a",
            "224k",
            "-f",
            "mp3",
            "pipe:1",
        ],
        input=track,
        stdout=subprocess.PIPE,
        check=True,
        timeout=70,
    ).stdout
    pcm = subprocess.run(
        opts + ["-ar", "2000", "-ac", "1", "-f", "s16le", "pipe:1"],
        input=mp3,
        stdout=subprocess.PIPE,
        check=True,
        timeout=30,
    ).stdout
    values = array.array("h", pcm)
    if len(values) < 16000 or max(values) < 150:
        raise ValueError("Short or empty recording")
    peaks = []
    for i in range(160):
        window = values[i * len(values) // 160 : (i + 1) * len(values) // 160]
        peaks.append(math.sqrt(sum(x * x for x in window) / len(window)))
    top = max(peaks)
    peaks = [max(3, round(100 * (v / top) ** 0.7)) for v in peaks]
    if not MIN_SECONDS * 2000 <= len(values) <= MAX_SECONDS * 2000:
        raise TooShort(
            f"Duration {len(values) / 2000:.2f}s is outside the allowed range"
        )
    out.write_bytes(mp3)
    return round(len(values) / 2000, 2), peaks


def generate(genre, song, folder, seed=None, report=lambda s: None, style=None):
    if seed is None:
        seed = secrets.randbits(40)
    g = plan(genre, song, seed, style)
    if api("prompt")["exec_info"]["queue_remaining"]:
        raise BlockingIOError("Queue busy")
    start = time.monotonic()
    job = api("prompt", {"prompt": g, "client_id": "radio42-" + secrets.token_hex(8)})[
        "prompt_id"
    ]
    if not isinstance(job, str) or str(uuid.UUID(job)) != job:
        raise ValueError("Invalid ComfyUI job identifier")
    report(job)
    while True:
        time.sleep(2)
        h = api("history/" + job).get(job)
        if h:
            break
        if time.monotonic() - start > 1200:
            raise TimeoutError("No result from ComfyUI")
        if not api("prompt")["exec_info"]["queue_remaining"] and not api(
            "history/" + job
        ).get(job):
            raise RuntimeError("Job removed from queue")
    if h["status"]["status_str"] != "success":
        raise RuntimeError("ComfyUI generation failed")
    ref = h["outputs"]["7"]["audio"][0]
    if ref["type"] != "temp":
        raise RuntimeError("Unexpected output type")
    audio = api(
        "view?"
        + urllib.parse.urlencode(
            {k: ref[k] for k in ("type", "subfolder", "filename")}
        ),
        raw=True,
    )
    uid = job.replace("-", "")
    target = folder / uid
    seconds, peaks = encode(audio, target.with_suffix(".mp3"), song)
    meta = dict(
        id=uid,
        genre=genre,
        song=song,
        seed=seed,
        target=target_seconds(seed),
        seconds=seconds,
        peaks=peaks,
        created=time.time(),
        elapsed=round(time.monotonic() - start, 1),
        job=job,
    )
    if genre == "rock":
        key, bpm, _, _ = rock_details(seed, style)
        meta.update(style=key, bpm=bpm)
    target.with_suffix(".part").write_text(json.dumps(meta))
    target.with_suffix(".part").replace(target.with_suffix(".json"))
    return meta
