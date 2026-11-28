"""Phone isolation, pairing lifecycle and least-privilege gateway regression."""
import http.client, json, ssl, subprocess, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from app import mobile_link as m
import test_companion


class RequestLimits(unittest.TestCase):
    def test_rate_budget_burst_refill_and_peer_isolation(self):
        now=[0];budget=m.RequestBudget(clock=lambda:now[0])
        for _ in range(3):self.assertTrue(budget.allow('peer',limit=3,period=60))
        self.assertFalse(budget.allow('peer',limit=3,period=60))
        self.assertTrue(budget.allow('other',limit=3,period=60))
        now[0]=20;self.assertTrue(budget.allow('peer',limit=3,period=60))
        self.assertFalse(budget.allow('peer',limit=3,period=60))
    def test_budget_memory_bounded(self):
        budget=m.RequestBudget()
        for n in range(600):budget.allow(str(n))
        self.assertEqual(len(budget.buckets),512)
    def test_json_rejects_duplicate_keys_at_any_depth(self):
        with self.assertRaises(ValueError):json.loads('{"a":{"b":1,"b":2}}',object_pairs_hook=m.strict_object)
    def test_peer_connection_cap_does_not_consume_global_slot(self):
        from unittest.mock import Mock
        server=object.__new__(m.PhoneServer);server.peer_lock=threading.Lock();server.peers={'peer':8};server.slots=Mock();server.shutdown_request=Mock()
        request=Mock();server.process_request(request,('peer',123))
        server.shutdown_request.assert_called_once_with(request);server.slots.acquire.assert_not_called()
        self.assertEqual(server.peers,{'peer':8})
    def test_peer_count_cleanup(self):
        server=object.__new__(m.PhoneServer);server.peer_lock=threading.Lock();server.peers={'peer':1}
        server.release_peer('peer');self.assertEqual(server.peers,{})


class Pairing(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.now=1000;self.state=m.State(self.temp.name,lambda:self.now)
    def pair(self):
        return self.state.pair(self.state.issue()['code'],'synthetic phone','127.0.0.1')
    def test_pair_is_single_use(self):
        code=self.state.issue()['code'];token=self.state.pair(code,'phone','one')
        self.assertIsNotNone(self.state.session(token))
        with self.assertRaises(ValueError):self.state.pair(code,'phone','two')
    def test_expired_pair(self):
        code=self.state.issue()['code'];self.now+=601
        with self.assertRaises(ValueError):self.state.pair(code,'phone','one')
    def test_reissued_pair_invalidates_old(self):
        old=self.state.issue()['code'];self.state.issue()
        with self.assertRaises(ValueError):self.state.pair(old,'phone','one')
    def test_pair_attempt_limit(self):
        for _ in range(8):
            with self.assertRaises(ValueError):self.state.pair('wrong','phone','one')
        with self.assertRaises(PermissionError):self.state.pair('wrong','phone','one')
        self.now+=901;self.pair()
    def test_raw_token_not_saved(self):
        token=self.pair();self.assertNotIn(token,self.state.path.read_text())
    def test_persistent_cookie_and_csrf(self):
        token=self.pair();old=self.state.session(token)
        restored=m.State(self.temp.name,lambda:self.now)
        self.assertEqual(restored.session(token),old)
    def test_expiry(self):
        token=self.pair();self.now+=m.SESSION_SECONDS+1;self.assertIsNone(self.state.session(token))
    def test_revoke(self):
        token=self.pair();session=self.state.session(token);self.state.revoke(session[1]['id'])
        self.assertIsNone(self.state.session(token))
    def test_request_ownership(self):
        a=self.state.session(self.pair())[0];b=self.state.session(self.pair())[0]
        request=self.state.claim(a,'a'*32)
        self.assertEqual(self.state.request_for(a,'a'*32),request)
        self.assertIsNone(self.state.request_for(b,'a'*32))
    def test_replay_survives_restart(self):
        key=self.state.session(self.pair())[0];request=self.state.claim(key,'a'*32)
        self.state.release(key,request);restored=m.State(self.temp.name,lambda:self.now)
        with self.assertRaises(ValueError):restored.claim(key,'a'*32)
    def test_only_one_active_per_device(self):
        key=self.state.session(self.pair())[0];self.state.claim(key,'a'*32)
        with self.assertRaises(ValueError):self.state.claim(key,'b'*32)
    def test_revoked_device_cannot_claim(self):
        token=self.pair();key,row,_=self.state.session(token);self.state.revoke(row['id'])
        with self.assertRaises(PermissionError):self.state.claim(key,'a'*32)
    def test_max_eight_devices(self):
        for _ in range(8):self.pair()
        with self.assertRaises(ValueError):self.pair()
    def test_client_rate_limit(self):
        key=self.state.session(self.pair())[0]
        for n in range(12):
            request=self.state.claim(key,f'{n:032x}');self.state.release(key,request)
        with self.assertRaises(ValueError):self.state.claim(key,'f'*32)
    def test_distributed_pair_attempts_limited(self):
        for n in range(64):
            with self.assertRaises(ValueError):self.state.pair('bad','phone',str(n))
        with self.assertRaises(PermissionError):self.state.pair('bad','phone','new_address')
        self.now+=901;self.assertIsNotNone(self.state.session(self.pair()))
    def test_receipt_write_failure_releases_claim(self):
        key=self.state.session(self.pair())[0]
        with patch.object(self.state,'save',side_effect=OSError('simulated disk failure')):
            with self.assertRaises(OSError):self.state.claim(key,'a'*32)
        self.assertNotIn(key,self.state.active)
        self.assertIsNotNone(self.state.claim(key,'a'*32))
    def test_expired_request_receipts_pruned(self):
        key=self.state.session(self.pair())[0];request=self.state.claim(key,'a'*32);self.state.release(key,request)
        self.now+=86401
        request=self.state.claim(key,'b'*32)
        self.assertNotIn(key+':'+('a'*32),self.state.data['receipts'])
        self.state.release(key,request)
    def test_old_receipt_does_not_block_forever(self):
        key=self.state.session(self.pair())[0];request=self.state.claim(key,'a'*32);self.state.release(key,request)
        self.now+=86401
        self.assertIsNotNone(self.state.claim(key,'a'*32))


class ExclusiveDevices(Pairing):
    def test_lock_keeps_cookie_csrf_and_persists(self):
        token=self.pair();session=self.state.session(token)
        pending=self.state.issue()['code'];status=self.state.lock_current()
        self.assertTrue(status['exclusive']);self.assertEqual(status['authorized_devices'],1)
        self.assertEqual(self.state.session(token),session)
        restored=m.State(self.temp.name,lambda:self.now)
        self.assertEqual(restored.session(token),session)
        with self.assertRaises(ValueError):restored.issue()
        with self.assertRaises(ValueError):self.state.pair(pending,'unapproved','other')
        self.assertIsNone(restored.session('unknown-token'))
    def test_empty_lock_and_unlocked_enrollment_rejected(self):
        with self.assertRaises(ValueError):self.state.lock_current()
        with self.assertRaises(ValueError):self.state.authorize_one()
    def test_one_local_authorization_is_single_use(self):
        token=self.pair();self.state.lock_current();grant=self.state.authorize_one()
        self.assertEqual(grant['expires_in'],120);self.assertTrue(self.state.security_status()['enrollment_open'])
        new=self.state.pair(grant['code'],'second authorized','other')
        self.assertIsNotNone(self.state.session(new));self.assertIsNotNone(self.state.session(token))
        self.assertFalse(self.state.security_status()['enrollment_open'])
        self.assertEqual(self.state.security_status()['authorized_devices'],2)
        with self.assertRaises(ValueError):self.state.pair(grant['code'],'third','other')
        with self.assertRaises(ValueError):self.state.issue()
    def test_temporary_authorization_expires_and_restart_closes_it(self):
        self.pair();self.state.lock_current();grant=self.state.authorize_one();self.now+=120
        with self.assertRaises(ValueError):self.state.pair(grant['code'],'late','other')
        grant=self.state.authorize_one();restored=m.State(self.temp.name,lambda:self.now)
        with self.assertRaises(ValueError):restored.pair(grant['code'],'restart','other')
    def test_unapproved_record_cannot_session_or_claim_or_relock(self):
        self.pair();self.state.lock_current();key=m.digest('injected-cookie')
        self.state.data['devices'][key]=dict(id='f'*16,label='not approved',expires=self.now+100,created=self.now,last_seen=self.now)
        self.assertIsNone(self.state.session('injected-cookie'));self.assertFalse(self.state.valid(key))
        with self.assertRaises(PermissionError):self.state.claim(key,'a'*32)
        self.state.lock_current();self.assertIsNone(self.state.session('injected-cookie'))
    def test_revoke_removes_approval_persistently(self):
        token=self.pair();_,row,_=self.state.session(token);self.state.lock_current();self.state.revoke(row['id'])
        restored=m.State(self.temp.name,lambda:self.now)
        self.assertIsNone(restored.session(token));self.assertEqual(restored.security_status()['authorized_devices'],0)
        code=restored.authorize_one()['code'];self.assertIsNotNone(restored.session(restored.pair(code,'recovery','other')))
    def test_enrollment_write_failure_does_not_admit_new_device(self):
        token=self.pair();self.state.lock_current();grant=self.state.authorize_one()
        snapshot=json.dumps(self.state.data,sort_keys=True);disk=self.state.path.read_bytes()
        with patch.object(self.state,'save',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):self.state.pair(grant['code'],'not saved','other')
        self.assertEqual(json.dumps(self.state.data,sort_keys=True),snapshot);self.assertEqual(self.state.path.read_bytes(),disk)
        self.assertIsNotNone(self.state.session(token));self.assertTrue(self.state.security_status()['enrollment_open'])
    def test_lock_and_revoke_rollback_on_storage_failure(self):
        token=self.pair();_,row,_=self.state.session(token)
        with patch.object(self.state,'save',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):self.state.lock_current()
            self.assertFalse(self.state.security_status()['exclusive'])
        self.state.lock_current()
        with patch.object(self.state,'save',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):self.state.revoke(row['id'])
        self.assertIsNotNone(self.state.session(token));self.assertEqual(self.state.security_status()['authorized_devices'],1)


@unittest.skipUnless(m.os.name=='nt','Windows DPAPI platform test')
class WindowsSessionEncryption(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'devices.json'
    def test_real_dpapi_roundtrip_and_randomization(self):
        raw=b'synthetic authentication material'
        a=m.protect_state(raw);b=m.protect_state(raw)
        self.assertNotEqual(a,b);self.assertNotIn(raw,a);self.assertEqual(m.protect_state(a,decrypt=True),raw)
    def test_legacy_migration_preserves_existing_cookie_and_csrf(self):
        state=m.State(self.temp.name);token=state.pair(state.issue()['code'],'synthetic','local')
        old=state.session(token);self.path.write_text(json.dumps(state.data),encoding='utf-8')
        restored=m.State(self.temp.name);self.assertEqual(restored.session(token),old)
        disk=self.path.read_text();self.assertEqual(json.loads(disk)['format'],'kele-dpapi-v1')
        for secret in (token,old[0],old[2],state.data['secret']):self.assertNotIn(secret,disk)
        self.assertFalse(self.path.with_suffix('.tmp').exists())
    def test_corrupt_envelope_does_not_reset_or_overwrite(self):
        for record in ({'format':'kele-dpapi-v1','ciphertext':'!bad!'}, {'format':'kele-dpapi-v1','ciphertext':m.base64.b64encode(b'bad encrypted data').decode()}, {'format':'kele-dpapi-v1'}):
            self.path.write_text(json.dumps(record),encoding='utf-8');before=self.path.read_bytes()
            with self.assertRaises(OSError):m.State(self.temp.name)
            self.assertEqual(self.path.read_bytes(),before)
    def test_wrong_windows_identity_fails_closed(self):
        m.State(self.temp.name);before=self.path.read_bytes()
        with patch.object(m,'protect_state',side_effect=OSError('synthetic wrong user')):
            with self.assertRaises(OSError):m.State(self.temp.name)
        self.assertEqual(self.path.read_bytes(),before)
    def test_protection_failure_never_writes_plaintext(self):
        state=m.State(self.temp.name);before=self.path.read_bytes()
        with patch.object(m,'protect_state',side_effect=OSError('synthetic encryption failure')):
            with self.assertRaises(OSError):state.save()
        self.assertEqual(self.path.read_bytes(),before);self.assertFalse(self.path.with_suffix('.tmp').exists())


class MobileAgent(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown
    def test_look_never_opens_computer_camera(self):
        with patch('app.agent.vision_mod.grab',side_effect=AssertionError('real camera forbidden')) as camera:
            events=list(self.agent.chat_stream('看看我今天的样子',mobile=True))
        camera.assert_not_called();self.assertIn('done',[event['type'] for event in events])
        user=next(event['message'] for event in events if event['type']=='user_saved')
        self.assertEqual(user['source'],'mobile')
        messages=self.llm.stream.call_args[0][0]
        self.assertTrue(any('手机文字聊天' in item['content'] for item in messages if item['role']=='system'))
    def test_mobile_cannot_invoke_local_tools(self):
        targets=['app.desktop_readonly.chat_action','app.inner_life.chat_action','app.life.chat_action',
                 'app.video_understanding.start','app.computer_control.execute','app.desktop_apps.launch']
        import contextlib
        with contextlib.ExitStack() as stack:
            mocks=[stack.enter_context(patch(target,side_effect=AssertionError('local tool forbidden'))) for target in targets]
            self.cfg.update({'computer':{'enabled':True}},persist=False)
            list(self.agent.chat_stream('打开浏览器并看我的电脑屏幕，下载视频',mobile=True))
            for mock in mocks:mock.assert_not_called()
    def test_original_history_and_memory_shared(self):
        old=self.store.add_message('user','原有的共同聊天，不能删除')
        memory=self.store.upsert_memory('profile','用户有一只叫栗子的猫')
        list(self.agent.chat_stream('我拿手机来陪你聊聊',mobile=True))
        rows=self.store.recent_messages(limit=20)
        self.assertIn(old['content'],[r['content'] for r in rows])
        self.assertEqual(self.store.get_memory(memory['id'])['content'],memory['content'])
        self.assertTrue(any(row['source']=='mobile' for row in rows))


class Gateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
        openssl=shutil.which('openssl')
        if not openssl:raise RuntimeError('OpenSSL required for HTTPS tests')
        subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(cls.root/'phone.key'),'-out',str(cls.root/'phone.crt'),'-days','1','-subj','/CN=localhost'],check=True,capture_output=True,creationflags=0x08000000)
        cls.requests=[]
        class Backend(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def log_message(self,*args):pass
            def do_GET(self):
                cls.requests.append(('GET',self.path,None))
                data=json.dumps({'messages':[dict(id=1,role='user',content='原有测试记录',created_at='2026-10-17',used_memory='PRIVATE'),dict(id=2,role='system',content='PRIVATE')],'stage':'熟悉'}).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                cls.requests.append(('POST',self.path,payload))
                if self.path=='/api/chat/stop':
                    raw=b'{"stopping":true}';self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
                events=[dict(type='user_saved',message=dict(id=3,role='user',content=payload['text'])),dict(type='delta',text='隔离回复'),dict(type='notice',message='PRIVATE ERROR'),dict(type='recall',memories=['PRIVATE']),dict(type='done',message=dict(id=4,role='assistant',content='隔离回复',used_memory='PRIVATE'))]
                raw=''.join('data: '+json.dumps(event,ensure_ascii=False)+'\n\n' for event in events).encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        cls.backend=ThreadingHTTPServer(('127.0.0.1',0),Backend)
        cls.backend.daemon_threads=True
        cls.bt=threading.Thread(target=cls.backend.serve_forever,daemon=True);cls.bt.start()
        cls.service=m.Service(cls.backend.server_port,cls.root,Path(__file__).parent/'web',dict(port=0,bind='127.0.0.1',addresses=['127.0.0.1'],networks=[]))
        cls.port=cls.service.httpd.server_port;cls.host='127.0.0.1:'+str(cls.port);cls.origin='https://'+cls.host
        cls.service.hosts={cls.host};cls.service.start()
    @classmethod
    def tearDownClass(cls):
        cls.service.close();cls.backend.shutdown();cls.backend.server_close();cls.temp.cleanup()
    def setUp(self):
        with self.service.state.lock:
            self.service.state.data.pop('security',None);self.service.state.pending=None
            self.service.state.data['devices']={};self.service.state.data['receipts']={};self.service.state.failures.clear();self.service.state.pair_attempts.clear();self.service.state.active.clear();self.service.state.save()
        self.cookie='';self.csrf='';self.requests.clear()
        self.service.budget.buckets.clear()
    def request(self,method,path,payload=None,headers=None):
        conn=http.client.HTTPSConnection('127.0.0.1',self.port,context=ssl._create_unverified_context(),timeout=5)
        h={'Host':self.host,'Origin':self.origin,'Content-Type':'application/json','X-Kele-CSRF':self.csrf}
        if self.cookie:h['Cookie']=self.cookie
        h.update(headers or {})
        conn.request(method,path,json.dumps(payload).encode() if payload is not None else None,h)
        response=conn.getresponse();result=(response.status,response.read(),dict(response.getheaders()));conn.close();return result
    def pair(self):
        code=self.service.state.issue()['code'];status,raw,headers=self.request('POST','/m/pair',dict(code=code,label='test phone'))
        self.assertEqual(status,200);self.cookie=headers['Set-Cookie'].split(';')[0]
        status,raw,_=self.request('GET','/m/session');self.assertEqual(status,200);self.csrf=json.loads(raw)['csrf']
        return headers
    def test_tls_landing(self):
        status,raw,headers=self.request('GET','/')
        self.assertEqual(status,200);self.assertIn('和可乐连接'.encode(),raw)
        self.assertIn("default-src 'self'",headers['Content-Security-Policy'])
        self.assertEqual(headers['Cache-Control'],'no-store')
    def test_cross_origin_response_isolation(self):
        status,raw,headers=self.request('GET','/')
        self.assertEqual(headers['Cross-Origin-Resource-Policy'],'same-origin')
        self.assertEqual(headers['Cross-Origin-Opener-Policy'],'same-origin')
        self.assertEqual(headers['X-DNS-Prefetch-Control'],'off')
        self.assertIn("worker-src 'self'",headers['Content-Security-Policy'])
    def test_request_budget_returns_retry_after(self):
        with patch.object(self.service.budget,'allow',return_value=False):
            status,raw,headers=self.request('GET','/')
        self.assertEqual(status,429);self.assertEqual(headers['Retry-After'],'15')
    def test_anonymous_token_guessing_rate_limited(self):
        for n in range(20):self.assertEqual(self.request('GET','/m/session')[0],401)
        self.assertEqual(self.request('GET','/m/session')[0],429)
    def test_malformed_cookie_never_hits_state(self):
        with patch.object(self.service.state,'session') as session:
            self.assertEqual(self.request('GET','/m/session',headers={'Cookie':'__Host-kele_phone=bad'})[0],401)
        session.assert_not_called()
    def test_oversized_header_rejected(self):
        self.assertEqual(self.request('GET','/',headers={'X-Test':'x'*17000})[0],431)
    def test_many_headers_rejected(self):
        self.assertEqual(self.request('GET','/',headers={f'X-Test-{i}':'v' for i in range(50)})[0],431)
    def test_get_with_body_rejected(self):
        self.assertEqual(self.request('GET','/',payload={})[0],400)
    def test_unexpected_stop_logout_fields_rejected(self):
        self.pair()
        self.assertEqual(self.request('POST','/m/stop',dict(id='a'*32,extra=True))[0],400)
        self.assertEqual(self.request('POST','/m/logout',dict(extra=True))[0],400)
        self.assertEqual(self.request('GET','/m/session')[0],200)
    def test_label_type_and_size_rejected(self):
        code=self.service.state.issue()['code']
        for label in (['bad'],'x'*41):
            self.assertEqual(self.request('POST','/m/pair',dict(code=code,label=label))[0],400)
        self.assertEqual(self.request('POST','/m/pair',dict(code=code,label='valid'))[0],200)
    def raw_request(self,head,body=b''):
        conn=ssl._create_unverified_context().wrap_socket(__import__('socket').create_connection(('127.0.0.1',self.port),timeout=5),server_hostname='localhost')
        try:
            conn.sendall(head.encode('ascii')+body)
            response=http.client.HTTPResponse(conn);response.begin();return response.status,response.read()
        finally:conn.close()
    def test_duplicate_critical_headers_rejected(self):
        for name,value in [('Host',self.host),('Origin',self.origin),('Cookie','x=y'),('Content-Length','0'),('X-Kele-CSRF','x')]:
            head=f'GET / HTTP/1.1\r\nHost: {self.host}\r\n'
            if name!='Host':head+=f'{name}: {value}\r\n'
            head+=f'{name}: {value}\r\n\r\n'
            self.assertEqual(self.raw_request(head)[0],400,name)
    def test_duplicate_json_keys_rejected(self):
        body=b'{"code":"bad","code":"second"}'
        head=f'POST /m/pair HTTP/1.1\r\nHost: {self.host}\r\nOrigin: {self.origin}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n'
        self.assertEqual(self.raw_request(head,body)[0],400)
    def test_transfer_encoding_and_expect_rejected(self):
        for header,status in [('Transfer-Encoding: chunked',400),('Expect: 100-continue',417)]:
            head=f'POST /m/pair HTTP/1.1\r\nHost: {self.host}\r\nOrigin: {self.origin}\r\n{header}\r\nContent-Length: 2\r\n\r\n'
            self.assertEqual(self.raw_request(head,b'{}')[0],status)
    def test_unauthenticated_history_blocked(self):
        self.assertEqual(self.request('GET','/m/history')[0],401);self.assertEqual(self.requests,[])
    def test_home_screen_manifest_contains_no_pair_secret(self):
        status,raw,headers=self.request('GET','/manifest.webmanifest')
        self.assertEqual(status,200);manifest=json.loads(raw)
        self.assertEqual(manifest['start_url'],'/');self.assertEqual(manifest['scope'],'/')
        self.assertEqual(manifest['display'],'standalone')
        self.assertIn('application/manifest+json',headers['Content-Type'])
        self.assertEqual(headers['Cache-Control'],'no-store')
        self.assertNotIn('token',raw.decode());self.assertNotIn('csrf',raw.decode())
    def test_home_screen_icons_are_static_public_images(self):
        for size in (180,192,512):
            status,raw,headers=self.request('GET',f'/icon-{size}.png')
            self.assertEqual(status,200);self.assertTrue(raw.startswith(b'\x89PNG'))
            self.assertEqual(headers['Content-Type'],'image/png')
        self.assertEqual(self.requests,[])
    def test_new_assets_keep_exact_route_allowlist(self):
        for route in ('/manifest.webmanifest?token=x','/icon-512.png/../phone.key','/mobile/icon-192.png','/sw.js?token=x','/sw.js/../phone.key'):
            self.assertEqual(self.request('GET',route)[0],404,route)
    def test_public_offline_assets_without_authentication(self):
        for route,kind in (('/sw.js','application/javascript'),('/offline.html','text/html'),('/offline.css','text/css')):
            status,raw,headers=self.request('GET',route)
            self.assertEqual(status,200);self.assertIn(kind,headers['Content-Type'])
            self.assertEqual(headers['Cache-Control'],'no-store');self.assertNotIn(b'PRIVATE',raw)
        self.assertEqual(self.requests,[])
    def test_wrong_host(self):
        self.assertEqual(self.request('GET','/',headers={'Host':'evil.example'})[0],403)
    def test_cross_origin_pair_blocked(self):
        code=self.service.state.issue()['code']
        self.assertEqual(self.request('POST','/m/pair',dict(code=code),{'Origin':'https://evil.example'})[0],403)
    def test_missing_origin_pair_blocked(self):
        code=self.service.state.issue()['code']
        self.assertEqual(self.request('POST','/m/pair',dict(code=code),{'Origin':''})[0],403)
    def test_cross_site_blocked(self):
        self.assertEqual(self.request('GET','/',headers={'Sec-Fetch-Site':'cross-site'})[0],403)
    def test_cookie_attributes(self):
        headers=self.pair();cookie=headers['Set-Cookie']
        for value in ('__Host-','Secure','HttpOnly','SameSite=Strict','Path=/'):self.assertIn(value,cookie)
    def test_shared_history_filtered(self):
        self.pair();status,raw,_=self.request('GET','/m/history');self.assertEqual(status,200)
        self.assertIn('原有测试记录'.encode(),raw);self.assertNotIn(b'PRIVATE',raw)
        self.assertEqual(self.requests[-1][1],'/api/history?limit=120')
    def test_no_proxy_to_admin_routes(self):
        self.pair()
        for path in ('/api/settings','/api/chat/clear','/api/memories/purge','/api/shutdown','/api/computer/launch','/api/mobile-link/pair','/api/mobile-link/lock','/api/mobile-link/enroll','/m/chat?path=/api/shutdown'):
            self.assertEqual(self.request('POST',path,{})[0],404,path)
        self.assertEqual(self.requests,[])
    def test_static_traversal_blocked(self):
        for path in ('/../config.json','/%2e%2e/config.json','/data/app.db','/mobile/../../config.json'):
            self.assertEqual(self.request('GET',path)[0],404)
    def test_csrf_rejected(self):
        self.pair();self.assertEqual(self.request('POST','/m/chat',dict(text='hi',id='a'*32),{'X-Kele-CSRF':'invalid'})[0],403)
        self.assertEqual(self.requests,[])
    def test_no_arbitrary_chat_payload(self):
        self.pair();self.assertEqual(self.request('POST','/m/chat',dict(text='hi',id='a'*32,diagnostic=True,photo_id='x'))[0],400)
    def test_stream_filtered_and_mobile_endpoint(self):
        self.pair();status,raw,_=self.request('POST','/m/chat',dict(text='手机测试',id='a'*32))
        self.assertEqual(status,200);self.assertIn('隔离回复'.encode(),raw);self.assertNotIn(b'PRIVATE',raw)
        self.assertEqual(self.requests[-1][1],'/api/mobile/chat/stream')
        self.assertEqual(set(self.requests[-1][2]),{'text','request_id'})
    def test_duplicate_not_forwarded(self):
        self.pair();self.request('POST','/m/chat',dict(text='hi',id='a'*32));n=len(self.requests)
        self.assertEqual(self.request('POST','/m/chat',dict(text='hi',id='a'*32))[0],400)
        self.assertEqual(len(self.requests),n)
    def test_logout_revokes(self):
        self.pair();self.assertEqual(self.request('POST','/m/logout',{})[0],200)
        self.assertEqual(self.request('GET','/m/history')[0],401)
    def test_no_delete(self):
        self.pair();self.assertEqual(self.request('DELETE','/api/memories/1')[0],405);self.assertEqual(self.requests,[])
    def test_oversized_payload(self):
        self.pair();self.assertEqual(self.request('POST','/m/chat',dict(text='x'*21000,id='a'*32))[0],400)
    def test_foreign_stop_is_noop(self):
        self.pair();self.assertFalse(json.loads(self.request('POST','/m/stop',dict(id='b'*32))[1])['stopping'])
        self.assertEqual(self.requests,[])
    def test_revocation_blocks_next_request(self):
        self.pair();key=next(iter(self.service.state.data['devices']));self.service.state.revoke(self.service.state.data['devices'][key]['id'])
        self.assertEqual(self.request('GET','/m/history')[0],401)
    def test_session_response_has_no_keys(self):
        self.pair();status,raw,_=self.request('GET','/m/session')
        self.assertEqual(status,200)
        self.assertEqual(set(json.loads(raw)),{'ok','csrf','label'})
    def test_upstream_error_is_generic(self):
        self.pair()
        with patch.object(self.service,'local_json',side_effect=OSError('PRIVATE API KEY')):
            status,raw,_=self.request('GET','/m/history')
        self.assertEqual(status,503);self.assertNotIn(b'PRIVATE',raw)
    def test_wrong_content_type_rejected(self):
        self.pair();self.assertEqual(self.request('POST','/m/chat',dict(text='hi',id='a'*32),{'Content-Type':'text/plain'})[0],400)
    def test_remote_address_rejected(self):
        original=self.service.networks
        self.service.networks=[]
        try:self.assertEqual(self.request('GET','/')[0],403)
        finally:self.service.networks=original

    def test_exclusive_preserves_session_and_chat_but_blocks_pairing(self):
        self.pair();oldcsrf=self.csrf;self.service.state.lock_current()
        self.assertEqual(self.request('GET','/m/session')[0],200)
        self.assertEqual(json.loads(self.request('GET','/m/session')[1])['csrf'],oldcsrf)
        self.assertEqual(self.request('POST','/m/chat',dict(text='synthetic allowed',id='c'*32))[0],200)
        self.assertEqual(self.request('POST','/m/pair',dict(code='AAAA-BBBB-CCCC',label='stranger'))[0],400)

    def test_exclusive_grant_is_needed_for_new_phone(self):
        self.pair();self.service.state.lock_current();self.cookie='';self.csrf=''
        self.assertEqual(self.request('GET','/m/history')[0],401)
        grant=self.service.state.authorize_one()
        self.assertEqual(self.request('POST','/m/pair',dict(code=grant['code'],label='approved second'))[0],200)
        self.assertFalse(self.service.state.security_status()['enrollment_open'])

class MobileIntegration(unittest.TestCase):
    def test_device_policy_endpoints_require_explicit_local_actions(self):
        from app import server
        from unittest.mock import Mock
        for path,confirm,method in [('/api/mobile-link/lock','lock_current_devices','lock_devices'),('/api/mobile-link/enroll','allow_one_device','authorize_one_device')]:
            handler=object.__new__(server.Handler);handler.error=Mock();handler.json=Mock()
            with patch.object(server,'get_app',return_value=Mock()),patch.object(m,method,return_value={'ok':True}) as action:
                for invalid in ({},{'confirm':'wrong'},{'confirm':confirm,'extra':True}):handler.handle_api_post(path,invalid)
                action.assert_not_called();self.assertEqual(handler.error.call_args.args[0],400)
                handler.handle_api_post(path,{'confirm':confirm});action.assert_called_once_with()
    def test_desktop_administration_rejects_foreign_origins_hosts_and_peers(self):
        from app import server
        from unittest.mock import Mock
        handler=object.__new__(server.Handler);handler.server=Mock(server_address=('127.0.0.1',8726));handler.client_address=('127.0.0.1',1)
        handler.headers={'Host':'127.0.0.1:8726'};self.assertTrue(handler.local_api_request())
        for headers,peer in [({'Host':'evil.example'},'127.0.0.1'),({'Host':'127.0.0.1:8726','Origin':'https://evil.example'},'127.0.0.1'),({'Host':'127.0.0.1:8726','Sec-Fetch-Site':'cross-site'},'127.0.0.1'),({'Host':'127.0.0.1:8726'},'192.168.1.10')]:
            handler.headers=headers;handler.client_address=(peer,1);self.assertFalse(handler.local_api_request())
    def test_server_syncs_desktop_when_mobile_finishes(self):
        from app import server
        from unittest.mock import Mock
        app=Mock();app.chat_request_lock=threading.Lock();app.chat_requests={}
        app.agent.chat_stream.return_value=iter([dict(type='done',message=dict(id=1,role='assistant',content='Synthetic reply'))])
        handler=object.__new__(server.Handler)
        handler.start_stream=Mock();handler.write_chunk=Mock();handler.end_stream=Mock();handler.error=Mock()
        with patch.object(server,'get_app',return_value=app):handler.chat_stream(dict(text='hi',request_id='phone-test'),mobile=True)
        app.hub.broadcast.assert_called_once_with({'type':'mobile_sync'})
        self.assertTrue(app.agent.chat_stream.call_args.kwargs['mobile'])
        self.assertEqual(app.chat_requests,{})
    def test_phone_and_desktop_turns_do_not_overlap(self):
        from app import server
        from unittest.mock import Mock
        for existing,mobile in [('phone-existing',False),('desktop-existing',True)]:
            app=Mock();app.chat_request_lock=threading.Lock();app.chat_requests={existing:threading.Event()}
            handler=object.__new__(server.Handler);handler.error=Mock();handler.start_stream=Mock()
            with patch.object(server,'get_app',return_value=app):handler.chat_stream(dict(text='hi',request_id='new'),mobile=mobile)
            self.assertEqual(handler.error.call_args.args[0],409)
            app.agent.chat_stream.assert_not_called();handler.start_stream.assert_not_called()

if __name__=='__main__':unittest.main()
