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

class SampleAnchorError(ValueError):
    """The sample table cannot be assigned to Lab IDs safely."""


def _anchor_error(d, detail, code="LAYOUT_NOT_RECOGNISED"):
    page = getattr(d["p"], "page_number", "?")
    raise SampleAnchorError(f"{code}: page {page}, Lab ID {d['lab']!r}: {detail}")


def _sample_row_top(chars, label, spec):
    # Use the manifest label and its +/-3 pt tolerance for the identity row
    # just as for the other sample rows; never infer a row from y alone.
    left, right = MAN["sample_columns"]["label_x"]
    for y in [spec["y_top"] + dy for dy in (0, -1.5, 1.5, -3, 3)]:
        text = "".join(c["text"] for c in sorted(
            [c for c in chars if left <= c["x0"] < right
             and y - 1 <= (c["top"] + c["bottom"]) / 2 <= y + 8],
            key=lambda c: c["x0"])).replace(" ", "")
        if text == label.replace(" ", ""):
            return y
    return None


def _sample_anchors(d, groups):
    row = MAN["sample_columns"]["rows"]["Lab ID"]
    top = _sample_row_top(d["chars"], "Lab ID", row)
    if top is None:
        _anchor_error(d, "sample Lab ID row not found")
    words = [(x, t) for x, t in words_row(d["chars"], top, 8)
             if x >= MAN["sample_columns"]["label_x"][1] and t.strip()]
    if not words:
        _anchor_error(d, "no sample Lab ID anchors")
    for i, (x, value) in enumerate(words):
        if not re.fullmatch(row["regex"], value):
            _anchor_error(d, f"invalid sample Lab ID {value!r} at x={x:g}")
        # The manifest's rating groups are in the same order as the sample
        # columns. An anchor must lie in its corresponding group, with no
        # skipped group or extra anchor. Never compact a hole to the left.
        if i >= len(groups) or not groups[i][0] <= x < groups[i][1]:
            _anchor_error(d, f"missing, extra or misplaced sample Lab ID anchor at x={x:g}")
    header = d["lab"]
    header_pattern = MAN["page_header"]["fields"]["lab_id"]["regex"]
    if (not re.fullmatch(header_pattern, header or "")
            or words[0][1].replace("-", "") != header):
        _anchor_error(d, f"current sample Lab ID {words[0][1]!r} differs from page header",
                      "LAB_ID_MISMATCH_PAGE_HEADER_VS_TABLE")
    return words


def _check_unanchored(d, x, text, cutoff, where):
    if cutoff is not None and x >= cutoff and text.strip():
        _anchor_error(d, f"{where} contains data without a sample Lab ID anchor at x={x:g}")


def parse_case(d):
    p=d['p'];ch=d['chars'];bands=d['bands'];T=MAN['top_block']
    out={'lab_id':d['lab'],'report_date':d['date']}
    for k,f in T['fields'].items(): out[k]=text_in(ch,f['box'])
    out['advice']=text_in(ch,T['advice']['box']);out['observation']=text_in(ch,T['observation']['box'])
    st=sorted([c for c in ch if c['fontname'].startswith('Times') and c['size']>=15 and 488<=c['x0']<580],key=lambda c:c['x0'])
    out['device_status']=''.join(c['text'] for c in st)
    # Only a validated, contiguous set of sample identities may own values.
    G=MAN['ratings']['groups_x']
    identity_words=_sample_anchors(d,G)
    anchors=[x for x,_ in identity_words]
    out['anchors']=anchors
    S=MAN['sample_columns']['rows']
    samples=[{S['Lab ID']['key']:value} for _,value in identity_words]
    # When an unused slot follows the last ID, data in that slot must not
    # be captured by the previous anchor's permissive last-column bound.
    cutoff=G[len(anchors)][0]-8 if len(anchors)<len(G) else None
    for lab,spec in S.items():
        if lab == 'Lab ID':
            continue  # identity comes from the validated words, never reassignment
        top=_sample_row_top(ch,lab,spec)
        if top is None: out.setdefault('flags',[]).append('MISSING_ROW '+lab);continue
        vals=['']*len(anchors)
        for x,t in words_row(ch,top,8):
            if x>=200:
                _check_unanchored(d,x,t,cutoff,lab)
                i=assign(anchors,x)
                if i is not None: vals[i]+=t
        for i,v in enumerate(vals): samples[i][spec['key']]=v
    # ratings
    rat=[]
    for gx0,gx1 in G:
        ls=sorted([c for c in ch if c['fontname']=='Arial,Bold' and gx0<=c['x0']<gx1 and 274<=(c['top']+c['bottom'])/2<=292 and c['text'] in 'NCW'],key=lambda c:c['x0'])
        rat.append(''.join(c['text'] for c in ls))
    if any(rat[len(anchors):]):
        _anchor_error(d, 'rating group exists without a sample Lab ID anchor')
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
                _check_unanchored(d,c['x0'],c['text'],cutoff,lab)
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
