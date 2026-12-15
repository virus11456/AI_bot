"""Bilingual voice path. All audio processing is local to the host."""
import os, json, subprocess, tempfile, re, time, threading, signal
from pathlib import Path
from collections import deque
from typing import NamedTuple
import numpy as np
from english import extend
from PIL import Image, ImageFont, ImageDraw
import sherpa_onnx as sherpa
from opencc import OpenCC

MODEL='gpt-6.2-sol'
EMOTIONS='neutral happy laughing funny sad angry crying loving embarrassed surprised shocked thinking winking cool relaxed delicious kissy confident sleepy silly confused'.split()
def chinese(t):
    return bool(re.search('[一-鿿]', t))

def ask(text, history=()):
    if not text or len(text)>480: raise ValueError("invalid transcript")
    rule="""You are Sprout, an independent bilingual voice assistant on a pocket device. Answer the last question directly in its main language. Use Traditional Chinese with natural Taiwan phrasing or conversational English, unless asked to translate. Give one short sentence, up to 36 Chinese characters or 22 English words. Plain text, no links. If unsure say so. Do not claim access to sensors or real-time information. No tools, files, commands, agents or external actions. Return one line: a single emotion label, then |, then the answer. Allowed labels: """+', '.join(EMOTIONS)+'. Prior turns and spoken question as JSON: '+json.dumps({'history':history,'question':text},ensure_ascii=False)
    with tempfile.TemporaryDirectory() as td:
        result=Path(td)/'answer'
        args=['codex','exec','--model',MODEL,'--ignore-user-config','--ignore-rules','--sandbox','read-only','--ephemeral','--skip-git-repo-check','-c','web_search="disabled"','-c','model_reasoning_effort="low"']
        for k in ['shell_tool','unified_exec','apps','plugins','computer_use','image_generation','multi_agent']:
            args+=['--disable',k]
        env={k:os.environ[k] for k in ('HOME','PATH','LANG','TMPDIR') if k in os.environ}
        proc=subprocess.Popen(args+['-o',str(result),'-'],cwd=td,env=env,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        try:proc.communicate(rule.encode(),timeout=37)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL);proc.wait();raise
        if proc.returncode or not result.exists():raise RuntimeError('GPT unavailable')
        full=' '.join(result.read_text().split())
        label,mark,answer=full.partition('|')
        if not mark:label,answer='neutral',full
        if not answer.strip():raise RuntimeError('No reply')
        return label.strip() if label.strip() in EMOTIONS else 'neutral',answer.strip()[:360]

class Turn(NamedTuple):
    question: str
    answer: str
    speaker: int
    audio: bytes


def speaker_id(answer):
    return int(os.getenv('ZH_VOICE', '3') if chinese(answer) else os.getenv('EN_VOICE', '0'))


def voice_threads():
    count = int(os.getenv('SPROUT_THREADS', '2'))
    if not 1 <= count <= 4:
        raise ValueError('SPROUT_THREADS must be between 1 and 4')
    return count


class Voice:
    def __init__(self,root,font):
        self.threads = voice_threads()
        root=Path(root)
        w=str(root/'sherpa-onnx-whisper-base/base-')
        self.asr=sherpa.OfflineRecognizer.from_whisper(encoder=w+'encoder.int8.onnx',decoder=w+'decoder.int8.onnx',tokens=w+'tokens.txt',language='',num_threads=self.threads)
        k=root/'kokoro-int8-multi-lang-v1_1'
        with tempfile.TemporaryDirectory() as td:
            extra=Path(td)/'extra.txt'
            extend(k/'lexicon-us-en.txt',extra)
            vk=sherpa.OfflineTtsKokoroModelConfig(model=str(k/'model.int8.onnx'),voices=str(k/'voices.bin'),tokens=str(k/'tokens.txt'),lexicon=','.join(str(k/f'lexicon-{lang}.txt') for lang in ('zh','us-en'))+','+str(extra),data_dir=str(k/'espeak-ng-data'),dict_dir=str(k/'dict'))
            cfg=sherpa.OfflineTtsConfig(model=sherpa.OfflineTtsModelConfig(kokoro=vk,num_threads=self.threads,provider='cpu'),rule_fsts=','.join(str(k/(t+'-zh.fst')) for t in ['phone','date','number']))
            self.tts=sherpa.OfflineTts(cfg)
        self.font=ImageFont.truetype(str(font),17,index=int(os.getenv('FONT_INDEX','0')))
        self.traditional=OpenCC('s2twp');self.simplified=OpenCC('t2s')
        self._init_session()

    def _init_session(self):
        self.turns = deque(maxlen=2)
        self.last = 0
        self.timer = None
        self.guard = threading.Lock()
        self.timings = {}

    @property
    def history(self):
        with self.guard:
            self._expire()
            return [[turn.question, turn.answer] for turn in self.turns]


    def recognize(self,pcm):
        x=np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768
        if len(x)<5600 or len(x)>320000:raise ValueError('bad length')
        x-=np.mean(x)
        if np.sqrt(np.mean(x*x))<0.001:raise ValueError('silence')
        x*=min(8,0.85/max(np.max(np.abs(x)),0.001))
        s=self.asr.create_stream()
        s.accept_waveform(16000,np.pad(x,(4000,9200)))
        self.asr.decode_stream(s)
        msg=s.result.text.strip()
        if not msg:raise ValueError('no speech')
        return self.traditional.convert(msg)
    def speak(self,answer,speaker=None):
        zh=chinese(answer)
        pron=self.simplified.convert(answer) if zh else answer
        a=self.tts.generate(pron,sid=speaker_id(answer) if speaker is None else speaker,speed=1.04)
        x=np.array(a.samples,dtype=np.float32)
        if len(x)<500 or np.max(np.abs(x))<1e-4:raise ValueError('empty audio')
        out=np.interp(np.arange(0,len(x),a.sample_rate/16000),np.arange(len(x)),x)
        return (np.clip(out[:16000*35],-1,1)*26000).astype('<i2').tobytes()
    def captions(self,answer):
        rows=[];line=''
        for token in re.findall(r'[a-zA-Z0-9]+|.',answer):
            if self.font.getlength(token)>216:parts=list(token)
            else:parts=[token]
            for c in parts:
                if self.font.getlength(line+c)>216:
                    rows.append(line.strip());line=''
                line+=c
        if line:rows.append(line.strip())
        pages=[]
        for off in range(0,min(24,len(rows)),4):
            img=Image.new('1',(224,96));d=ImageDraw.Draw(img)
            for y,s in enumerate(rows[off:off+4]):d.text((112,12+24*y),s,fill=1,font=self.font,anchor='mm')
            pages.append(img.tobytes())
        return pages

    def _expire(self):
        if time.monotonic() - self.last >= 180:
            self.turns.clear()

    def forget(self):
        with self.guard:
            self._expire()

    def respond(self, pcm):
        start = time.monotonic()
        question = self.recognize(pcm)
        recognized = time.monotonic()
        # Only reuse synthesized audio after a fresh answer, never skip GPT.
        emotion, answer = ask(question, self.history)
        answer = self.traditional.convert(answer)
        answered = time.monotonic()
        speaker = speaker_id(answer)
        with self.guard:
            self._expire()
            audio = next((t.audio for t in reversed(self.turns)
                          if t.answer == answer and t.speaker == speaker), None)
        reused = audio is not None
        if not reused:
            audio = self.speak(answer, speaker)
        spoken = time.monotonic()
        pages = self.captions(answer)
        with self.guard:
            self._expire()
            self.turns.append(Turn(question, answer, speaker, audio))
            self.last = time.monotonic()
            self.timings = dict(asr=recognized-start, answer=answered-recognized,
                                tts=spoken-answered, captions=self.last-spoken, reused=reused)
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(180, self.forget)
            self.timer.daemon = True
            self.timer.start()
        return emotion, pages, audio
