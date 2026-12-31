#!/usr/bin/env python3
"""GM Remote: private local-network web interface for personally owned LG webOS TVs."""
import base64, hashlib, hmac, http.server, ipaddress, json, os, queue, secrets, socket, ssl, struct, sys, threading, time
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent
CONFIG=Path(os.environ.get('LOCALAPPDATA') or Path.home())/'GMRemote'/'config.json'
PORT=8765
MAX_FRAME=2*1024*1024
PRIVATE=[ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','169.254.0.0/16')]
def private_ip(value):
    try:
        a=ipaddress.ip_address(value); return a.version==4 and any(a in n for n in PRIVATE)
    except ValueError: return False

def load_config():
    try:
        c=json.loads(CONFIG.read_text(encoding='utf-8')); assert isinstance(c,dict)
    except (OSError,ValueError,AssertionError): c={}
    if not isinstance(c.get('token'),str) or len(c['token'])<24: c['token']=secrets.token_urlsafe(27)
    if not isinstance(c.get('tvs'),dict): c['tvs']={}
    return c

config=load_config()
def save_config():
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    tmp=CONFIG.with_suffix('.tmp'); tmp.write_text(json.dumps(config,indent=2),encoding='utf-8'); os.replace(tmp,CONFIG)

class RemoteError(Exception): pass
class CommandError(RemoteError): pass
class WebSocket:
    def __init__(self,url,expected_ip,pin=None,timeout=6):
        u=urlsplit(url); host=u.hostname
        if u.scheme not in ('ws','wss') or host!=expected_ip or not private_ip(host) or u.username or u.password or u.fragment or u.port not in (3000,3001):
            raise RemoteError('Indirizzo WebSocket TV non valido.')
        self.sock=None; self.file=None; self.lock=threading.Lock(); self.fingerprint=None
        try:
            self.sock=socket.create_connection((host,u.port),timeout=timeout)
            if u.scheme=='wss':
                # Local TVs use self-signed certificates. Trust on first explicit pairing,
                # then pin this certificate for subsequent connections on this IP.
                ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); ctx.check_hostname=False; ctx.verify_mode=ssl.CERT_NONE
                self.sock=ctx.wrap_socket(self.sock,server_hostname=host)
                cert=self.sock.getpeercert(binary_form=True)
                self.fingerprint=hashlib.sha256(cert).hexdigest()
                if pin and not hmac.compare_digest(pin,self.fingerprint): raise RemoteError('Certificato TV cambiato. Controlla l’IP e dissocia soltanto se riconosci il televisore.')
            key=base64.b64encode(secrets.token_bytes(16)).decode('ascii')
            path=(u.path or '/')+('?' + u.query if u.query else '')
            if '\r' in path or '\n' in path: raise RemoteError('Percorso TV non valido.')
            self.sock.sendall((f'GET {path} HTTP/1.1\r\nHost: {host}:{u.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode('ascii'))
            self.file=self.sock.makefile('rb'); status=self.file.readline(4096)
            if not status.startswith(b'HTTP/1.1 101 '): raise RemoteError('La TV non ha accettato il collegamento WebSocket.')
            headers={}
            for i in range(50):
                line=self.file.readline(4096)
                if line==b'\r\n': break
                if not line or b':' not in line: raise RemoteError('Risposta TV non valida.')
                k,v=line.split(b':',1); headers[k.strip().lower()]=v.strip()
            else: raise RemoteError('Risposta TV troppo grande.')
            accept=base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
            if headers.get(b'sec-websocket-accept')!=accept or headers.get(b'upgrade',b'').lower()!=b'websocket': raise RemoteError('Handshake TV non valido.')
        except Exception:
            self.close(); raise
    def settimeout(self,t): self.sock.settimeout(t)
    def _read(self,n):
        data=self.file.read(n)
        if data is None or len(data)!=n: raise RemoteError('Connessione TV interrotta.')
        return data
    def send(self,data,opcode=1):
        if isinstance(data,str): data=data.encode('utf-8')
        n=len(data); head=bytes([0x80|opcode]); mask=secrets.token_bytes(4)
        if n<126: head+=bytes([0x80|n])
        elif n<65536: head+=bytes([0x80|126])+struct.pack('!H',n)
        else: head+=bytes([0x80|127])+struct.pack('!Q',n)
        frame=head+mask+bytes(v^mask[i%4] for i,v in enumerate(data))
        with self.lock: self.sock.sendall(frame)
    def json(self,data): self.send(json.dumps(data,separators=(',',':'),ensure_ascii=False))
    def receive(self):
        parts=[]; total=0; started=False
        while True:
            a,b=self._read(2); fin=bool(a&128); op=a&15; n=b&127
            if a&112 or b&128: raise RemoteError('Frame TV non valido.')
            if n==126: n=struct.unpack('!H',self._read(2))[0]
            elif n==127: n=struct.unpack('!Q',self._read(8))[0]
            if n>MAX_FRAME or total+n>MAX_FRAME: raise RemoteError('Risposta TV troppo grande.')
            data=self._read(n)
            if op==8: raise RemoteError('La TV ha chiuso la connessione.')
            if op==9: self.send(data,10); continue
            if op==10: continue
            if op==1 and not started: started=True
            elif op!=0 or not started: raise RemoteError('Frame TV non supportato.')
            parts.append(data); total+=n
            if fin: return b''.join(parts).decode('utf-8')
    def receive_json(self):
        data=json.loads(self.receive())
        if not isinstance(data,dict): raise RemoteError('Risposta TV non valida.')
        return data
    def close(self):
        if self.sock:
            try: self.sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            try: self.sock.close()
            except OSError: pass
        if self.file:
            try: self.file.close()
            except OSError: pass

PERMISSIONS=['LAUNCH','CONTROL_AUDIO','CONTROL_POWER','CONTROL_INPUT_TV','CONTROL_INPUT_MEDIA_PLAYBACK','CONTROL_INPUT_JOYSTICK','CONTROL_MOUSE_AND_KEYBOARD','READ_INSTALLED_APPS']
COMMANDS={'OFF':'system/turnOff','VOLUP':'audio/volumeUp','VOLDOWN':'audio/volumeDown','CHUP':'tv/channelUp','CHDOWN':'tv/channelDown','PLAY':'media.controls/play','PAUSE':'media.controls/pause'}
KEYS=set('HOME BACK UP DOWN LEFT RIGHT ENTER MUTE MENU EXIT INFO DASH REWIND FASTFORWARD 0 1 2 3 4 5 6 7 8 9'.split())
APPS={'netflix':('netflix',),'youtube':('youtube.leanback.v4','youtube'),'amazon':('amazon','amazon.video'),'disney':('com.disney.disneyplus-prod','disneyplus')}

class TV:
    def __init__(self):
        self.state='idle'; self.message=''; self.ip=config.get('last_ip',''); self.legacy=False
        self.ws=None; self.pointer=None; self.lock=threading.RLock(); self.command_lock=threading.Lock(); self.generation=0; self.ready_at=0
    def status(self):
        with self.lock: return {'state':self.state,'ip':self.ip,'message':self.message}
    def _set(self,state,message=''):
        with self.lock: self.state=state; self.message=message
    def _drop(self):
        old=[self.ws,self.pointer]; self.ws=self.pointer=None
        for w in old:
            if w: w.close()
    def connect(self,ip,legacy):
        if not private_ip(ip): raise RemoteError('Inserisci l’indirizzo IP locale della TV (es. 192.168.1.25).')
        with self.lock:
            self.generation+=1; gen=self.generation; self._drop(); self.ip=ip; self.legacy=bool(legacy); self._set('connecting')
            config['last_ip']=ip; save_config()
        threading.Thread(target=self._pair,args=(gen,ip,legacy),daemon=True).start(); return self.status()
    def _pair(self,gen,ip,legacy):
        w=None
        try:
            with self.lock: saved=dict(config['tvs'].get(ip,{}))
            scheme,port=('ws',3000) if legacy else ('wss',3001)
            w=WebSocket(f'{scheme}://{ip}:{port}',ip,saved.get('cert') if not legacy else None)
            w.settimeout(75)
            with self.lock:
                if gen!=self.generation: w.close(); return
                self.ws=w
            payload={'forcePairing':False,'pairingType':'PROMPT','manifest':{'manifestVersion':1,'appVersion':'1.0','permissions':PERMISSIONS}}
            if saved.get('key'): payload['client-key']=saved['key']
            w.json({'id':'register','type':'register','payload':payload})
            while True:
                result=w.receive_json(); p=result.get('payload') or {}; typ=result.get('type')
                with self.lock:
                    if gen!=self.generation: return
                    if typ=='registered':
                        key=p.get('client-key') or saved.get('key')
                        if not key: raise RemoteError('La TV non ha restituito la chiave di associazione.')
                        record={'key':key}
                        if w.fingerprint: record['cert']=w.fingerprint
                        elif saved.get('cert'): record['cert']=saved['cert']
                        config['tvs'][ip]=record; save_config(); w.settimeout(7); self._set('ready'); return
                    if typ=='error' or p.get('returnValue') is False: raise RemoteError('Associazione rifiutata. '+str(result.get('error') or p.get('errorText') or 'Riprova dopo Dissocia.'))
                    if p.get('pairingType')=='PIN': self._set('pin','Inserisci il PIN che appare sulla TV.')
                    else: self._set('pairing','Conferma la richiesta di connessione sulla TV.')
        except Exception as e:
            if w: w.close()
            with self.lock:
                if gen==self.generation:
                    self.ws=None; self._set('error',self.error_text(e,legacy))
    @staticmethod
    def error_text(e,legacy=False):
        if isinstance(e,(socket.timeout,TimeoutError)): return 'TV non raggiungibile o nessuna conferma ricevuta. Verifica rete, IP e richiesta sul televisore.'
        if isinstance(e,RemoteError): return str(e)
        return 'Collegamento non riuscito. Verifica IP, Wi-Fi e compatibilità webOS.'+(' Prova la modalità compatibilità per TV più vecchie.' if not legacy else '')
    def send_pin(self,pin):
        if not isinstance(pin,str) or not pin.isdigit() or not 1<=len(pin)<=12: raise RemoteError('PIN non valido.')
        with self.lock:
            if self.state!='pin' or not self.ws: raise RemoteError('Nessuna richiesta PIN in corso.')
            self.ws.json({'type':'request','id':'pin','uri':'ssap://pairing/setPin','payload':{'pin':pin}})
    def forget(self):
        with self.lock:
            self.generation+=1; self._drop(); config['tvs'].pop(self.ip,None); save_config(); self._set('idle')
        return self.status()
    def _request(self,ws,uri,payload=None):
        id='r-'+secrets.token_hex(5)
        msg={'id':id,'type':'request','uri':'ssap://'+uri}
        if payload is not None: msg['payload']=payload
        ws.json(msg)
        for _ in range(40):
            m=ws.receive_json()
            if m.get('id')!=id: continue
            p=m.get('payload') or {}
            if m.get('type')=='error' or p.get('returnValue') is False:
                raise CommandError('Comando non supportato o rifiutato dalla TV: '+str(m.get('error') or p.get('errorText') or ''))
            return p
        raise RemoteError('Nessuna risposta al comando.')
    def command(self,key,cmd,app):
        if sum(bool(x) for x in (key,cmd,app))!=1 or (key and key not in KEYS) or (cmd and cmd not in COMMANDS) or (app and app not in APPS): raise CommandError('Comando non valido.')
        with self.command_lock:
            with self.lock:
                if not self.ws or self.state!='ready': raise CommandError('Collega prima la TV.')
                w=self.ws; gen=self.generation; ip=self.ip; pointer=self.pointer
            try:
                if key:
                    if not pointer:
                        p=self._request(w,'com.webos.service.networkinput/getPointerInputSocket'); url=p.get('socketPath','')
                        if w.fingerprint and not url.startswith('wss://'): raise CommandError('La TV ha richiesto un canale puntatore non cifrato.')
                        pointer=WebSocket(url,ip,w.fingerprint)
                        with self.lock:
                            if gen!=self.generation: pointer.close(); raise CommandError('Connessione cambiata.')
                            self.pointer=pointer
                    try: pointer.send(f'type:button\nname:{key}\n\n')
                    except Exception:
                        pointer.close()
                        with self.lock:
                            if gen==self.generation: self.pointer=None
                        raise CommandError('Puntatore TV scollegato. Premi di nuovo il tasto.')
                elif cmd=='OFF':
                    self._request(w,COMMANDS[cmd]); self._set('idle',''); self._drop()
                elif cmd: self._request(w,COMMANDS[cmd])
                else:
                    last=None
                    for aid in APPS[app]:
                        try: self._request(w,'system.launcher/launch',{'id':aid}); last=None; break
                        except CommandError as e: last=e
                    if last: raise last
                return {'ok':True}
            except CommandError: raise
            except Exception as e:
                with self.lock:
                    if gen==self.generation: self._drop(); self._set('error',self.error_text(e,self.legacy))
                raise RemoteError(self.error_text(e,self.legacy))

tv=TV()

def discover():
    query=('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: urn:lge-com:service:webos-second-screen:1\r\n\r\n').encode()
    found=set(); deadline=time.monotonic()+3
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM,socket.IPPROTO_UDP) as s:
        s.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_TTL,2); s.settimeout(.5); s.sendto(query,('239.255.255.250',1900))
        while time.monotonic()<deadline:
            try: data,addr=s.recvfrom(8192)
            except socket.timeout: continue
            if private_ip(addr[0]) and b'webos-second-screen' in data.lower(): found.add(addr[0])
    return sorted(found)

class Handler(http.server.BaseHTTPRequestHandler):
    server_version='GMRemote/1.0'; sys_version=''
    def log_message(self,fmt,*args): pass
    def output(self,status,body,mime):
        self.send_response(status); self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers(); self.wfile.write(body)
    def json(self,status,body): self.output(status,json.dumps(body,ensure_ascii=False).encode(),'application/json; charset=utf-8')
    def allowed(self):
        return (private_ip(self.client_address[0]) or self.client_address[0]=='127.0.0.1') and hmac.compare_digest(self.headers.get('X-GM-Token',''),config['token'])
    def do_GET(self):
        p=urlsplit(self.path).path
        if p.startswith('/api/'):
            if not self.allowed(): return self.json(403,{'error':'Apri il link personale mostrato sul PC.'})
            if p=='/api/status': return self.json(200,tv.status())
            return self.json(404,{'error':'Risorsa non trovata.'})
        assets={'/':('index.html','text/html; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/app.js':('app.js','application/javascript; charset=utf-8'),'/icon.png':('icon.png','image/png')}
        if p not in assets: return self.output(404,b'Not found','text/plain')
        f,mime=assets[p]; self.output(200,(ROOT/'web'/f).read_bytes(),mime)
    def do_POST(self):
        if not self.allowed(): return self.json(403,{'error':'Accesso non autorizzato.'})
        if self.headers.get('Content-Type','').split(';')[0]!='application/json': return self.json(415,{'error':'Formato non valido.'})
        try:
            n=int(self.headers.get('Content-Length','0')); assert 0<n<=4096
            data=json.loads(self.rfile.read(n)); assert isinstance(data,dict)
            p=urlsplit(self.path).path
            if p=='/api/connect': result=tv.connect(data.get('ip',''),data.get('legacy',False))
            elif p=='/api/forget': result=tv.forget()
            elif p=='/api/discover': result={'devices':discover()}
            elif p=='/api/pin': tv.send_pin(data.get('pin','')); result={'ok':True}
            elif p=='/api/command': result=tv.command(data.get('key',''),data.get('command',''),data.get('app',''))
            else: return self.json(404,{'error':'Risorsa non trovata.'})
            self.json(200,result)
        except (ValueError,TypeError,AssertionError): self.json(400,{'error':'Richiesta non valida.'})
        except RemoteError as e: self.json(400,{'error':str(e)})
        except OSError: self.json(502,{'error':'Errore di rete o di configurazione locale.'})
        except Exception: self.json(500,{'error':'Errore interno. Riprova.'})

def local_ips():
    ips=set()
    try:
        # UDP connect chooses the default interface without transmitting any packets.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1',9)); ips.add(s.getsockname()[0])
    except OSError: pass
    try: ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError: pass
    return sorted(i for i in ips if private_ip(i))

def main():
    save_config()
    server=http.server.ThreadingHTTPServer(('0.0.0.0',PORT),Handler)
    server.daemon_threads=True
    print('\n GM REMOTE | Telecomando personale per LG webOS\n')
    print(' Apri Safari su iPhone e digita uno dei link sotto (stessa rete Wi-Fi):\n')
    ips=local_ips()
    if not ips: print(' Nessun IP locale rilevato: verifica il Wi-Fi del PC.')
    for i in ips: print(f' http://{i}:{PORT}/#{config["token"]}\n')
    print(' Lascia questa finestra aperta. Non condividere il link con altre persone.\n Per terminare premi Ctrl+C.\n')
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__=='__main__': main()
