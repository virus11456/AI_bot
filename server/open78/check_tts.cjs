'use strict';
// One explicitly authorised, potentially billable synthesis. No audio saved.
// Pass the trusted export directory from apply.py, never credentials.
const {resolve} = require('node:path');
const rate = 24000;
const voice = 'zh_female_wanwanxiaohe_moon_bigtts';
const sentence = '你好，我是小芽。';
const started = performance.now();

function stop(reason) {
  // Never print provider errors, headers, text, or session identifiers.
  process.stderr.write('TTS_CHECK ' + reason + '\n');
  process.exit(1);
}

process.on('uncaughtException', () => stop('ERROR'));
process.on('unhandledRejection', () => stop('ERROR'));
if (process.argv.length !== 3 || !process.getuid?.() ||
    process.env.OPEN78_ENABLE_TTS !== '1' || process.env.OPEN78_CONFIRM_ONE_TTS !== '1' ||
    process.env.NODE_TLS_REJECT_UNAUTHORIZED === '0') stop('DISABLED');

const dir = resolve(process.argv[2], 'tts-server');
try {
  require(resolve(dir, 'config.js')).authHeaders();
} catch {
  stop('CONFIG');
}
const {BytedanceTtsClient} = require(resolve(dir, 'bytedance_tts.js'));
setTimeout(() => stop('TIMEOUT'), 20000);
const client = new BytedanceTtsClient();
client.on('error', () => stop('CONNECTION'));
client.on('close', () => stop('DISCONNECTED'));
client.once('ready', () => {
  const session = client.newSession(voice, rate);
  let sent = false, size = 0, first;
  const packets = [];
  session.on('error', () => stop('PROVIDER'));
  session.on('cancelled', () => stop('CANCELLED'));
  session.once('started', () => {
    sent = true;
    session.write(sentence);
    session.finish();
  });
  session.on('audio', pcm => {
    if (!sent || !Buffer.isBuffer(pcm) || !pcm.length) stop('FORMAT');
    size += pcm.length;
    if (size > rate * 2 * 10) stop('OVERSIZE');
    first ??= Math.round(performance.now() - started);
    packets.push(pcm);
  });
  session.once('finished', () => {
    if (!sent || size % 2 || size < rate * 2 / 5) stop('SHORT_OR_INVALID');
    // Signed 16-bit little-endian mono PCM as requested by the adapter.
    // Require at least 20 ms of varying signal, excluding DC and single clicks.
    const audio = Buffer.concat(packets);
    let sum = 0, active = 0;
    for (let i = 0; i < size; i += 2) sum += audio.readInt16LE(i);
    const mean = sum / (size / 2);
    for (let i = 0; i < size; i += 2) {
      if (Math.abs(audio.readInt16LE(i) - mean) >= 64) active++;
    }
    if (active < rate / 50) stop('SILENT');
    console.log('TTS_CHECK PASS first_ms=%d pcm_ms=%d', first, Math.round(size * 500 / rate));
    process.exit(0);
  });
});
