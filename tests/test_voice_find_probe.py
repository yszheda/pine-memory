import base64
import io
import json
import unittest
import wave

from probe_voice_find_item import ITEM, NAME, QUESTION, input_frame, read_call, tool_result


class FindItemsWireTest(unittest.TestCase):
    def setUp(self):
        self.arguments = {"items": [ITEM], "question": QUESTION, "delegate_confirmed": True}
        self.result = {"backend": "picoclaw", "answer": "合成位置"}

    def test_streaming_call_uses_outer_id_and_sends_result_before_done(self):
        event = {"type": "response.tool_call.args.raw", "tool_call_id": "tc_1",
                 "raw": {"name": NAME, "arguments": json.dumps(self.arguments)}}
        self.assertEqual(read_call(event), ("tc_1", self.arguments))
        delta, done = tool_result(event, self.result)
        self.assertEqual(delta["tool_call_id"], done["tool_call_id"])
        self.assertEqual(json.loads(delta["delta"]["text"]), self.result)
        self.assertEqual(done, {"type": "input.tool_result.done", "tool_call_id": "tc_1"})

    def test_semantic_v2_uses_complete_call_and_result(self):
        event = {"type": "response.tool_call.done", "tool_call_id": "tc_1",
                 "call": {"name": NAME, "arguments": self.arguments}}
        self.assertEqual(read_call(event), ("tc_1", self.arguments))
        self.assertEqual(tool_result(event, self.result),
                         [{"type": "input.tool_result", "tool_call_id": "tc_1", "content": self.result}])

    def test_does_not_execute_partial_calls_or_requests_without_consent(self):
        self.assertIsNone(read_call({"type": "response.tool_call.args.delta", "delta": NAME}))
        self.arguments["delegate_confirmed"] = False
        with self.assertRaisesRegex(RuntimeError, "consent"):
            read_call({"type": "response.tool_call.done", "tool_call_id": "tc_2",
                       "call": {"name": NAME, "arguments": self.arguments}})

    def test_protocol_five_audio_has_nested_input_id_and_wav_header(self):
        pcm = bytes(32000)
        message = input_frame(pcm, "probe-1")
        self.assertEqual(message["input"]["input_id"], "probe-1")
        with wave.open(io.BytesIO(base64.b64decode(message["input"]["audio"])), "rb") as wav:
            self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 16000))
            self.assertEqual(wav.readframes(16000), pcm)
