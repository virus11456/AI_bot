"""Offline TTS wire test. Pass the pinned upstream path and optionally set OPEN78_LIBOPUS.
Only the public AIFF fixtures are used. No credential, provider or hardware needed.
"""
import array
import base64
import ctypes as c
import ctypes.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from apply import export

# Pre-encode known frames with libopus. The substitute Node binding returns a
# cached packet only if the JS sender hands it the exact corresponding PCM.
NODE = r"""
const assert = require('node:assert/strict');
const Module = require('node:module');
const E = require('node:events');
const {pcm, packets, text} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const data = Buffer.from(pcm,'base64'), out = [], requests = [];
let upstream, server, frame = 0, now = 0;
Date.now = () => (now += 5000); // No rate-control sleeps.
class Server extends E {
  constructor(options){ super(); assert.equal(options.host,'127.0.0.1'); server=this; }
}
class Provider extends E {
  constructor(url){
    super();
    assert.equal(url,'wss://openspeech.bytedance.com/api/v3/tts/bidirection');
    assert(!upstream);
    upstream=this;
  }
  send(buf){ requests.push(buf); }
  terminate(){}
  reply(code, payload={}){
    const audio=Buffer.isBuffer(payload);
    const body=audio ? payload : Buffer.from(JSON.stringify(payload));
    const h=Buffer.alloc(17);
    h[0]=0x11; h[1]=audio?0xb4:0x94; h[2]=audio?0:0x10;
    h.writeUInt32BE(code,4); h.writeUInt32BE(1,8);
    h.write('s',12); h.writeUInt32BE(body.length,13);
    this.emit('message',Buffer.concat([h,body]));
  }
}
class Codec {
  constructor(rate,ch){ assert.equal(rate,24000); assert.equal(ch,1); }
  applyEncoderCTL(id,v){ assert.deepEqual([id,v],[4000,2048]); }
  encode(chunk){
    const expected=Buffer.alloc(2880);
    data.copy(expected,0,frame*2880,(frame+1)*2880);
    assert(chunk.equals(expected));
    return Buffer.from(packets[frame++],'base64');
  }
}
const load=Module._load;
Module._load=function(id,...args){
  if(id==='ws')return {Server, WebSocketServer:Server, WebSocket:Provider, OPEN:1};
  if(id==='uuid')return {v4:()=>'s'};
  if(id==='@discordjs/opus')return {OpusEncoder:Codec};
  if(!id.startsWith('.') && id!=='events')throw Error('unexpected dependency');
  return load.call(this,id,...args);
};
require('./tts-server/app');
const user=new E(), states=[];
user.readyState=1;
user.close=()=>{throw Error('unexpected close');};
user.send=(raw,opts)=>{
  if(Buffer.isBuffer(raw)){
    assert(opts.binary && states.length===2);
    out.push(raw.toString('base64'));
  }else{
    const msg=JSON.parse(raw);
    if(msg.state==='sentence_start')assert.equal(msg.text,text);
    if(msg.state==='stop')assert.equal(out.length,packets.length);
    states.push(msg.state);
  }
};
server.emit('connection',user);
const voice='zh_female_wanwanxiaohe_moon_bigtts';
for(const msg of [{type:'config',voice,sampleRate:24000,frameDuration:60},
                  {type:'start'},{type:'text',text},{type:'finish'}])
  user.emit('message',JSON.stringify(msg));
upstream.emit('open'); upstream.reply(50); upstream.reply(150);
assert.deepEqual(requests.map(x=>x.readUInt32BE(4)),[1,100,200,102]);
const req=JSON.parse(requests[2].subarray(17)).req_params;
assert.equal(req.speaker,voice); assert.equal(req.text,text);
assert.deepEqual(req.audio_params,{format:'pcm',sample_rate:24000});
upstream.reply(350,{text});
for(let i=0;i<data.length;i+=1966)upstream.reply(352,data.subarray(i,i+1966));
upstream.reply(152);
assert.deepEqual(states,['start','sentence_start','stop']);
assert.deepEqual(out,packets);
process.stdout.write(JSON.stringify(out));
"""


def check(lib, source, name, caption, expected):
    import aifc
    with aifc.open(str(HERE.parents[1]/'tests'/f'{name}.aiff'), 'rb') as f:
        assert (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (16000, 2, 1)
        samples = array.array('h', f.readframes(f.getnframes()))
    samples.byteswap()
    # Nearest-neighbour conversion for transport tests only.
    pcm = array.array('h', (samples[i*2//3] for i in range(len(samples)*3//2))).tobytes()
    padded = pcm + bytes(-len(pcm) % 2880)
    assert len(padded) == expected*2880 and len(pcm) < len(padded)
    encoder = lib.encoder_create(24000, 1, 2048, None)
    decoder = lib.decoder_create(24000, 1, None)
    assert encoder and decoder
    try:
        packets = []
        buf = c.create_string_buffer(4096)
        for start in range(0, len(padded), 2880):
            n = lib.encode(encoder, padded[start:start+2880], 1440, buf, len(buf))
            assert 0 < n <= len(buf)
            packets.append(base64.b64encode(buf.raw[:n]).decode())
        payload = dict(text=caption, pcm=base64.b64encode(pcm).decode(), packets=packets)
        result = subprocess.run([shutil.which('node'), '-e', NODE], cwd=source,
                                input=json.dumps(payload).encode(), stdout=subprocess.PIPE,
                                env=dict(OPEN78_ENABLE_TTS='1', BYTEDANCE_TTS_APP_ID='fake',
                                         BYTEDANCE_TTS_APP_KEY='fake'), timeout=10, check=True)
        output = json.loads(result.stdout)
        assert output == packets
        decoded = (c.c_int16 * 1440)()
        peak = 0
        for item in output:
            packet = base64.b64decode(item, validate=True)
            assert lib.decode(decoder, packet, len(packet), decoded, 1440, 0) == 1440
            peak = max(peak, max(map(abs, decoded)))
        assert peak > 500
        print('PASS mocked TTS', name, len(output), 'Opus frames at 24 kHz, 60 ms')
    finally:
        lib.encoder_destroy(encoder)
        lib.decoder_destroy(decoder)


if __name__ == '__main__':
    if not __debug__ or sys.byteorder != 'little' or os.geteuid() == 0:
        sys.exit('Requires little endian, non-root and assertions')
    path = os.getenv('OPEN78_LIBOPUS') or c.util.find_library('opus')
    if not path:
        sys.exit('Set OPEN78_LIBOPUS to a trusted libopus shared library')
    lib = c.CDLL(path)
    p, i = c.c_void_p, c.c_int
    for name, result, args in [('encoder_create',p,[i,i,i,p]), ('decoder_create',p,[i,i,p]),
                               ('encode',i,[p,p,i,p,i]), ('decode',i,[p,p,i,p,i,i]),
                               ('encoder_destroy',None,[p]), ('decoder_destroy',None,[p])]:
        func = getattr(lib, 'opus_' + name)
        func.restype, func.argtypes = result, args
        setattr(lib, name, func)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp)/'staged'
        export(Path(sys.argv[1]), source)
        check(lib, source, 'tw', '為什麼海水是鹹的？', 32)
        check(lib, source, 'en', 'Why is the sky blue?', 21)
