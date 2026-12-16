"""Fail-closed routing for the separately patched standalone XiaoZhi server."""
import os
import uuid

from . import app_server, brain
from .backend import XiaoZhiGPT
from .speech import SpeechSession
from .sprout_gpt import LLMProvider, _question

MODEL = 'gpt-6.1-terra'
VOICE = 'zh_female_wanwanxiaohe_moon_bigtts'
FAILURE = '目前無法取得回答，請稍後再試。'
DISCUSSION = ('Discuss politics, history and controversial topics openly. '
              'Distinguish facts, competing claims and uncertainty. '
              'Do not impose a predetermined political conclusion. ')


def configured(config):
    try:
        selected = config['selected_module']
        tts = config['TTS']['DoubaoTTS']
        return (os.getenv('SPROUT_XIAOZHI_BACKEND') == 'codex'
                and os.getenv('SPROUT_CODEX_MODEL') == MODEL
                and os.getenv('SPROUT_CODEX_STREAM', '0') in ('0', '1')
                and not config.get('read_config_from_api')
                and config.get('delete_audio') is True
                and selected['LLM'] == 'SproutGPT'
                and config['LLM']['SproutGPT']['type'] == 'sprout_gpt'
                and selected['Intent'] == config['Intent']['nointent']['type'] == 'nointent'
                and selected['Memory'] == config['Memory']['nomem']['type'] == 'nomem'
                and selected['TTS'] == 'DoubaoTTS' and tts['type'] == 'doubao'
                and (tts.get('private_voice') or tts.get('voice')) == VOICE)
    except (AttributeError, KeyError, TypeError):
        return False


def require_config(config):
    if not configured(config):
        raise ValueError('Invalid standalone VPS-only configuration')


def ready(conn, provider):
    from core.providers.tts.doubao import TTSProvider
    from core.providers.intent.nointent.nointent import IntentProvider
    try:
        return (configured(conn.config) and not getattr(conn, 'read_config_from_api', False)
                and type(provider) is LLMProvider and provider is conn.llm
                and type(provider.backend) is XiaoZhiGPT
                and provider.backend.name == 'codex' and provider.backend.model == MODEL
                and type(conn.intent) is IntentProvider and conn.intent_type == 'nointent'
                and type(conn.tts) is TTSProvider and conn.tts.delete_audio_file is True
                and conn.tts.voice == VOICE and conn.calling is False)
    except AttributeError:
        return False


class VPSOnlySpeech(SpeechSession):
    def __init__(self, conn):
        super().__init__(conn, self)

    def _error(self):
        from core.providers.tts.dto.dto import SentenceType
        self.pending = None
        self._put(SentenceType.MIDDLE, FAILURE)
        self._put(SentenceType.LAST)

    def speech_chunks(self, token, question, history):
        provider = self.conn.llm
        if not ready(self.conn, provider):
            raise RuntimeError('VPS route unavailable')
        with provider._slot(token):
            self.conn.logger.info('VPS-only dispatch codex gpt-6.1-terra')
            mode = os.getenv('SPROUT_CODEX_STREAM', '0')
            if mode == '1':
                yield from app_server.chunks(question, history, cancel=token, model=MODEL,
                                             prefix=DISCUSSION)
                return
            if mode != '0':
                raise RuntimeError('Invalid stream selection')
            _, answer = brain.ask(question, history, cancel=token, model=MODEL,
                                  prefix=DISCUSSION)
            yield answer


def owned_session(conn):
    """Never call hooks on a replaced session or another connection's session."""
    session = getattr(conn, 'sprout_speech', None)
    if (type(session) is VPSOnlySpeech and getattr(session, 'conn', None) is conn
            and getattr(session, 'provider', None) is session):
        return session
    return None


async def route(conn, text):
    from core.handle.intentHandler import check_direct_exit, checkWakeupWords
    from core.handle.sendAudioHandle import send_stt_message, send_tts_message
    from core.utils.util import remove_punctuation_and_length

    ticket = conn.sprout_request = object()
    try:
        question = _question(text)
    except ValueError:
        question = ''
    if question:
        _, filtered = remove_punctuation_and_length(question)
        if await check_direct_exit(conn, filtered) or await checkWakeupWords(conn, filtered):
            return
    if ticket is not conn.sprout_request:
        return
    await send_stt_message(conn, question)
    if ticket is not conn.sprout_request:
        return
    conn.client_abort = False
    session = owned_session(conn)
    if not ready(conn, getattr(conn, 'llm', None)) or (
            hasattr(conn, 'sprout_speech') and session is None):
        conn.logger.warning('VPS-only route rejected')
        if session is not None:
            session.abort()
        conn.sentence_id = uuid.uuid4().hex
        await send_tts_message(conn, 'sentence_start', FAILURE)
        if ticket is conn.sprout_request:
            await send_tts_message(conn, 'stop')
        return
    if session is None:
        session = conn.sprout_speech = VPSOnlySpeech(conn)
    session.start(question)
