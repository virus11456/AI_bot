"""Prepare verified Whisper & Kokoro archives. Requires Python 3.12+."""
import sys,tempfile,shutil,urllib.request,hashlib,tarfile
from pathlib import Path
ASSETS=[
 ('asr','sherpa-onnx-whisper-base','911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de'),
 ('tts','kokoro-int8-multi-lang-v1_1','259c9c8bc906d6078e4e0570421885dabb68b539c2f970fcbb890a58eeaf3e9c')]
def install(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    for role,name,sha in ASSETS:
        if (root/name).exists():raise FileExistsError(name)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            archive=Path(tmp)/'model.tar.bz2'
            url=f'https://github.com/k2-fsa/sherpa-onnx/releases/download/{role}-models/{name}.tar.bz2'
            with urllib.request.urlopen(url,timeout=120) as f,archive.open('wb') as out:shutil.copyfileobj(f,out)
            with archive.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!=sha:raise ValueError('Checksum mismatch')
            with tarfile.open(archive) as tf:tf.extractall(tmp,filter='data')
            (Path(tmp)/name).rename(root/name)
if __name__=='__main__':install(Path(sys.argv[1]))
