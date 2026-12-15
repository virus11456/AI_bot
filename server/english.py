"""Fill common regular English plurals missing in the bilingual lexicon."""
import re
def extend(source, dest):
    entries={}
    for row in source.read_text().splitlines():
        w,_,phones=row.partition(' ')
        if phones:entries[w]=phones.strip()
    extra={'chatgpt':'ʧ ˈ æ t ʤ ˈ i p ˈ i t ˈ i','gpt':'ʤ ˈ i p ˈ i t ˈ i'}
    for w,p in entries.items():
        if len(w)<3 or not re.fullmatch('[a-z]+',w):continue
        if re.search(r'[^aeiou]y$',w):plural=w[:-1]+'ies'
        elif w.endswith(('s','x','z','ch','sh')):plural=w+'es'
        else:plural=w+'s'
        if plural in entries:continue
        sound=p.split()[-1]
        ending='ᵻ z' if sound in {'s','z','ʃ','ʒ','ʧ','ʤ'} else 's' if sound in {'p','t','k','f','θ'} else 'z'
        extra.setdefault(plural,p+' '+ending)
    dest.write_text(''.join(k+' '+v+'\n' for k,v in extra.items() if k not in entries))
