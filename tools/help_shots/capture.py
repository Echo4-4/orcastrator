"""Take the Help screenshots (red numbered circles) into static/help/*.png.

    python3 tools/help_shots/capture.py [name ...]

Needs playwright and pillow, plus the Orca panel packages for the Orca shots.
"""
import json, os, shutil, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import *
from spec import SHOTS
only = set(sys.argv[1:])
want = lambda n: not only or n in only
def marks(name): return [dict(sel=m['sel'], anchor=m['anchor'], box=m['box'], off=m['off']) for m in SHOTS[name]['marks']]
def snap(pg, name, **kw):
    if want(name): shot(pg, name, marks(name), **kw)

def make_projects(pg):
    for nm, tpl in (('three-tier-app', '3-tier VPC'), ('web-demo', 'Public web server')):
        pg.goto(B + '/aws'); pg.wait_for_timeout(1200)
        pg.fill('input[placeholder^="Project name"]', nm); pg.get_by_text(tpl).first.click(); pg.wait_for_timeout(2500)
def fake_state():
    g = json.load(open(f'{DATA}/projects/web-demo/graph.json'))
    nm = [n['name'] for n in g['nodes'] if n['type'] == 'aws_instance'][0]
    st = {"version": 4, "terraform_version": "1.9.5", "resources": [{"mode": "managed", "type": "aws_instance", "name": nm, "instances": [{"attributes": {"id": "i-0a1b2c3d4e5f67890", "instance_state": "running", "public_ip": "54.210.18.77", "private_ip": "10.0.1.14", "public_dns": "ec2-54-210-18-77.compute-1.amazonaws.com", "key_name": "web-demo-key"}}]}]}
    open(f'{DATA}/projects/web-demo/tf/terraform.tfstate', 'w').write(json.dumps(st))
    return nm
def demo_repo():
    d = os.path.expanduser('~/infra-demo')
    try: os.makedirs('/home/you', exist_ok=True); d = '/home/you/infra-demo'
    except OSError: pass
    shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    run = lambda *a: subprocess.run(a, cwd=d, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run('git', 'init', '-q', '-b', 'main'); run('git', 'config', 'user.email', 'you@example.com'); run('git', 'config', 'user.name', 'You')
    open(d + '/README.md', 'w').write('# infra\n'); open(d + '/main.tf', 'w').write('resource "aws_vpc" "main" {}\n')
    run('git', 'add', '-A'); run('git', 'commit', '-qm', 'Initial infra from Orcastrator'); run('git', 'checkout', '-qb', 'feature/rds-backup')
    open(d + '/rds.tf', 'w').write('backup = on\n'); run('git', 'add', '-A'); run('git', 'commit', '-qm', 'Add RDS backup config'); run('git', 'checkout', '-q', 'main')
    open(d + '/alb.tf', 'w').write('listener = 80\n'); run('git', 'add', '-A'); run('git', 'commit', '-qm', 'Add load balancer listener'); run('git', 'merge', '-q', '--no-edit', 'feature/rds-backup')
    open(d + '/README.md', 'a').write('# infra (edited)\n'); open(d + '/sg.tf', 'w').write('ssh = 22\n'); run('git', 'add', 'sg.tf')
    return d

def orcastrator_shots():
    with session(tf=True) as pg:
        make_projects(pg); nm = fake_state(); repo = demo_repo()
        pg.goto(B + '/'); pg.wait_for_timeout(2200); snap(pg, 'home'); snap(pg, 'soon')
        pg.goto(B + '/aws'); pg.wait_for_timeout(1500); snap(pg, 'aws-projects')
        pg.goto(B + '/aws/web-demo/arch'); pg.wait_for_timeout(2000); snap(pg, 'aws-canvas')
        pg.set_viewport_size({'width': 1600, 'height': 1250}); pg.wait_for_timeout(400)
        pg.locator('#nodes .card', has_text='EC2 instance').first.click(); pg.wait_for_timeout(800); snap(pg, 'aws-inspector')
        pg.set_viewport_size({'width': 1600, 'height': 900}); pg.wait_for_timeout(400)
        pg.get_by_role('button', name='Code', exact=True).first.click(); pg.wait_for_timeout(900); snap(pg, 'aws-code')
        pg.get_by_role('button', name='Run', exact=True).first.click(); pg.wait_for_timeout(900); snap(pg, 'aws-run')
        pg.goto(B + '/aws/three-tier-app/arch'); pg.wait_for_timeout(2000)
        pg.locator('#side-tabs button, #side button').filter(has_text='Issues').first.click(); pg.wait_for_timeout(900); snap(pg, 'aws-issues')
        pg.goto(B + '/aws/three-tier-app/ov'); pg.wait_for_timeout(1500); snap(pg, 'aws-overview')
        pg.goto(B + '/aws/web-demo/res'); pg.wait_for_timeout(1500); snap(pg, 'aws-resources')
        pg.goto(B + '/aws/web-demo/sec'); pg.wait_for_timeout(1500); pg.locator('[data-sg]').first.click(); pg.wait_for_timeout(800); snap(pg, 'aws-sg'); pg.keyboard.press('Escape')
        pg.goto(B + '/aws/web-demo/arch'); pg.wait_for_timeout(1500)
        pg.select_option('#exp', 'offline zip (no internet)…'); pg.wait_for_timeout(1500); snap(pg, 'aws-export'); pg.keyboard.press('Escape')
        pg.goto(B + '/aws/web-demo/arch'); pg.wait_for_timeout(1500); pg.locator('#impp').click(); pg.wait_for_timeout(900); snap(pg, 'aws-import')
        pg.goto(B + '/servers'); pg.wait_for_timeout(1800); snap(pg, 'servers')
        pg.set_viewport_size({'width': 1600, 'height': 1150})
        pg.goto(B + f'/servers/web-demo/{nm}'); pg.wait_for_timeout(2000); snap(pg, 'server')
        pg.set_viewport_size({'width': 1600, 'height': 900})
        pg.goto(B + '/orca'); pg.wait_for_timeout(2500); snap(pg, 'orca-setup')
        pg.goto(B + '/loom'); pg.wait_for_timeout(2500); snap(pg, 'loom-start')
        lf = pg.frame_locator('#loomframe')     # Loom runs in a frame (static/loom/index.html)
        lf.locator('#path').fill(repo); lf.get_by_role('button', name='Open', exact=True).first.click(); pg.wait_for_timeout(2500)
        lf.locator('button:text-is("Diff")').first.click(); pg.wait_for_timeout(700)
        lf.locator('text=sg.tf').first.click(); pg.wait_for_timeout(1200)
        snap(pg, 'loom-repo')
        pg.goto(B + '/loom/graph'); pg.wait_for_timeout(2200); snap(pg, 'loom-graph')
        pg.set_viewport_size({'width': 1600, 'height': 1100})
        pg.goto(B + '/requirements'); pg.wait_for_timeout(1500); snap(pg, 'requirements')
        print('page errors:', pg.errs)

def orca_shots():
    from orca_lib import orca_session, OB
    with orca_session() as pg:
        pg.goto(OB + '/'); pg.wait_for_timeout(2500); snap(pg, 'orca-dash')
        pg.goto(OB + '/containers'); pg.wait_for_timeout(2000); snap(pg, 'orca-containers')
        pg.goto(OB + '/containers/shop-db-1'); pg.wait_for_timeout(2000); snap(pg, 'orca-detail')
        pg.goto(OB + '/images'); pg.wait_for_timeout(2000); snap(pg, 'orca-images')
        pg.goto(OB + '/stacks'); pg.wait_for_timeout(2000); snap(pg, 'orca-stacks')
        print('page errors:', pg.errs)

if __name__ == '__main__':
    if any(want(n) for n in SHOTS if not n.startswith('orca-dash') and not n.startswith('orca-c') and n not in ('orca-detail','orca-images','orca-stacks')): orcastrator_shots()
    if any(want(n) for n in ('orca-dash','orca-containers','orca-detail','orca-images','orca-stacks')): orca_shots()
