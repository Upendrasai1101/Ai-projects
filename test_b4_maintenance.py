import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import app
import file_processor as fp
import memory
import user_profile as profile


class TestB4(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "documents").mkdir()
        self.addCleanup(self.tmp.cleanup)
        for obj, name, replacement in [
            (profile, "MEMORY_DIR", str(self.root / "profiles")),
            (app, "UPLOAD_DIR", str(self.root)),
            (app, "chat_histories", {}),
        ]:
            p = patch.object(obj, name, replacement)
            p.start()
            self.addCleanup(p.stop)
        self.a = app.app.test_client()
        self.b = app.app.test_client()

    def test_profiles_isolated(self):
        for client, name in [(self.a, "Ada"), (self.b, "Lin")]:
            self.assertEqual(client.post("/profile", json={"name": name}).status_code, 200)
        self.assertEqual(self.a.get("/memory").json["memory"], {"name":"Ada"})
        self.assertEqual(self.b.get("/memory").json["memory"], {"name":"Lin"})
        self.a.post("/memory/clear")
        self.assertEqual(self.a.get("/memory").json["memory"], {})
        self.assertEqual(self.b.get("/memory").json["memory"], {"name":"Lin"})

    def test_profile_atomic_write_failure(self):
        self.a.post("/profile", json={"name":"Ada"})
        with patch.object(profile.os, "replace", side_effect=OSError):
            self.assertEqual(self.a.post("/profile", json={"name":"Lin"}).status_code,500)
        self.assertEqual(self.a.get("/memory").json["memory"]["name"], "Ada")
        self.assertEqual(len(list((self.root/"profiles").iterdir())), 1)

    def test_profile_corrupt_preserved(self):
        self.a.post("/profile", json={"name":"Ada"})
        path = next((self.root/"profiles").glob("*.json"))
        path.write_text("bad", encoding="utf-8")
        self.assertEqual(self.a.get("/memory").json["memory"], {})
        self.assertEqual(self.a.post("/profile", json={"name":"Lin"}).status_code,500)
        self.assertEqual(path.read_text(), "bad")

    def test_history_same_id_two_clients(self):
        with self.a:
            self.a.get("/profile")
            key_a = app._conversation_key("same")
            app._save_turn(key_a, "private alpha", "answer")
        with self.b:
            self.b.get("/profile")
            key_b = app._conversation_key("same")
            app._save_turn(key_b, "private beta", "answer")
        self.assertNotEqual(key_a,key_b)
        self.assertNotIn("beta", str(app._conversation_context(key_a)))
        self.a.post("/reset",json={"session_id":"same"})
        self.assertFalse(app._conversation_context(key_a))
        self.assertTrue(app._conversation_context(key_b))

    def test_memory_gate_skips_generic(self):
        with patch.object(memory,"extract_with_llm") as extract:
            for message in ["Explain Java", "What is my name?", "My password is abc", "Pretend my name is Ada"]:
                memory.extract_and_save_memory(message,"fake",Mock())
            extract.assert_not_called()

    def test_memory_grounding(self):
        response = Mock(status_code=200)
        response.json.return_value = {"choices":[{"message":{"content":json.dumps({"name":"Ada","skills":"invented","other":"Ada"})}}]}
        with patch("requests.post",return_value=response):
            self.assertEqual(memory.extract_with_llm("My name is Ada","fake"), {"name":"Ada"})

    def test_mixed_bracket_success(self):
        with patch.object(fp,"process_file",side_effect=[("[Page 1]\nalpha","PDF"),("[Image Analysis]: beta","Image"),("[Audio: missing key]","Audio")]):
            result = fp.process_mixed_files([("a","a.pdf"),("b","b.png"),("c","c.mp3")],"summarize")
        self.assertIn("alpha", result)
        self.assertIn("beta", result)
        self.assertIn("Extraction unavailable",result)

    def test_context_relevance(self):
        result = fp.select_file_context("ordinary paragraph "*1500+"uniquekeyword result", "uniquekeyword", 3000)
        self.assertIn("uniquekeyword",result)
        self.assertLess(len(result), 3100)

    def test_word_table(self):
        from docx import Document
        doc = Document()
        doc.add_paragraph("Overview")
        doc.add_table(1,2).rows[0].cells[1].text = "table result"
        path = self.root/"demo.docx"
        doc.save(path)
        self.assertFalse(fp.validate_upload(path,path.name))
        self.assertIn("table result",fp.extract_word(path))

    def test_excel_blank_cells(self):
        import openpyxl
        wb = openpyxl.Workbook()
        wb.active.append(["A",None,"C"])
        path = self.root/"demo.xlsx"
        wb.save(path)
        self.assertFalse(fp.validate_upload(path,path.name))
        self.assertIn("A | | C", fp.extract_excel(path))

    def test_ppt_table(self):
        from pptx import Presentation
        from pptx.util import Inches
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        table = slide.shapes.add_table(1,1, Inches(1), Inches(1), Inches(3), Inches(1)).table
        table.cell(0,0).text = "table result"
        path = self.root/"demo.pptx"
        prs.save(path)
        self.assertFalse(fp.validate_upload(path,path.name))
        self.assertIn("table result",fp.extract_pptx(path))

    def test_upload_reject_invalid(self):
        with patch.object(app,"process_file") as process:
            result = self.a.post("/upload",data={"files":(io.BytesIO(b"not pdf"),"demo.pdf")})
            self.assertEqual(result.status_code,400)
            process.assert_not_called()
        self.assertFalse(list((self.root/"documents").iterdir()))

    def test_upload_failure_cleanup(self):
        with patch.object(app,"process_file",return_value=("[PDF extraction failed.]","PDF")):
            result = self.a.post("/upload",data={"files":(io.BytesIO(b"%PDF-1.4"),"demo.pdf")})
        self.assertEqual(result.status_code,422)
        self.assertFalse(list((self.root/"documents").iterdir()))

    def test_upload_duplicate_names_and_context(self):
        def extract(path, name, question=""):
            return ("[Page 1] "+Path(path).read_bytes().decode(),"PDF")
        with patch.object(fp,"process_file",side_effect=extract), patch.object(app,"ask_ai",return_value="Synthetic reply") as ask:
            result=self.a.post("/upload",data={"session_id":"same","question":"Compare files",
                "files":[(io.BytesIO(b"%PDF-1.4 alpha"),"same.pdf"),(io.BytesIO(b"%PDF-1.4 beta"),"same.pdf")]})
        self.assertEqual(result.status_code,200)
        self.assertIn("alpha",str(ask.call_args))
        self.assertIn("beta",str(ask.call_args))
        self.assertFalse(list((self.root/"documents").iterdir()))
        with self.a:
            self.a.get("/profile")
            self.assertIn("alpha",str(app._conversation_context(app._conversation_key("same"))))
        with self.b:
            self.b.get("/profile")
            self.assertFalse(app._conversation_context(app._conversation_key("same")))

    def test_audio_video_upload_rejected(self):
        with patch.object(app, "process_file") as process:
            for ext in ("wav", "mp3", "ogg", "mp4", "avi", "mov"):
                self.assertFalse(fp.allowed_file("test." + ext))
                response = self.a.post("/upload", data={"files": (io.BytesIO(b"test"), "test." + ext)})
                self.assertEqual(response.status_code, 400)
            process.assert_not_called()

    def test_image_prompt_grounded(self):
        path = self.root/"image.png"
        path.write_bytes(b"synthetic")
        response = Mock(status_code=200)
        response.json.return_value = {"choices":[{"message":{"content":"One square."}}]}
        with patch.object(fp,"_get_vision_key",return_value="fake"), patch.object(fp.requests,"post",return_value=response) as post:
            self.assertIn("One square.",fp.extract_image(str(path)))
            prompt = post.call_args.kwargs["json"]["messages"][0]["content"][1]["text"]
            self.assertIn("Do not duplicate objects",prompt)
            self.assertIn("uncertain rather than guessing",prompt)

    def test_flat_graphic_varied_components(self):
        from PIL import Image, ImageDraw
        from image_evidence import flat_graphic_evidence
        path = self.root/"graphic.png"
        im = Image.new("RGB",(320,240),"black")
        draw = ImageDraw.Draw(im)
        draw.rectangle((15,15,55,55),fill="yellow")
        draw.rectangle((160,15,220,35),fill="yellow")
        draw.ellipse((100,120,170,170),fill="cyan")
        im.save(path)
        evidence=flat_graphic_evidence(path)
        self.assertIn("Visible filled components: 3",evidence)
        self.assertIn("square, yellow",evidence)
        self.assertIn("rectangle, yellow",evidence)
        self.assertIn("ellipse, cyan",evidence)
        self.assertIn("Uniform background: black",evidence)

    def test_flat_graphic_skips_vision(self):
        from PIL import Image, ImageDraw
        path=self.root/"graphic.png"
        im=Image.new("RGB",(160,100),"white")
        draw=ImageDraw.Draw(im)
        draw.ellipse((10,10,60,60),fill="purple")
        draw.ellipse((90,10,140,60),fill="purple")
        im.save(path)
        with patch.object(fp.requests,"post") as post:
            result=fp.extract_image(str(path),"Count shapes")
        self.assertIn("Visible filled components: 2",result)
        self.assertFalse(fp.extraction_error(result))
        post.assert_not_called()

    def test_complex_image_defers(self):
        from PIL import Image
        from image_evidence import flat_graphic_evidence
        path=self.root/"gradient.png"
        im=Image.new("RGB",(100,100))
        im.putdata([(x*2,y*2,(x+y)%256) for y in range(100) for x in range(100)])
        im.save(path)
        self.assertIsNone(flat_graphic_evidence(path))

    def test_ambiguous_graphic_defers(self):
        from PIL import Image,ImageDraw
        from image_evidence import flat_graphic_evidence
        path=self.root/"complex.png"
        im=Image.new("RGB",(180,120),"white")
        d=ImageDraw.Draw(im)
        d.polygon([(20,20),(60,80),(100,20)],fill="red")
        im.save(path)
        self.assertIsNone(flat_graphic_evidence(path))
        d.rectangle((0,0,10,10),fill="blue")
        im.save(path)
        self.assertIsNone(flat_graphic_evidence(path))


if __name__ == "__main__":
    unittest.main()

