import unittest
from unittest.mock import patch
import app as main
from model_config import project_identity_reply, PROJECT_IDENTITY_EN

class ProjectIdentityTests(unittest.TestCase):
    def test_attribution_in_both_modes_without_provider_calls(self):
        with patch.dict(main.app.config,{'PANDA_STORE':None}), patch.object(main,'chat_histories',{}), patch.object(main,'live_search',side_effect=AssertionError('No external search expected')), patch.object(main,'extract_and_save_memory',side_effect=AssertionError('No external model expected')):
            client=main.app.test_client()
            for mode in ('normal','live'):
                response=client.post('/chat',json={'search_mode':mode,'message':'Who created you, how were you created and who maintains you?','session_id':'identity-test'})
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.json['reply'],PROJECT_IDENTITY_EN)
                self.assertFalse(response.json['searched'])
                self.assertEqual(response.json['sources'],[])
                for name in ('Claude Code','Codex','ChatGPT','Upendra Sai Chaturvedula'):
                    self.assertIn(name,response.json['reply'])
    def test_multilingual_identity(self):
        for query in ('ninnu evaru create chesaru ela create chesaru and everu maintance chesaru','నిన్ను ఎవరు సృష్టించారు?','how were you built?','who created and maintains you?'):
            answer=project_identity_reply(query)
            self.assertIsNotNone(answer)
            self.assertIn('Claude Code',answer)
            self.assertIn('Codex',answer)
    def test_other_queries_are_not_overridden(self):
        for query in ('Who created Python?','Who created you and what is the current IPL score?','How was the Taj Mahal built?','Tell me about Claude Code','Who maintains the Windows kernel?'):
            self.assertIsNone(project_identity_reply(query))
if __name__=='__main__': unittest.main()
