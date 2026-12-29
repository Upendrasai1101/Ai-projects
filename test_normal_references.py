"""Normal Chat retrieval and fallback tests. No network or user files."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import app
import search_tool as search


class NormalReferences(unittest.TestCase):
    def setUp(self):
        self.ddg = self.enterContext(patch("duckduckgo_search.DDGS")).return_value.text
        self.ddg.return_value = [dict(title="Card game forum", href="https://example.org/games",
                                     body="How to fill in card number 11982")]
        self.wiki = self.enterContext(patch.object(search.requests, "get"))
        self.google = self.enterContext(patch("googlesearch.search", autospec=True))
        self.google.return_value = []
        self.question = "the heights of Alpha Peak and B2 in metres"

    def test_comparison_route(self):
        self.wiki.return_value.json.return_value = {"query": {"pages": {
            "1": dict(title="Alpha Peak", extract="Alpha Peak is a mountain. It was measured in 2018 at 2,345.2 metres."),
            "2": dict(title="B2", extract="B2, also known as South Peak, rises to 1,820 meters."),
        }}}
        def complete(messages, **kw):
            self.assertTrue(kw["response_format"]["json_schema"]["strict"])
            self.assertIn("Alpha Peak: 2,345.2 m", messages[-1]["content"])
            self.assertNotIn("Card game", messages[-1]["content"])
            return "Alpha Peak: 2345.2 m\nB2: 1,820 m\nSHOW_CHART: heights"
        with (patch.object(app, "get_profile_context", return_value=""),
              patch.object(app, "extract_and_save_memory"), patch.object(app, "chat_histories", {}),
              patch.object(app, "ask_groq", side_effect=complete), patch.object(app, "ask_openrouter") as alt,
              patch.object(app, "live_search") as live):
            res = app.app.test_client().post("/chat", json={
                "message": "Create a bar chart comparing " + self.question + "."})
            self.assertEqual(res.status_code, 200, res.json)
            self.assertEqual(res.json["widget_data"]["datasets"][0]["data"], [2345.2, 1820])
            self.assertEqual(len(res.json["sources"]), 2)
            self.assertEqual(self.wiki.call_args.kwargs["params"]["titles"], "Alpha Peak|B2")
            self.google.assert_not_called()
            live.assert_not_called()
            alt.assert_not_called()

    def test_partial_coverage_and_google_signature(self):
        self.ddg.return_value = [dict(title="Alpha Peak", href="https://example.org/a",
                                     body="Alpha Peak: 400 m")]
        self.wiki.side_effect = search.requests.Timeout()
        self.google.return_value = [SimpleNamespace(title="B2 summit", url="https://example.org/b",
                                                    description="B2: 301 metres")]
        result = search.search_reference_pages(self.question)
        self.assertEqual(self.wiki.call_args.kwargs["params"]["titles"], "B2")
        self.assertEqual([r["summary"] for r in result], ["Alpha Peak: 400 m", "B2: 301 metres"])
        self.assertTrue(self.google.call_args.kwargs["advanced"])

    def test_unrelated_and_missing(self):
        self.wiki.return_value.json.return_value = {"query": {"pages": {
            "1": dict(title="B2", extract="B2: 21 m", pageprops={"disambiguation": ""})}}}
        self.assertEqual(search.search_reference_pages(self.question), [])
        self.google.assert_called_once()

    def test_unrelated_news_falls_through(self):
        feed = SimpleNamespace(entries=[{"title": "Card game news", "link": "https://example.org"}])
        with patch.object(search.feedparser, "parse", return_value=feed), \
                patch.object(search, "search_reference_pages", return_value=[]) as fallback:
            self.assertEqual(search.get_web_search("latest robotics news"), [])
            fallback.assert_called_once_with("latest robotics news", chart=False)

    def test_measurement_ignores_nearby_distance(self):
        self.assertIsNone(search.reference_measurement("Place", "Place is 210 m away from the coast.", "m"))
        self.assertIsNone(search.reference_measurement("X", "X2 is 59 m high.", "m"))

    def test_valid_results_need_no_extra_provider(self):
        self.ddg.return_value = [dict(title=name, href=f"https://example.org/{i}",
            body=f"{name} reaches {i+100} metres.") for i, name in enumerate(["Alpha Peak", "B2"])]
        self.assertEqual(len(search.search_reference_pages(self.question)), 2)
        self.wiki.assert_not_called()
        self.google.assert_not_called()

    def test_normal_table_keeps_requested_column_and_coverage(self):
        table = "| Summit | Height (ft) | Height (m) |\n|---|---|---|\n| Alpha Peak | 6562 | 2000 |\n| B2 | 3281 | 1000 |"
        self.ddg.return_value = [dict(title="Survey measurements", href="https://example.org/table", body=table)]
        rows = search.search_reference_pages(self.question)
        self.assertEqual(len(rows), 1)
        self.assertIn("|Alpha Peak|", rows[0]["summary"])
        self.wiki.assert_not_called()
        self.google.assert_not_called()

    @patch.object(app, "GROQ_KEYS", ["dummy"])
    @patch.object(app, "OPENROUTER_API_KEY", "dummy")
    @patch.object(app.time, "sleep")
    @patch.object(app.requests, "post")
    def test_empty_groq_free_fallback(self, post, sleep):
        def reply(text):
            response = Mock(status_code=200)
            response.json.return_value = {"choices": [{"message": {"content": text}}]}
            return response
        post.side_effect = [reply("  "), reply("Recovered")]
        self.assertEqual(app.ask_ai([]), "Recovered")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "openrouter/free")
        post.side_effect = [reply(None), Mock(status_code=503)]
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            app.ask_ai([])

    def test_target_missing_measurement(self):
        self.ddg.side_effect = [
            [dict(title="Alpha Peak", href="https://example.org/a", body="Alpha Peak: 400 m")],
            [dict(title="B2", href="https://example.org/b", body="B2: 310 metres")]]
        self.wiki.return_value.json.return_value = {"query": {"pages": {}}}
        self.assertEqual(len(search.search_reference_pages(self.question)), 2)
        self.assertIn('"B2"', self.ddg.call_args.kwargs["keywords"])
