import subprocess, time, os, sys, shutil
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from contextlib import contextmanager
from playwright.sync_api import sync_playwright
import lib
OB='http://127.0.0.1:8080'
@contextmanager
def orca_session(vw=1600,vh=900):
    shutil.rmtree(''+os.path.join(lib.WORK,'orcadata')+'',ignore_errors=True)
    fd=subprocess.Popen(['python3',os.path.join(os.path.dirname(os.path.abspath(__file__)),'fake_docker.py')])
    env=dict(os.environ,ORCA_TOKEN='demo',ORCA_DATA_DIR=''+os.path.join(lib.WORK,'orcadata')+'',ORCA_PORT='8080',DOCKER_HOST='tcp://127.0.0.1:2375')
    srv=subprocess.Popen(['python3','-m','orca.main'],cwd=os.path.join(lib.ROOT,'orca_panel'),env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(4)
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(); pg=b.new_page(viewport={'width':vw,'height':vh})
            pg.errs=[]; pg.on('pageerror',lambda e:pg.errs.append(str(e)))
            pg.goto(OB+'/?token=demo'); pg.wait_for_timeout(2500)
            yield pg
            b.close()
    finally:
        srv.terminate(); fd.terminate()
