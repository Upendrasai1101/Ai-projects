import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import app


TECH_QUERY = "What are the latest technology developments reported internationally this week?"


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(app, "_budget", app.TavilyBudget()))
        self.enterContext(patch.dict(os.environ, TAVILY_REQUESTS_PER_MINUTE="10000",
                                    TAVILY_MONTHLY_CREDIT_LIMIT="1000"))
        self.usage = self.enterContext(patch.object(app.requests, "get"))
        self.usage.return_value.status_code = 200
        self.usage.return_value.json.return_value = {"account": {"plan_usage": 0, "plan_limit": 1000}}
        self.enterContext(patch.object(app, "_rotation_index", 0))
        self.enterContext(patch.object(app, "_invalid_keys", {}))
        self.client = app.app.test_client()
        self.clock = self.enterContext(patch.object(app, "live_now",
            return_value=datetime(2024, 3, 1, 0, 15, tzinfo=app.LIVE_IST)))
        self.enterContext(patch.dict(os.environ, TAVILY_API_KEY="test-token", TAVILY_API_KEY1="", TAVILY_API_KEY2="", TAVILY_API_KEY3="", PANDA_LIVE_RETRY="0"))
        self.enterContext(patch.object(app, "chat_histories", {}))
        self.post = self.enterContext(patch.object(app.requests, "post"))
        self.post.return_value.status_code = 200
        self.memory = self.enterContext(patch.object(app, "extract_and_save_memory"))
        self.groq = self.enterContext(patch.object(app, "ask_groq", return_value="Normal reply"))
        self.search = self.enterContext(patch.object(app, "get_web_search", return_value=[]))
        self.reference = self.enterContext(patch.object(app, "search_reference_pages", return_value=[]))

    def live(self, mode="basic", query="Explain gravity", expected_calls=1):
        before = self.post.call_count
        response = self.client.post("/chat", json={
            "message": query, "search_mode": "live", "answer_mode": mode,
        })
        self.assertLessEqual(self.post.call_count - before, expected_calls)
        if response.status_code == 200:
            self.assertEqual(self.post.call_count - before, expected_calls)
        self.groq.assert_not_called()
        self.memory.assert_not_called()
        self.search.assert_not_called()
        self.assertNotIn(b"test-token", response.data)
        self.assertEqual(app.chat_histories, {})
        return response

    def test_answer_modes(self):
        self.post.return_value.json.return_value = {
            "answer": "Original answer", "results": [
                {"title": "Example", "url": "https://example.org/a"},
                {"url": "javascript:alert(1)"},
            ],
        }
        for mode in ("basic", "advanced"):
            data = self.live(mode).json
            self.assertEqual(data["reply"], "Original answer")
            self.assertEqual([s["url"] for s in data["sources"]], ["https://example.org/a"])
            self.assertEqual(self.post.call_args.kwargs["json"],
                             {"query": "Explain gravity", "include_answer": "advanced",
                              "search_depth": "advanced", "topic": "general",
                              "include_published_date": True})

    def test_selected_live_language_uses_only_tavily(self):
        self.post.return_value.json.return_value = {
            "answer": "Synthetic answer", "results": [
                {"title": "Example", "url": "https://example.org/a"},
            ],
        }
        for language in ("te", "hi", "ta", "es", "fr", "de", "ja", "zh", "ar"):
            with self.subTest(language=language):
                before = self.post.call_count
                response = self.client.post("/chat", json={
                    "message": "Explain gravity", "search_mode": "live",
                    "language": language, "answer_mode": "advanced",
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.post.call_count - before, 1)
                sent = self.post.call_args.kwargs["json"]
                self.assertEqual(sent["language"], language)
                self.assertTrue(sent["query"].startswith("Explain gravity"))
                self.assertEqual(response.json["sources"][0]["url"], "https://example.org/a")
        self.groq.assert_not_called()
        self.memory.assert_not_called()

    def test_invalid_live_language_rejected(self):
        response = self.client.post("/chat", json={
            "message": "Explain gravity", "search_mode": "live",
            "language": "unsupported",
        })
        self.assertEqual(response.status_code, 400)
        self.post.assert_not_called()
        self.groq.assert_not_called()

    def test_live_routing(self):
        self.post.return_value.json.return_value = {"answer": "OK"}
        for query, topic, dates in [
            ("Explain gravity", "general", {}),
            ("Today's weather", "general", {}),
            ("Latest phone price", "general", {}),
            ("Breaking news", "news", {"time_range": "day"}),
            ("Today's headlines", "news", {"time_range": "day"}),
            ("Recent news", "news", {"time_range": "week"}),
            ("Latest news about 1998", "news", {}),
            ("News from 2018 to 2020", "news",
             {"start_date": "2018-01-01", "end_date": "2020-12-31"}),
            ("Stock market news today", "finance", {"time_range": "day"}),
            ("Latest share price", "finance", {}),
            ("Latest stock price", "finance", {}),
            ("Nifty 50 today", "general", {}),
            ("Latest news from the past 30 days", "news",
             {"start_date": "2024-02-01", "end_date": "2024-03-01"}),
            ("Current Nifty 50 value", "general", {}),
            ("Quarterly earnings news", "finance", {}),
        ]:
            with self.subTest(query=query):
                self.assertEqual(self.live(query=query).status_code, 200)
                payload = self.post.call_args.kwargs["json"]
                self.assertEqual(payload["topic"], topic)
                self.assertEqual({k: payload[k] for k in ("start_date", "end_date", "time_range")
                                  if k in payload}, dates)

    def test_news_freshness(self):
        self.post.return_value.json.return_value = {"answer": "OK"}
        for query, topic, dates in [
            ("What are the latest official announcements from NASA this week?",
             "news", {"time_range": "week"}),
            ("Latest official announcements", "news", {"time_range": "week"}),
            ("Recent government announcements", "news", {"time_range": "week"}),
            ("Today's official announcements", "news", {"time_range": "day"}),
            ("Latest university announcements", "news", {"time_range": "week"}),
            ("University announcements this week", "news", {"time_range": "week"}),
            ("Official announcement this past week", "news", {"time_range": "week"}),
            ("Historical NASA announcements from 2013", "general", {}),
            ("Latest NASA announcements from 2013", "news", {}),
            ("What is NASA?", "general", {}),
            ("Today's weather", "general", {}),
            ("Latest weather announcements", "general", {}),
            ("Recent phone price announcements", "general", {}),
            ("Forecast announcements this week", "general", {}),
            ("Today's live score announcements", "general", {}),
            ("Latest stock market announcements", "finance", {}),
            ("Latest stock market developments", "finance", {"time_range": "week"}),
            ("Recent developments in science", "news", {"time_range": "week"}),
            ("What developments were reported this week?", "news", {"time_range": "week"}),
            ("Developments reported this week", "news", {"time_range": "week"}),
            ("Political developments this week", "news", {"time_range": "week"}),
            ("News reported this week about 2026", "news", {"time_range": "week"}),
            ("Today's news about the 2024 election", "news", {"time_range": "day"}),
            ("Latest news on the 2030 World Cup", "news", {"time_range": "week"}),
            ("Breaking news", "news", {"time_range": "day"}),
            ("News from 2019", "news", {"start_date": "2019-01-01", "end_date": "2019-12-31"}),
            ("Headlines from 2018 to 2020", "news",
             {"start_date": "2018-01-01", "end_date": "2020-12-31"}),
            ("Latest news published in 2017", "news", {}),
            ("World news", "news", {}),
            ("Weather reported this week", "general", {}),
            ("Phone prices reported this week", "general", {}),
            ("How many days are in this week?", "general", {}),
            ("Current Nifty 50 value", "general", {}),
            ("Current stock price", "finance", {}),
            ("Stock market developments this week", "finance", {"time_range": "week"}),
        ]:
            for mode in ("basic", "advanced"):
                with self.subTest(query=query, mode=mode):
                    self.post.reset_mock()
                    self.assertEqual(self.live(mode, query).status_code, 200)
                    self.post.assert_called_once()
                    self.assertEqual(self.post.call_args.args[0], "https://api.tavily.com/search")
                    expected = {
                        "query": query, "topic": topic, "include_answer": "advanced",
                        "search_depth": "advanced", "include_published_date": True, **dates,
                    }
                    if dates and (topic == "news" or "this week" in query.lower()):
                        expected["filter_by_published_date"] = True
                    self.assertEqual(self.post.call_args.kwargs["json"], expected)

    def test_contextual_development_topics(self):
        self.post.return_value.json.return_value = {"results": []}
        cases = [
            (TECH_QUERY, "news"),
            ("What are the latest scientific developments worldwide?", "news"),
            ("What major developments were reported globally this week?", "news"),
            ("What are the latest developments in technology?", "news"),
            ("What technology developments were reported yesterday?", "news"),
            ("What are the latest developments in Indian stock markets?", "finance"),
            ("What is software development?", "general"),
            ("What are the stages of technology development?", "general"),
            ("What is the current Nifty 50 value?", "general"),
            ("What is the weather forecast this week?", "general"),
            ("What was reported internationally today?", "news"),
            ("Energy developments over the last 7 days", "news"),
            ("Recent scientific developments", "news"),
            ("Historical technology developments in 2013", "general"),
            ("Phone prices reported internationally today", "general"),
            ("Live scores reported globally yesterday", "general"),
            ("Weather developments reported internationally this week", "general"),
            ("Latest developments in weather forecasts", "general"),
            ("Latest developments in phone prices", "general"),
        ]
        for mode in ("basic", "advanced"):
            for query, topic in cases:
                with self.subTest(mode=mode, query=query):
                    self.assertEqual(self.live(mode, query).status_code, 200)
                    payload = self.post.call_args.kwargs["json"]
                    self.assertEqual(payload["topic"], topic)
                    self.assertEqual(payload["search_depth"], "advanced")

    def test_international_technology_week(self):
        self.clock.return_value = datetime(2026, 12, 16, 8, tzinfo=app.LIVE_IST)
        dates = [
            ("old", "2025-03-11"), ("sunday", "2026-12-13T18:29:59Z"),
            ("monday", "2026-12-13T18:30:00Z"), ("today", "2026-12-16"),
            ("future", "2026-12-17"), ("undated", None), ("invalid", "bad"),
        ]
        self.post.return_value.json.return_value = {
            "answer": "Unsupported provider claim",
            "results": [{"url": f"https://example.org/{name}", "title": name,
                         "content": "Technology developments", "published_date": stamp}
                        for name, stamp in dates],
        }
        for mode in ("basic", "advanced"):
            with self.subTest(mode=mode):
                self.post.reset_mock()
                response = self.live(mode, TECH_QUERY)
                self.assertEqual(response.status_code, 200)
                self.post.assert_called_once()
                self.assertEqual(self.post.call_args.kwargs["json"], {
                    "query": TECH_QUERY, "topic": "news", "include_answer": "advanced",
                    "search_depth": "advanced", "include_published_date": True,
                    "time_range": "week", "filter_by_published_date": True,
                })
                data = response.json
                self.assertIn("2026-12-14 to 2026-12-16", data["reply"])
                self.assertNotIn("Unsupported provider claim", data["reply"])
                self.assertEqual([(s["title"], s["published_date"]) for s in data["sources"]],
                                 [("monday", "2026-12-14"), ("today", "2026-12-16")])
                self.assertEqual(data["reply"].count("Technology developments"), 1)

    def test_finance_freshness(self):
        self.post.return_value.json.return_value = {"answer": "OK"}
        reported = ("What are the latest developments in India's stock market, "
                    "including Nifty 50 and major financial market movements?")
        for query, window in [
            (reported, "week"),
            ("Latest developments in India's stock market, including Nifty 50", "week"),
            ("Recent developments in Indian equity markets", "week"),
            ("Today's stock market developments", "day"),
            ("Latest Indian financial market movements", "week"),
            ("Latest development in stock indices", "week"),
            ("Latest developments in financial markets", "week"),
            ("Breaking stock market news", "day"),
            ("Today's financial news", "day"),
            ("Current stock index value", None),
            ("Latest stock price", None),
            ("Current stock prices", None),
            ("Current exchange rates", None),
            ("Historical stock market developments in 2020", None),
        ]:
            for mode in ("basic", "advanced"):
                with self.subTest(query=query, mode=mode):
                    self.post.reset_mock()
                    self.assertEqual(self.live(mode, query).status_code, 200)
                    self.post.assert_called_once()
                    self.assertEqual(self.post.call_args.args[0], "https://api.tavily.com/search")
                    expected = {
                        "query": query, "topic": "finance", "include_answer": "advanced",
                        "search_depth": "advanced", "include_published_date": True,
                    }
                    if window:
                        expected["time_range"] = window
                    if "today" in query.lower():
                        expected["filter_by_published_date"] = True
                    self.assertEqual(self.post.call_args.kwargs["json"], expected)

    def test_calendar_windows(self):
        for intent, first, last, relative in [
            ("today", "2024-03-01", "2024-03-01", "day"),
            ("yesterday", "2024-02-29", "2024-02-29", None),
            ("this week", "2024-02-26", "2024-03-01", "week"),
            ("last 7 days", "2024-02-24", "2024-03-01", "week"),
            ("this month", "2024-03-01", "2024-03-01", None),
            ("last month", "2024-02-01", "2024-02-29", None),
            ("this year", "2024-01-01", "2024-03-01", None),
            ("last year", "2023-01-01", "2023-12-31", None),
            ("from 2019", "2019-01-01", "2019-12-31", None),
            ("between 2023-12-31 and 2024-01-02", "2023-12-31", "2024-01-02", None),
        ]:
            for mode in ("basic", "advanced"):
                with self.subTest(intent=intent, mode=mode):
                    query = "Science news " + intent
                    dates = [first, last, "2010-01-01", "2024-03-02", None, "2024-02-30"]
                    self.post.return_value.json.return_value = {"answer": "Unproven", "results": [
                        {"url": f"https://example.org/{i}", "published_date": d, "content": "Science"}
                        for i, d in enumerate(dates)]}
                    data = self.live(mode, query).json
                    self.assertEqual([s["published_date"] for s in data["sources"]], dates[:2])
                    self.assertIn("Science (example.org,", data["reply"])
                    self.assertNotIn("Unproven", data["reply"])
                    params = ({"time_range": relative} if relative else
                              {"start_date": first, "end_date": last})
                    self.assertEqual(self.post.call_args.kwargs["json"], dict(
                        query=query, topic="news", include_answer="advanced", search_depth="advanced",
                        include_published_date=True, filter_by_published_date=True, **params))

    def test_midnight_and_duplicates(self):
        self.post.return_value.json.return_value = {"results": [
            {"url": "https://example.org/" + path, "published_date": stamp, "content": "Daily briefing"}
            for path, stamp in [("a", "2024-02-29T18:29:59Z"), ("a", "2024-02-29T18:30:00Z"),
                                ("b", "Thu, 29 Feb 2024 18:31:00 GMT"), ("c", "2024-03-01"),
                                ("d", "2024-03-01T00:16:00+05:30"), ("e", "2024-02-29")]]}
        sources = self.live(query="Announcements today").json["sources"]
        self.assertEqual([s["url"][-1] for s in sources], list("abc"))
        self.assertEqual([s["published_date"] for s in sources], ["2024-03-01"] * 3)

    def test_year_rollover(self):
        self.clock.return_value = datetime(2023, 12, 31, 18, 30, tzinfo=timezone.utc).astimezone(app.LIVE_IST)
        self.post.return_value.json.return_value = {}
        self.live(query="News last month")
        self.assertEqual(self.post.call_args.kwargs["json"]["start_date"], "2023-12-01")
        self.live(query="News yesterday")
        self.assertEqual(self.post.call_args.kwargs["json"]["end_date"], "2023-12-31")

    def test_no_qualifying_evidence(self):
        for dates in [[], ["2024-02-29"], [None, "invalid"], ["2024-03-02"]]:
            self.post.return_value.json.return_value = {"answer": "Unsupported", "results": [
                {"url": f"https://example.org/{i}", "published_date": d} for i, d in enumerate(dates)]}
            data = self.live(query="News today").json
            self.assertEqual(data["sources"], [])
            self.assertIn("No Live Search results", data["reply"])
            self.assertNotIn("Unsupported", data["reply"])

    def test_relevance_ranking_and_attribution(self):
        self.post.return_value.json.return_value = {"answer": "Unsupported", "results": [
            {"url": f"https://example.org/{i}", "published_date": "2024-03-01",
             "title": title, "content": content}
            for i, (title, content) in enumerate([
                ("Football", "Match results"), ("Orbital missions", "Lunar rockets"),
                ("Space", "NASA launch")])]}
        data = self.live(query="NASA launch news today").json
        self.assertNotIn("Unsupported", data["reply"])
        self.assertEqual([s["title"] for s in data["sources"]], ["Space"])
        self.assertEqual(data["sources"][0]["source"], "example.org")
        self.assertIn("NASA launch", data["reply"])
        self.assertNotIn("Match results", data["reply"])
        self.assertNotIn("Lunar rockets", data["reply"])

    def test_calendar_week_differs_from_last_seven_days(self):
        self.post.return_value.json.return_value = {"results": [
            {"url": "https://example.org/sunday", "title": "Sunday briefing", "published_date": "2024-02-25"}]}
        self.assertEqual(self.live(query="News this week").json["sources"], [])
        self.assertEqual(len(self.live(query="News last 7 days").json["sources"]), 1)

    def test_unrestricted_and_finance_answers(self):
        self.post.return_value.json.return_value = {"answer": "Original", "results": [
            {"url": "https://example.org"}]}
        for query in ["World news", "Current Nifty 50 value", "Latest financial market developments",
                      "What is gravity?", "Latest news about 1998"]:
            data = self.live(query=query).json
            if query == "Current Nifty 50 value":
                self.assertIn("No Live Search results", data["reply"])
                self.assertEqual(data["sources"], [])
            else:
                self.assertEqual(data["reply"], "Original")
                self.assertEqual(len(data["sources"]), 1)

    def test_invalid_range(self):
        for period in ["2023-02-29 to 2023-03-01", "2024-01-02 to 2024-01-01"]:
            self.assertEqual(self.live(query="News from " + period).status_code, 400)
        self.post.assert_not_called()

    def test_live_sources(self):
        first = {"url": "https://example.org/b", "title": "First", "content": "Details",
                 "published_date": "Tue, 11 Mar 2025 17:00:00 GMT"}
        self.post.return_value.json.return_value = {
            "answer": "Only part is known.", "results": [
                first, dict(first, title="Duplicate"),
                {"url": "https://example.org/a", "published_date": "2025-04-02"},
            ]}
        data = self.live().json
        self.assertEqual(data["reply"], "Only part is known.")
        self.assertEqual(data["sources"][0], dict(first, source="example.org", published_date="2025-03-11"))
        self.assertEqual(len(data["sources"]), 2)
        self.assertEqual(data["sources"][1]["published_date"], "2025-04-02")

    def test_live_excerpts(self):
        self.post.return_value.json.return_value = {
            "answer": " ", "results": [{"url": "https://example.org", "content": None}] + [
                {"url": f"https://example.org/{i}", "content": str(i) * 500} for i in range(4)]}
        data = self.live().json
        self.assertNotIn("Tavily", data["reply"])
        excerpts = [s for s in data["sources"] if s.get("show_excerpt")]
        self.assertEqual([s["url"] for s in excerpts], [f"https://example.org/{i}" for i in range(3)])
        self.assertTrue(all(len(s["content"]) == 400 for s in excerpts))

    def test_live_invalid_metadata(self):
        self.post.return_value.json.return_value = {"results": [
            None, {}, {"url": 42}, {"url": "https://example.org", "published_date": "bad",
                                  "title": [], "content": {}},
            {"url": "http://example.org/2", "published_date": []},
        ] + [{"url": url} for url in ("javascript:alert(1)", "//example.org", "https:///a",
                                      "https://bad host", "https://user@example.org",
                                      "https://[", "https://example.org:99999")]}
        sources = self.live().json["sources"]
        self.assertEqual(len(sources), 2)
        for source in sources:
            self.assertIsNone(source["published_date"])
            self.assertEqual((source["title"], source["content"]), ("", ""))

    def test_live_preserves_existing_session(self):
        history = [{"role": "user", "content": "Earlier question"}]
        app.chat_histories["existing"] = history.copy()
        self.post.return_value.json.return_value = {"answer": "OK"}
        data = self.client.post("/chat", json={"message": "New question", "search_mode": "live",
                                               "session_id": "existing"}).json
        self.assertEqual(data["session_id"], "existing")
        self.assertEqual(app.chat_histories, {"existing": history})
        self.assertEqual(self.post.call_args.kwargs["json"]["query"], "New question")
        self.groq.assert_not_called()
        self.memory.assert_not_called()
        self.search.assert_not_called()

    def test_errors(self):
        self.assertEqual(self.live("auto").status_code, 400)
        with patch.dict(os.environ, TAVILY_API_KEY=""):
            self.assertEqual(self.live().status_code, 503)
        self.post.assert_not_called()
        for status, expected in [(401, 502), (429, 429), (500, 502)]:
            app._invalid_keys.clear()
            self.post.return_value.status_code = status
            self.assertEqual(self.live().status_code, expected)
        self.post.side_effect = app.requests.Timeout("test-token")
        self.assertEqual(self.live().status_code, 504)

    def test_empty_and_partial(self):
        self.post.return_value.json.return_value = {"answer": None, "results": []}
        self.assertIn("No Live Search results", self.live().json["reply"])
        self.post.return_value.json.return_value = {"results": [{"url": "https://example.org"}]}
        self.assertEqual(len(self.live().json["sources"]), 1)

    def test_unknown_subjects_pass_through(self):
        self.post.return_value.json.return_value = {"answer": "Original"}
        for subject in ("Zorvex 73", "Kylune", "\u0c24\u0c46\u0c32\u0c41\u0c17\u0c41"):
            for mode in ("basic", "advanced"):
                for suffix, topic in ((" gurinchi cheppu", "general"),
                                      (" stock quote", "finance"), (" news today", "news")):
                    query = subject + suffix
                    self.assertEqual(self.live(mode, query).status_code, 200)
                    payload = self.post.call_args.kwargs["json"]
                    self.assertEqual((payload["query"], payload["topic"]), (query, topic))

    def test_rolling_intervals(self):
        self.post.return_value.json.return_value = {"results": []}
        for period, start, end in [
            ("past 15 days", "2024-02-16", "2024-03-01"),
            ("previous 2 weeks", "2024-02-17", "2024-03-01"),
            ("last week", "2024-02-19", "2024-02-25"),
            ("last 1 day", "2024-03-01", "2024-03-01"),
        ]:
            self.assertEqual(self.live(query="Zorvex updates " + period).status_code, 200)
            payload = self.post.call_args.kwargs["json"]
            self.assertEqual((payload["start_date"], payload["end_date"]), (start, end))
        self.post.reset_mock()
        for days in (0, 999999999):
            self.assertEqual(self.live(query=f"News past {days} days").status_code, 400)
        self.post.assert_not_called()

    def test_unmatched_dated_sources_are_rejected(self):
        self.post.return_value.json.return_value = {"answer": "Unverified", "results": [
            {"url": "https://example.org/a", "content": "News today about pottery",
             "published_date": "2024-03-01"}]}
        for subject in ("AI", "Zorvex"):
            data = self.live(query=f"{subject} news today").json
            self.assertIn("No Live Search results", data["reply"])
            self.assertNotIn("Unverified", data["reply"])
            self.assertEqual(data["sources"], [])
        self.assertIn("News today about pottery", self.live(query="News today").json["reply"])

    def test_dated_direct_answer_and_clean_fallback(self):
        result = {"url": "https://example.org/report", "published_date": "2024-03-01",
                  "content": "Subscribe today for unlimited access. Coral reefs recovered slowly. "
                             "Coral cover rose by 5%."}
        for mode in ("basic", "advanced"):
            for answer, expected in [
                ("Coral cover rose by 5%. Coral cover doubled.", "Coral cover rose by 5%."),
                ("Coral cover rose by 50%.", "Coral reefs recovered slowly."),
                (None, "Coral reefs recovered slowly."),
            ]:
                self.post.return_value.json.return_value = {"answer": answer, "results": [
                    result, dict(result, url="https://example.org/old",
                                 published_date="2024-02-27", content="Coral cover doubled.")]}
                data = self.live(mode, "Coral news today").json
                self.assertIn(expected + " (example.org, 2024-03-01)", data["reply"])
                self.assertNotIn("Subscribe", str(data))
                self.assertNotIn("doubled", data["reply"])
                self.assertNotIn("50%", data["reply"])
                self.assertFalse(data["sources"][0].get("show_excerpt"))

    def test_dated_summary_limits_and_title_fallback(self):
        self.post.return_value.json.return_value = {"results": [
            {"url": f"https://example.org/{i}", "published_date": "2024-03-01",
             "title": f"Orbital mission {i}", "content": "Sign up for newsletters."}
            for i in range(7)]}
        for mode, count in [("basic", 5), ("advanced", 5)]:
            reply = self.live(mode, "Orbital news today").json["reply"]
            self.assertEqual(reply.count("Orbital mission"), count)
            self.assertNotIn("Sign up", reply)

    def test_explicit_window_across_topics(self):
        self.clock.return_value = datetime(2026, 12, 16, 20, tzinfo=app.LIVE_IST)
        for query, topic in [
            ("Which countries have announced major changes to their education policies in the last 12 days?", "general"),
            ("Coral observations over the last 12 days", "general"),
            ("Bond yields over the past 12 days", "finance"),
            ("Research news in the previous 12 days", "news"),
        ]:
            for mode in ("basic", "advanced"):
                with self.subTest(query=query, mode=mode):
                    self.post.return_value.json.return_value = {
                        "answer": "Outdated claim",
                        "results": [{"url": f"https://example.org/{i}", "published_date": stamp,
                                     "content": "Outdated claim" if i != 1 else query}
                                    for i, stamp in enumerate(["2026-12-04", "2026-12-05",
                                                               None, "2026-12-17", "2025-12-15"])]}
                    data = self.live(mode, query).json
                    payload = self.post.call_args.kwargs["json"]
                    self.assertEqual(payload["topic"], topic)
                    self.assertTrue(payload["filter_by_published_date"])
                    self.assertEqual((payload["start_date"], payload["end_date"]),
                                     ("2026-12-05", "2026-12-16"))
                    self.assertEqual([s["published_date"] for s in data["sources"]], ["2026-12-05"])
                    self.assertNotIn("Outdated claim", data["reply"])
                    self.assertIn("example.org", data["reply"])

    def test_stale_only_general_fails_closed(self):
        self.post.return_value.json.return_value = {"answer": "Old claim", "results": [
            {"url": "https://example.org/x", "published_date": "2020-03-15", "content": "Old claim"}]}
        for period in ("yesterday", "today", "last 23 days", "previous 3 weeks",
                       "2024-01-01 to 2024-02-01", "past 2 months", "past 1 year"):
            data = self.live(query="Volcanic activity " + period).json
            self.assertEqual(data["sources"], [])
            self.assertIn("No Live Search results", data["reply"])
            self.assertNotIn("Old claim", data["reply"])
        self.post.reset_mock()
        self.assertEqual(self.live(query="Observations last 0 days").status_code, 400)
        self.post.assert_not_called()

    def test_rolling_month_boundaries(self):
        today = datetime(2024, 3, 31).date()
        for period, first in [("last 1 month", "2024-03-01"), ("past 2 months", "2024-02-01"),
                              ("previous 1 year", "2023-04-01")]:
            start, end = app.publication_window(period, today, {})
            self.assertEqual((start.isoformat(), end), (first, today))

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1")
    def test_event_retry_after_unrelated_sports(self):
        self.clock.return_value = datetime(2026, 12, 16, 20, tzinfo=app.LIVE_IST)
        query = ("What are the final results of the IPL 2027 player auction completed today, "
                 "December 16, 2026? Include the most expensive players and major team decisions.")
        def result(text):
            return {"url": "https://example.org/a", "published_date": "2026-12-16", "content": text}
        self.post.return_value.json.side_effect = [
            {"answer": "Unverified", "results": [result("Player of the Season on December 16, 2026.")]},
            {"results": [result("The IPL 2027 player auction ended on December 16, 2026.")]}]
        data = self.live(query=query, expected_calls=2).json
        first, second = [call.kwargs["json"] for call in self.post.call_args_list]
        self.assertIn(query.split("?")[1], first["query"])
        self.assertEqual(second["query"], query)
        self.assertNotIn("today", first["query"])
        self.assertNotEqual(first["query"], second["query"])
        self.assertNotIn("filter_by_published_date", first)
        self.assertIn("IPL 2027 player auction", data["reply"])
        self.assertNotIn("Season", str(data))

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1")
    def test_event_date_separate_from_publication(self):
        for relative, stamp in [("yesterday", "2024-02-29"), ("tomorrow", "2024-03-02")]:
            self.post.return_value.json.return_value = {"results": [
                {"url": "https://example.org/wrong", "content": "Zorvex opened on 2023-03-02.",
                 "published_date": "2024-03-01"},
                {"url": "https://example.org/right", "content": f"Zorvex opening date is {stamp}.",
                 "published_date": "2024-03-01"}]}
            data = self.live(query=f"Zorvex opening {relative}?").json
            self.assertEqual([s["url"] for s in data["sources"]], ["https://example.org/right"])
            self.assertIn(stamp, data["reply"])
            self.assertIn(stamp, self.post.call_args.kwargs["json"]["query"])

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1")
    def test_retry_preserves_dates_and_budget(self):
        self.post.return_value.json.return_value = {"answer": "Unsupported", "results": [
            {"url": "https://example.org/a", "content": "Coral bleaching", "published_date": "2019-01-01"}]}
        for mode, count in [("basic", 2), ("advanced", 2)]:
            data = self.live(mode, "Coral news today", expected_calls=count).json
            self.assertEqual(data["sources"], [])
            self.assertNotIn("Unsupported", data["reply"])
        self.post.return_value.status_code = 429
        before = self.post.call_count
        self.assertEqual(self.live(query="Coral news today").status_code, 429)
        self.assertEqual(self.post.call_count - before, 1)

    def test_edition_year_is_distinct_from_calendar_date(self):
        self.post.return_value.json.return_value = {"results": [
            {"url": f"https://example.org/{year}", "published_date": "2024-03-01",
             "content": f"Orion {year} exhibition opened March 1, 2024."}
            for year in (2019, 2025)]}
        data = self.live(query="Orion 2025 exhibition opened today, March 1, 2024").json
        self.assertIn("Orion 2025", data["reply"])
        self.assertNotIn("2019", str(data))

    def test_event_primary_and_followup_are_independent(self):
        for phrase in ("held today", "held on March 1, 2024", "held on 2024-03-01"):
            q = f"Orion festival {phrase}? Include the prices and results."
            self.assertEqual(app.event_day(q, self.clock.return_value.date()).isoformat(), "2024-03-01")
        self.assertIsNone(app.event_day("Stock prices today", self.clock.return_value.date()))

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1", PANDA_LIVE_EXTRACT="1")
    def test_selective_extract_both_modes(self):
        url = "https://example.org/ranking"
        for mode in ("basic", "advanced"):
            self.post.return_value.json.side_effect = [
                {"results": [{"url": url, "published_date": "2024-03-01",
                              "title": "Orion festival results and rankings"}]},
                {"results": [{"url": "https://other.example.org/a", "raw_content": "Wrong page"},
                             {"url": url, "raw_content": "# Orion festival rankings\n"
                              "Orion festival ended March 1, 2024.\n### 2. Blue\n### 1. Green"}]}]
            data = self.live(mode, "Orion festival held today? Include rankings and prices.", 2).json
            self.assertEqual(self.post.call_args.args[0], "https://api.tavily.com/extract")
            self.assertEqual(self.post.call_args.kwargs["json"]["urls"], [url])
            self.assertLess(data["reply"].index("Green"), data["reply"].index("Blue"))
            self.assertNotIn("Wrong page", str(data))
            self.assertEqual(data["sources"][0]["url"], url)

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1", PANDA_LIVE_EXTRACT="1")
    def test_extract_failure_preserves_search_without_retry(self):
        first = {"results": [{"url": "https://example.org/x", "published_date": "2024-03-01",
                               "content": "Orion festival ended March 1, 2024."}]}
        for failure in (app.requests.Timeout(), {"results": None}, {"failed_results": []}):
            self.post.return_value.json.side_effect = [first, failure]
            data = self.live("basic", "Orion festival held today? Include rankings.", 2).json
            self.assertIn("Orion festival ended", data["reply"])

    def test_extract_rejects_wrong_event_date(self):
        q = "Orion festival held today? Include rankings."
        day = self.clock.return_value.date()
        article = "# Orion festival rankings\nOrion festival held March 1, 2023.\n## 1. Green"
        self.assertEqual(app.article_evidence(q, {"published_date": "2024-03-01"},
                         article, day, app.evidence_matcher(q, day)), [])

    def test_extract_url_and_batch_limits(self):
        links = ["http://example.org", "https://127.0.0.1", "https://localhost",
                 "https://user:pass@example.org", "https://host.internal", "https://[::1]"]
        self.assertFalse(any(map(app.extractable_url, links)))
        sources = [{"url": f"https://example.org/{i}", "title": "Coral", "content": ""}
                   for i in range(8)]
        self.assertEqual(len(app.extract_candidates("Coral news", sources,
                         app.evidence_matcher("Coral news", None))), 3)

    def test_full_event_query_reaches_both_depths(self):
        self.post.return_value.json.return_value = {"results": []}
        queries = [
            "Which designs won on March 1, 2024? Include winners, prices and teams.",
            "Orion expo on 2024-03-01? Who attended? Which designs won?",
            "What changed on March 1, 2024? Names and prices kuda cheppandi.",
        ]
        for query in queries:
            for mode in ("basic", "advanced"):
                self.live(mode, query)
                payload = self.post.call_args.kwargs["json"]
                self.assertEqual(payload["query"], query)
                self.assertEqual(payload["include_answer"], "advanced")
        self.assertIn("designs", app.detail_terms(queries[1]))

    @patch.dict(os.environ, PANDA_LIVE_EXTRACT="1")
    def test_late_article_date_and_table_context(self):
        url = "https://example.org/field"
        query = "Orion expedition on 2024-03-01? Include stations and readings."
        page = ("Navigation. " * 400 + "\nOrion expedition took place March 1, 2024.\n"
                "## Orion expedition stations\n"
                "| Station | Reading | Unit |\n| :--- | ---: | :---: |\n"
                "| North | -17 | C |\n| East | 23 | C |\n| Broken | 10 |\n"
                "## Unrelated archive\n| Station | Reading |\n|---|---|\n| West | 900 |\n")
        for mode in ("basic", "advanced"):
            self.post.return_value.json.side_effect = [
                {"results": [{"url": url, "title": "Orion expedition", "published_date": "2024-03-01"}]},
                {"results": [{"url": url, "raw_content": page}]}]
            data = self.live(mode, query, 2).json
            self.assertIn("Orion expedition stations \u2014 Station: North | Reading: -17 | Unit: C", data["reply"])
            self.assertIn("Station: East | Reading: 23", data["reply"])
            self.assertNotIn("Broken", data["reply"])
            self.assertNotIn("West", data["reply"])

    def test_long_paragraph_and_conflicting_dates(self):
        day = self.clock.return_value.date()
        query = "Orion expedition today? Include readings."
        score = app.evidence_matcher(query, day)
        source = {"published_date": day.isoformat(), "title": "Orion expedition"}
        page = ("Unrelated background. " * 90 +
                "Orion expedition measured readings of 21 on March 1, 2024. "
                "Orion expedition measured readings of 47 on March 1, 2023.")
        lines = app.article_evidence(query, source, page, day, score)
        self.assertTrue(any("21" in line for line in lines))
        self.assertFalse(any("47" in line for line in lines))

    def test_paraphrase_selects_source_without_copying_unsupported_claim(self):
        self.post.return_value.json.return_value = {
            "answer": "Aster demand grew by 17%. Aster demand fell by 82%.",
            "results": [{"url": "https://example.org/a", "published_date": "2024-03-01",
                         "content": "Aster released a report. Demand for Aster increased by 17%."}]}
        reply = self.live(query="Aster news today").json["reply"]
        self.assertIn("Demand for Aster increased by 17%", reply)
        self.assertNotIn("82%", reply)

    @patch.dict(os.environ, PANDA_LIVE_AUTO_PARAMETERS="1")
    def test_auto_parameters_opt_in_keeps_depth(self):
        self.post.return_value.json.return_value = {"results": []}
        for mode in ("basic", "advanced"):
            self.live(mode, "How do tides work?")
            payload = self.post.call_args.kwargs["json"]
            self.assertNotIn("topic", payload)
            self.assertTrue(payload["auto_parameters"])
            self.assertTrue(payload["include_usage"])
            self.assertEqual(payload["search_depth"], "advanced")

    def test_search_table_with_blank_header_and_no_extract(self):
        query = "Orion expedition on 2024-03-01? Include stations and readings."
        content = ("Orion expedition ended on March 1, 2024.\n"
                   "| | |\n|---|---|\n| Station | Reading |\n| Delta | -12 |\n")
        self.post.return_value.json.return_value = {"results": [{
            "url": "https://example.org/measurements", "published_date": "2024-03-01",
            "title": "Orion expedition stations", "content": content}]}
        with patch.dict(os.environ, PANDA_LIVE_EXTRACT="0"):
            reply = self.live(query=query).json["reply"]
        self.assertIn("Station: Delta | Reading: -12", reply)

    def test_direct_event_order_without_publication_timestamp(self):
        query = "Orion festival held today? Include prices."
        answer = "Orion festival ended March 1, 2024. Orion prices reached 42 euros."
        for mode in ("basic", "advanced"):
            self.post.return_value.json.return_value = {"answer": answer, "results": [
                {"url": "https://example.org/a", "content": answer},
                {"url": "https://example.org/b", "content": "Orion festival prices reached 98 euros."}]}
            data = self.live(mode, query).json
            self.assertIn("42 euros", data["reply"])
            self.assertNotIn("98 euros", data["reply"])
            self.assertNotIn("None", data["reply"])
            self.assertEqual(len(data["sources"]), 1)

    def test_event_disagreement_visible(self):
        claims = [f"Orion festival attendance on March 1, 2024 reached {n} visitors." for n in (75, 90)]
        self.post.return_value.json.return_value = {"answer": claims[0], "results": [
            {"url": f"https://example.org/{i}", "content": line} for i, line in enumerate(claims)]}
        reply = self.live(query="Orion festival held today?").json["reply"]
        self.assertIn("figures differ", reply)
        for claim in claims:
            self.assertIn(claim, reply)

    def test_multiple_pages_share_budget(self):
        sources = [{"url": f"https://example.org/{i}", "source": "example.org",
                    "published_date": None} for i in range(3)]
        rows = [f"Field stations \u2014 Station: North {i} | Reading: {20+i}" for i in range(8)]
        groups = [(sources[0], rows), (sources[1], ["1. Green", "2. Blue"]),
                  (sources[2], ["Weather readings reached 35 degrees.", rows[0]])]
        chosen = app.select_passages(groups, {"readings", "stations"}, None)
        self.assertEqual(len(chosen), 8)
        self.assertEqual(len({s["url"] for s, line in chosen}), 3)
        rendered = "\n".join(app.render_passages(chosen))
        self.assertLess(rendered.index("Green"), rendered.index("Blue"))
        self.assertEqual(rendered.count("Field stations"), 1)
        self.assertEqual(rendered.count("Station: North 0 "), 1)

    def test_wrong_date_breaks_context(self):
        answer = "Orion festival held March 1, 2024. Orion prices reached 900 euros."
        content = "Orion festival held March 1, 2024. Orion ended March 1, 2023. Orion prices reached 900 euros."
        self.post.return_value.json.return_value = {"answer": answer, "results": [
            {"url": "https://example.org/a", "content": content}]}
        with patch.dict(os.environ, PANDA_LIVE_EXTRACT="0"):
            reply = self.live(query="Orion festival held today? Include prices.").json["reply"]
        self.assertNotIn("900 euros", reply)

    def test_search_rows_satisfy_details_without_extract(self):
        text = ("Orion expedition held March 1, 2024.\n## Orion expedition readings\n"
                "| Station | Reading |\n|---|---|\n| North | 42 |\n"
                "Orion expedition held March 1, 2023.\n## Orion expedition readings\n"
                "| Station | Reading |\n|---|---|\n| South | 71 |\n")
        self.post.return_value.json.return_value = {"results": [
            {"url": "https://example.org/a", "content": text}]}
        reply = self.live(query="Orion expedition held today? Include readings.").json["reply"]
        self.assertIn("North", reply)
        self.assertNotIn("South", reply)

    def test_snapshot_is_independent_of_subject_and_clause_order(self):
        for mode in ("basic", "advanced"):
            for subject in ("iPhone", "Zorvex courses", "Kylune stations"):
                self.post.return_value.json.return_value = {
                    "answer": subject + " is available.",
                    "results": [{"url": "https://example.org/a", "published_date": "2023-10-12",
                                 "title": subject, "content": subject + " is available."}]}
                for query in (f"What is the latest {subject} model officially available in India as of today? "
                              "Include its launch date, starting price in India, key specifications and major improvements over its predecessor.",
                              f"Which {subject} and prices are available as of today?",
                              f"Tell me about {subject}. What is available today?",
                              f"{subject} as of today?"):
                    with self.subTest(query=query, mode=mode):
                        data = self.live(mode, query).json
                        request = self.post.call_args.kwargs["json"]
                        self.assertEqual(request["query"], query)
                        self.assertFalse(set(request) & {"time_range", "filter_by_published_date",
                                                         "start_date", "end_date", "auto_parameters"})
                        expected = subject + " is available."
                        if "launch date" in query:
                            expected += "\n\nCould not verify the requested date or price."
                        elif "prices" in query:
                            expected += "\n\nCould not verify the requested price."
                        self.assertEqual(data["reply"], expected)
                        self.assertEqual(len(data["sources"]), 1)

    def test_publication_overrides_subject_and_followup(self):
        for mode in ("basic", "advanced"):
            for query in ("News published today about prices", "Weather reports published today",
                          "Current exchange rates? Use only sources published today.",
                          "Zorvex as of today? Articles published yesterday."):
                self.post.return_value.json.return_value = {
                    "answer": "Stale", "results": [{"url": "https://example.org/old",
                    "published_date": "2023-10-01", "content": query}]}
                response = self.live(mode, query).json
                request = self.post.call_args.kwargs["json"]
                self.assertTrue(request["filter_by_published_date"])
                self.assertEqual(response["sources"], [])
                self.assertNotIn("Stale", response["reply"])
                if "yesterday" in query:
                    self.assertEqual(request["start_date"], "2024-02-29")
                else:
                    self.assertEqual(request["time_range"], "day")

    def test_followup_event_date_and_publication_are_distinct(self):
        self.post.return_value.json.return_value = {"results": []}
        self.live(query="Zorvex festival? Which events happened yesterday?")
        payload = self.post.call_args.kwargs["json"]
        self.assertIn("2024-02-29", payload["query"])
        self.assertNotIn("filter_by_published_date", payload)
        self.live(query="Zorvex papers published on 2024-02-29")
        payload = self.post.call_args.kwargs["json"]
        self.assertTrue(payload["filter_by_published_date"])
        self.assertEqual(payload["start_date"], payload["end_date"])

    @patch.dict(os.environ, PANDA_LIVE_AUTO_PARAMETERS="1")
    def test_auto_cannot_reintroduce_snapshot_time_filter(self):
        self.post.return_value.json.return_value = {"results": []}
        self.live(query="Zorvex availability as of today?")
        self.assertNotIn("auto_parameters", self.post.call_args.kwargs["json"])

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1")
    def test_regional_recovery_respects_budget(self):
        for mode in ("basic", "advanced"):
            for country, amount in (("India", "\u20b912,900"), ("Japan", "\u00a528,000")):
                query = f"Latest Orin devices available in {country} today? Include launch date and starting price."
                self.post.return_value.json.side_effect = [
                    {"answer": "US price $399. Pricing has not been confirmed.",
                     "results": [{"url": "https://example.org/us", "content":
                        "Orin devices cost $399 in the US. Orin reportedly uses a prototype."}]},
                    {"results": [{"url": "https://example.org/local", "content":
                        f"Orin launched in {country} on February 14, 2024. Orin starts at {amount} in {country}."}]}]
                data = self.live(mode, query, 2).json
                self.assertEqual(self.post.call_args.kwargs["json"]["search_depth"], "advanced")
                self.assertIn(amount, data["reply"])
                self.assertIn("February 14", data["reply"])
                self.assertNotIn("399", data["reply"])
                self.assertNotIn("prototype", data["reply"])
                self.assertEqual([s["url"] for s in data["sources"]], ["https://example.org/local"])

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1")
    def test_supported_local_answer_no_retry(self):
        line = "Zendo launched in France on February 12, 2024 at \u20ac299."
        self.post.return_value.json.return_value = {"answer": "Zendo might cost $990.",
            "results": [{"url": "https://example.org/a", "content": line + " " + line}]}
        reply = self.live(query="Current Zendo price in France? Include launch date.").json["reply"]
        self.assertEqual(reply, line)

    @patch.dict(os.environ, PANDA_LIVE_RETRY="1")
    def test_failed_recovery_preserves_only_supported_claims(self):
        self.post.return_value.json.side_effect = [{"answer": "Zendo costs $999 in Canada.",
            "results": [{"url": "https://example.org/a", "content":
                "Zendo is available in Canada. Zendo is expected to cost $777 in Canada."}]},
            app.requests.Timeout("test-token")]
        reply = self.live("advanced", "Current Zendo price in Canada?", 2).json["reply"]
        self.assertIn("available in Canada", reply)
        self.assertIn("Could not verify", reply)
        self.assertNotIn("$", reply)

    def test_snapshot_rejects_speculation_and_unrelated_price(self):
        self.post.return_value.json.return_value = {"answer": "Zendo is officially priced at $299.",
            "results": [{"url": "https://example.org/a", "content":
                "Zendo is tipped to launch in Canada at $299. Other devices cost $900 in Canada."}]}
        reply = self.live(query="Current Zendo price in Canada?").json["reply"]
        self.assertNotIn("$", reply)
        self.assertIn("No Live Search results", reply)

    def test_current_disagreement_does_not_choose_provider_amount(self):
        self.post.return_value.json.return_value = {
            "answer": "Zendo costs 120 euros in France.",
            "results": [{"url": f"https://example.org/{n}", "content": f"Zendo costs {n} euros in France."}
                        for n in (120, 140)]}
        reply = self.live(query="Current Zendo price in France?").json["reply"]
        self.assertIn("disagree", reply)
        self.assertNotIn("120", reply)
        self.assertNotIn("140", reply)

    def test_generated_prose_survives_question_rewording(self):
        for subject, field, value in [
                ("Orion expedition", "leaders", "Mira and Teo"),
                ("Vela conference", "speakers", "Isha and Ravi"),
                ("Lumen software", "platforms", "Linux and Windows"),
                ("Arden library", "hours", "9 AM to 4 PM")]:
            answer = f"{subject} is active. The {field} are {value}."
            self.post.return_value.json.return_value = {
                "answer": answer, "results": [{"url": "https://example.org/report", "title": subject,
                "content": f"## Overview\n{subject} is active.\n| {field} | {value} |"}]}
            for query in (f"Tell me about {subject} and its {field}?",
                          f"Tell me about {subject}. Include {field}.",
                          f"What is the current status of {subject}? Include {field}."):
                for mode in ("basic", "advanced"):
                    with self.subTest(mode=mode, query=query):
                        self.assertEqual(self.live(mode, query).json["reply"], answer)

    def test_default_budget_is_one_request(self):
        with patch.dict(os.environ):
            for flag in ("PANDA_LIVE_RETRY", "PANDA_LIVE_EXTRACT"):
                os.environ.pop(flag, None)
            for mode in ("basic", "advanced"):
                for query in ("Orion festival held today? Include results.",
                              "Current Orion price in Canada?", "Orion news today"):
                    self.post.return_value.json.return_value = {
                        "results": [{"url": "https://example.org/a", "title": "Orion festival",
                                     "published_date": "2024-03-01"}]}
                    self.assertEqual(self.live(mode, query).status_code, 200)
                    self.assertEqual(self.post.call_args.args[0], "https://api.tavily.com/search")

    def test_same_prompt_uses_fresh_provider_response(self):
        query = "Current status of Argo? Include updates."
        for status in ("open", "closed"):
            answer = f"Argo is {status}."
            self.post.return_value.json.return_value = {"answer": answer, "results": [
                {"url": "https://example.org/report", "title": "Argo updates", "content": status}]}
            self.assertEqual(self.live(query=query).json["reply"], answer)

    def test_missing_price_keeps_supported_summary(self):
        self.post.return_value.json.return_value = {
            "answer": "Nova supports wireless charging. Nova costs $499 in the US.",
            "results": [{"url": "https://example.org/report", "title": "Nova features",
                         "content": "Nova features: wireless charging. Nova supports wireless charging."}]}
        reply = self.live(query="Current Nova price in India? Include features.").json["reply"]
        self.assertIn("wireless charging", reply)
        self.assertNotIn("$499", reply)
        self.assertIn("Could not verify", reply)

    def test_currency_abbreviation_is_not_a_sentence_boundary(self):
        self.assertEqual(app.live_sentences("Cost is Rs. 1200. More details."),
                         ["Cost is Rs. 1200.", "More details."])

    def test_normal_history(self):
        with patch.object(app, "get_profile_context", return_value=""), patch.object(
                app, "needs_search", return_value=True):
            for body in ({"message": "hello"}, {"message": "again", "search_mode": "normal"}):
                self.assertEqual(self.client.post("/chat", json=body).json["reply"], "Normal reply")
        self.assertEqual(self.groq.call_args.args[0][-2]["content"], "Normal reply")
        self.assertEqual(self.memory.call_count, 2)
        self.assertEqual(self.search.call_count, 2)
        self.post.assert_not_called()

    @patch.dict(os.environ, TAVILY_API_KEY2="second")
    def test_provider_credit_denial_stops_without_retry(self):
        for status in (432, 433):
            self.post.return_value.status_code = status
            response = self.live()
            self.assertEqual(response.status_code, 429)
            self.assertIn("credit limit", response.json["error"])
        self.assertEqual(self.post.call_count, 2)

    def test_budget_last_credits_and_refresh(self):
        account = self.usage.return_value.json.return_value["account"]
        account["plan_usage"] = 998
        self.post.return_value.json.return_value = {"results": []}
        with patch.object(app.time, "monotonic", return_value=100) as clock:
            self.assertEqual(self.live().status_code, 200)
            self.assertEqual(self.live(expected_calls=0).status_code, 429)
            self.assertEqual(app.fetch_evidence([{"url": "https://example.org"}], "test-token"), {})
            self.assertEqual(self.post.call_count, 1)
            account["plan_usage"] = 0
            clock.return_value = 161
            self.assertEqual(self.live().status_code, 200)

    @patch.dict(os.environ, TAVILY_REQUESTS_PER_MINUTE="15", TAVILY_API_KEY2="second")
    def test_shared_rolling_limit(self):
        self.post.return_value.json.return_value = {"results": []}
        with patch.object(app.time, "monotonic", return_value=100) as clock:
            for _ in range(13):
                self.assertEqual(self.live().status_code, 200)
            self.assertEqual(self.live(expected_calls=0).status_code, 429)
            self.assertEqual(self.usage.call_count + self.post.call_count, 15)
            clock.return_value = 161
            self.assertEqual(self.live().status_code, 200)

    def test_unverified_usage_and_key_cap(self):
        self.usage.return_value.json.return_value = {}
        self.assertEqual(self.live(expected_calls=0).status_code, 503)
        self.usage.return_value.json.return_value = {
            "account": {"plan_usage": 5, "plan_limit": 1000}, "key": {"limit": 6, "usage": 5}}
        self.assertEqual(self.live(expected_calls=0).status_code, 429)
        self.post.assert_not_called()

    def test_calendar_comparison_uses_local_day(self):
        self.post.return_value.json.return_value = {
            "answer": "Tomorrow is March 3, 2024.",
            "results": [{"url": "https://example.org/calendar",
                         "content": "The equinox is on March 3, 2024 in India."}]}
        result = self.live(query="What date is tomorrow in India and is it the equinox in IST?").json
        self.assertIn("02 March 2024", result["reply"])
        self.assertIn("No,", result["reply"])
        self.assertNotIn("Tomorrow is March 3", result["reply"])
        self.assertIn("29 February 2024", self.live(query="What was yesterday's date?", expected_calls=0).json["reply"])

    def test_price_rank_filters_wrong_edition_and_navigation(self):
        self.post.return_value.json.return_value = {"results": [
            {"url": "https://example.org/a", "content":
             "View matches ABC 2025 most expensive sale $90. ABC 2024 costliest sale $85."},
            {"url": "https://example.org/b", "content":
             "At the ABC 2025 auction the most expensive painting was Luna, sold to Nova for $77 on December 16, 2024."}]}
        for phrase in ("highest bid", "costliest", "most expensive"):
            result = self.live(query=f"What was the {phrase} at the ABC 2025 auction? Include price.").json
            self.assertIn("$77", result["reply"])
            self.assertNotIn("$85", result["reply"])
            self.assertEqual([s["url"] for s in result["sources"]], ["https://example.org/b"])

    def test_price_units_and_conflicts(self):
        self.assertEqual(app.ranked_amounts("ABC 2027 Rs 28 crore"),
                         app.ranked_amounts("INR 28.00 cr"))
        self.assertNotEqual(app.ranked_amounts("28 lakh"), app.ranked_amounts("28 crore"))
        self.assertFalse(app.ranked_amounts("ABC 2027"))
        line = "At ABC 2027 the costliest painting was Luna Nova for Rs 28 crore."
        item = {"url": "https://example.org/a", "content": line + " " + line.replace("28", "27")}
        self.post.return_value.json.return_value = {"answer": line, "results": [item]}
        query = "What was the most expensive painting at ABC 2027? Include price."
        result = self.live(query=query).json
        self.assertIn("different amounts", result["reply"])
        self.assertEqual(len(result["sources"]), 1)
        self.post.return_value.json.return_value["results"].append(
            {"url": "https://example.net/b", "content": line.replace("28", "28.00")})
        self.assertIn("Luna Nova", self.live(query=query).json["reply"])

    def test_visual_requests_no_unwanted_widgets(self):
        for q in ("Tell me about Hyderabad", "Compare revenue across countries",
                  "Explain how to draw a graph", "Show the data without a chart",
                  "Show a map and a chart", "Who won the highest bid?"):
            self.assertIsNone(app.requested_visual(q))
        with patch.object(app, "get_profile_context", return_value=""), patch.object(app, "needs_search", return_value=False):
            self.groq.return_value = "Location\nSHOW_MAP: River Town"
            for q, expected in [("Tell me about River Town", None), ("Show River Town on a map", "map")]:
                r = self.client.post("/chat", json={"message": q})
                self.assertEqual(r.json["widget_type"], expected)
                self.assertEqual(r.json["reply"], "Location")
            self.groq.return_value = "A: 10\nB: 20\nSHOW_CHART: values"
            r = self.client.post("/chat", json={"message": "Show a chart of market shares"})
            self.assertIsNone(r.json["widget_type"])
        self.post.assert_not_called()

    def test_visual_local_data_both_modes(self):
        for mode in ("live", "normal"):
            for q, visual, kind in [
                ("Create a pie chart with Red 40%, Blue 60%", "auto", "chart"),
                ("A: 2, B: 7", "chart", "chart"),
                ("Map: 34.125 S, 18.456 E", "auto", "map")]:
                r = self.client.post("/chat", json={"message": q, "search_mode": mode, "visual": visual})
                self.assertEqual(r.json["widget_type"], kind)
                if kind == "map":
                    self.assertEqual(r.json["widget_data"]["lat"], -34.125)
                self.assertFalse(r.json["searched"])
        self.post.assert_not_called()
        self.usage.assert_not_called()
        self.groq.assert_not_called()

    def test_live_chart_evidence_and_controls(self):
        q = "Compare factory outputs visually"
        for excerpt, expected in [("Alpha: 12 kg; Beta: 8 kg", "chart"),
                                  ("Alpha: 120 kg; Beta: 8 kg", None),
                                  ("Alpha: 12 kg; Beta: 8 lb", None)]:
            self.post.return_value.json.return_value = {"answer": "Alpha: 12 kg\nBeta: 8 kg",
                "results": [{"url": "https://example.org/table", "content": excerpt}]}
            r = self.live(query=q).json
            self.assertEqual(r["widget_type"], expected)
            if expected:
                self.assertEqual(r["widget_data"]["datasets"][0]["data"], [12, 8])
        r = self.client.post("/chat", json={"message": q, "search_mode": "live", "visual": "text"})
        self.assertIsNone(r.json["widget_type"])
        self.assertEqual(self.post.call_args.kwargs["json"]["query"], q)

    def test_live_coordinates_need_matching_evidence(self):
        for content, expected in [("17.385 N, 78.486 E", "map"), ("17.385 S, 78.486 E", None)]:
            self.post.return_value.json.return_value = {"answer": "Place: 17.385 N, 78.486 E",
                "results": [{"url": "https://example.org/place", "content": content}]}
            r = self.live(query="Show the venue on a map").json
            self.assertEqual(r["widget_type"], expected)
            self.assertIn("Place", r["reply"])
        self.assertIsNone(app.supplied_visual("Map: 99.999, 188.123", "map"))

    @patch.object(app, "get_profile_context", return_value="")
    def test_normal_map_only_no_news(self, profile):
        self.groq.return_value = "SHOW_MAP: River Town, India"
        result = self.client.post("/chat", json={"message": "Show River Town, India on a map."}).json
        self.assertEqual(result["reply"], "Map of River Town, India.")
        self.assertEqual(result["widget_type"], "map")
        self.assertEqual(result["sources"], [])
        self.assertFalse(result["searched"])
        with self.client.session_transaction() as user_session:
            key = (user_session["uid"], "default")
        self.assertNotIn("SHOW_MAP", app.chat_histories[key][-1]["content"])
        self.search.assert_not_called()
        self.reference.assert_not_called()

    @patch.object(app, "get_profile_context", return_value="")
    def test_normal_chart_references(self, profile):
        self.groq.return_value = "North Peak: 8848.86\nSouth Peak: 8611\nSHOW_CHART: comparison"
        self.reference.return_value = [dict(title="Heights", url="https://example.org/heights",
            summary="North Peak rises to 8,848.86 metres. South Peak is 8,611 meters high.")]
        q = "Create a bar chart comparing the heights of North Peak and South Peak in metres."
        r = self.client.post("/chat", json={"message": q}).json
        self.assertEqual(r["widget_data"]["datasets"][0]["data"], [8848.86, 8611])
        self.assertEqual(r["widget_data"]["datasets"][0]["label"], "m")
        self.search.assert_not_called()
        self.reference.assert_called_once()
        self.post.assert_not_called()

    def test_live_rounded_measurements(self):
        self.post.return_value.json.return_value = {
            "answer": "North Peak: 8,849 m\nSouth Peak: 8,611 m",
            "results": [{"url": "https://example.org/h",
                         "content": "North Peak stands at 8848.86 metres. South Peak is 8611 meters."}]}
        q = "Create a chart comparing the heights of North Peak and South Peak in metres."
        result = self.live(query=q).json
        self.assertEqual(result["widget_data"]["datasets"][0]["data"], [8849, 8611])
        for other in ("South Peak is 8,611 feet", "South Peak is 8,610 metres",
                      "South Peak and East Peak are 8611 m", "South Peak is not 8611 m"):
            self.post.return_value.json.return_value["results"][0]["content"] = "North Peak: 8849 m. " + other
            self.assertIsNone(self.live(query=q).json["widget_type"])

    def test_live_prose_chart_with_unrelated_result(self):
        q = "Show a chart comparing the heights of Hill One and Hill Two in metres."
        self.post.return_value.json.return_value = {
            "answer": "Hill One is 480 m high and Hill Two is 730 m high.",
            "results": [
                {"url": "https://example.org/help", "content": "How to make a chart"},
                {"url": "https://example.org/sites", "content": "Hill One: 480 m; Hill Two: 730 m"}]}
        result = self.live(query=q).json
        self.assertEqual(result["widget_data"]["datasets"][0]["data"], [480, 730])
        self.assertEqual([s["url"] for s in result["sources"]], ["https://example.org/sites"])
        self.groq.assert_not_called()

    def test_live_table_preserves_rows(self):
        q = "Show a chart comparing the heights of East Bluff and West Bluff in metres."
        table = "| Site | Height (m) |\n|---|---|\n| East Bluff | 1800 |\n| West Bluff | 2200 |"
        self.post.return_value.json.return_value = {
            "answer": table,
            "results": [{"url": "https://example.org/table", "content": table}]}
        result = self.live(query=q).json
        self.assertEqual(result["widget_data"]["datasets"][0]["data"], [1800, 2200])
        self.groq.assert_not_called()
        self.post.assert_called_once()
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["max_results"], 12)
        self.assertEqual(payload["chunks_per_source"], 3)

    def test_live_recovers_chart_when_provider_omits_rows(self):
        q = "Show a chart comparing the heights of East Bluff and West Bluff in metres."
        self.post.return_value.json.return_value = {
            "answer": "Insufficient data to compare.",
            "results": [{"url": "https://example.org/measurements",
                         "content": "East Bluff: 1800 m. West Bluff: 2200 m."}]}
        result = self.live(query=q).json
        self.assertEqual(result["widget_data"]["datasets"][0]["data"], [1800, 2200])
        self.assertIn("West Bluff: 2200 m", result["reply"])
        self.groq.assert_not_called()

    def test_live_coordinate_precision(self):
        data = {"answer": "Tower at 48.858222° N latitude and 2.294500° E longitude, also 48.8584° N, 2.2945° E.",
                "results": [{"url": "https://example.org/geo", "content": "Coordinates: 48.8583, 2.2946"}]}
        self.post.return_value.json.return_value = data
        q = "Show the tower on a map"
        self.assertEqual(self.live(query=q).json["widget_type"], "map")
        data["answer"] += " Another town: 50.0001, 2.2945."
        self.assertIsNone(self.live(query=q).json["widget_type"])

    def tokens(self):
        return [c.kwargs["headers"]["Authorization"] for c in self.post.call_args_list]

    @patch.dict(os.environ, TAVILY_API_KEY1="one", TAVILY_API_KEY2="two", TAVILY_API_KEY3="three")
    def test_round_robin(self):
        self.post.return_value.json.return_value = {"results": []}
        for _ in range(4):
            self.assertEqual(self.live().status_code, 200)
        self.assertEqual(self.tokens(), ["Bearer one", "Bearer two", "Bearer three", "Bearer one"])

    @patch.dict(os.environ, TAVILY_API_KEY2="two", TAVILY_API_KEY3=" two ")
    def test_invalid_key_cooldown(self):
        ok = self.post.return_value
        ok.json.return_value = {"results": []}
        self.post.side_effect = [unittest.mock.Mock(status_code=401), ok, ok]
        self.assertEqual(self.live(expected_calls=2).status_code, 200)
        self.assertEqual(self.live().status_code, 200)
        self.assertEqual(self.tokens(), ["Bearer test-token", "Bearer two", "Bearer two"])
        with patch.object(app.time, "monotonic", return_value=app.time.monotonic()+301):
            self.assertEqual(set(app.tavily_candidates()), {"test-token", "two"})

    @patch.dict(os.environ, TAVILY_API_KEY3="three")
    def test_connect_timeout_and_rate_limit(self):
        ok = self.post.return_value
        ok.json.return_value = {"results": []}
        self.post.side_effect = [app.requests.ConnectTimeout(), ok, unittest.mock.Mock(status_code=429)]
        self.assertEqual(self.live(expected_calls=2).status_code, 200)
        self.assertEqual(self.live().status_code, 429)
        self.assertEqual(self.tokens(), ["Bearer test-token", "Bearer three", "Bearer three"])

    def test_public_assets(self):
        for path, status in [("/", 200), ("/script.js", 200), ("/static/js/canvas.js", 200),
                             ("/.env", 404), ("/.env.example", 404)]:
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, status, path)
