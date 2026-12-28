"""Offline validation of UI and deployment-template safety invariants."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parent

class Markup(HTMLParser):
    def __init__(self):
        super().__init__(); self.ids=[]; self.stack=[]; self.parents={}
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs); id_=attrs.get('id')
        if id_:
            self.ids.append(id_); self.parents[id_]=list(self.stack)
        if tag not in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}:
            self.stack.append((tag,id_,attrs.get('class','')))
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if self.stack and self.stack[-1][0]==tag: self.stack.pop()
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                del self.stack[i:];break

class B7Frontend(unittest.TestCase):
    def setUp(self):
        self.html=(ROOT/'index.html').read_text(encoding='utf-8'); self.js=(ROOT/'script.js').read_text(encoding='utf-8')
        self.dom=Markup(); self.dom.feed(self.html)
    def test_unique_ids_and_essential_controls(self):
        self.assertFalse([k for k,v in Counter(self.dom.ids).items() if v>1])
        for key in ('welcome','user-input','upload-btn','send-btn','search-mode','visual-mode','account-dialog','admin-container','studio-btn','canvas-open-btn'):
            self.assertIn(key,self.dom.ids)
    def test_composer_and_canvas_navigation(self):
        for old in ('media-img-btn','media-vid-btn','media-aud-btn'):
            self.assertNotIn(old,self.dom.ids)
        self.assertTrue(any(id_=='sidebar' for _,id_,_ in self.dom.parents['canvas-open-btn']))
        self.assertIn('Panda AI can make mistakes. Please verify important information.',self.html)
        self.assertNotIn("Today's IPL score",self.html)
    def test_single_welcome_and_accessibility(self):
        self.assertIn("document.getElementById('welcome').outerHTML",self.js)
        self.assertIn('return initialWelcomeMarkup',self.js)
        self.assertIn('aria-controls="sidebar"',self.html)
        self.assertIn('prefers-reduced-motion:reduce',self.html)
        self.assertIn('aria-expanded',self.js)
    def test_disabled_safe_sync_template(self):
        s=(ROOT/'sync_to_hf.yml').read_text(encoding='utf-8')
        self.assertIn('if: ${{ false }}',s)
        self.assertNotIn('find . -mindepth',s)
        self.assertNotIn('git add -A',s)
        self.assertNotIn('cp "$SOURCE/memory.json"',s)
        files=re.search(r'REQUIRED_FILES="([^"]+)"',s).group(1).split()
        for f in files: self.assertTrue((ROOT/f).is_file(),f)
        for f in ('accounts.py','model_config.py','image_evidence.py','visual_requests.py','.dockerignore'):
            self.assertIn(f,files)
        for f in ('memory.json','tasks.json','.env','panda_local.sqlite3'):
            self.assertNotIn(f,files)

if __name__=='__main__': unittest.main()
