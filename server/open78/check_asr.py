import os,sys,time,json,runpy,re
out=os.dup(1)
d=os.open(os.devnull,os.O_WRONLY)
os.dup2(d,1)
os.dup2(d,2)
def report(*a):
 os.write(out,('ASR78 '+' '.join(map(str,a))+'\n').encode())
def deny(e,a):
 if e in ('socket.connect','socket.getaddrinfo'):raise PermissionError
sys.addaudithook(deny)
os.environ.update(OPEN78_DEVICE='cpu',HF_HUB_OFFLINE='1',MODELSCOPE_OFFLINE='1')
now=time.monotonic
start=now()
phase=0
try:
 if not __debug__:raise ValueError
 import aifc,numpy as np
 assert sys.byteorder=='little' and all(os.path.isdir(p) for p in ['model','vad'])
 g=runpy.run_path('staged/asr-worker/app.py')
 m=g['ModelManager']()
 def local(model,**kw):
  assert kw['device']=='cpu'
  path={'iic/SenseVoiceSmall':'model','iic/speech_fsmn_vad_zh-cn-16k-common-pytorch':'vad'}[model]
  return g['AutoModel'](model=os.path.abspath(path),trust_remote_code=False,**kw)
 m.load_models.__globals__['AutoModel']=local
 phase=1
 m.load_models()
 report('LOAD_MS',round((now()-start)*1000))
 class Sink:
  def send(self,s):self.answer=json.loads(s)['content']
 passed=True
 for phase,k in enumerate(['tw','en'],2):
  with aifc.open('tests/'+k+'.aiff','rb') as a:
   assert (a.getframerate(),a.getsampwidth(),a.getnchannels())==(16000,2,1)
   pcm=np.frombuffer(a.readframes(a.getnframes()),'>i2').astype('<i2').tobytes()
  sink=Sink()
  w=g['AsrWorker'](sink,'test',m)
  start=now()
  w.start('manual')
  for i in range(0,len(pcm),1920):w.on_audio_frame(pcm[i:i+1920])
  w.stop()
  s=re.findall(r'[^\W_]+',getattr(sink,'answer','').lower())
  if k=='tw':
   ok=bool(re.fullmatch(r'[\u70ba\u4e3a]\u4ec0[\u9ebc\u4e48]\u6d77\u6c34\u662f[\u9e79\u54b8]\u7684',''.join(s)))
  else:ok=s=='why is the sky blue'.split()
  passed &= ok
  report(k,int(bool(s)),int(ok),round((now()-start)*1000))
 if not passed:
  phase=4
  raise ValueError
except BaseException:
 report('FAIL',phase)
 sys.exit(1)
