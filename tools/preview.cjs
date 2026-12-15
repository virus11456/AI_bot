const fs=require('fs');
let frames=fs.readFileSync('device/Sprout/sprites.h','utf8').split('\n').filter(x=>x.startsWith('{0x')).map(x=>x.match(/0x[0-9a-f]+/g).map(Number));
if(frames.length!==368) throw Error('frames');
const {execFileSync}=require('child_process');
const langs=['tw','en'];
const cuts=langs.map(k=>Number(execFileSync('ffprobe',['-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1','tests/'+k+'.aiff'],{encoding:'utf8'})));
const path=require('path');
const examples=require('../tests/replay.json');
const folders=process.argv.slice(2);
if(!folders.length) folders.push('.');
if(folders.length>2) throw Error('Usage: node tools/preview.cjs [standard-dir] [brief-dir]');
const audio=folders.map(folder=>langs.map(k=>execFileSync('ffmpeg',[
  '-nostdin','-loglevel','error','-i','tests/'+k+'.aiff','-i',path.join(folder,'reply-'+k+'.wav'),
  '-filter_complex','[0:a]aresample=24000,apad=pad_len=14400[a];[1:a]aresample=24000[b];[a][b]concat=n=2:v=0:a=1[out]',
  '-map','[out]','-codec:a','libmp3lame','-b:a','96k','-f','mp3','pipe:1'
]).toString('base64')));
fs.mkdirSync('docs',{recursive:true});
let data=[0,11,21,22].map(i=>frames.slice(i*16,i*16+16));
fs.writeFileSync('docs/preview.html',`<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>小芽 • 語音試聽</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f2eb;color:#22231f;font:16px/1.6 system-ui,sans-serif;min-height:100vh;display:grid;place-items:center}main{width:min(92%,820px);display:grid;grid-template-columns:280px auto;gap:70px;align-items:center;padding:54px 0}.device{background:#151615;border-radius:42px;padding:14px;box-shadow:0 4px #383935,0 30px 50px -22px #332d2350;position:relative}.screen{border-radius:30px;background:#09090d;color:white;text-align:center;overflow:hidden;height:336px;padding:15px 9px}header{display:flex;justify-content:space-between;padding:0 12px;font:bold 11px monospace;letter-spacing:.05em;color:#ffa22b}#state{color:#ddd}canvas{display:block;margin:10px auto 0;width:132px;image-rendering:pixelated}#words{display:grid;place-items:center;height:107px;line-height:1.48;font-size:16px;text-wrap:balance}progress{width:80%;height:6px;accent-color:#ff9c29}h1{font-size:38px;line-height:1.25;margin:10px 0 16px;letter-spacing:-.03em}p{color:#484b44}small{color:#65665f;display:block;margin-top:20px}b{font:700 12px monospace;letter-spacing:.16em;color:#994614}button{font:inherit;font-weight:bold;cursor:pointer;padding:11px 21px;border-radius:30px;border:1px solid #aaa99e;background:transparent;color:inherit;margin:7px 4px 0 0}button:hover,button[aria-pressed=true]{background:#242522;color:white;border-color:#242522}button:focus-visible{outline:3px solid #d76516}#ok{display:block;border:none;background:#ffa22b;margin:10px auto 0;color:#191914;font:bold 15px monospace;padding:9px 24px}#ok:hover{background:#ffbb69}@media(max-width:690px){main{display:flex;flex-direction:column;gap:34px;text-align:center;padding:30px 0}.device{width:280px}h1{font-size:29px}p{margin:7px auto;max-width:360px}small{max-width:360px;margin:14px auto}}
.choices{display:flex;gap:6px;flex-wrap:wrap}.choices button{margin:0;padding:10px 20px}fieldset{border:0;padding:0;margin:18px 0 0}fieldset[hidden]{display:none}legend{padding:0;margin-bottom:6px;font-size:14px;font-weight:600}.choices button[aria-pressed=true]{background:#282822;color:#fff}#ok{min-width:96px;min-height:44px}button:focus-visible{outline-offset:3px}
@media(max-width:690px){.choices{justify-content:center}fieldset{margin-top:12px}legend{margin-inline:auto}main{gap:20px;padding:22px 0}small{margin-top:14px}}
</style><main><div class="device"><div class="screen"><header>SPROUT<span id="state">READY</span></header><canvas width="32" height="32" aria-label="小芽像素動畫"></canvas><div id="words" aria-live="polite">按 OK 試聽</div><progress value="0" max="1"></progress></div><button id="ok">OK</button></div>
<section><b>SPROUT &nbsp; / &nbsp; VOICE DEMO</b><h1>和小芽說說話</h1><p>選擇語言和回答長度，按 OK 試聽。</p>
<fieldset><legend>語言</legend><div class="choices"><button id="tw">中文</button><button id="en">English</button></div></fieldset>
<fieldset id="length"><legend>回答長度</legend><div class="choices"><button id="standard">一般回答</button><button id="brief">簡短回答</button></div></fieldset>
<small>這是自架語音的離線示範。使用固定提問和合成語音，等待縮短為 0.6 秒。按下播放鍵不會開啟麥克風，也不會變更小智設定。</small></section></main>
<script>
const art=${JSON.stringify(data)},clips=${JSON.stringify(audio)},examples=${JSON.stringify(langs.map(k=>examples[k]))};
const $=s=>document.querySelector(s),g=$('canvas').getContext('2d'),buttons=[$('#tw'),$('#en')],styles=[$('#standard'),$('#brief')],sound=new Audio();
let mode=0,idx=0,style=0,frame=0;
$('#length').hidden=clips.length<2;
function render(){let mat=art[mode][frame++%16];g.clearRect(0,0,32,32);g.fillStyle='#ffa22b';for(let y=0;y<32;y++)for(let x=0;x<32;x++)if((mat[y]>>>x)&1)g.fillRect(x,y,1,1)}
function update(next){if(next!==mode){mode=next;frame=0;render()}$('#state').textContent=['READY','THINKING','LISTENING','SPEAKING'][mode];$('#words').textContent=['按 OK 試聽','•••',examples[idx].question,examples[idx][style?'brief':'standard']][mode];buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(idx===i)));styles.forEach((b,i)=>b.setAttribute('aria-pressed',String(style===i)))}
function stop(){sound.pause();update(0);$('progress').value=0;$('#ok').textContent='OK'}
function play(){stop();sound.src='data:audio/mpeg;base64,'+clips[style][idx];update(2);$('#ok').textContent='■ STOP';sound.play().catch(()=>{if(sound.paused){stop();$('#words').textContent='請用瀏覽器開啟試聽'}})}
buttons.forEach((b,i)=>b.onclick=()=>{idx=i;stop()});styles.forEach((b,i)=>b.onclick=()=>{style=i;stop()});$('#ok').onclick=()=>mode?stop():play();
sound.onended=stop;setInterval(()=>{if(mode){let t=sound.currentTime,cut=${JSON.stringify(cuts)}[idx];let n=t<cut?2:t<cut+.6?1:3;if(n!==mode)update(n);$('progress').value=t/(sound.duration||10)}render()},130);update(0);render();
</script></html>`);
