"""CID to Unicode via the embedded font cmap (pdfminer + fontTools) and visual-order text.

Verified route for Persian: 6250 glyphs on Sechaun pages 6-8, zero U+FFFD (docs/persian_glyph_check.md).
ToUnicode is never used. install() replaces pdfminer's to_unichr for CID fonts.
"""
import io
import re
import unicodedata
import collections
import pdfminer.pdffont as pf
from pdfminer.pdftypes import resolve1
from fontTools.ttLib import TTFont

cache = {}
AR = re.compile('[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]')

def build(font):
    ff=resolve1(font.descriptor.get('FontFile2'))
    tt=TTFont(io.BytesIO(ff.get_data())); cm=tt.getBestCmap(); order=tt.getGlyphOrder(); idx={n:i for i,n in enumerate(order)}
    rev={}
    for u,gn in sorted(cm.items(),reverse=True): rev[idx[gn]]=u
    return rev

def to_unichr(self,cid):
    k=id(self)
    if k not in cache: cache[k]=build(self)
    u=cache[k].get(cid); return chr(u) if u else '\ufffd'

def norm_letters(s):
    for a,b in (('\u06BE','\u0647'),('\u064A','\u06CC'),('\u0643','\u06A9'),('\u0640','')): s=s.replace(a,b)
    return re.sub(r'\s+',' ',s).strip()

def logical(visual):
    if not AR.search(visual): return re.sub(r'\s+',' ',visual).strip()
    r=visual[::-1]; r=unicodedata.normalize('NFKC',r)
    r=r.translate(str.maketrans('()','\u0001\u0002')).translate(str.maketrans('\u0001\u0002',')('))
    r=re.sub(r'[A-Za-z0-9%.<>/:\-@]+',lambda m:m.group(0)[::-1],r)
    return norm_letters(r)

def lines_of(chars):
    d=collections.defaultdict(list)
    for c in chars: d[round((c['top']+c['bottom'])/2/3)].append(c)
    return [sorted(d[k],key=lambda c:c['x0']) for k in sorted(d)]

def visual_line(cs):
    # insert space on big gaps
    out='';prev=None
    for c in cs:
        if prev is not None and c['x0']-prev['x1']>2.2 and c['text']!=' ' and prev['text']!=' ': out+=' '
        out+=c['text'];prev=c
    return out

def text_in(chars,box,decode=True,join=' '):
    x0,x1,y0,y1=box
    cs=[c for c in chars if x0<=c['x0']<x1 and y0<=(c['top']+c['bottom'])/2<=y1]
    return join.join(logical(visual_line(l)) for l in lines_of(cs)).strip()

def install():
    pf.PDFCIDFont.to_unichr = to_unichr
    return True
