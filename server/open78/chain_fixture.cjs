// Run a pinned, patched frontend with an in-memory ws and synthetic providers.
'use strict';
const assert = require('node:assert/strict');
const {EventEmitter} = require('node:events');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const {createInterface} = require('node:readline');
const {resolve} = require('node:path');
const asr = process.argv[2] === 'asr-server';
const socket = new EventEmitter();
socket.readyState = 1;
socket.close = () => { throw Error('Unexpected close'); };
socket.send = raw => {
  if (asr) assert.deepEqual(Object.keys(JSON.parse(raw)).sort(), ['text','type']);
  process.stdout.write(JSON.stringify(Buffer.isBuffer(raw) ? [...raw] : raw) + '\n');
};
class Server extends EventEmitter {
  constructor(options) {
    super();
    assert.equal(options.host, '127.0.0.1');
    assert.equal(options.port, asr ? 8082 : 8083);
    queueMicrotask(() => this.emit('connection', socket));
  }
}
class Codec {
  constructor(rate, channels) {
    assert.equal(rate, asr ? 16000 : 24000);
    assert.equal(channels, 1);
  }
  applyEncoderCTL() {}
  decode(buf) { return buf; }
  encode(buf) { assert.equal(buf.length, 2880); return Buffer.from('frame'); }
}
class Manager {
  getWorker() {
    const job = new EventEmitter();
    job.finish = () => {};
    job.sendAudio = data => { job.word = data.toString(); };
    job.sendJson = data => {
      if (data.state === 'start') job.started = data.mode === 'manual';
      if (data.state === 'stop') {
        assert(job.started && job.word);
        job.emit('text', job.word, [42], 'https://private.invalid/');
      }
    };
    return Object.assign(new EventEmitter(), {newSession: () => job});
  }
}
class Voice extends EventEmitter {
  constructor() { super(); queueMicrotask(() => this.emit('ready')); }
  close() {}
  newSession(voice, rate) {
    assert.equal(voice, 'zh_female_wanwanxiaohe_moon_bigtts');
    assert.equal(rate, 24000);
    const job = new EventEmitter();
    job.write = text => {
      job.emit('sentence_start', text);
      job.emit('audio', Buffer.alloc(2880));
      job.emit('sentence_end', text);
    };
    job.finish = () => job.emit('finished');
    queueMicrotask(() => job.emit('started'));
    return job;
  }
}
const modules = new Map([
  ['ws', {Server, WebSocketServer: Server, OPEN: 1}],
  ['@discordjs/opus', {OpusEncoder: Codec}],
  ['./manager', Manager],
  ['./bytedance_tts', {BytedanceTtsClient: Voice}],
  ['./config', require(resolve('config.js'))],
]);
if (!asr) modules.set('./tts-list', require(resolve('tts-list.js')));
runInNewContext(readFileSync('app.js', 'utf8'), {
  require(name) { assert(modules.has(name)); return modules.get(name); },
  Buffer, setTimeout, clearTimeout, process: {env: process.env}, console,
});
createInterface({input: process.stdin}).on('line', line => {
  const data = JSON.parse(line);
  socket.emit('message', Buffer.from(data), Array.isArray(data));
});
