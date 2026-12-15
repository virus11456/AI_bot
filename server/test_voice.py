"""Local, ephemeral TLS integration test. The live switch uses a signed-in Codex CLI."""
import tempfile,time,ipaddress,os,secrets,ssl,socket,threading,hmac,sys
from datetime import datetime,timedelta,timezone
import numpy as np,soundfile as sf
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from gateway import take,Gateway,Voice,EMOTIONS
from PIL import Image
import voice
from setup_keys import init
from pair import payload,send
def test_usb(root,key):
    data=payload(root,[('home','test-0001'),('手機熱點','test-0002')],9443)
    assert len(data)==2374 and data[2340:2372]==key and int.from_bytes(data[-2:],'little')==9443
    assert data[2177:].startswith('手機熱點'.encode())
    class Sim:
        def reset_input_buffer(self):self.step=0
        def write(self,blob):
            assert blob==[b'SPROUT01\n',data][self.step]
            self.step+=1;return len(blob)
        def readline(self):return [None,b'SPROUT READY',b'SPROUT STORED'][self.step]
    send(Sim(),data)
    for ssid,pw in [('x'*33,'12345678'),('abc','short'),('','12345678')]:
        try:payload(root,[(ssid,pw),('','')],9443)
        except ValueError:continue
        raise AssertionError('accepted invalid credentials')
    print('PASS simulated USB setup / Wi-Fi validation')
def read_file(f):
    x,sr=sf.read(f,dtype='float32',always_2d=True);x=x.mean(axis=1)
    return (np.interp(np.arange(0,len(x),sr/16000),np.arange(len(x)),x)*31000).astype('<i2').tobytes()
def test():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)/'keys';init(root,'localhost')
        v=Voice(os.environ['MODEL_DIR'],os.environ['FONT_PATH'])
        key=bytes.fromhex((root/'device.hex').read_text());test_usb(root,key)
        server=Gateway(v,root/'server.pem',root/'server.key',key)
        sock=socket.create_server(('127.0.0.1',0));threading.Thread(target=server.serve,args=(sock,),daemon=True).start()
        ctx=ssl.create_default_context(cafile=str(root/'ca.pem'))
        def connect(k):
            s=ctx.wrap_socket(socket.create_connection(sock.getsockname(),timeout=53),server_hostname='localhost')
            assert take(s,4)==b'SP01'
            s.sendall(hmac.digest(k,take(s,32),'sha256'));return s
        def push(s,x):
            for i in range(0,len(x),640):
                blob=x[i:i+640];s.sendall(len(blob).to_bytes(2,'big')+blob)
            s.sendall(b'\0\0')
        with connect(secrets.token_bytes(32)) as s:assert not s.recv(1)
        print('PASS invalid credential refused')
        with connect(key) as s:
            assert take(s,1)==b'R'
            with connect(key) as b:assert take(b,1)==b'B'
            push(s,bytes(16000));assert take(s,1)==b'E'
        print('PASS busy and silence')
        with connect(key) as s:
            assert take(s,1)==b'R';s.sendall(b'\x08\x02');assert not s.recv(1)
        print('PASS oversize rejected')
        def fail(q,h):raise RuntimeError('simulated GPT unavailable')
        voice.ask=fail
        with connect(key) as s:
            assert take(s,1)==b'R';push(s,read_file(sys.argv[1]));assert take(s,1)==b'E'
        assert not v.history;print('PASS no fallback on GPT failure')
        live='--live' in sys.argv
        if live:voice.ask=original
        else:
            def replay(q,h):
                if '海水' in q:return 'neutral','河流把岩石溶出的鹽分帶進海裡，海水蒸發後，鹽分就留了下來。'
                if 'sky' in q.lower():return 'neutral','The sky looks blue because air molecules scatter blue sunlight more strongly than red sunlight.'
                raise ValueError('Unexpected transcript')
            voice.ask=replay
            print('Offline replay of previously recorded GPT answers')
        for lang,file in zip(['tw','en'],sys.argv[1:3]):
            pcm=read_file(file)
            with connect(key) as s:
                assert take(s,1)==b'R'
                t=time.monotonic();push(s,pcm)
                assert take(s,1)==b'A'
                emotion,count=take(s,2)
                length=int.from_bytes(take(s,4),'big')
                assert count in range(1,7) and length<=1120000
                for i in range(count):
                    img=Image.frombytes('1',(224,96),take(s,2688))
                    assert img.getbbox()
                    img.save('captions-'+lang+str(i)+'.png')
                result=take(s,length)
                assert len(result)>10000
                if not live and lang=='en':assert 'molecules' in v.recognize(result).lower()
                sf.write('reply-'+lang+'.wav',np.frombuffer(result,dtype='<i2'),16000)
                print(lang,EMOTIONS[emotion],count,'pages',len(result)/32000,'audio sec',round(time.monotonic()-t,2),'latency',v.history[-1])
        if live:return
        for _ in range(2):
            with connect(key) as s:
                assert take(s,1)==b'R';push(s,bytes(16000));assert take(s,1)==b'E'
        with connect(key) as s:assert take(s,1)==b'B'
        print('PASS limit')
original=voice.ask
if __name__=='__main__':test()
