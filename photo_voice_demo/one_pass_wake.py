"""Strict local wake phrases with a single endpoint-aware streaming recognizer."""
from collections import deque
import re
import sys
import unicodedata


def command(text):
    syllables = "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                        if not c.isspace() and not unicodedata.combining(c))
    if syllables == "nihaosongguo":
        return "你好松果"
    if syllables in ("songguobangwojizhuzhegefangzaizheli",
                     "songguobangwojizhuzheigefangzaizheli"):
        return "松果帮我记住这个放在这里"
    return None


def english_command(text):
    words = " ".join(re.findall(r"[a-z']+", text.casefold()))
    if words in ("hello pine", "hellopine"):
        return "你好松果"
    if words == "pine remember this here":
        return "松果帮我记住这个放在这里"
    return None


def recognizer(root, files, *, library=None):
    sys.path.insert(0, str(library or root / "lib"))
    from sherpa_onnx import OnlineRecognizer

    return OnlineRecognizer.from_transducer(
        tokens=str(root / "tokens.txt"), **files, num_threads=1,
        decoding_method="greedy_search", enable_endpoint_detection=True,
        rule1_min_trailing_silence=3.0, rule2_min_trailing_silence=.64,
        rule3_min_utterance_length=30.0)


class OnePass:
    def __init__(self, model, decide=None):
        self.model = model
        self.decide = decide or command
        self.stream = None
        self.lead = deque(maxlen=8)  # Retain weak initial syllables in this worker only.

    def feed(self, samples):
        if self.stream is None:
            if float((samples ** 2).mean()) < .0004:
                self.lead.append(samples)
                return None
            self.stream = self.model.create_stream()
            for block in self.lead:
                self.stream.accept_waveform(16000, block)
            self.lead.clear()
        stream = self.stream
        stream.accept_waveform(16000, samples)
        while self.model.is_ready(stream):
            self.model.decode_stream(stream)
            if self.model.is_endpoint(stream):
                self.stream = None
                return self.decide(self.model.get_result(stream))
        return None
