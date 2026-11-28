"""仅使用临时数据库，验证共同记录、聊天游戏和日记来源。"""
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
import test_companion
from app import together,agency,inner_life as inner,own_space as space

class Together(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def pair(self,text='今晚想聊聊月亮'):
        return [self.store.add_message('user',text),self.store.add_message('assistant','那就从这轮月亮聊起。')]

    def count(self,table):
        conn=together.database()
        try:return conn.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
        finally:conn.close()

    def test_moment_preserves_exact_words_and_original_database(self):
        pair=self.pair();old=self.store.recent_messages();saved=together.save_moment(self.store)
        self.assertEqual(self.store.recent_messages(),old)
        self.assertEqual([m['content'] for m in saved['messages']],[m['content'] for m in pair])
        self.assertEqual(saved['message_ids'],[m['id'] for m in pair]);self.assertEqual(saved['artifact']['kind'],'diary')
        content,_=space.read('diary',saved['artifact']['filename']);self.assertIn(pair[0]['content'],content.decode())

    def test_duplicate_keeps_one_artifact_and_first_title(self):
        pair=self.pair();ids=[m['id'] for m in pair]
        saved=together.save_moment(self.store,ids,'想留下这一句');files=space.listing('diary')
        second=together.save_moment(self.store,list(reversed(ids)),'另一个标题')
        self.assertTrue(second['existing']);self.assertEqual(second['title'],saved['title'])
        self.assertEqual(space.listing('diary'),files);self.assertEqual(self.count('moments'),1)

    def test_incomplete_user_turn_not_saved_as_shared_moment(self):
        pair=self.pair();self.store.add_message('user','接下来还没回答的话')
        saved=together.save_moment(self.store);self.assertEqual(saved['message_ids'],[m['id'] for m in pair])

    def test_moment_requires_two_sides_and_real_sources(self):
        pair=self.pair();fake=self.store.add_message('assistant','合成测试',source='diagnostic')
        for ids in ([True,pair[1]['id']],[pair[0]['id'],pair[0]['id']],[pair[0]['id'],999],[pair[0]['id'],fake['id']],[pair[0]['id']]):
            with self.assertRaises(ValueError):together.save_moment(self.store,ids)
        self.assertEqual(self.count('moments'),0)

    def test_cross_conversation_cannot_read_or_copy(self):
        pair=self.pair();saved=together.save_moment(self.store);together.game(self.store,'start')
        self.store.new_conversation()
        self.assertEqual(together.moments(self.store)['total'],0);self.assertIsNone(together.current_game(self.store))
        with self.assertRaises(ValueError):together.read_moment(self.store,saved['id'])
        with self.assertRaises(ValueError):together.save_moment(self.store,[m['id'] for m in pair])

    def test_permissions_stop_creation_but_keep_old_pages_readable(self):
        self.pair();saved=together.save_moment(self.store);agency.update_permissions({'own_notebooks':False})
        with self.assertRaises(ValueError):together.save_moment(self.store)
        self.assertEqual(together.read_moment(self.store,saved['id'])['id'],saved['id'])
        agency.update_permissions({'own_games':False})
        with self.assertRaises(ValueError):together.game(self.store,'start')

    def test_search_literal_percent_and_pagination(self):
        for i in range(5):
            pair=self.pair(f'第{i}页 '+('%_原话' if i==3 else '普通片段'))
            together.save_moment(self.store,[m['id'] for m in pair],f'小片刻{i}')
        first=together.moments(self.store,limit=2);second=together.moments(self.store,before=first['next_before'],limit=2)
        self.assertEqual(first['total'],5);self.assertFalse(set(x['id'] for x in first['items'])&set(x['id'] for x in second['items']))
        self.assertEqual(together.moments(self.store,'%_')['total'],1)

    def test_title_and_id_bounds(self):
        self.pair()
        for title in ([],True,'','x'*81):
            with self.assertRaises(ValueError):together.save_moment(self.store,title=title)
        for before in (True,-1,'1'):
            with self.assertRaises(ValueError):together.moments(self.store,before=before)

    def test_quoted_commands_and_ordinary_number_leave_game_untouched(self):
        for text in ('我猜42','他说“玩猜数字”','如果玩猜数字会怎样','不要玩猜数字','我今年42岁'):
            self.assertIsNone(together.chat_reply(text,self.store))
        self.assertIsNone(together.current_game(self.store))

    def test_secret_hidden_from_api_and_prompt_until_finished(self):
        with patch.object(together.secrets,'randbelow',return_value=66):result=together.game(self.store,'start')
        self.assertNotIn('secret',result);self.assertNotIn('answer',result)
        self.assertNotIn('secret',json.dumps(together.overview(self.store)))
        # 时间戳和随机会话编号可能含“67”；只核对模型获得的游戏资料。
        prompt=together.context('猜数字',self.store)
        data,_=json.JSONDecoder().raw_decode(prompt[prompt.index('{'):])
        self.assertNotIn('secret',data['游戏']);self.assertNotIn('answer',data['游戏'])
        self.assertNotIn('67',data['游戏']['reply'])
        self.assertEqual(together.game(self.store,'finish')['answer'],67)

    def test_guesses_adjust_range_and_win_by_actual_secret(self):
        with patch.object(together.secrets,'randbelow',return_value=66):start=together.game(self.store,'start')
        low=together.game(self.store,'guess',20,start['id']);self.assertEqual((low['low'],low['high']),(21,100))
        high=together.game(self.store,'guess',90,low['id']);self.assertEqual((high['low'],high['high']),(21,89))
        won=together.game(self.store,'guess',67,high['id']);self.assertEqual(won['state'],'won');self.assertEqual(won['answer'],67)
        self.assertEqual(won['guesses'],[20,90,67]);self.assertEqual(self.count('game_rounds'),4)

    def test_duplicate_guess_does_not_spend_attempt(self):
        with patch.object(together.secrets,'randbelow',return_value=99):together.game(self.store,'start')
        first=together.game(self.store,'guess',20);again=together.game(self.store,'guess',20)
        self.assertEqual(first['id'],again['id']);self.assertEqual(again['guesses'],[20]);self.assertEqual(self.count('game_rounds'),2)

    def test_invalid_or_outside_range_does_not_spend_attempt(self):
        with patch.object(together.secrets,'randbelow',return_value=99):together.game(self.store,'start')
        first=together.game(self.store,'guess',50)
        for n in (True,0,101,1,50.5,'60'):
            with self.assertRaises(ValueError):together.game(self.store,'guess',n)
        self.assertEqual(together.current_game(self.store)['id'],first['id'])

    def test_pause_resume_keeps_same_secret_and_history(self):
        with patch.object(together.secrets,'randbelow',return_value=41):start=together.game(self.store,'start')
        paused=together.game(self.store,'pause',version=start['id']);self.assertEqual(paused['state'],'paused')
        with self.assertRaises(ValueError):together.game(self.store,'guess',42)
        resumed=together.game(self.store,'resume',version=paused['id']);self.assertEqual(resumed['session_id'],start['session_id'])
        self.assertEqual(together.game(self.store,'guess',42)['state'],'won')

    def test_stale_version_rejects_double_click(self):
        with patch.object(together.secrets,'randbelow',return_value=99):start=together.game(self.store,'start',version=0)
        together.game(self.store,'guess',10,version=start['id'])
        with self.assertRaises(ValueError):together.game(self.store,'guess',20,version=start['id'])
        self.assertEqual(together.current_game(self.store)['guesses'],[10])

    def test_new_start_preserves_unfinished_game(self):
        with patch.object(together.secrets,'randbelow',return_value=99):start=together.game(self.store,'start')
        again=together.game(self.store,'start');self.assertTrue(again['existing']);self.assertEqual(again['id'],start['id'])
        together.game(self.store,'finish');new=together.game(self.store,'start')
        self.assertNotEqual(new['session_id'],start['session_id']);self.assertEqual(self.count('game_rounds'),3)

    def test_eight_wrong_attempts_finish_and_reveal(self):
        with patch.object(together.secrets,'randbelow',return_value=99):together.game(self.store,'start')
        for n in range(1,9):result=together.game(self.store,'guess',n)
        self.assertEqual(result['state'],'finished');self.assertEqual(result['answer'],100)

    def test_voice_chinese_number_and_explicit_commands(self):
        with patch.object(together.secrets,'randbelow',return_value=41):reply=together.chat_reply('玩猜数字',self.store)
        self.assertIn('藏好了',reply);self.assertIn('猜中',together.chat_reply('我猜四十二',self.store))
        together.chat_reply('玩猜数字',self.store)
        self.assertIn('先停',together.chat_reply('暂停猜数字',self.store))
        self.assertIn('接着来',together.chat_reply('继续猜数字',self.store))

    def test_game_chat_route_uses_no_model_and_preserves_original_message(self):
        with patch.object(together.secrets,'randbelow',return_value=41):result=self.agent.chat('玩猜数字')
        self.assertEqual(result['message']['source'],'grounded_reply');self.assertIn('藏好了',result['text'])
        result=self.agent.chat('我猜四十二');self.assertIn('猜中',result['text'])
        self.llm.stream.assert_not_called();self.llm.complete.assert_not_called()
        self.assertEqual(self.store.recent_messages()[-2]['content'],'我猜四十二')

    def test_chat_save_keeps_prior_exchange_and_duplicate_skips_ack(self):
        pair=self.pair();result=self.agent.chat('把刚才聊天留作纪念')
        saved=together.moments(self.store)['items'][0];self.assertEqual(saved['message_ids'],[m['id'] for m in pair])
        again=self.agent.chat('把刚才聊天留作纪念');self.assertIn('已经留好',again['text'])
        self.assertEqual(self.count('moments'),1);self.llm.stream.assert_not_called()

    def test_no_shared_page_without_real_conversation(self):
        result=self.agent.chat('把刚才聊天留作纪念');self.assertIn('真实消息',result['text'])
        self.assertEqual(self.count('moments'),0)

    def test_diary_uses_local_date_and_more_than_100_sources(self):
        today=space.now().date();stamp=space.now().replace(hour=1,minute=0,second=0)
        for i in range(105):inner.record_activity('rest',{'summary':'记录'+str(i)},i+1,created_at=stamp.isoformat())
        yesterday=stamp-timedelta(hours=3)
        inner.record_activity('rest',{'summary':'UTC是前一天但本地是今天'},200,created_at=stamp.astimezone(__import__('datetime').timezone.utc).isoformat())
        inner.record_activity('rest',{'summary':'真正的昨天'},201,created_at=yesterday.isoformat())
        saved=inner.review_day(self.cfg);self.assertEqual(saved['evidence_count'],106)
        self.assertEqual(len(saved['source_ids']),106);self.assertNotIn(107,saved['source_ids'])
        self.assertTrue(inner.review_day(self.cfg)['existing'])

    def test_long_diary_has_new_full_source_attachment(self):
        old=space.create('activities','旧日记','这段原文永远保留');oldbytes=space.read('activities',old['filename'])[0]
        for i in range(35):inner.record_activity('rest',{'summary':'详细内容'+str(i)+'字'*490},i+1)
        saved=inner.review_day(self.cfg);self.assertEqual(saved['evidence_count'],35)
        content,_=space.read(saved['full_evidence']['kind'],saved['full_evidence']['filename'])
        self.assertEqual(len(json.loads(content)['sources']),35)
        self.assertEqual(space.read('activities',old['filename'])[0],oldbytes)
        self.assertIn('完整原记录另存新附件',inner.read_work(saved['artifact'])['text'])

    def test_diary_old_conflicting_summary_has_read_annotation(self):
        inner.record_activity('music',{'summary':'没有自动播放，但是已低音量播放。'},1)
        saved=inner.review_day(self.cfg);self.assertIn('读取校注',inner.read_work(saved['artifact'])['text'])

    def test_repeated_fillers_get_current_turn_guard_without_rewriting_history(self):
        from app import language
        turns=[{'role':'assistant','content':'我就瘫着吧哈哈'},{'role':'assistant','content':'咱俩继续瘫着哈哈'}]
        original=json.dumps(turns,ensure_ascii=False)
        guard=language.turn_guard('我们聊点轻松的',turns)
        self.assertIn('瘫着',guard);self.assertIn('不要再用',guard)
        self.assertEqual(json.dumps(turns,ensure_ascii=False),original)
        self.assertNotIn('瘫着',language.turn_guard('我想瘫着',turns).split('改用')[0])

    def test_light_chat_does_not_assume_user_body_or_laziness(self):
        from app import language
        self.assertIn('没有说明自己懒',language.turn_guard('今晚先不谈工作了，我想听你随口接一句轻松的。'))

if __name__=='__main__':unittest.main()
