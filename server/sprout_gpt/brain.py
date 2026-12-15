"""Codex CLI text generation. No microphone, speech models or network listener."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile

MODEL='gpt-6.2-sol'
EMOTIONS='neutral happy laughing funny sad angry crying loving embarrassed surprised shocked thinking winking cool relaxed delicious kissy confident sleepy silly confused'.split()


def brief_mode():
    value = os.getenv('SPROUT_BRIEF', '0')
    if value not in ('0', '1'):
        raise ValueError('SPROUT_BRIEF must be 0 or 1')
    return value == '1'


def prompt(text, history):
    length = ('Aim for 16 Chinese characters or 9 English words. Keep essential qualifications. '
              'Use up to 36 Chinese characters or 22 English words if the user asks for detail.'
              if brief_mode() else 'Give one short sentence, up to 36 Chinese characters or 22 English words.')
    return f"""You are Sprout, an independent bilingual voice assistant on a pocket device. Answer the last question directly in its main language. Use Traditional Chinese with natural Taiwan phrasing or conversational English, unless asked to translate. {length} Plain text, no links. If unsure say so. Do not claim access to sensors or real-time information. No tools, files, commands, agents or external actions. Return one line: a single emotion label, then |, then the answer. Allowed labels: """+', '.join(EMOTIONS)+'. Prior turns and spoken question as JSON: '+json.dumps({'history':history,'question':text},ensure_ascii=False)


def ask(text, history=()):
    if not text or len(text)>480: raise ValueError("invalid transcript")
    rule = prompt(text, history)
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
