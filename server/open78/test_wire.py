"""Python 3.12 -IBS test_wire.py REPO WEBSOCKETS_WHEEL. Local synthetic data only."""
import asyncio
from contextlib import asynccontextmanager, suppress
import json, os, secrets, shlex, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch

# Three equal-sized 20ms mono CELT silence frames, Opus code 3 CBR.
SILENCE = bytes.fromhex('fb 03 ff fe ff fe ff fe')
CASES = [('記住藍色','記住了。'),('What color?', 'Blue!'), ('打斷','第一句。'),
         ('故障',None),('Recover?', 'Restored!')]

def fake():
    assert sys.argv[1:3] == ['app-server','--stdio']
    model = 'gpt-6.1-terra'
    def rpc(method, **result):
        req = json.loads(input())
        assert req['method'] == method
        print(json.dumps(dict(id=req['id'], result=result)), flush=True)
        return req['params']
    rpc('initialize')
    assert json.loads(input())['method'] == 'initialized'
    rpc('account/read',account=dict(type='chatgpt'))
    opts = rpc('thread/start',model=model, modelProvider='openai',
               thread=dict(id='h', ephemeral=True),approvalPolicy='never',sandbox=dict(type='readOnly'))
    assert opts['model']==model and opts['modelProvider']=='openai'
    turn = rpc('turn/start',turn=dict(id='t'))
    log = Path(os.environ['HOME'])/'calls'
    i = log.stat().st_size if log.exists() else 0
    q,a = CASES[i]
    data = json.loads(turn['input'][0]['text'].split('spoken question as JSON: ',1)[1])
    assert turn['model']==model and data==dict(question=q,history=[list(c) for c in CASES[:min(i,2)]])
    with log.open('ab') as f: f.write(b'1')
    def emit(method, **kw):
        print(json.dumps(dict(method=method,params=dict(threadId='h',turnId='t',**kw))),flush=True)
    if a is None:
        emit('model/rerouted')
        a = 'Unwanted fallback!'
    item = dict(type='agentMessage',id='a',phase='final_answer')
    emit('item/started',item=item)
    for delta in ['hap','py|',a]:
        emit('item/agentMessage/delta',itemId='a',delta=delta)
    if i==2:
        time.sleep(10)
        return
    emit('item/completed',item=dict(item,text='happy|'+a))
    emit('turn/completed',turn=dict(id='t',status='completed'))

async def exercise(token):
    from open78 import bridge as b
    import websockets, websockets.asyncio.server as server
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus
    assert websockets.__version__=='15.0.1'
    host='127.0.0.1'
    mics,voices,spoken=[],[],[]
    queued, interrupted = asyncio.Event(), asyncio.Event()
    normal_closes = asyncio.Queue()
    async def receive(ws): return json.loads(await ws.recv())
    async def asr(ws):
        i=len(mics)
        assert await receive(ws)==dict(type='listen',state='start',mode='manual')
        assert await ws.recv()==SILENCE
        assert await receive(ws)==dict(type='listen',state='stop')
        mics.append(i)
        await b.send(ws,'text',text=CASES[i][0])
    async def tts(ws):
        i=len(voices)
        assert await receive(ws)==dict(type='config',voice='zh_female_wanwanxiaohe_moon_bigtts',
                                       sampleRate=24000,frameDuration=60)
        assert await receive(ws)==dict(type='start')
        voices.append(i)
        await b.send(ws,'tts',state='start')
        async for raw in ws:
            msg=json.loads(raw)
            if msg==dict(type='finish'):
                await b.send(ws,'tts',state='stop')
                await asyncio.wait_for(ws.wait_closed(), 3)
                normal_closes.put_nowait((i, ws.close_code))
                return
            assert msg==dict(type='text',text=CASES[i][1])
            spoken.append(i)
            await b.send(ws,'tts',state='sentence_start',text=msg['text'])
            await ws.send(SILENCE)
            if i == 2:
                # Overflow the default 16-frame high-water mark before abort.
                for _ in range(31):
                    await ws.send(SILENCE)
                queued.set()
                await asyncio.wait_for(ws.wait_closed(), 3)
                interrupted.set()
                return
            await b.send(ws,'tts',state='sentence_end',text=msg['text'])

    ready=asyncio.get_running_loop().create_future()
    serve=server.serve
    def url(s): return f'ws://127.0.0.1:{s.sockets[0].getsockname()[1]}'
    @asynccontextmanager
    async def ephemeral(fn,h,p,**kw):
        assert (h,p)==(host,8084)
        async with serve(fn,h,0,**kw) as s:
            ready.set_result(url(s)+'/xiaozhi/v1/')
            yield s
    async with serve(asr,host,0) as a, serve(tts,host,0) as t:
        with patch.object(b,'ASR',url(a)),patch.object(b,'TTS',url(t)),patch.object(server,'serve',ephemeral):
            task=asyncio.create_task(b.main())
            try:
                addr=await ready
                def ws(key):
                    return connect(addr,proxy=None,compression=None,additional_headers={
                        'Authorization':'Bearer '+key,'Protocol-Version':'1'})
                try:
                    async with ws('invalid'): raise AssertionError('Unexpected authorization')
                except InvalidStatus as e:
                    assert e.response.status_code==401
                async with ws(token) as d:
                    audio=dict(format='opus',sample_rate=16000,channels=1,frame_duration=60)
                    await b.send(d,'hello',version=1,transport='websocket',audio_params=audio)
                    hello=await receive(d)
                    sid=hello['session_id']
                    assert sid and hello['audio_params']==dict(audio,sample_rate=24000)
                    for i,(q,ans) in enumerate(CASES):
                        await b.send(d,'listen',session_id=sid,state='start',mode='manual')
                        await d.send(SILENCE)
                        await b.send(d,'listen',session_id=sid,state='stop')
                        seen=[]
                        while True:
                            raw=await asyncio.wait_for(d.recv(),4)
                            if isinstance(raw,bytes):
                                assert raw==SILENCE
                                seen.append('opus')
                                if i==2:
                                    assert queued.is_set() and seen.count('opus') == 1
                                    abort_at = time.monotonic()
                                    await b.send(d,'abort',session_id=sid)
                                continue
                            msg=json.loads(raw)
                            assert msg['session_id']==sid
                            if msg['type']=='llm':
                                assert msg==dict(type='llm',session_id=sid,emotion='happy')
                            state=msg.get('state',msg['type'])
                            seen.append((state,msg.get('text',msg.get('emotion'))))
                            if state=='stop': break
                        want=[('stt',q),('start',None)]
                        if ans: want.extend([('llm','happy'),('sentence_start',ans),'opus'])
                        else: want.append(('sentence_start',b.ERROR))
                        assert seen==want+[('stop',None)],seen
                        if i == 2:
                            elapsed = time.monotonic() - abort_at
                            assert elapsed < 0.5, elapsed  # detect the 1 s close timeout
                            await asyncio.wait_for(interrupted.wait(), 0.5)
                            print('32 queued, abort to stop (ms)', round(elapsed * 1000, 2))
                assert mics==voices==list(range(5)) and spoken==[0,1,2,4]
                assert sorted([await asyncio.wait_for(normal_closes.get(), 1) for _ in range(3)]) == [
                    (0, 1000), (1, 1000), (4, 1000)]
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError): await task

if __name__=='__main__':
    if sys.argv[1:2]==['app-server']:
        fake()
    else:
        if not __debug__ or not os.geteuid(): sys.exit('non-root, no -O')
        sys.path[:0]=[str(Path(sys.argv[1]).resolve()/'server'),str(Path(sys.argv[2]).resolve())]
        with tempfile.TemporaryDirectory() as tmp:
            cli=Path(tmp)/'codex'
            cli.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,'-IBS',str(Path(__file__).resolve())])+' "$@"\n')
            cli.chmod(0o700)
            key=secrets.token_hex(32)
            with patch.dict(os.environ,dict(HOME=tmp,PATH=tmp,SPROUT_OPEN78_ENABLE='1',SPROUT_OPEN78_TOKEN=key),clear=True):
                asyncio.run(asyncio.wait_for(exercise(key),18))
            assert (Path(tmp)/'calls').read_bytes()==b'11111'
        print('WIRE PASS 401, 5 fake CLI, memory, abort, reroute rejection, recovery, 4 emotions/frames')
