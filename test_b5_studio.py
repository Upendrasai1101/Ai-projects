import unittest
from unittest.mock import Mock, patch
import app
import media_generator as media


class TestB5Studio(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def test_capabilities_no_generation(self):
        self.assertEqual(self.client.get("/studio-capabilities").json,
                         {"discovery":["image","video","audio"],"generation":[]})

    def test_generation_never_falls_back_to_stock(self):
        with patch.object(app, "discover_media") as discover:
            response = self.client.post("/generate-media",json={"type":"image","prompt":"a landscape"})
        self.assertEqual(response.status_code,503)
        self.assertFalse(response.json["generated"])
        discover.assert_not_called()

    def test_discovery_validates_input_before_dispatch(self):
        for body in [None,[],{"type":"other","prompt":"test"},{"type":"image","prompt":""},
                     {"type":"image","prompt":1},{"type":"video","prompt":"x"*501}]:
            with patch.object(app,"discover_media") as dispatch:
                response=self.client.post("/discover-media",json=body)
                self.assertEqual(response.status_code,400)
                dispatch.assert_not_called()

    def test_discovery_provenance_for_every_type(self):
        for kind,source in [("image","unsplash"),("video","pexels"),("audio","cdn")]:
            with patch.object(media,"discover_"+kind,return_value={"type":kind,"source":source,"url":"https://example.invalid/test"}) as handler:
                response=self.client.post("/discover-media",json={"type":kind,"prompt":" sample "})
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.json["mode"],"discovery")
                self.assertFalse(response.json["generated"])
                self.assertEqual(response.json["source"],source)
                handler.assert_called_once_with("sample")

    def test_discovery_error_not_fake_success(self):
        with patch.object(media,"discover_image",return_value={"error":"Unavailable","details":"private debug"}):
            response=self.client.post("/discover-media",json={"type":"image","prompt":"test"})
        self.assertEqual(response.status_code,502)
        self.assertEqual(response.json,{"error":"Unavailable"})

    def test_image_search_does_not_call_generation_provider(self):
        result=Mock(status_code=200)
        result.json.return_value={"results":[{"urls":{"regular":"https://example.invalid/photo.jpg"}}]}
        with patch.object(media,"_UNSPLASH_KEY","mock"),patch.object(media.requests,"get",return_value=result) as get,patch.object(media.requests,"post") as post:
            data=media.discover_media("image","landscape")
        self.assertEqual(data["source"],"unsplash")
        self.assertFalse(data["generated"])
        post.assert_not_called()
        get.assert_called_once()


if __name__ == "__main__":
    unittest.main()
