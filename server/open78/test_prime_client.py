"""python3.12 -IBS test_prime_client.py /absolute/path/websockets-15.0.1-py3-none-any.whl"""
import asyncio
import json
import re
import secrets
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1].endswith('.whl'):
    sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve(strict=True)))
sys.path.insert(0, str(HERE))

import prime_client as ui
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed, InvalidStatus

PIN = '012345678912'
URL = 'ws://' + ui.HOST + '/voice'
AUDIO = b'\x10\x02' * 4800


def client(origin=ui.ORIGIN):
    return connect(URL, proxy=None, origin=origin, compression=None, logger=ui.QUIET)


async def http(path='/', host=ui.HOST, extra=''):
    reader, writer = await asyncio.open_connection(ui.IP, 18087)
    writer.write(f'GET {path} HTTP/1.1\r\nHost: {host}\r\n{extra}\r\n'.encode())
    try:
        return (await asyncio.wait_for(reader.read(), 2)).decode()
    finally:
        writer.close()
        await writer.wait_closed()


class TestClient(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.token = secrets.token_hex(32)
        self.proxy = await self.enterAsyncContext(ui.listener(self.token, PIN))

    async def test_http(self):
        self.assertEqual(self.proxy.sockets[0].getsockname(), ('127.0.0.1', 18087))
        page = await http()
        self.assertIn('200 OK', page)
        self.assertIn('text/html; charset=utf-8', page)
        self.assertIn("frame-ancestors 'none'", page)
        self.assertIn('no-store', page)
        self.assertNotIn('__SPRITES__', page)
        self.assertNotIn(self.token, page)
        self.assertNotIn(PIN, page)
        nonce = re.search('script nonce="([a-f0-9]+)"', page)[1]
        self.assertIn(f"script-src 'nonce-{nonce}'", page)
        self.assertNotIn(nonce, await http())
        for route in ('/?token=x', '/voice', '/prime_client.py'):
            self.assertIn('404 Not Found', await http(route))
        self.assertIn('403 Forbidden', await http(host='example.invalid:18087'))
        self.assertIn('403 Forbidden', await http(extra='Host: other\r\n'))
        for origin in (None, 'null', 'http://localhost:18087', 'http://127.0.0.1:18086'):
            with self.assertRaises(InvalidStatus):
                async with client(origin):
                    self.fail('Unexpected upgrade')

    async def test_access(self):
        for token, pin in (('A'*64, PIN), ('a'*64, PIN), (self.token, 'short'), (self.token, '0'*12)):
            with self.assertRaises(ValueError):
                ui.listener(token, pin)
        for i in range(6):
            async with client() as ws:
                await ws.send(PIN if i == 5 else 'wrong')
                await asyncio.wait_for(ws.wait_closed(), 2)
                self.assertEqual(ws.close_code, 4003 if i < 4 else 4001)

    async def test_relay(self):
        received = []
        async def backend(ws):
            received.append((ws.request.path, ws.request.headers.get('Authorization') == 'Bearer '+self.token,
                             'Origin' in ws.request.headers))
            async for data in ws:
                received.append(data)
                await ws.send(data)
        async with serve(backend, ui.IP, 0, logger=ui.QUIET) as service:
            port = service.sockets[0].getsockname()[1]
            self.assertEqual(ui.UPSTREAM, 'ws://127.0.0.1:18086/voice')
            with patch.object(ui, 'UPSTREAM', f'ws://127.0.0.1:{port}/voice'):
                async with client() as ws:
                    await ws.send(PIN)
                    self.assertEqual(json.loads(await asyncio.wait_for(ws.recv(), 2)), {'type':'ready'})
                    for data in (AUDIO, 'abort', AUDIO*40):
                        await ws.send(data)
                        self.assertEqual(await ws.recv(), data)
                    await ws.send(AUDIO[:-2])
                    with self.assertRaises(ConnectionClosed):
                        await ws.recv()
                async with client() as ws:
                    await ws.send(PIN)
                    await asyncio.wait_for(ws.wait_closed(), 2)
                    self.assertEqual(ws.close_code, 4001)
        self.assertEqual(received, [('/voice', True, False), AUDIO, 'abort', AUDIO*40])

    async def test_redirect(self):
        paths = []
        def redirect(conn, req):
            paths.append(req.path)
            response = conn.respond(302, '')
            response.headers['Location'] = '/trap'
            return response
        async def unexpected(ws):
            self.fail()
        async with serve(unexpected, ui.IP, 0, process_request=redirect, logger=ui.QUIET) as service:
            port = service.sockets[0].getsockname()[1]
            with patch.object(ui, 'UPSTREAM', f'ws://127.0.0.1:{port}/voice'):
                async with client() as ws:
                    await ws.send(PIN)
                    await asyncio.wait_for(ws.wait_closed(), 2)
                    self.assertEqual(ws.close_code, 1011)
        self.assertEqual(paths, ['/voice'])


class TestPage(unittest.TestCase):
    def test_mic_and_interrupt(self):
        js = ui.page().split('<script nonce="__NONCE__">')[1].split('</script>')[0]
        before = """
const assert=require('node:assert/strict'), nodes={}, events={}, sent=[]
const window={addEventListener(k,f){events[k]=f}}
const document={...window,querySelector(k){return nodes[k]??={getContext(){return {clearRect(){},fillRect(){}}}}}}
const matchMedia=()=>({matches:false}), intervals=new Map()
const setInterval=(fn,ms)=>intervals.set(ms,fn)
const location={host:'127.0.0.1:18087'}
let stopped=0, cancelled=0, src, source, node
class WebSocket {
  static OPEN=1
  readyState=1
  constructor(url){assert.equal(url,'ws://127.0.0.1:18087/voice')}
  send(data){sent.push(data)}
  close(){}
}
class AudioContext {
  sampleRate=16000
  currentTime=0
  state='running'
  audioWorklet={async addModule(){}}
  resume(){}
  createMediaStreamSource(){return {connect:n=>n,disconnect(){}}}
  createBuffer(c,n,r){assert.equal(r,16000);return {copyToChannel(){}, duration:n/r}}
  createBufferSource(){return src={connect(){},start(){},stop(){cancelled++},disconnect(){}}}
  close(){}
}
class AudioWorkletNode {
  constructor(){node=this}
  port={}
  connect(){}
  disconnect(){}
}
let track,clock=1234
const performance={now:()=>clock}
const navigator={mediaDevices:{getUserMedia(){
  const current=track={stop(){stopped++},readyState:'live'}
  return {getTracks:()=>[current]}
}}}
"""
        after = """
;(async()=>{
  assert.equal(art.length,368)
  pin.value='012345678912'
  action.onclick()
  socket.onopen()
  assert.equal(pin.value,'')
  assert.deepEqual(sent,['012345678912'])
  const msg=o=>socket.onmessage({data:JSON.stringify(o)})
  msg({type:'ready'})
  assert.equal(phase,'idle')
  await listen()
  assert.equal(phase,'record')
  node.port.onmessage({data:new Float32Array(4800).fill(.5)})
  assert.ok(meter.value>0)
  assert.equal($('#monitor').hidden,false)
  action.onclick()
  assert.equal(meter.value,0)
  assert.equal($('#monitor').hidden,true)
  assert.equal(stopped,1)
  assert.equal(sent[1].length,4800)
  assert.equal(sent[1][0],16384)
  assert.equal(phase,'wait')
  clock+=326
  msg({type:'stt',text:'問題'})
  assert.equal(timing.textContent,'辨識 0.33 秒 · 已等候 0.33 秒')
  clock+=5000
  intervals.get(200)()
  assert.equal(timing.textContent,'辨識 0.33 秒 · 已等候 5.33 秒')
  msg({type:'emotion',emotion:'happy'})
  assert.equal($('#status').textContent,'正在合成語音')
  msg({type:'caption',text:'回答'})
  clock+=1022
  receive(new ArrayBuffer(9600))
  assert.equal(timing.textContent,'辨識 0.33 秒 · 首段抵達 6.35 秒')
  clock+=1000
  intervals.get(200)()
  assert.equal(timing.textContent,'辨識 0.33 秒 · 首段抵達 6.35 秒')
  assert.equal(phase,'play')
  assert.equal(face,1)
  action.onclick()
  assert.equal(cancelled,1)
  assert.equal(sent[2],'abort')
  msg({type:'caption',text:'舊回答'})
  receive(new ArrayBuffer(9600))
  msg({type:'stop'})
  assert.equal(phase,'abort')
  clock+=200
  intervals.get(200)()
  assert.equal(timing.textContent,'')
  assert.equal($('#answer').textContent,'回答')
  assert.equal(playing.size,0)
  msg({type:'stop',aborted:true})
  assert.equal(phase,'idle')
  await listen()
  document.hidden=true
  events.visibilitychange()
  document.hidden=false
  assert.equal(stopped,2)
  assert.equal(sent.length,3)
  await listen()
  node.port.onmessage({data:new Float32Array(5000)})
  assert.equal(meter.value,0)
  finish()
  assert.equal(stopped,3)
  assert.equal(sent.length,3)
  await listen()
  node.port.onmessage({data:new Float32Array(192001).fill(-2)})
  assert.equal(sent[3].length,192000)
  assert.equal(sent[3][0],-32767)
  msg({type:'caption',text:'New'})
  receive(new ArrayBuffer(9600))
  msg({type:'stop'})
  assert.equal(phase,'play')
  src.onended()
  assert.equal(phase,'idle')
  assert.equal($('#answer').textContent,'New')
  await listen()
  node.port.onmessage({data:new Float32Array(8000).fill(.25)})
  finish()
  msg({type:'stt',text:'等待時打斷'})
  interrupt()
  clock+=200
  intervals.get(200)()
  assert.equal(timing.textContent,'')
  msg({type:'stop',aborted:true})
  assert.equal(phase,'idle')
  await listen()
  node.port.onmessage({data:new Float32Array(4900).fill(.6)})
  finish()
  msg({type:'caption',text:'Test'})
  receive(new ArrayBuffer(9600))
  msg({type:'stop'})
  assert.equal(phase,'play')
  assert.equal(timeout._destroyed,false)
  interrupt()
  assert.equal(timeout._destroyed,true)
  assert.equal(phase,'idle')
  await listen()
  events.pagehide()
  assert.equal(stopped,7)
  assert.equal(phase,'done')
  assert.equal(timing.textContent,'')
  // A new page session. Disconnecting the microphone must not submit partial audio.
  linkForTest()
  function linkForTest(){
    pin.value='012345678912'
    link()
    socket.onopen()
    msg({type:'ready'})
  }
  const beforeLoss=sent.length
  await listen()
  node.port.onmessage({data:new Float32Array(8000).fill(.25)})
  const lost=track
  lost.onended()
  assert.equal(stopped,8)
  assert.equal(phase,'idle')
  assert.equal(recording,null)
  assert.equal(sent.length,beforeLoss)
  await listen()
  lost.onended()
  assert.equal(phase,'record')
  node.port.onmessage({data:new Float32Array(8000).fill(.25)})
  track.readyState='ended'
  finish()
  assert.equal(stopped,9)
  assert.equal(sent.length,beforeLoss)
  await listen()
  node.port.onmessage({data:new Float32Array(8000).fill(.25)})
  finish()
  msg({type:'stt',text:'重試'})
  msg({type:'error',text:'失敗'})
  msg({type:'stop'})
  assert.equal(phase,'idle')
  assert.equal(timing.textContent,'')
  await listen()
  node.port.onmessage({data:new Float32Array(8000).fill(.25)})
  finish()
  assert.equal(sent.length,beforeLoss+2)
  assert.equal(timing.textContent,'已等候 0.00 秒')
  socket.onclose({code:1006})
  assert.equal(phase,'done')
  assert.equal(timing.textContent,'')
  assert.equal(pending,false)
  linkForTest()
  await listen()
  node.port.onmessage({data:new Float32Array(8000).fill(.25)})
  socket.readyState=2
  const sentBeforeClose=sent.length
  finish()
  assert.equal(phase,'done')
  assert.equal(sent.length,sentBeforeClose)
  assert.equal(recording,null)
})().catch(e=>{console.error(e);process.exit(1)})
"""
        subprocess.run(['node', '-'], input=before + js + after, text=True, timeout=8, check=True)


if __name__ == '__main__':
    unittest.main()
