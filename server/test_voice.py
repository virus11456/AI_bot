"""Local, ephemeral TLS integration test. The live switch uses a signed-in Codex CLI."""
import argparse
import tempfile,os,secrets,ssl,socket,threading,hmac,sys
import numpy as np,soundfile as sf
from pathlib import Path
from gateway import take,Gateway,Voice,EMOTIONS
from device_client import read_file, request
from playback import add_playback_options, playback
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
def test():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tw')
    parser.add_argument('en')
    parser.add_argument('--live', action='store_true', help='Send two questions using a real Codex login')
    parser.add_argument('--parts', action='store_true', help='Request early audio at a natural pause')
    add_playback_options(parser)
    args = parser.parse_args()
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
            assert take(s,1)==b'R';push(s,read_file(args.tw));assert take(s,1)==b'E'
        assert not v.history;print('PASS no fallback on GPT failure')
        live=args.live
        if live:voice.ask=original
        else:
            from replay_gateway import replay
            voice.ask=replay
            print('Offline short examples' if voice.brief_mode() else 'Offline replay of recorded answers')
        print('Inference threads', v.threads, 'parallel TTS', v.tail_tts is not None)
        for lang,file in zip(['tw','en'],[args.tw,args.en]):
            pcm=read_file(file)
            parts = args.parts
            early = []

            def record_first(audio, seconds):
                early.append((audio, seconds))

            with playback(args.playback) as player:
                emotion,pages,result,elapsed=request(root,sock.getsockname(),pcm, player=player,
                                                     on_first=record_first if parts else None)
            if parts and not live:
                # The short English answer fits in one part.
                expected = 0 if voice.brief_mode() and lang == 'en' else 1
                assert len(early) == expected, 'Unexpected segment count'
            if early:
                audio, first = early[0]
                assert result.startswith(audio) and len(result) > len(audio)
                duration = len(audio) / 32000
                print(f'{lang} first={first:.2f}s first_audio={duration:.2f}s '
                      f'estimated_gap={max(0, elapsed-first-duration):.2f}s')
            for i,img in enumerate(pages):
                img.save('captions-'+lang+str(i)+'.png')
            assert len(result)>10000
            if not live and lang=='en':assert 'molecules' in v.recognize(result).lower()
            sf.write('reply-'+lang+'.wav',np.frombuffer(result,dtype='<i2'),16000)
            print(lang,EMOTIONS[emotion],len(pages),'pages',len(result)/32000,'audio sec',round(elapsed,2),'latency',v.history[-1])
            print('Stage seconds', {k: round(t, 3) for k, t in v.timings.items() if k != 'reused'})
            if not live:
                _,_,repeat,latency=request(root,sock.getsockname(),pcm)
                assert v.timings['reused'] and repeat==result
                print('PASS',lang,'repeat audio',round(latency,2),'seconds')
        if sys.platform in ('linux', 'darwin'):
            import resource
            scale = 1024 if sys.platform=='linux' else 1024**2
            print('Peak RSS MiB',round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/scale))
original=voice.ask
if __name__=='__main__':test()
