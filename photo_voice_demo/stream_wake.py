"""Local streaming keyword detection. Microphone samples stay in memory."""
from collections import deque
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import NamedTemporaryFile
import unicodedata

ROOT = Path("/root/.local/share/photo_voice_demo/kws")
ENGLISH_ROOT = ROOT.parent / "kws-en/model"
MODEL_VERSION = "epoch-12-avg-2-chunk-16-left-64.int8.onnx"
SAMPLE_RATE = 16000
BLOCK_BYTES = 6400
WAKE_KEYWORD = "你好松果"
POINT_KEYWORD = "松果帮我记住这个放在这里"
POINT_SILENCE = .70


def model_files(root=None):
    root = root or ROOT
    return {name: str(root / f"{name}-{MODEL_VERSION}") for name in ("encoder", "decoder", "joiner")}


def english_available():
    return (ROOT / "lib/sherpa_onnx").is_dir() and all(
        Path(path).is_file() for path in (*model_files(ENGLISH_ROOT).values(), ENGLISH_ROOT / "tokens.txt"))


def detector(allow_point=False):
    sys.path.insert(0, str(ROOT / "lib"))
    import sherpa_onnx

    def load(keywords):
        return sherpa_onnx.KeywordSpotter(
            tokens=str(ROOT / "tokens.txt"), **model_files(), keywords_file=str(keywords),
            num_threads=1, max_active_paths=8, keywords_score=3.0, keywords_threshold=0.15)

    keywords = Path(__file__).with_name("pine.txt")
    if allow_point:
        return load(keywords)
    # Keep the existing graph when the experimental long cue is off. Sherpa
    # reads this static word list synchronously at construction.
    with NamedTemporaryFile(mode="w", encoding="utf-8") as wake_only:
        wake_only.writelines(line + "\n" for line in keywords.read_text(encoding="utf-8").splitlines()
                             if line.endswith("@" + WAKE_KEYWORD))
        wake_only.flush()
        return load(wake_only.name)


def mono(data, np):
    # MaixCAM2 hw:0,0 at nominal 16 kHz delivers L,R,0,0 per sample.
    # Verified with a 1 kHz tone. Reading every second word halves the pitch.
    samples = np.frombuffer(data, dtype="<i2").reshape(-1, 4)[:, 0].astype(np.float32)
    samples -= samples.mean()
    return samples / max(8192., float(np.abs(samples).max()))


def uninterrupted(timestamps):
    # Sherpa can stitch tokens across intervening words. Require the eight
    # initials/finals of the four syllables to form one short utterance.
    return (
        len(timestamps) == 8
        and timestamps[-1] - timestamps[0] <= 1.8
        and all(0 <= timestamps[i + 1] - timestamps[i] <= .34 for i in range(7))
    )


def point_timing(timestamps):
    # The wake name can be followed by one short pause. Within the sentence,
    # the decoder must find all 24 initials/finals without stitching clauses.
    return (
        len(timestamps) == 24
        and timestamps[-1] - timestamps[0] <= 4.4
        and all(0 <= end - start <= (.60 if index in (0, 3) else .38)
                for index, (start, end) in enumerate(zip(timestamps, timestamps[1:])))
    )


def exact_point_pronunciation(text):
    # This model emits pinyin. The natural tone of 果 and unstressed 个 varies.
    plain = "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                    if not c.isspace() and not unicodedata.combining(c))
    return plain in ("songguobangwojizhuzhegefangzaizheli", "songguobangwojizhuzheigefangzaizheli")


class PointVerifier:
    def __init__(self, heartbeat):
        self.heartbeat = heartbeat
        self.recognizer = None

    def __call__(self, frames):
        # Only run an unbiased pass for a full keyword candidate. A keyword
        # match alone can omit a preceding negation or hallucinate a last word.
        if self.recognizer is None:
            from sherpa_onnx import OnlineRecognizer

            self.recognizer = OnlineRecognizer.from_transducer(
                tokens=str(ROOT / "tokens.txt"), **model_files(), num_threads=1,
                decoding_method="greedy_search")
        stream = self.recognizer.create_stream()
        for samples in frames:
            stream.accept_waveform(SAMPLE_RATE, samples)
        stream.input_finished()
        while self.recognizer.is_ready(stream):
            self.recognizer.decode_stream(stream)
            self.heartbeat()
        return exact_point_pronunciation(self.recognizer.get_result(stream))


class StreamingWake:
    def __init__(self, spotter, verify):
        self.spotter = spotter
        self.stream = spotter.create_stream()
        self.verify = verify
        # 6.5 seconds of 50 ms microphone blocks, kept only in this worker.
        self.recent = deque(maxlen=130)
        self.sample_count = 0
        self.voice_start = self.voice_end = self.point_deadline = None

    def feed(self, samples):
        center = (self.sample_count + len(samples) / 2) / SAMPLE_RATE
        self.sample_count += len(samples)
        now = self.sample_count / SAMPLE_RATE
        if self.verify is not None:
            self.recent.append((center, samples))
            if float((samples ** 2).mean()) >= .0004:
                if self.voice_end is None or center - self.voice_end >= POINT_SILENCE:
                    self.voice_start = center
                    self.point_deadline = None
                self.voice_end = center

        self.stream.accept_waveform(SAMPLE_RATE, samples)
        while self.spotter.is_ready(self.stream):
            self.spotter.decode_stream(self.stream)
            # The 1.12.39 Python accessors consume the result. Read label and
            # timestamps from one native result, rather than two accessors.
            match = self.spotter.keyword_spotter.get_result(self.stream)
            if match.keyword == WAKE_KEYWORD and uninterrupted(match.timestamps):
                return WAKE_KEYWORD
            if (self.verify is not None and match.keyword == POINT_KEYWORD and point_timing(match.timestamps)
                    and self.voice_end is not None and now - self.voice_end <= .85):
                self.point_deadline = now + 1.4

        if self.point_deadline is not None:
            if now >= self.point_deadline:
                self.point_deadline = None
            elif now - self.voice_end >= POINT_SILENCE:
                self.point_deadline = None
                # Token timestamps reset after silence in Sherpa. Use the
                # sample clock to capture one complete local utterance.
                if self.recent[0][0] <= self.voice_start:
                    clip = [block for time, block in self.recent if time >= self.voice_start - .35]
                    try:
                        if self.verify(clip):
                            return POINT_KEYWORD
                    except (ImportError, RuntimeError, ValueError, TypeError):
                        print("Point wake verification unavailable", flush=True)
        return None


def record(parent_pid, decoder, heartbeat, control=None):
    import numpy as np
    if os.getppid() != parent_pid:
        return None
    mic = subprocess.Popen(["arecord", "-q", "-B", "500000", "-D", "hw:0,0", "-r", "16000",
                            "-c", "2", "-f", "S16_LE", "-t", "raw"], stdout=subprocess.PIPE)
    try:
        pending = bytearray()
        print("Streaming wake ready", flush=True)
        watched = [mic.stdout] if control is None else [mic.stdout, control]
        while os.getppid() == parent_pid:
            available = select.select(watched, [], [], .25)[0]
            if control in available:
                return os.read(control, 4096)[-1:]
            if mic.stdout not in available:
                continue
            data = os.read(mic.stdout.fileno(), BLOCK_BYTES - len(pending))
            if not data:
                return None
            pending.extend(data)
            if len(pending) < BLOCK_BYTES:
                continue
            samples = mono(pending, np)
            pending.clear()
            match = decoder.feed(samples)
            if match:
                print("Point wake matched" if match == POINT_KEYWORD else "Wake matched", flush=True)
                return match
            heartbeat()
    finally:
        mic.terminate()
        try:
            mic.wait(timeout=1)
        except subprocess.TimeoutExpired:
            mic.kill()
            mic.wait()
        mic.stdout.close()
    return None


def listen(parent_pid, heartbeat=lambda: None, checking=lambda active: None, *, allow_point=False):
    spotter = detector(allow_point=allow_point)
    verifier = PointVerifier(heartbeat)

    def verify(frames):
        # Hold the pointing frames locally while the second speech pass runs.
        checking(True)
        matched = False
        try:
            matched = verifier(frames)
            return matched
        finally:
            if not matched:
                checking(False)

    decoder = StreamingWake(spotter, verify if allow_point else None)
    return record(parent_pid, decoder, heartbeat)


def listen_warm(parent_pid, control, notify, *, language="zh"):
    from one_pass_wake import OnePass, english_command, recognizer

    if language == "en":
        if not english_available():
            return
        model = recognizer(ENGLISH_ROOT, model_files(ENGLISH_ROOT), library=ROOT / "lib")
        decision = english_command
    else:
        model = recognizer(ROOT, model_files())
        decision = None
    command = None
    while os.getppid() == parent_pid:
        if command is None:
            command = os.read(control, 4096)[-1:]
        if command == b"L":
            result = record(parent_pid, OnePass(model, decision), notify, control)
            if result is None:  # Recorder failure should retry, rather than appearing ready.
                return
            if result in (POINT_KEYWORD, WAKE_KEYWORD):
                # record has already released the microphone.
                notify(b"T" if result == POINT_KEYWORD else b"W")
                command = None
            else:
                command = result
        elif command == b"I":
            notify(b"I")
            command = None
        else:
            return
