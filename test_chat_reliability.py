"""Offline checks for chat routing, comparison evidence and mail drafts."""
import json
import unittest

import app
from modules.mail.mail_prompts import build_pitch_prompt, verified_contacts
from visual_requests import comparison_text, sourced_visual


class Reliability(unittest.TestCase):
    def test_word_boundaries(self):
        self.assertFalse(app.needs_search("Java arrays"))
        self.assertTrue(app.needs_search("Hi, latest RR news?"))

    def test_duplicate_rows(self):
        row = dict(label="Alpha", value=42, unit="km")
        self.assertEqual(comparison_text(json.dumps(dict(rows=[row, row]))), "Alpha: 42 km")
        other = dict(row, value=41)
        self.assertIn("Conflicting", comparison_text(json.dumps(dict(rows=[row, other]))))

    def test_evidence(self):
        def chart(metric="mean", extra=""):
            return sourced_visual("chart", "Compare mean diameters of Alpha and Beta in km",
                                  "Alpha: 42 km\nBeta: 35 km",
                                  [{"content": f"Alpha {metric} diameter: 42 km. Beta mean diameter: 35 km. {extra}"}])
        self.assertTrue(chart())
        self.assertIsNone(chart("polar"))
        self.assertIsNone(chart(extra="Alpha mean diameter: 45 km."))

    def test_pitch(self):
        data = dict(sender_skills="Kotlin", sender_project="Atlas", target_job="Developer",
                    recipient="Morgan", contact="me@example.org")
        for value in list(data.values())[:4]:
            self.assertIn(value, build_pitch_prompt(data))
        draft = "2026-12-20\nme@example.org\nEmail: fake@example.org\nPhone: +91 9876543210"
        self.assertEqual(verified_contacts(draft, data), "2026-12-20\nme@example.org")

    def test_cluster_with_outlier_guard(self):
        points = "-33.85681, 151.21514 and -33.8568, 151.2153, -33.856159, 151.215256, and -33.8571, 151.2149"
        sources = [{"content": "-33.8568, 151.2153"}]
        self.assertTrue(sourced_visual("map", "show site on map", points, sources))
        self.assertIsNone(sourced_visual("map", "show site on map", points + " or 51.1000, 2.3456", sources))

    def test_comparison_formats(self):
        q = "Show a chart comparing the heights of North Ridge and West Ridge in metres."
        text = "North Ridge is 1,245 m high and West Ridge is 978 metres high."
        table = "| Site | Height (m) |\n|---|---|\n| North Ridge | 1245 |\n| West Ridge | 978 |"
        conflicting = table + "\nWest Ridge is 990 m high."
        self.assertIsNone(sourced_visual("chart", q, text, [{"content": conflicting}]))
        for answer in (text, table, "- North Ridge: 1245 m\n- West Ridge: 978 m"):
            for source in (text, table):
                widget = sourced_visual("chart", q, answer, [{"content": source}])
                self.assertEqual(widget["datasets"][0]["data"], [1245, 978])
        for bad in (text.replace("978", "979"), text.replace("metres", "feet"),
                    text.replace("West", "East"), text.replace("is 978", "is not 978")):
            self.assertIsNone(sourced_visual("chart", q, text, [{"content": bad}]))

    def test_source_relevance(self):
        from visual_requests import comparison_sources
        q = "Show a bar chart comparing the mean diameters of Aster and Birch in km."
        rows = [{"title": "How to plot a bar chart"}, {"content": "Aster and Birch diameters"}]
        self.assertEqual(comparison_sources(q, rows), rows[1:])

    def test_alternate_units_and_rounding_in_both_directions(self):
        q = "Show a chart comparing the heights of Blue Hill and Green Hill in metres."
        source = [{"content": "Blue Hill: 4,052 ft (1235.06 m). Green Hill: 2,100 m."},
                  {"content": "Blue Hill: 1235 m. Green Hill: 2100 m."}]
        for answer in ("Blue Hill: 1235.06 m\nGreen Hill: 2100 m",
                       "Blue Hill: 1235 m\nGreen Hill: 2100 m"):
            self.assertIsNotNone(sourced_visual("chart", q, answer, source))
        source.append({"content": "Blue Hill: 1238 m."})
        self.assertIsNone(sourced_visual("chart", q, answer, source))

    def test_metric_heading_and_incompatible_metrics(self):
        q = "Show a chart comparing mean diameters of Cobalt and Jade in km."
        answer = "Cobalt: 3400 km\nJade: 5200 km"
        for content in ("Mean diameters:\nCobalt: 3400 km\nJade: 5200 km",
                        "Mean diameters: Cobalt: 3400 km; Jade: 5200 km"):
            self.assertIsNotNone(sourced_visual("chart", q, answer, [{"content": content}]))
        self.assertIsNone(sourced_visual("chart", q, answer, [{"content":
            "Mean diameters:\nCobalt: 3400 km\nJade polar diameter: 5200 km"}]))
        self.assertIsNone(sourced_visual("chart", q, answer, [{"content":
            "Equatorial diameters:\nCobalt: 3400 km\nJade: 5200 km"}]))

    def test_filtered_sources_and_partial_reply(self):
        from visual_requests import comparison_sources, checked_chart_reply
        q = "Show a chart comparing the heights of Blue Hill and Green Hill in metres."
        sources = [{"title": "Blue Hill quiz", "content": "What is Blue Hill?"},
                   {"title": "Measured elevation", "content": "Blue Hill: 1235 m."}]
        self.assertEqual(comparison_sources(q, sources), sources[1:])
        answer = "Blue Hill: 1235 m\nGreen Hill: 2100 m"
        self.assertIsNone(sourced_visual("chart", q, answer, sources))
        reply = checked_chart_reply(answer, None, q, sources)
        self.assertIn("Blue Hill: 1235 m", reply)
        self.assertIn("Green Hill", reply)
        self.assertNotIn("2100", reply)
        sources.append({"content": "Blue Hill: 1500 m."})
        reply = checked_chart_reply(answer, None, q, sources)
        self.assertNotIn("1235", reply)
        self.assertIn("disagree", reply)
        reply = checked_chart_reply("No comparison available.", None, q, sources[:2])
        self.assertIn("Blue Hill: 1235 m", reply)
        self.assertIn("Green Hill", reply)

    def test_year_and_metric_boundaries(self):
        q = "Show a chart comparing mean diameters of Alpha and Beta in km in 2024."
        from visual_requests import _supported
        self.assertTrue(_supported("Alpha", "", "3400", "km",
                                  ["Mean diameters (2024):\nAlpha: 3400 km"], q))
        self.assertFalse(_supported("Alpha", "", "3400", "km",
                                   ["Mean diameters (2023):\nAlpha: 3400 km"], q))
        self.assertFalse(_supported("Alpha", "", "3400", "km",
                                   ["Beta mean diameter: 5200 km and Alpha polar diameter: 3400 km"], q))

    def test_geographical_name_variants_and_measurement_punctuation(self):
        from visual_requests import visual_query, comparison_names
        q = "Show a chart comparing the heights of Mount Cedar and Mount Birch in metres."
        sources = [{"content": "Cedar (2300 m); Mt. Birch, standing at 1800 m."}]
        answer = "Cedar: 2300 m\nBirch: 1800 m"
        widget = sourced_visual("chart", q, answer, sources)
        self.assertEqual(widget["datasets"][0]["data"], [2300, 1800])
        self.assertNotIn("chart", visual_query(q, "chart"))
        rivers = "Show a chart comparing lengths of Alder and Cedar rivers in km."
        self.assertEqual(comparison_names(rivers), ["Alder", "Cedar river"])
        self.assertIsNotNone(sourced_visual("chart", rivers, "Alder: 350 km\nCedar: 280 km",
                                           [{"content": "Alder: 350 km; Cedar River: 280 km."}]))
        self.assertIsNone(sourced_visual("chart", q, answer,
                                        [{"content": "Cedar: 2300 m; Cedar: 1800 m."}]))

    def test_radius_cannot_verify_diameter_even_in_fallback(self):
        from visual_requests import checked_chart_reply, _supported
        q = "Show a chart comparing the mean diameters of Aster and Birch in km."
        for content in ("Mean values: Aster: 2439.7 km radius.",
                        "Mean diameters: Aster: 2439.7 km radius.",
                        "Aster: 2439.7 km mean radius.",
                        "Mean values: Aster: 2439.7 km."):
            self.assertFalse(_supported("Aster", "", "2439.7", "km", [content], q))
            reply = checked_chart_reply("Aster: 2439.7 km", None, q, [{"content": content}])
            self.assertNotIn("2439.7", reply)
        self.assertTrue(_supported("Aster", "", "4879.4", "km",
                                  ["Mean diameters: Aster: 4879.4 km."], q))

    def test_extended_landmark_with_independent_agreement(self):
        points = "12.34560, 45.67890 or 12.34900, 45.68000"
        sources = [{"content": "12.345600, 45.678900"}, {"content": "12.34561, 45.67891"}]
        self.assertIsNotNone(sourced_visual("map", "Show the viaduct on a map", points, sources))
        self.assertIsNone(sourced_visual("map", "Show the viaduct on a map", points, sources[:1]))
        self.assertIsNone(sourced_visual("map", "Show the viaduct on a map",
                                        points + " or 20.1000, 55.1000", sources))

    def test_unsupported_project_claims(self):
        from modules.mail.mail_prompts import grounded_pitch
        data = dict(sender_name="Alex", sender_skills="SQL", sender_project="Library catalog",
                    target_job="Backend Intern", recipient="Hiring Team")
        draft = grounded_pitch("Alex built REST APIs and reduced latency by 40%.", data)
        for value in data.values():
            self.assertIn(value, draft)
        self.assertNotIn("REST", draft)
        self.assertNotIn("40", draft)
