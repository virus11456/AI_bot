"""Streaming boundaries for short Chinese and English speech replies."""
import re

_PAIRS = {'「': '」', '『': '』', '“': '”', '"': '"', '（': '）', '(': ')', '《': '》',
          '«': '»', '【': '】', '〈': '〉', '［': '］', '[': ']', '„': '“'}
_ABBREV = re.compile(r'(?<![a-z])(?:(?:[a-z]\.)+|(?:mr|mrs|ms|dr|prof|sr|jr|st|vs|no)\.)$', re.I)
_RESTART = re.compile(r'(?<![a-zA-Z])(?:[A-Z]\.)+\s+(Now|Next|Then|Finally|Meanwhile)$')
_URL = re.compile(r'(?:https?://|www\.)[^\s<>"。！？，；：「」『』、]*$', re.I)
_FACTORIAL = re.compile(r'\d!+$')
_END = '。！？!?；;：'
_FIRST = '，,、'
_TRIM = _END + _FIRST + ' \t\r\n'


def spoken_text(raw):
    # Keep signs, leading decimal points, units and paired quotation marks.
    text = raw.lstrip(_TRIM).rstrip()
    while text and text[-1] in _TRIM + '.':
        if _FACTORIAL.search(text) or (text[-1] in '!?;,' and _URL.search(text)):
            break
        text = text[:-1]
    return text if any(c.isalnum() for c in text) else ''


def phrases(chunks):
    """Yield lossless slices. Only flush an unfinished tail on normal completion."""
    buf = ''
    closers = []
    first = True
    after_number = False
    for chunk in chunks:
        for char in chunk:
            if not closers:
                # Look ahead across delta boundaries for 1,280 and 15：30.
                cut = after_number and not char.isdigit()
                after_number = False
                # A period needs a following word. Keep Dr. Smith, U.S. and
                # initials together, even when the next word is capitalized.
                if buf.endswith(' ') and not char.isspace():
                    prev = buf.rstrip()
                    cut = (prev.endswith('.') and not _ABBREV.search(prev)
                           and (char.isupper() or char.isdigit() or '\u3400' <= char <= '\u9fff'))
                # Wait for a whole transition word to distinguish e.g. Next
                # from a surname beginning with the same letters.
                restart = _RESTART.search(buf) if not char.isalpha() else None
                if restart:
                    yield buf[:restart.start(1)]
                    first = False
                    buf = buf[restart.start(1):]
                elif cut:
                    yield buf
                    first = False
                    buf = ''

            buf += char
            if char in '!?;,' and _URL.search(buf):
                continue
            numeric = len(buf) >= 2 and buf[-2].isdigit()
            if closers and char == closers[-1]:
                closers.pop()
            elif (numeric and char == '"') or (char == '!' and _FACTORIAL.search(buf)):
                # Inch marks do not open quotes. Keep 5! = 120 together.
                continue
            elif char in _PAIRS:
                closers.append(_PAIRS[char])
            if closers or not (char in _END or first and char in _FIRST):
                continue
            if char in ',，：' and numeric:
                after_number = True
                continue
            if spoken_text(buf):
                yield buf
                first = False
                buf = ''
    if buf:
        yield buf
