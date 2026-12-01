import unittest
from dataclasses import replace
from pathlib import Path
from backend.demo import demo
from backend.models import Brief, Message
from backend.agents import FixtureExecution
from backend.providers import LocalTestCommunication
from backend.workflow import run_campaign


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.brief = Brief('Test Brand','Analytics','Awareness','Creators','Friendly',('#123456',),('Instagram',),7)

    def test_brief_validation(self):
        for changes in ({'brand':' '},{'colors':('blue',)},{'platforms':()},{'duration':0},{'duration':True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.brief, **changes)

    def test_message_validation(self):
        m = Message.create('campaign','visual','copy','concept',{})
        for changes in ({'sender':'copy'},{'kind':'feedback'},{'payload':None},{'timestamp':'invalid'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(m, **changes)

    def test_bidirectional_revision(self):
        bus = LocalTestCommunication()
        result = run_campaign(self.brief, FixtureExecution(), bus)
        self.assertEqual(result['status'],'pending_human_approval')
        self.assertEqual(result['revision_count'],1)
        self.assertEqual([m.kind for m in bus.logs],['concept','feedback','concept','feedback'])
        self.assertTrue(bus.logs[1].payload['revise'])
        self.assertFalse(bus.logs[3].payload['revise'])
        self.assertEqual(bus.logs[2].payload['headline'],result['copy']['headline'])
        self.assertEqual(len({m.message_id for m in bus.logs}),4)
        self.assertFalse(bus.pending)

    def test_revision_limit(self):
        class NeverAlign(FixtureExecution):
            def execute(self, agent, brief, context):
                result = super().execute(agent, brief, context)
                if agent == 'copy':
                    result['feedback']['revise'] = True
                return result
        for limit in (0,1,2):
            result = run_campaign(self.brief,NeverAlign(),LocalTestCommunication(),limit)
            self.assertEqual(result['revision_count'],limit)
            self.assertEqual(len(result['logs']),2*(limit+1))
            self.assertFalse(result['alignment_resolved'])
        with self.assertRaises(ValueError):
            run_campaign(self.brief,FixtureExecution(),LocalTestCommunication(),3)

    def test_provider_failure(self):
        class BrokenBus(LocalTestCommunication):
            def send(self,message):
                raise RuntimeError('private provider details')
        result = run_campaign(self.brief,FixtureExecution(),BrokenBus())
        self.assertEqual(result['status'],'failed')
        self.assertNotIn('private provider details',str(result))

    def test_failed_agent_output(self):
        class BrokenAgent(FixtureExecution):
            def execute(self,agent,brief,context): return {}
        self.assertEqual(run_campaign(self.brief,BrokenAgent(),LocalTestCommunication())['status'],'failed')

    def test_outputs(self):
        result = demo()
        self.assertEqual(result['mode'],'local_fixture')
        self.assertEqual(result['status'],'pending_human_approval')
        self.assertEqual(len(result['calendar']),7)
        self.assertTrue(result['alignment_resolved'])
        self.assertTrue(result['copy']['captions'])
        self.assertTrue(result['copy']['hashtags'])
        self.assertTrue(result['copy']['cta'])

    def test_secret_protection(self):
        root = Path(__file__).resolve().parents[1]
        rules = (root/'.gitignore').read_text().splitlines()
        for rule in ('.env','.env.*','!.env.example','.venv/','*.key','secrets/'):
            self.assertIn(rule,rules)
        for line in (root/'.env.example').read_text().splitlines():
            if 'KEY=' in line or 'URL=' in line:
                self.assertEqual(line.split('=',1)[1],'')


if __name__ == '__main__': unittest.main()
