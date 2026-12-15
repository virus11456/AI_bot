const fs=require('fs');
let frames=fs.readFileSync('device/Sprout/sprites.h','utf8').split('\n').filter(x=>x.startsWith('{0x')).map(x=>x.match(/0x[0-9a-f]+/g).map(Number));
if(frames.length!==368) throw Error('frames');
const {execFileSync}=require('child_process');
const langs=['tw','en'];
const cuts=langs.map(k=>Number(execFileSync('ffprobe',['-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1','tests/'+k+'.aiff'],{encoding:'utf8'})));
for(const k of langs){
  execFileSync('ffmpeg',['-nostdin','-loglevel','error','-y','-i','tests/'+k+'.aiff','-i','reply-'+k+'.wav','-filter_complex','[0:a]aresample=24000,apad=pad_len=14400[a];[1:a]aresample=24000[b];[a][b]concat=n=2:v=0:a=1[out]','-map','[out]','-codec:a','libmp3lame','-b:a','96k','Sprout-Direct-'+k+'.mp3']);
}
fs.mkdirSync('docs',{recursive:true});
let audio=['tw','en'].map(k=>fs.readFileSync('Sprout-Direct-'+k+'.mp3').toString('base64'));
let data=[0,11,21,22].map(i=>frames.slice(i*16,i*16+16));
fs.writeFileSync('docs/preview.html',`<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>小芽 • 語音試聽</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f2eb;color:#22231f;font:16px/1.6 system-ui,sans-serif;min-height:100vh;display:grid;place-items:center}main{width:min(92%,820px);display:grid;grid-template-columns:280px auto;gap:70px;align-items:center;padding:54px 0}.device{background:#151615;border-radius:42px;padding:14px;box-shadow:0 4px #383935,0 30px 50px -22px #332d2350;position:relative}.screen{border-radius:30px;background:#09090d;color:white;text-align:center;overflow:hidden;height:336px;padding:15px 9px}header{display:flex;justify-content:space-between;padding:0 12px;font:bold 11px monospace;letter-spacing:.05em;color:#ffa22b}#state{color:#ddd}canvas{display:block;margin:10px auto 0;width:132px;image-rendering:pixelated}#words{display:grid;place-items:center;height:107px;line-height:1.48;font-size:16px;text-wrap:balance}progress{width:80%;height:6px;accent-color:#ff9c29}h1{font-size:38px;line-height:1.25;margin:10px 0 16px;letter-spacing:-.03em}p{color:#484b44}small{color:#65665f;display:block;margin-top:20px}b{font:700 12px monospace;letter-spacing:.16em;color:#994614}button{font:inherit;font-weight:bold;cursor:pointer;padding:11px 21px;border-radius:30px;border:1px solid #aaa99e;background:transparent;color:inherit;margin:7px 4px 0 0}button:hover,button[aria-pressed=true]{background:#242522;color:white;border-color:#242522}button:focus-visible{outline:3px solid #d76516}#ok{display:block;border:none;background:#ffa22b;margin:10px auto 0;color:#191914;font:bold 15px monospace;padding:9px 24px}#ok:hover{background:#ffbb69}@media(max-width:690px){main{display:flex;flex-direction:column;gap:34px;text-align:center;padding:30px 0}.device{width:280px}h1{font-size:29px}p{margin:7px auto;max-width:360px}small{max-width:360px;margin:14px auto}}
</style><main><div class="device"><div class="screen"><header>SPROUT / GPT<span id="state">READY</span></header><canvas width="32" height="32" aria-label="小芽像素動畫"></canvas><div id="words" aria-live="polite">按 OK 試聽</div><progress value="0" max="1"></progress></div><button id="ok">OK</button></div>
<section><b>SPROUT &nbsp; / &nbsp; VOICE DEMO</b><h1>和小芽說說話</h1><p>選一段對話，聽聽 GPT 的回答。播放時按 OK 可以停止。</p><button id="tw">中文試聽</button><button id="en">English</button><small>離線示範，使用預錄問題與合成語音，不會啟用麥克風。等待時間已縮短。畫面模擬裝置上的動畫與字幕。</small></section></main>
<script>
const art=${JSON.stringify(data)},clips=${JSON.stringify(audio)},q=['為什麼海水是鹹的？','Why is the sky blue?'],a=['河流把岩石溶出的鹽分帶進海裡，海水蒸發後，鹽分就留了下來。','The sky looks blue because air molecules scatter blue sunlight more strongly than red sunlight.'];
const $=s=>document.querySelector(s),g=$('canvas').getContext('2d'),buttons=[$('#tw'),$('#en')],sound=new Audio();
let mode=0,idx=0,frame=0;
function render(){let mat=art[mode][frame++%16];g.clearRect(0,0,32,32);g.fillStyle='#ffa22b';for(let y=0;y<32;y++)for(let x=0;x<32;x++)if((mat[y]>>>x)&1)g.fillRect(x,y,1,1)}
function update(next){if(next!==mode){mode=next;frame=0;render()}$('#state').textContent=['READY','THINKING','LISTENING','SPEAKING'][mode];$('#words').textContent=['按 OK 試聽','•••',q[idx],a[idx]][mode];buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(mode!==0&&idx===i)))}
function stop(){sound.pause();update(0);$('progress').value=0;$('#ok').textContent='OK'}
function play(i){stop();idx=i;sound.src='data:audio/mpeg;base64,'+clips[i];update(2);$('#ok').textContent='■ STOP';sound.play().catch(()=>{if(sound.paused){stop();$('#words').textContent='請用瀏覽器開啟試聽'}})}
buttons.forEach((b,i)=>b.onclick=()=>mode&&idx===i?stop():play(i));$('#ok').onclick=()=>mode?stop():play(idx);
sound.onended=stop;setInterval(()=>{if(mode){let t=sound.currentTime,cut=${JSON.stringify(cuts)}[idx];let n=t<cut?2:t<cut+.6?1:3;if(n!==mode)update(n);$('progress').value=t/(sound.duration||10)}render()},130);update(0);render();
</script></html>`);
