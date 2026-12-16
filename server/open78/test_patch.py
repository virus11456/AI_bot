"""Offline check of the pinned patch, including provider setup and cancellation races."""
import contextlib
import io
import logging
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apply import export

NODE = r"""
const assert = require('node:assert/strict');
const Module = require('node:module');
const E = require('node:events');
const servers = new Map(), upstream = [], output = [];
console.log = console.error = (...args) => output.push(args.join(' '));
global.setInterval = () => {};
class Server extends E {
  constructor(options){
    super();
    assert.equal(options.host, '127.0.0.1');
    assert(!options.verifyClient({origin:'https://example.invalid'}));
    assert(options.verifyClient({}));
    this.options = options;
    servers.set(options.port, this);
  }
}
class Socket extends E {
  constructor() { super(); this.sent=[]; this.readyState=1; }
  send(frame){ this.sent.push(Buffer.isBuffer(frame) ? frame : JSON.parse(frame)); }
  close(){ if(this.readyState===1){this.readyState=3;this.emit('close');} }
  terminate(){ this.close(); }
  msg(obj){ this.emit('message',JSON.stringify(obj),false); }
}
class Provider extends Socket {
  constructor(url, options) {
    super();
    assert.equal(url,'wss://openspeech.bytedance.com/api/v3/tts/bidirection');
    const auth = process.argv[1] === 'modern'
      ? {'X-Api-Key':'fake-modern','X-Api-Resource-Id':'seed-tts-1.0'}
      : {'X-Api-App-Id':'fake-id','X-Api-Access-Key':'fake-token',
         'X-Api-Resource-Id':'seed-tts-1.0'};
    assert.deepEqual(options.headers,{...auth,'X-Api-Connect-Id':'s'});
    upstream.push(this);
  }
  event(code, data={}){
    const header = Buffer.alloc(17);
    header[1]=0x94; header.writeUInt32BE(code,4);
    header.writeUInt32BE(1,8); header.write('s',12);
    const content=Buffer.from(JSON.stringify(data));
    header.writeUInt32BE(content.length,13);
    this.emit('message',Buffer.concat([header,content]));
  }
}
class Codec {
  applyEncoderCTL(){}
  decode(frame){assert.equal(frame.toString(),'opus'); return Buffer.from('pcm');}
  encode(frame){assert.equal(frame.length,2880);return Buffer.from('opus');}
}
const load=Module._load;
Module._load=function(id,...args){
  if(id==='ws')return {WebSocketServer:Server, Server, OPEN:1, WebSocket:Provider};
  if(id==='@discordjs/opus')return {OpusEncoder:Codec};
  if(id==='uuid')return {v4:()=>'s'};
  if(!id.startsWith('.') && id!=='events')throw Error('unexpected dependency');
  return load.call(this,id,...args);
};
require('./asr-server/app');
const worker=new Socket(), user=new Socket();
servers.get(8081).emit('connection',worker,{socket:{}});
servers.get(8082).emit('connection',user);
user.msg({type:'listen',state:'start',mode:'manual'});
user.emit('message',Buffer.from('opus'),true);
user.msg({type:'listen',state:'stop'});
assert.equal(worker.sent[1].subarray(9).toString(),'pcm');
assert.equal(worker.sent[2].state,'stop');
worker.msg({type:'chat',session_id:'s',content:'sentinel',embedding:[1],url:'private'});
assert.deepEqual(user.sent,[{type:'text',text:'sentinel'}]);
user.close();
assert.equal(worker.sent.at(-1).type,'finish');

const modern={VOLCENGINE_TTS_API_KEY:'fake-modern'};
const id={BYTEDANCE_TTS_APP_ID:'fake-id'}, token={BYTEDANCE_TTS_APP_KEY:'fake-token'};
const legacy={...id,...token};
function configure(env){
  for(const name of Object.keys({...modern,...legacy}))delete process.env[name];
  Object.assign(process.env,env);
}
for(const env of [{}, modern, legacy]){
  configure(env);
  assert.throws(()=>require('./tts-server/app'), /disabled/);
}
process.env.OPEN78_ENABLE_TTS='1';
for(const env of [{},id,token,{...modern,...id},{...modern,...token},{...modern,...legacy},
                  {...modern,BYTEDANCE_TTS_APP_ID:''},{...legacy,VOLCENGINE_TTS_API_KEY:''},
                  {VOLCENGINE_TTS_API_KEY:' '},{VOLCENGINE_TTS_API_KEY:'fake\r\nheader'},
                  {...id,BYTEDANCE_TTS_APP_KEY:' '},{...token,BYTEDANCE_TTS_APP_ID:''}]){
  configure(env);
  assert.throws(()=>require('./tts-server/app'), /disabled/);
}
assert(!servers.has(8083));
assert.equal(upstream.length,0);
configure(process.argv[1]==='modern'?modern:legacy);
require('./tts-server/app');
const voice='zh_female_wanwanxiaohe_moon_bigtts';
function open(name=voice){
  const t=new Socket();
  servers.get(8083).emit('connection',t);
  t.msg({type:'config',voice:name,sampleRate:24000,frameDuration:60});
  t.msg({type:'start'});
  return t;
}
assert.equal(open('wrong').readyState,3);
assert.equal(upstream.length,0);
const t=open(), u=upstream[0];
t.msg({type:'text',text:'sentinel'});
t.msg({type:'finish'});
u.emit('open'); u.event(50); u.event(150);
assert.deepEqual(u.sent.map(f=>f.readUInt32BE(4)),[1,100,200,102]);
assert.equal(JSON.parse(u.sent[2].subarray(17)).req_params.speaker,voice);
assert.equal(JSON.parse(u.sent[2].subarray(17)).req_params.text,'sentinel');
u.event(350,{text:'sentinel'});
const sample=Buffer.alloc(19);
sample[1]=0xb4; sample.writeUInt32BE(1,8); sample.write('s',12); sample.writeUInt32BE(2,13);
u.emit('message',sample);
u.event(152);
assert.deepEqual(t.sent.map(f=>f.state||f.toString()),['start','sentence_start','opus','stop']);
t.close();
const cancel=open();
const stopped=upstream.at(-1);
cancel.msg({type:'abort'});
stopped.event(50);
assert.equal(stopped.sent.length,0);
assert.equal(cancel.readyState,3);
const failure=open(), bad=upstream.at(-1);
bad.event(50); bad.event(150); bad.event(153,{text:'sentinel'});
assert.equal(failure.readyState,3);
assert.equal(upstream.length,3);
assert(!/sentinel|fake/.test(output.join('')));
"""


def check_worker(root):
    modules = {name: Mock() for name in ('numpy', 'funasr', 'funasr.utils.postprocess_utils', 'websocket')}
    fake = modules['funasr']
    fake.AutoModel.return_value.generate.return_value = [{'text':'sentinel'}]
    modules['funasr.utils.postprocess_utils'].rich_transcription_postprocess.side_effect = lambda v: v
    with patch.dict(sys.modules, modules), patch.dict(os.environ, {}, clear=True), \
            patch.object(logging, 'basicConfig'):
        app = runpy.run_path(str(root/'asr-worker/app.py'))
        client = app['AsrTaskClient']()
        client.initialize()
        assert [c.kwargs['model'] for c in fake.AutoModel.call_args_list] == [
            'iic/speech_fsmn_vad_zh-cn-16k-common-pytorch', 'iic/SenseVoiceSmall']
        client.wsapp = Mock()
        worker = client.get_worker('s')
        worker.start('manual')
        worker.audio_buffer = SimpleNamespace(shape=(16000,))
        worker.stop()
        assert fake.AutoModel.return_value.generate.call_args.kwargs['language'] == 'auto'
        client.wsapp.send.assert_called_once()
        assert app['json'].loads(client.wsapp.send.call_args.args[0]) == dict(
            type='chat', session_id='s', content='sentinel')
        assert app['ASR_TASK_SERVER_URL']=='ws://127.0.0.1:8081'
        modules['websocket'].WebSocketApp.return_value.run_forever.return_value = None
        client.run()
        modules['websocket'].WebSocketApp.return_value.run_forever.assert_called_once_with(
            suppress_origin=True, http_no_proxy=['127.0.0.1'])


def test(source):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)/'output'
        export(source,root)
        assert (root/'LICENSE').read_bytes() == Path(__file__).with_name('LICENSE.upstream').read_bytes()
        assert not (root/'asr-worker/audio_storage.py').exists()
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            check_worker(root)
        assert 'sentinel' not in stdout.getvalue()
        for mode in ('legacy','modern'):
            subprocess.run(['node','-e',NODE,mode],cwd=root,env={'PATH':os.environ['PATH']},
                           check=True,timeout=10)
        bad = Path(tmp)/'bad'
        shutil.copytree(root,bad)
        try:
            export(bad,Path(tmp)/'rejected')
        except ValueError:
            assert not (Path(tmp)/'rejected').exists()
        else:
            raise AssertionError('modified upstream accepted')
        print('PASS pinned export, local ASR worker and WebSockets, one voice, async TTS, abort and no retry')


if __name__ == '__main__':
    test(Path(sys.argv[1]))
