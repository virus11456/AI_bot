"""Pronunciation and pause hints. The displayed answer stays unchanged."""
import re


def pronunciation(text):
    """Expand common measurements in Chinese speech, leaving English alone."""
    if not re.search('[一-鿿]', text):
        return text
    number = r'(?<![A-Za-z0-9.,+−-])([−-]?)(\d+(?:\.\d+)?)'
    unit = r'\s*(°C|℃|%|％|kg|km|cm|mm)(?![A-Za-z0-9])'
    names = {'kg': '公斤', 'km': '公里', 'cm': '公分', 'mm': '毫米'}

    def expand(match):
        sign, value, suffix = match.groups()
        if suffix in ('°C', '℃'):
            return '攝氏' + ('零下' if sign else '') + value + '度'
        prefix = '負' if sign else ''
        if suffix in ('%', '％'):
            return prefix + '百分之' + value
        return prefix + value + names[suffix]

    return re.sub(number + unit, expand, text)


def split_reply(text):
    """Find one natural pause, without breaking a word, a decimal or a short reply."""
    pauses = re.finditer(
        r'(?<=[，。！？；])|(?<=[,!?;])(?=\s)|'
        r'\s+(?=(?:because|but|so that|while|although|whereas|rather than|instead of|'
        r'(?:more|less) [a-z]+ than)\s)', text, re.I)
    zh = bool(re.search('[一-鿿]', text))
    choices = []
    for pause in pauses:
        first, rest = text[:pause.start()].strip(), text[pause.end():].strip()
        if zh:
            sizes = [len(re.findall('[一-鿿]', part)) for part in (first, rest)]
            if min(sizes) < 5:
                continue
        else:
            if min(len(part.split()) for part in (first, rest)) < 4:
                continue
            sizes = [len(first), len(rest)]
        # A slightly longer first phrase gives the second engine time to finish.
        choices.append((abs(sizes[0] / sum(sizes) - 0.55), first, rest))
    if not choices:
        return text, ''
    _, first, rest = min(choices)
    return first, rest
