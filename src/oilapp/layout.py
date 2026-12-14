"""Layout: page classification, case segmentation, sample columns, sections and rows.

Reads text through oilapp.textdecode (text_in, logical, visual_line) and follows the manifest.
"""
import re
import json
import collections
import pdfplumber
from .config import load_manifest
from .textdecode import AR, cache, text_in, logical, visual_line, lines_of, norm_letters

MAN = load_manifest()
BAND = (0.66, 0.92, 0.99)

def isband(r):
    c=r.get('non_stroking_color'); return c and len(c)==3 and tuple(round(float(x),2) for x in c)==BAND

def clean_chars(p):
    cs=[c for c in p.chars if 0<=c['x0']<=p.width]
    out=[];i=0
    while i<len(cs):
        if ''.join(c['text'] for c in cs[i:i+5])=='Value' and 246<=cs[i]['x0']<=277: i+=5;continue
        out.append(cs[i]);i+=1
    return out,cs

def words_row(chars,top,h=9):
    cs=sorted([c for c in chars if top-1<=(c['top']+c['bottom'])/2<=top+h and c['x0']>=0],key=lambda c:c['x0'])
    ws=[];cur=[]
    for c in cs:
        if cur and c['x0']-cur[-1]['x1']>4: ws.append(cur);cur=[]
        cur.append(c)
    if cur: ws.append(cur)
    return [(w[0]['x0'],''.join(c['text'] for c in w)) for w in ws]

def assign(anchors,x):
    for i in range(len(anchors)):
        lo=anchors[i]-8; hi=anchors[i+1]-8 if i+1<len(anchors) else anchors[i]+90
        if lo<=x<hi: return i
    return None

def parse_page(p):
    chars,raw=clean_chars(p)
    bands=sorted([r for r in p.rects if isband(r)],key=lambda r:r['top'])
    hdr=any(''.join(c['text'] for c in chars if bands and bands[0]['top']-1<=c['top']<=bands[0]['bottom']).find('Header')>=0 for _ in [0])
    if len(bands)<5 or not hdr: return {'type':'chart','lab':text_in(chars,[44,82,16,27])}
    H=MAN['page_header']['fields']
    d={'type':'data','chars':chars,'p':p,'bands':bands,
       'lab':text_in(chars,H['lab_id']['box']),'date':text_in(chars,H['report_date_jalali']['box'])}
    return d

def parse_case(d):
    p=d['p'];ch=d['chars'];bands=d['bands'];T=MAN['top_block']
    out={'lab_id':d['lab'],'report_date':d['date']}
    for k,f in T['fields'].items(): out[k]=text_in(ch,f['box'])
    out['advice']=text_in(ch,T['advice']['box']);out['observation']=text_in(ch,T['observation']['box'])
    st=sorted([c for c in ch if c['fontname'].startswith('Times') and c['size']>=15 and 488<=c['x0']<580],key=lambda c:c['x0'])
    out['device_status']=''.join(c['text'] for c in st)
    # anchors
    labrow=None
    for w in words_row(ch,306,8):
        pass
    anchors=[x for x,t in words_row(ch,306,8) if re.fullmatch(r'\d{4}-\d{4}',t)]
    out['anchors']=anchors
    S=MAN['sample_columns']['rows'];samples=[{} for _ in anchors]
    for lab,spec in S.items():
        top=None
        for y in [spec['y_top']+dy for dy in (0,-1.5,1.5,-3,3)]:
            t=''.join(c['text'] for c in sorted([c for c in ch if 15<=c['x0']<120 and y-1<=(c['top']+c['bottom'])/2<=y+8],key=lambda c:c['x0'])).replace(' ','')
            if t==lab.replace(' ',''): top=y;break
        if top is None: out.setdefault('flags',[]).append('MISSING_ROW '+lab);continue
        vals=['']*len(anchors)
        for x,t in words_row(ch,top,8):
            if x>=200:
                i=assign(anchors,x)
                if i is not None: vals[i]+=t
        for i,v in enumerate(vals): samples[i][spec['key']]=v
    # ratings
    G=MAN['ratings']['groups_x'];rat=[]
    for gx0,gx1 in G:
        ls=sorted([c for c in ch if c['fontname']=='Arial,Bold' and gx0<=c['x0']<gx1 and 274<=(c['top']+c['bottom'])/2<=292 and c['text'] in 'NCW'],key=lambda c:c['x0'])
        rat.append(''.join(c['text'] for c in ls))
    for i,s in enumerate(samples): s['rating']=rat[i] if i<len(rat) else ''
    # sections
    cat={(r['section'],r['label']):r for r in MAN['measurement_catalog']['rows']}
    meas=[]
    for bi in range(1,len(bands)):
        b=bands[bi];nxt=bands[bi+1]['top'] if bi+1<len(bands) else 760
        title=text_in(ch,[450,590,b['top'],b['bottom']])
        rows=collections.defaultdict(list)
        for c in ch:
            if b['bottom']+0.5<=c['top']<nxt-0.5 and c['x0']>=0 and (c['top']+c['bottom'])/2<nxt: rows[round(c['top']/3)].append(c)
        for k in sorted(rows):
            cs=rows[k]
            lab=''.join(c['text'] if True else '' for c in sorted([c for c in cs if 15<=c['x0']<145],key=lambda c:c['x0']))
            lab=' '.join(w for _,w in words_row(cs,min(c['top'] for c in cs),9) if False) or lab
            lab=re.sub(r'\s+',' ',visual_line(sorted([c for c in cs if 15<=c['x0']<145],key=lambda c:c['x0']))).strip()
            if not lab or lab in('Method Unit Result','Method','Unit','Result'): continue
            mu=visual_line(sorted([c for c in cs if 145<=c['x0']<236],key=lambda c:c['x0']))
            vals=['']*len(anchors);rawv=['']*len(anchors)
            for c in sorted([c for c in cs if c['x0']>=236],key=lambda c:c['x0']):
                i=assign(anchors,c['x0'])
                if i is not None: rawv[i]+=c['text']
            for i in range(len(anchors)):
                v=logical(rawv[i]).strip() if AR.search(rawv[i]) else rawv[i].strip()
                vals[i]=v
            meas.append({'title':title,'label':lab,'mu':mu,'vals':vals,'top':min(c['top'] for c in cs)})
    out['samples']=samples;out['meas']=meas
    return out

def run(path):
    cases=[]
    with pdfplumber.open(path) as pdf:
        cur=None
        for i,p in enumerate(pdf.pages):
            d=parse_page(p)
            if d['type']=='data':
                cur=parse_case(d);cur['start']=i+1;cur['pages']=1;cases.append(cur)
            else:
                if cur and d['lab']==cur['lab_id']: cur['pages']+=1
    return cases


def page_kinds(path):
    """Classify every page: ('data'|'chart'|'unknown', lab_id_or_None). Used for UNKNOWN_PAGE."""
    out = []
    with pdfplumber.open(path) as pdf:
        for p in pdf.pages:
            chars, _ = clean_chars(p)
            H = MAN["page_header"]["fields"]
            lab = text_in(chars, H["lab_id"]["box"])
            valid = bool(re.fullmatch(r"\d{8}", lab or ""))
            d = parse_page(p)
            if d["type"] == "data":
                out.append(("data", lab))
            elif valid:
                out.append(("chart", lab))
            else:
                out.append(("unknown", None))
    return out
