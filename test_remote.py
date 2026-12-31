import base64, hashlib, http.client, json, os, socket, struct, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
import gm_remote as gm

def fake_server(listener, messages):
    c,_=listener.accept(); c.settimeout(4)
    with c, c.makefile('rb') as f:
        lines=[]
        while True:
            line=f.readline(); assert line
            if line==b'\r\n': break
            lines.append(line)
        key=[x.split(b':',1)[1].strip() for x in lines if x.lower().startswith(b'sec-websocket-key:')][0]
        accept=base64.b64encode(hashlib.sha1(key+b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
        c.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '+accept+b'\r\n\r\n')
        def read():
            a,b=f.read(2); n=b&127; assert b&128
            if n==126:n=struct.unpack('!H',f.read(2))[0]
            elif n==127:n=struct.unpack('!Q',f.read(8))[0]
            mask=f.read(4); data=f.read(n); obj=json.loads(bytes(v^mask[i%4] for i,v in enumerate(data)))
            messages.append(obj); return obj
        def send(obj):
            data=json.dumps(obj).encode(); assert len(data)<126; c.sendall(bytes([0x81,len(data)])+data)
        reg=read(); assert reg['type']=='register'; send({'type':'response','id':'register','payload':{'pairingType':'PROMPT'}}); send({'type':'registered','id':'register','payload':{'client-key':'test-key'}})
        req=read(); send({'type':'response','id':req['id'],'payload':{'returnValue':True}})

class Tests(unittest.TestCase):
    def test_pair_and_volume_with_mock_tv(self):
        with tempfile.TemporaryDirectory() as d, socket.socket() as l:
            l.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); l.bind(('127.0.0.1',3000)); l.listen(1)
            messages=[]; worker=threading.Thread(target=fake_server,args=(l,messages),daemon=True); worker.start()
            with patch.object(gm,'private_ip',lambda x:x=='127.0.0.1'),patch.object(gm,'CONFIG',Path(d)/'config.json'),patch.object(gm,'config',{'token':'test','tvs':{}}):
                tv=gm.TV(); tv.connect('127.0.0.1',True)
                deadline=time.monotonic()+3
                while tv.status()['state'] not in ('ready','error') and time.monotonic()<deadline: time.sleep(.025)
                self.assertEqual(tv.status()['state'],'ready',tv.status())
                self.assertEqual(tv.command('','VOLUP',''),{'ok':True}); self.assertEqual(messages[1]['uri'],'ssap://audio/volumeUp')
                self.assertEqual(gm.config['tvs']['127.0.0.1']['key'],'test-key'); tv.forget(); self.assertEqual(tv.status()['state'],'idle')
            worker.join(2)
    def test_http_and_authorization(self):
        server=gm.http.server.ThreadingHTTPServer(('127.0.0.1',0),gm.Handler)
        t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
        try:
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=2)
            c.request('GET','/'); r=c.getresponse(); self.assertEqual(r.status,200); self.assertIn(b'GM',r.read()); c.close()
            c.request('GET','/api/status'); r=c.getresponse(); self.assertEqual(r.status,403); r.read(); c.close()
            c.request('GET','/api/status',headers={'X-GM-Token':gm.config['token']}); r=c.getresponse(); self.assertEqual(r.status,200); self.assertIn('state',json.loads(r.read())); c.close()
            c.request('POST','/api/connect',body=json.dumps({'ip':'8.8.8.8'}),headers={'X-GM-Token':gm.config['token'],'Content-Type':'application/json'}); r=c.getresponse(); self.assertEqual(r.status,400); r.read(); c.close()
        finally: server.shutdown(); server.server_close()
    def test_local_ip(self):
        self.assertTrue(gm.private_ip('192.168.1.1')); self.assertFalse(gm.private_ip('8.8.8.8')); self.assertFalse(gm.private_ip('127.0.0.1'))

if __name__=='__main__': unittest.main(verbosity=2)
