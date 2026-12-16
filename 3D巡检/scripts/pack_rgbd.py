import base64,json,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root/'data/motion/rgbd'
three=Path(sys.argv[1])/'frontend/node_modules/three'
def enc(p):return base64.b64encode(p.read_bytes()).decode()
imports={}
for name,path in [('core','build/three.core.js'),('three','build/three.module.js'),('orbit','examples/jsm/controls/OrbitControls.js')]:
    content=(three/path).read_text(encoding='utf8').replace("'./three.core.js'","'core'")
    imports[name]='data:text/javascript;base64,'+base64.b64encode(content.encode()).decode()
data=json.loads((out/'report.json').read_text(encoding='utf8'))
data['images']=[enc(out/('kf'+str(v['index'])+'.jpg')) for v in data['views']]
data['bin']=[enc(out/f'{phase}.bin') for phase in ('room','motion')]
data['video']=enc(out/'clip.webm')
html=(root/'scripts/rgbd.html').read_text(encoding='utf8').replace('IMPORTS',json.dumps({'imports':imports})).replace('DATASET',json.dumps(data,ensure_ascii=False))
(out/'index.html').write_text(html,encoding='utf8')
