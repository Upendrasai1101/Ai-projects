"""Exercise Groq requests with synthetic inputs and mocked HTTP responses."""
import json
import os
import unittest
from unittest.mock import mock_open, patch

import app
import file_processor
import memory
import model_config as models


class ModelRoutes(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.enterContext(patch.dict(os.environ, GROQ_API_KEY_1="test"))
        self.enterContext(patch("modules.study.study_routes._user_name", return_value="Student"))
        self.http = self.enterContext(patch("requests.post"))
        self.http.return_value.status_code = 200

    def respond(self, content):
        self.http.return_value.json.return_value = {"choices": [{"message": {
            "content": content if isinstance(content, str) else json.dumps(content)}}]}

    def check_request(self, model, schema=None):
        body = self.http.call_args.kwargs["json"]
        self.assertEqual(body["model"], model)
        self.assertGreater(body["max_completion_tokens"], 0)
        self.assertNotIn("max_tokens", body)
        self.assertEqual(body.get("response_format"), schema)
        if schema:
            contract = schema["json_schema"]
            self.assertTrue(contract["strict"])
            self.assertFalse(contract["schema"]["additionalProperties"])
            self.assertEqual(set(contract["schema"]["required"]), set(contract["schema"]["properties"]))
        return body

    def test_text_routes(self):
        self.respond("Sample")
        for path, body, field in [
            ("/mail/generate", {"mode": "pitch"}, "email"),
            ("/mail/generate", {"mode": "draft"}, "email"),
            ("/study/ask", {"question": "What is a list?"}, "answer"),
            ("/study/summarize", {"topic": "Arrays"}, "summary"),
            ("/orator/generate", {"topic": "Space exploration"}, "text"),
        ]:
            with self.subTest(path=path, body=body):
                res = self.client.post(path, json=body)
                self.assertEqual(res.status_code, 200, res.json)
                self.assertEqual(res.json[field], "Sample")
                self.check_request("openai/gpt-oss-120b")

    def test_chart(self):
        chart = dict(chart_type="bar", title="Totals", labels=["A", "B"],
                     datasets=[dict(label="Sales", data=[1, 2])])
        self.respond(chart)
        self.assertEqual(self.client.post("/charts/render", json={"query": "Sales"}).json, chart)
        self.check_request("openai/gpt-oss-120b", models.CHART_FORMAT)
        for bad in ([1], [True, 3], [1, "2"]):
            chart["datasets"][0]["data"] = bad
            self.respond(chart)
            self.assertEqual(self.client.post("/charts/render", json={"query": "Sales"}).status_code, 502)

    def test_map(self):
        place = dict(lat=17.4, lon=78.5, label="Hyderabad", zoom=10, description="City")
        self.respond(place)
        self.assertEqual(self.client.post("/maps/resolve", json={"query": "Hyderabad"}).json, place)
        self.check_request("openai/gpt-oss-120b", models.MAP_FORMAT)
        for bad in (dict(lat=91), dict(lon=-181), dict(zoom=20)):
            self.respond({**place, **bad})
            self.assertEqual(self.client.post("/maps/resolve", json={"query": "City"}).status_code, 502)

    def test_memory(self):
        self.respond({**dict.fromkeys(models.MEMORY_FIELDS), "skills": "Java", "extra": "ignore"})
        self.assertEqual(memory.extract_with_llm("I use Java", "test"), {"skills": "Java"})
        self.check_request("openai/gpt-oss-20b", models.MEMORY_FORMAT)
        self.respond(dict.fromkeys(models.MEMORY_FIELDS))
        self.assertEqual(memory.extract_with_llm("Hello", "test"), {})

    def test_vision_and_existing_models(self):
        self.respond("A tree")
        with (patch.object(file_processor, "_get_vision_key", return_value="test"),
              patch("builtins.open", mock_open(read_data=b"mock"))):
            self.assertIn("A tree", file_processor.extract_image("test.png"))
        body = self.check_request("qwen/qwen3.8-27b")
        self.assertEqual(body["messages"][0]["content"][0]["type"], "image_url")
        self.assertEqual(models.GROQ_AUDIO_MODEL, "whisper-large-v3-turbo")
        self.assertEqual(app.GROQ_MODEL, "openai/gpt-oss-20b")

    def test_rate_limit(self):
        self.http.return_value.status_code = 429
        self.assertEqual(self.client.post("/mail/generate", json={"mode": "pitch"}).status_code, 429)
        self.assertEqual(memory.extract_with_llm("Hello", "test"), {})
