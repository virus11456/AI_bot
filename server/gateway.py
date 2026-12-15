"""Single-device TLS endpoint. No public listener by default."""
import hmac, ssl, socket, struct, os, time, secrets, threading, collections
from pathlib import Path
from voice import Voice, EMOTIONS

def take(s,n,until=None):
    data=bytearray()
    while len(data)<n:
        if until:
            left=until-time.monotonic()
            if left<=0:raise TimeoutError()
            s.settimeout(min(6,left))
        b=s.recv(n-len(data))
        if not b:raise EOFError
        data.extend(b)
    return bytes(data)

class Gateway:
    def __init__(self,engine,cert,key,token):
        if len(token)!=32:raise ValueError('32 random bytes required')
        self.secret=token;self.engine=engine
        self.ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        self.ctx.load_cert_chain(cert,key)
        self.hits=collections.deque()
        self.lock=threading.Lock()
        self.slots=threading.BoundedSemaphore(4)
    def client(self,conn):
        try:
            conn.settimeout(6)
            with self.ctx.wrap_socket(conn,server_side=True) as s:
                nonce=secrets.token_bytes(32)
                s.sendall(b'SP01'+nonce)
                proof = take(s, 32, time.monotonic() + 6)
                parts = hmac.compare_digest(proof, hmac.digest(self.secret, b'SP01-parts\0' + nonce, 'sha256'))
                if not parts and not hmac.compare_digest(proof, hmac.digest(self.secret, nonce, 'sha256')):
                    return
                if not self.lock.acquire(False):s.sendall(b'B');return
                try:
                    now=time.monotonic()
                    while self.hits and self.hits[0]<now-60:self.hits.popleft()
                    if len(self.hits)>=6:s.sendall(b'B');return
                    s.sendall(b'R')
                    data=bytearray();end=time.monotonic()+26
                    while True:
                        if time.monotonic()>end:raise TimeoutError()
                        n=int.from_bytes(take(s,2,end),'big')
                        if n==0:break
                        if n>2048 or n%2 or len(data)+n>640000:raise ValueError('audio')
                        data.extend(take(s,n,end))
                    self.hits.append(now)
                    sent = 0

                    def send_first(audio):
                        nonlocal sent
                        if sent or not 0 < len(audio) < 1120000 or len(audio) % 2:
                            raise ValueError('Invalid first segment')
                        s.settimeout(10)
                        s.sendall(b'P' + struct.pack('!I', len(audio)) + audio)
                        sent = len(audio)

                    try:
                        if parts:
                            em, pages, wav = self.engine.respond(data, on_first=send_first)
                        else:
                            em, pages, wav = self.engine.respond(data)
                        if (not 1 <= len(pages) <= 6 or any(len(p) != 2688 for p in pages)
                                or not sent < len(wav) <= 1120000 or len(wav) % 2 or em not in EMOTIONS):
                            raise ValueError('Invalid reply')
                        wav = wav[sent:]
                    except Exception as exc:
                        print('Voice request failed:',type(exc).__name__,flush=True);s.sendall(b'E');return
                    s.settimeout(42)
                    s.sendall(b'A'+struct.pack('!BBI',EMOTIONS.index(em),len(pages),len(wav))+b''.join(pages)+wav)
                    try:s.settimeout(2);s.unwrap().close()
                    except OSError:pass
                finally:self.lock.release()
        except (OSError,EOFError,ValueError,TimeoutError):pass
        finally:conn.close();self.slots.release()
    def serve(self,sock):
        while True:
            c,_=sock.accept()
            if not self.slots.acquire(False):c.close();continue
            threading.Thread(target=self.client,args=(c,),daemon=True).start()
if __name__=='__main__':
    if os.getuid()==0:raise SystemExit('Use an isolated unprivileged account')
    root=Path(os.getenv('CREDENTIALS_DIRECTORY') or os.environ['SPROUT_CONFIG'])
    token=bytes.fromhex((root/'device.hex').read_text().strip())
    server=Gateway(Voice(os.environ['MODEL_DIR'],os.environ['FONT_PATH']),root/'server.pem',root/'server.key',token)
    port = int(os.getenv('PORT', '9443'))
    with socket.create_server((os.getenv('BIND', '127.0.0.1'), port), backlog=4) as sock:
        if port == 0:
            print(f'Listening on port {sock.getsockname()[1]}', flush=True)
        server.serve(sock)
