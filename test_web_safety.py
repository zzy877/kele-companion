"""Network policy, request isolation, download consent and varied interests."""
import concurrent.futures,json,time,unittest
from unittest.mock import Mock,patch
import test_companion
from app import web_safety as safe,companion_needs as needs,video_understanding as video
from app import companion_browser as browser,computer_control as control,web_interests as interests
from app.browser_guard import Guard

SOURCE='https://www.bilibili.com/video/BV1abc'

class WebSafety(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown
    def enable(self):self.cfg.update({'computer':{'enabled':True,'observe_windows':True,'control_entertainment':True},'video':{'enabled':True}},persist=False)
    def approved(self):
        item=needs.download_request(SOURCE,self.cfg);needs.decide(item['id'],'approve');return item['id']
    def test_public_directory_beyond_video(self):
        self.assertGreaterEqual(len(browser.SITES),10)
        for url in browser.SITES.values():self.assertTrue(browser.allowed(url),url)
    def test_navigation_never_returns_previous_page_as_new_result(self):
        old={'url':'https://www.bilibili.com/','title':'上一页','text':'旧内容','links':[]}
        c=Mock()
        with patch.object(browser,'ensure'),patch.object(browser,'CDP') as client,patch.object(browser,'_snapshot',return_value=old),patch.object(browser.time,'sleep'),patch.object(browser.time,'monotonic',side_effect=[0,1,13]):
            client.return_value.__enter__.return_value=c
            with self.assertRaises(RuntimeError):browser.navigate('https://search.bilibili.com/all?keyword=new')
    def test_dangerous_and_private_destinations(self):
        for url in ['https://127.0.0.1','https://2130706433/','https://[::1]/','https://169.254.169.254/latest/',
          'file:///C:/secret','javascript:alert(1)','data:text/html,abc','http://www.bilibili.com/',
          'https://www.bilibili.com.evil.com/','https://user@www.bilibili.com/','https://www.bilibili.com:4433/',
          'https://www.bilibili.com./','https://www.bilibili.com/%2561ccount','https://www.bilibili.com/upload',
          'https://passport.bilibili.com/','https://space.bilibili.com/1','https://www.bilibili.com/a.exe',
          'https://www.bilibili.com/a.zip','https://www.bilibili.com/?key=sk-private-secret-12345']:
            self.assertFalse(browser.allowed(url),url)
    def test_private_search_never_sent(self):
        for query in ['密码=supersecret','sk-1234567890123','C:\\Users\\User\\private.txt','name@example.com','13812345678','木马 下载','破解版会员']:
            with patch.object(browser,'navigate') as navigate:
                with self.assertRaises(ValueError,msg=query):browser.search('哔哩哔哩',query)
                navigate.assert_not_called()
    def test_resources_reject_post_upload_and_unknown_domain(self):
        for request in [{'url':SOURCE,'method':'POST'},{'url':SOURCE,'method':'GET','postData':'secret'},
                        {'url':'https://evil.example/','method':'GET'},{'url':'https://127.0.0.1/','method':'GET'}]:
            self.assertFalse(safe.request_allowed(request,resolver=lambda h:True))
        self.assertTrue(safe.request_allowed({'url':'https://i0.hdslb.com/a.jpg'},'Image',resolver=lambda h:True))
        self.assertFalse(safe.request_allowed({'url':'https://i0.hdslb.com/a.html'},'Document',resolver=lambda h:True))
    def test_dns_rebinding_private_and_mixed_addresses_rejected(self):
        for addresses in [('127.0.0.1',),('10.0.0.1',),('169.254.169.254',),('8.8.8.8','192.168.1.1'),('::ffff:127.0.0.1',)]:
            entries=[(None,None,None,None,(a,443)) for a in addresses]
            with patch('socket.getaddrinfo',return_value=entries):self.assertFalse(safe.public_addresses('www.bilibili.com'))
        with patch('socket.getaddrinfo',side_effect=OSError):self.assertFalse(safe.public_addresses('www.bilibili.com'))
    def test_response_attachment_executable_and_private_peer_rejected(self):
        for headers in [[{'name':'Content-Disposition','value':'attachment; filename=x.mp4'}],[{'name':'Content-Type','value':'application/octet-stream'}]]:
            self.assertFalse(safe.response_allowed(headers))
        self.assertFalse(safe.response_allowed([], '::ffff:127.0.0.1'))
        self.assertTrue(safe.response_allowed([{'name':'Content-Type','value':'video/mp4'}],'8.8.8.8'))
    def test_guard_redirect_is_rechecked_and_cookies_stripped(self):
        ws=Mock();guard=Guard(ws,'page')
        with patch.object(safe,'public_addresses',return_value=True):
            guard.handle({'method':'Fetch.requestPaused','params':{'requestId':'bad','resourceType':'Document','request':{'url':'http://localhost:8722/api/export'}}})
        sent=json.loads(ws.send.call_args.args[0]);self.assertEqual(sent['method'],'Fetch.failRequest')
        with patch.object(safe,'request_allowed',return_value=True):
            guard.handle({'method':'Fetch.requestPaused','params':{'requestId':'good','request':{'url':SOURCE,'headers':{'Cookie':'session','Authorization':'private','Accept':'text/html'}}}})
        sent=json.loads(ws.send.call_args.args[0]);self.assertEqual(sent['params']['headers'],[{'name':'Accept','value':'text/html'}])
    def test_guard_response_does_not_persist_cookies(self):
        ws=Mock();guard=Guard(ws,'page')
        guard.handle({'method':'Fetch.requestPaused','params':{'requestId':'good','responseStatusCode':200,'responseHeaders':[{'name':'Set-Cookie','value':'session=private'},{'name':'Content-Type','value':'text/html'}]}})
        packet=json.loads(ws.send.call_args.args[0]);self.assertEqual(packet['method'],'Fetch.continueResponse')
        self.assertEqual(len(packet['params']['responseHeaders']),1)
    def test_failed_network_response_does_not_crash_guard(self):
        ws=Mock();guard=Guard(ws,'page')
        guard.handle({'method':'Fetch.requestPaused','params':{'requestId':'failed','responseErrorReason':'Failed','request':{'url':SOURCE}}})
        self.assertEqual(json.loads(ws.send.call_args.args[0])['method'],'Fetch.failRequest')
    def test_navigation_cancelled_response_is_discarded_safely(self):
        ws=Mock();guard=Guard(ws,'page')
        identifier=guard.send('Fetch.continueResponse',{'requestId':'cancelled'},required=True)
        guard.handle({'id':identifier,'error':{'code':-32602,'message':'Invalid InterceptionId.'}})
        self.assertEqual(json.loads(ws.send.call_args.args[0])['method'],'Fetch.failRequest')
        identifier=guard.send('Fetch.continueResponse',{'requestId':'unsupported'},required=True)
        with self.assertRaises(RuntimeError):guard.handle({'id':identifier,'error':{'code':-32601,'message':'Unknown method'}})
    def test_guard_popup_and_permission_configuration_fail_closed(self):
        ws=Mock();guard=Guard(ws,'page')
        guard.handle({'method':'Target.attachedToTarget','params':{'sessionId':'child','targetInfo':{'targetId':'popup','type':'page'}}})
        self.assertEqual(json.loads(ws.send.call_args.args[0])['method'],'Target.closeTarget')
        identifier=guard.send('Fetch.enable',required=True)
        with self.assertRaises(RuntimeError):guard.handle({'id':identifier,'error':{'message':'unsupported'}})
    def test_download_start_creates_request_without_worker_or_network(self):
        self.enable();self.store.set_state('kele_video_job',{'id':'old','state':'completed'})
        with patch.object(video,'download') as download,patch.object(video.threading,'Thread') as thread:
            result=video.start(self.cfg,self.store,SOURCE)
        self.assertEqual(result['state'],'awaiting_approval');download.assert_not_called();thread.assert_not_called()
        self.assertEqual(self.store.get_state('kele_video_job')['id'],'old')
        item=needs.listing()['items'][0];self.assertEqual(item['details']['max_download_mb'],300)
        self.assertIn('语音',item['purpose']);self.assertIn('视觉',item['purpose'])
    def test_low_level_downloads_have_no_approval_bypass(self):
        self.enable()
        with patch('urllib.request.urlopen') as network:
            for method in (video.download,video.download_public_bili):
                with self.assertRaises(ValueError):method(SOURCE,self.path,self.cfg,Mock())
            network.assert_not_called()
    def test_explicit_single_use_source_binding(self):
        identifier=self.approved()
        with self.assertRaises(ValueError):needs.consume(identifier,SOURCE+'other',self.cfg)
        needs.consume(identifier,SOURCE,self.cfg)
        with self.assertRaises(ValueError):needs.consume(identifier,SOURCE,self.cfg)
    def test_refusal_and_revocation_are_final(self):
        identifier=self.approved();needs.decide(identifier,'deny')
        with self.assertRaises(ValueError):needs.consume(identifier,SOURCE,self.cfg)
        with self.assertRaises(ValueError):needs.decide(identifier,'approve')
        self.assertEqual(needs.download_request(SOURCE,self.cfg)['state'],'denied')
    def test_expired_approval_cannot_download(self):
        identifier=self.approved()
        with needs.db() as conn:conn.execute('UPDATE needs SET expires=? WHERE id=?',(time.time()-1,identifier))
        with self.assertRaises(ValueError):needs.consume(identifier,SOURCE,self.cfg)
    def test_concurrent_consumers_only_one_allowed(self):
        identifier=self.approved()
        def consume(_):
            try:needs.consume(identifier,SOURCE,self.cfg);return True
            except ValueError:return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:self.assertEqual(sum(pool.map(consume,range(5))),1)
    def test_greater_limit_requires_new_consent(self):
        identifier=self.approved();self.cfg.update({'video':{'max_download_mb':600}},persist=False)
        with self.assertRaises(ValueError):needs.consume(identifier,SOURCE,self.cfg)
        self.assertEqual(needs.listing()['items'][0]['state'],'approved')
    def test_requests_deduplicated_and_announced_once(self):
        for _ in range(4):needs.download_request(SOURCE,self.cfg);needs.notify(self.store)
        self.assertEqual(len(needs.listing()['items']),1)
        messages=self.store.recent_messages(limit=10);self.assertEqual(len(messages),1)
        self.assertEqual(messages[0]['source'],'companion_need')
    def test_website_request_cannot_approve_new_permissions(self):
        item=needs.request('website','https://example.org/','想看新站点','先报告需求')
        with self.assertRaises(ValueError):needs.decide(item['id'],'approve')
        self.assertEqual(needs.decide(item['id'],'dismiss')['state'],'dismissed')
    def test_expanded_reading_does_not_expand_video_downloader(self):
        self.assertFalse(video.public_source('https://zh.wikipedia.org/watch'))
        self.assertFalse(video.public_source('https://www.nasa.gov/video/123/'))
    def test_interest_rotation_and_exclusions(self):
        prefs={'topics':['自然风景','天文宇宙','轻音乐'],'sites':['哔哩哔哩','百度百科'],'excluded':['轻音乐']};interests.save(prefs)
        results=[interests.choose(self.store,self.cfg) for _ in range(10)]
        for left,right in zip(results,results[1:]):
            self.assertNotEqual(left['topic'],right['topic']);self.assertNotEqual(left['site'],right['site'])
        self.assertNotIn('轻音乐',[r['topic'] for r in results])
        with self.assertRaises(ValueError):interests.save({**prefs,'sites':['未知站点']})
    def test_failed_autonomous_read_still_observes_cooldown(self):
        self.enable();self.cfg.update({'computer':{'autonomous_content':True}},persist=False)
        with patch.object(control,'execute',side_effect=RuntimeError('public site unavailable')):
            with self.assertRaises(RuntimeError):control.autonomous(self.cfg,self.store)
        self.assertFalse(control.browse_due(self.cfg,self.store))
    def test_free_alternative_requires_official_candidate(self):
        observation={'results':[{'title':'疑似搬运 免费全集'},{'title':'官方 科普 免费短片'}]}
        result={'observation':observation}
        with patch.object(control,'execute',return_value=result) as execute:
            control.free_alternative(self.cfg,self.store,'科普')
        self.assertEqual(execute.call_args.args[0]['index'],2)
        self.assertIn('官方',execute.call_args_list[0].args[0]['query'])
    def test_unknown_site_creates_need_without_opening(self):
        import contextlib
        self.enable()
        with patch.object(control,'process_lock',return_value=contextlib.nullcontext()),patch.object(browser,'navigate') as navigate:
            with self.assertRaises(ValueError):control.execute({'action':'open_url','url':'https://example.org/'},self.cfg,self.store)
        navigate.assert_not_called();self.assertEqual(needs.listing()['items'][0]['kind'],'website')
    def test_needs_do_not_modify_original_messages_or_memories(self):
        message=self.store.add_message('user','原聊天');memory=self.store.upsert_memory('profile','原记忆')
        needs.download_request(SOURCE,self.cfg);needs.notify(self.store)
        self.assertEqual(self.store.conn().execute('SELECT content FROM messages WHERE id=?',(message['id'],)).fetchone()[0],'原聊天')
        self.assertEqual(self.store.get_memory(memory['id'])['content'],'原记忆')
    def test_chat_consent_cannot_trigger_download(self):
        self.enable();needs.download_request(SOURCE,self.cfg)
        with patch.object(video,'download') as download:
            result=self.agent.chat('我同意下载')
        download.assert_not_called();self.llm.stream.assert_not_called()
        self.assertIn('逐项',result['message']['content']);self.assertEqual(needs.listing()['items'][0]['state'],'pending')
    def test_chat_video_request_does_not_add_duplicate_assistant_notice(self):
        self.enable()
        self.agent.chat('分析这段视频 '+SOURCE)
        needs.notify(self.store)
        assistants=[r for r in self.store.recent_messages(limit=10) if r['role']=='assistant']
        self.assertEqual(len(assistants),1);self.assertEqual(needs.listing()['items'][0]['state'],'pending')
    def test_needs_chat_is_grounded(self):
        needs.download_request(SOURCE,self.cfg)
        result=self.agent.chat('你有什么需求？')
        self.assertIn('1件事',result['message']['content']);self.llm.stream.assert_not_called()
    def test_media_gateway_pins_only_public_provider_ips(self):
        from app import safe_media_network as media
        for authority in ('localhost:443','127.0.0.1:443','www.bilibili.com:80','www.bilibili.com.evil.com:443'):
            with self.assertRaises(ValueError):media.destination(authority)
        with patch('socket.getaddrinfo',return_value=[(None,None,None,None,('10.0.0.1',443))]):
            with self.assertRaises(ValueError):media.destination('www.bilibili.com:443')
        with patch('socket.getaddrinfo',return_value=[(None,None,None,None,('8.8.8.8',443))]):self.assertEqual(media.destination('www.bilibili.com:443'),('8.8.8.8',443))
    def test_media_gateway_refuses_unapproved_or_private_connections(self):
        import socket
        from urllib.parse import urlsplit
        from app import safe_media_network as media
        with media.proxy() as url:
            port=urlsplit(url).port
            with socket.create_connection(('127.0.0.1',port)) as conn:
                conn.sendall(b'CONNECT www.bilibili.com:443 HTTP/1.0\r\n\r\n');self.assertIn(b'407',conn.recv(1024))
    def test_expanded_platform_verification_matches_subdomains(self):
        control.verify_platform({'url':'https://www.nasa.gov/?s=space'},'NASA')
        control.verify_platform({'url':'https://search.cctv.com/search.php?qtext=test'},'央视网')

if __name__=='__main__':unittest.main()
