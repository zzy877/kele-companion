import base64
import io
import unittest
import json
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from app.call_session import decode_call_frame, call_context, MAX_ENCODED


class CallFrameTests(unittest.TestCase):
    def frame(self, size=(1280, 720)):
        out = io.BytesIO(); Image.new('RGB', size, '#e5cbb3').save(out, 'JPEG')
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode()

    def test_normalizes_and_resizes_in_memory(self):
        result = decode_call_frame(self.frame())
        with Image.open(io.BytesIO(result)) as image:
            self.assertEqual(image.format, 'JPEG')
            self.assertEqual(image.size, (960, 540))

    def test_rejects_fake_corrupt_oversize_and_wrong_types(self):
        for value in ([], 7, 'file:///private.jpg', 'data:image/svg+xml;base64,AA==',
                      'data:image/jpeg;base64,!!!', 'data:image/png;base64,aGVsbG8=',
                      'x' * (MAX_ENCODED + 1), self.frame((4097, 2))):
            with self.subTest(value=str(value)[:60]), self.assertRaises(ValueError):
                decode_call_frame(value)

    def test_camera_off_context_prevents_extra_capture(self):
        self.assertIsNone(decode_call_frame(None))
        self.assertIsNone(decode_call_frame(''))
        self.assertIn('不要再调用本机摄像头', call_context(False))
        self.assertIn('一张即时画面', call_context(True))


class CallRouteTests(unittest.TestCase):
    def setUp(self):
        from app import server
        self.seen=[]
        def chat(text, **kwargs):
            self.seen.append((text, kwargs))
            yield {'type':'delta','text':'我在。'}
            yield {'type':'done','message':{},'reply_status':'completed'}
        self.fake=SimpleNamespace(agent=SimpleNamespace(chat_stream=chat), chat_request_lock=threading.Lock(), chat_requests={})
        self.mock=patch.object(server,'get_app',return_value=self.fake);self.mock.start()
        self.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.http.server_port)

    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join();self.mock.stop()

    def send(self, payload):
        request=urllib.request.Request(self.url+'/api/chat/stream',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
        return urllib.request.urlopen(request,timeout=5)

    def test_inline_frame_reaches_chat_without_photo_store(self):
        from app import companion_hub
        with patch.object(companion_hub,'photo',side_effect=AssertionError('call frames must remain ephemeral')):
            with self.send({'text':'看看我','call_active':True,'call_frame':CallFrameTests().frame()}) as result:
                self.assertIn(b'completed',result.read())
        text,kw=self.seen[0];self.assertEqual(text,'看看我');self.assertTrue(kw['image_data'].startswith(b'\xff\xd8'));self.assertIsNone(kw['image_id'])
        self.assertIn('一张即时画面',kw['vision_note']);self.assertEqual(self.fake.chat_requests,{})

    def test_camera_off_and_bad_frame(self):
        with self.send({'text':'看看我','call_active':True}) as result:result.read()
        self.assertIn('不要再调用本机摄像头',self.seen[0][1]['vision_note'])
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.send({'text':'你好','call_active':True,'call_frame':'bad'})
        self.assertEqual(raised.exception.code,400);self.assertEqual(len(self.seen),1)

    def test_shared_photo_during_call_is_not_labeled_as_live_camera(self):
        from app import companion_hub
        data=decode_call_frame(CallFrameTests().frame())
        with patch.object(companion_hub,'photo',return_value=(data,{})):
            with self.send({'text':'这张老照片怎么样','call_active':True,'photo_id':'shared-photo'}) as response:response.read()
        kwargs=self.seen[0][1]
        self.assertEqual(kwargs['image_id'],'shared-photo')
        self.assertIn('用户主动分享的静态图片',kwargs['vision_note'])
        self.assertIn('不是摄像头实时画面',kwargs['vision_note'])

    def test_static_missing_or_sibling_file_returns_404(self):
        for path in ('/avatar3d/missing.vrm','/../web-private/config.json'):
            with self.assertRaises(urllib.error.HTTPError) as raised:urllib.request.urlopen(self.url+path,timeout=5)
            self.assertEqual(raised.exception.code,404)


class CallLeaseTests(unittest.TestCase):
    def test_one_window_cannot_end_another_and_stale_leases_expire(self):
        from app import call_session as calls
        with patch.object(calls, '_leases', {}), patch.object(calls.time, 'monotonic', return_value=100) as clock:
            calls.update_lease('session-one', True);calls.update_lease('session-two', True)
            calls.update_lease('session-one', False);self.assertTrue(calls.active_call())
            clock.return_value=191;self.assertFalse(calls.active_call())
            calls.update_lease('session-three', True);self.assertEqual(len(calls._leases), 1)

    def test_video_call_blocks_autonomous_camera(self):
        from app import call_session as calls
        from app.life import camera_due
        with patch.object(calls, '_leases', {}):
            calls.update_lease('video-camera', True)
            self.assertFalse(camera_due(None, None))
            calls.update_lease('video-camera', False)
