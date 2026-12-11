"""Write static/help-shots.js (the text for each numbered circle) from spec.py. Run from the project folder."""
import sys, json
sys.path.insert(0,'tools/help_shots'); import spec
shots={k:{'alt':v['alt'],'marks':[m['text'] for m in v['marks']]} for k,v in spec.SHOTS.items()}
open('static/help-shots.js','w').write('/* Generated from tools/help_shots/spec.py: python3 tools/help_shots/build_text.py */\nconst HELP_SHOTS = '+json.dumps(shots,indent=1,ensure_ascii=False)+';\n')
