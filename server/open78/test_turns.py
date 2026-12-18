"""Network-free tests. Use the real Gateway, Resident, codec and quota paths."""
from pathlib import Path
import sys
import os
import audioop
import asyncio
import tempfile
import unittest
import json
from collections import deque
from contextlib import asynccontextmanager
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
BASE = Path(os.environ.get('TURN_SOURCE',HERE)).resolve()
sys.path.insert(0,str(BASE))
import passport_prime as p
from sprout_gpt import resident

def deny(event,args):
    if event in ('subprocess.Popen','socket.bind','socket.connect','os.system','os.exec','os.kill','os.killpg'):
        raise AssertionError(event)

TW='為什麼海水是鹹的？'
EN='Why is the sky blue?'
FOLLOW='前面兩個問題分別在問什麼？'
ANS={TW:'海水有鹽。',EN:'Scattering.',FOLLOW:'海水與天空。'}

class Pipe:
    """Emulate App Server JSON RPC. No child process or network."""
    def __init__(self,case):
        self.case=case
        self.stdin=self.stdout=self
        self.queue=deque()
    def write(self,line):
        req=json.loads(line)
        m=req['method']
        if m=='initialized':
            return
        result={}
        extra=[]
        if m=='account/read':
            result={'account':{'type':'chatgpt'}}
        elif m=='thread/start':
            if self.case.prepare_error:
                self.case.prepare_error=False
                self.queue.append({'error':'startup failed'})
                return
            self.case.threads+=1
            self.thread='thread'+str(self.case.threads)
            result=dict(model=p.b.MODEL,modelProvider='openai',thread=dict(id=self.thread,ephemeral=True),
                        sandbox={'type':'readOnly'},approvalPolicy='never')
        elif m=='turn/start':
            data=req['params']
            assert data['threadId']==self.thread and data['model']=='gpt-6.1-terra'
            prompt=data['input'][0]['text']
            question=json.loads(prompt.split('Prior turns and spoken question as JSON: ')[1])
            self.case.calls.append((question['question'],question['history']))
            if self.case.model_error:
                self.case.model_error=False
                self.queue.append({'error':'generation failed'})
                return
            answer='happy|'+ANS[question['question']]
            result={'turn':{'id':'turn'}}
            for verb in ('started','completed'):
                extra.append(dict(method='item/'+verb,params=dict(threadId=self.thread,turnId='turn',
                                  item=dict(id='msg',type='agentMessage',text=answer,phase='final_answer'))))
            extra.append(dict(method='turn/completed',params=dict(threadId=self.thread,
                              turn=dict(id='turn',status='completed'))))
        else:
            assert m=='initialize'
        self.queue.append(dict(id=req['id'],result=result))
        self.queue.extend(extra)
    def readline(self,limit):
        return json.dumps(self.queue.popleft()).encode()+b'\n'
    def flush(self): pass
    def close(self): pass
    def wait(self,timeout): pass

class Device:
    def __init__(self):
        self.rx=asyncio.Queue()
        self.tx=asyncio.Queue()
    async def send(self,data): await self.tx.put(data)
    async def recv(self):
        item=await self.rx.get()
        if item is None:
            raise StopAsyncIteration
        return item
    def __aiter__(self): return self
    __anext__=recv
    async def close(self,code):
        await self.tx.put(('closed',code))
        await self.rx.put(None)
    async def emit(self,kind,**fields):
        await self.rx.put(json.dumps(dict(type=kind,**fields)))
    async def read(self): return await asyncio.wait_for(self.tx.get(),3)

class Turns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.usage=self.root/'.prime-usage'
        self.threads=0
        self.calls=[]
        self.prepare_error=self.model_error=False
        self.sources={k:p.lab.sample(k) for k in ('tw','en')}
        self.spawn=self.enterContext(patch.object(resident.subprocess,'Popen',side_effect=lambda *a,**k:Pipe(self)))
        self.enterContext(patch.object(resident.app,'_environment',return_value={}))
        self.enterContext(patch.object(resident.Resident,'_kill',return_value=None))
    def quota(self,n):
        self.assertEqual({f.name:f.read_bytes() for f in self.usage.iterdir()},
                         {'serve'+str(i):b'' for i in range(n)})
    @asynccontextmanager
    async def link(self):
        def recognize(pcm):
            self.assertGreater(audioop.rms(pcm,2),160)
            return self.question
        def voice(text):
            self.assertIn(text,ANS.values())
            return self.sources['tw'][12000:17760]
        gw=p.Gateway(self.root,'serve',recognize,voice,overlap=True,resident=True)
        self.dev=Device()
        task=asyncio.create_task(gw.handle(self.dev))
        try:
            await self.dev.emit('hello',version=1,transport='websocket',audio_params=p.b.AUDIO)
            hello=p.b.parse(await self.dev.read())
            self.assertEqual(hello['audio_params'],{**p.b.AUDIO,'sample_rate':24000})
            self.sid=hello['session_id']
            yield
        finally:
            await self.dev.rx.put(None)
            await asyncio.wait_for(task,3)
            self.assertFalse(gw.busy)
    async def speak(self,question,auto=False):
        self.question=question
        await self.dev.emit('listen',session_id=self.sid,state='start',mode='auto' if auto else 'manual')
        with p.codec(16000,encode=True) as encode:
            for frame in p.packets(self.sources['en' if question==EN else 'tw'],16000,encode):
                await self.dev.rx.put(frame)
            if auto:
                for _ in range(18):
                    await self.dev.rx.put(encode(bytes(1920)))
        if not auto:
            await self.dev.emit('listen',session_id=self.sid,state='stop')
    async def event(self,kind,**fields):
        self.assertEqual(p.b.parse(await self.dev.read()),dict(type=kind,session_id=self.sid,**fields))
    async def success(self,question,abort=False):
        await self.event('stt',text=question)
        await self.event('tts',state='start')
        await self.event('llm',emotion='happy')
        await self.event('tts',state='sentence_start',text=ANS[question])
        with p.codec(24000) as decode:
            raw=decode(await self.dev.read())
            if abort:
                await self.dev.emit('abort',session_id=self.sid)
            else:
                for _ in range(3):
                    raw+=decode(await self.dev.read())
                self.assertEqual(len(raw),4*2880)
                self.assertGreater(audioop.rms(raw,2),16)
        await self.event('tts',state='stop')
    async def error(self,text):
        await self.event('tts',state='start')
        await self.event('tts',state='sentence_start',text=text)
        await self.event('tts',state='stop')
    async def test_history_reconnect_and_limit(self):
        async with self.link():
            for q in (TW,EN,FOLLOW):
                await self.speak(q,auto=q!=EN)
                await self.success(q)
        self.assertEqual(self.spawn.call_count,1)
        async with self.link():
            await self.speak(EN)
            await self.success(EN)
            await self.speak(TW)
            await self.error(p.lab.LIMIT)
        first=[TW,ANS[TW]]
        self.assertEqual(self.calls,[(TW,[]),(EN,[first]),(FOLLOW,[first,[EN,ANS[EN]]]),(EN,[])])
        self.assertEqual(self.threads,4)
        self.quota(4)
    async def test_abort_error_recovery(self):
        async with self.link():
            await self.speak(TW)
            await self.success(TW)
            await self.speak(EN)
            await self.success(EN,abort=True)
            self.model_error=True
            await self.speak(EN)
            await self.event('stt',text=EN)
            await self.error(p.b.ERROR)
            await self.speak(FOLLOW)
            await self.success(FOLLOW)
        earlier=[[TW,ANS[TW]]]
        self.assertEqual(self.calls,[(TW,[]),(EN,earlier),(EN,earlier),(FOLLOW,earlier)])
        self.quota(4)
    async def test_prepare_error_recovery(self):
        self.prepare_error=True
        async with self.link():
            await self.speak(TW)
            await self.error(p.b.ERROR)
            self.assertEqual(self.calls,[])
            self.quota(1)
            await self.speak(EN)
            await self.success(EN)
        self.assertEqual(self.calls,[(EN,[])])
        self.quota(2)
    async def test_auto_quiet_closes(self):
        async with self.link():
            await self.dev.emit('listen',session_id=self.sid,state='start',mode='auto')
            with p.codec(16000,encode=True) as encode:
                for _ in range(200):
                    await self.dev.rx.put(encode(bytes(1920)))
            self.assertEqual(await self.dev.read(),('closed',1000))
        self.assertFalse(self.calls)
        self.quota(0)

if __name__=='__main__':
    sys.addaudithook(deny)
    unittest.main()
