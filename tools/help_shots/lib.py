import subprocess, time, json, os, shutil, sys
from contextlib import contextmanager
from playwright.sync_api import sync_playwright
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJ=ROOT
WORK=os.environ.get('HELP_SHOTS_WORK','/tmp/help_shots')
OUT=os.path.join(ROOT,'static','help')
BIN=os.path.join(WORK,'bin')
os.makedirs(OUT,exist_ok=True); os.makedirs(BIN,exist_ok=True)
PORT=8433
DATA=os.path.join(WORK,'data')
B=f'http://127.0.0.1:{PORT}'
W,H=1440,860

@contextmanager
def session(fresh=True, vw=W, vh=H, tf=False):
    if fresh: shutil.rmtree(DATA, ignore_errors=True)
    env=dict(os.environ)
    if tf: make_stubs(); env['PATH']=BIN+':'+env['PATH']
    srv=subprocess.Popen(['python3','orcastrator.py','--no-browser','--port',str(PORT),'--data-dir',DATA],cwd=PROJ,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
    time.sleep(2)
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(); pg=b.new_page(viewport={'width':vw,'height':vh})
            errs=[]; pg.on('pageerror',lambda e:errs.append(str(e)))
            pg.errs=errs
            yield pg
            b.close()
    finally:
        srv.terminate()

MARK_JS='''
(marks)=>{
  const out=[];
  document.querySelectorAll('.hmark').forEach(e=>e.remove());
  for(const m of marks){
    const r=m.rect; // {x,y,w,h}
    if(m.box!==false){
      const d=document.createElement('div'); d.className='hmark';
      d.style.cssText=`position:fixed;left:${r.x-3}px;top:${r.y-3}px;width:${r.w+6}px;height:${r.h+6}px;border:2px solid #e5233a;border-radius:6px;z-index:2147483646;pointer-events:none;box-shadow:0 0 0 1px rgba(255,255,255,.35)`;
      document.body.appendChild(d);
    }
    const a=m.anchor||'tl'; const S=30;
    let cx,cy;
    const off=m.off||[0,0];
    if(a==='tl'){cx=r.x-3;cy=r.y-3}
    else if(a==='tr'){cx=r.x+r.w+3;cy=r.y-3}
    else if(a==='bl'){cx=r.x-3;cy=r.y+r.h+3}
    else if(a==='br'){cx=r.x+r.w+3;cy=r.y+r.h+3}
    else if(a==='l'){cx=r.x-3-S/2+4;cy=r.y+r.h/2}
    else if(a==='r'){cx=r.x+r.w+3+S/2-4;cy=r.y+r.h/2}
    else if(a==='t'){cx=r.x+r.w/2;cy=r.y-3}
    else if(a==='b'){cx=r.x+r.w/2;cy=r.y+r.h+3}
    else if(a==='c'){cx=r.x+r.w/2;cy=r.y+r.h/2}
    cx+=off[0];cy+=off[1];
    const c=document.createElement('div'); c.className='hmark';
    c.textContent=m.n;
    c.style.cssText=`position:fixed;left:${cx-S/2}px;top:${cy-S/2}px;width:${S}px;height:${S}px;border-radius:50%;background:#e5233a;color:#fff;font:700 17px/${S}px Arial,sans-serif;text-align:center;z-index:2147483647;pointer-events:none;border:2px solid #fff;box-sizing:border-box;box-shadow:0 2px 6px rgba(0,0,0,.5)`;
    document.body.appendChild(c);
  }
}'''

def make_stubs():
    """Fake terraform / ssh / ssh-keygen so the pages look like a fully set up computer. Nothing real is run."""
    stubs={'terraform':'case "$1" in version|-version|--version) echo "Terraform v1.9.5"; echo "on linux_amd64";; *) echo stub;; esac',
           'ssh':'echo "OpenSSH_9.6p1 Ubuntu-3ubuntu13, OpenSSL 3.0.13" >&2',
           'ssh-keygen':'echo "OpenSSH_9.6p1" >&2'}
    for n,body in stubs.items():
        p=os.path.join(BIN,n)
        with open(p,'w') as f: f.write('#!/bin/sh\n'+body+'\nexit 0\n')
        os.chmod(p,0o755)

def rect_of(pg, sel):
    """A selector starting with 'loom|' is looked up inside the Loom frame; boxes are in page coordinates."""
    sels = sel if isinstance(sel, list) else [sel]
    boxes=[]
    for one in sels:
        import re as _re
        base = pg
        if one.startswith('loom|'):
            base, one = pg.frame_locator('#loomframe'), one[len('loom|'):]
        mm=_re.match(r'^(.*) >> nth=(-?\d+)$', one)
        loc = base.locator(mm.group(1)).locator('visible=true').nth(int(mm.group(2))) if mm else base.locator(one).locator('visible=true').first
        loc.wait_for(state='visible', timeout=6000)
        bb = loc.bounding_box()
        if not bb: raise RuntimeError('no box '+one)
        boxes.append(bb)
    x0=min(b['x'] for b in boxes); y0=min(b['y'] for b in boxes)
    x1=max(b['x']+b['width'] for b in boxes); y1=max(b['y']+b['height'] for b in boxes)
    return {'x':x0,'y':y0,'w':x1-x0,'h':y1-y0}

def shot(pg, name, marks, clip=None, outdir=None):
    """marks: list of dict(sel=..., anchor=..., box=bool, off=[dx,dy]); numbered 1..n in order."""
    ms=[]; missing=[]
    for i,m in enumerate(marks,1):
        try:
            r=rect_of(pg,m['sel'])
        except Exception as e:
            missing.append(f'  mark {i}: {m["sel"]}'); continue
        ms.append(dict(m,n=i,rect=r))
    if missing:
        pg.screenshot(path=os.path.join(WORK,'FAILED-'+name+'.png'))
        print(f'MISSING in {name}:'); print('\n'.join(missing)); return False
    pg.add_style_tag(content='#toast,.toast,[class*="toast"]{display:none!important}')
    pg.evaluate(MARK_JS, ms)
    pg.wait_for_timeout(150)
    kw={'path':os.path.join(outdir or OUT, name+'.png')}
    if clip: kw['clip']=clip
    pg.screenshot(**kw)
    pg.evaluate("document.querySelectorAll('.hmark').forEach(e=>e.remove())")
    print('shot',name,len(ms),'/',len(marks)); return True