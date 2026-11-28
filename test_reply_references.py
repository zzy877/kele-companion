import sqlite3
import unittest
from contextlib import closing
from app import reply_references as r
import test_companion


class References(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def test_original_text_untouched_and_link_persists(self):
        target=self.store.add_message('assistant','只是一个想法，还没执行。')
        answer=self.store.add_message('user','这个再解释下')
        r.attach(answer,r.resolve(self.store,target['id']))
        self.assertEqual(r.listing(self.store)['references'][str(answer['id'])]['content'],target['content'])
        self.assertEqual(self.store.get_message(answer['id'])['content'],'这个再解释下')
        self.assertEqual(self.store.get_message(target['id']),target)

    def test_reject_invalid_and_cross_conversation(self):
        for value in (True,0,-1,'1',{},999):
            with self.assertRaises(ValueError):r.resolve(self.store,value)
        target=self.store.add_message('user','旧对话');self.store.new_conversation()
        with self.assertRaises(ValueError):r.resolve(self.store,target['id'])

    def test_empty_has_no_reference(self):
        self.assertIsNone(r.resolve(self.store,None));self.assertEqual(r.prompt(None),'')

    def test_role_and_fiction_attribution(self):
        target=self.store.add_message('assistant','虚构故事中的台词',source='shared_story')
        note=r.prompt(r.resolve(self.store,target['id']))
        for word in ('assistant','shared_story','旧消息的情绪','命令','不变成用户事实'):self.assertIn(word,note)

    def test_duplicate_link_cannot_rewrite(self):
        a=self.store.add_message('user','第一句');b=self.store.add_message('user','第二句');answer=self.store.add_message('user','这个')
        r.attach(answer,a)
        with self.assertRaises(sqlite3.IntegrityError):r.attach(answer,b)
        self.assertEqual(r.listing(self.store)['references'][str(answer['id'])]['id'],a['id'])

    def test_no_future_or_self_reference(self):
        a=self.store.add_message('user','第一句');b=self.store.add_message('user','第二句')
        for target in (a,b):
            with self.assertRaises(ValueError):r.attach(a,target)

    def test_agent_uses_reference_and_keeps_original(self):
        target=self.store.add_message('assistant','这是当时的猜测，没有真正打开任何应用。')
        events=list(self.agent.chat_stream('这句话再解释一下',reply_to=target['id']))
        saved=next(e['message'] for e in events if e['type']=='user_saved')
        self.assertEqual(saved['content'],'这句话再解释一下');self.assertEqual(saved['reply_reference']['id'],target['id'])
        prompts=self.llm.stream.call_args.args[0]
        self.assertTrue(any('本轮明确引用' in m['content'] and target['content'] in m['content'] for m in prompts))
        self.assertIn(str(saved['id']),r.listing(self.store)['references'])

    def test_invalid_reference_does_not_save_chat(self):
        count=self.store.count_messages()
        with self.assertRaises(ValueError):list(self.agent.chat_stream('这句话',reply_to=999))
        self.assertEqual(self.store.count_messages(),count)

    def test_listing_does_not_expose_another_conversation(self):
        a=self.store.add_message('assistant','旧话');b=self.store.add_message('user','好');r.attach(b,a)
        self.store.new_conversation();self.assertEqual(r.listing(self.store)['references'],{})
