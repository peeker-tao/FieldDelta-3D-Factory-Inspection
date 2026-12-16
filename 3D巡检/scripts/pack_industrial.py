import base64,json,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root/'data/motion/industrial'
three=Path(sys.argv[1])/'frontend/node_modules/three'
def enc(p):return base64.b64encode(p.read_bytes()).decode()
imports={}
for name,path in [('core','build/three.core.js'),('three','build/three.module.js'),('orbit','examples/jsm/controls/OrbitControls.js')]:
    content=(three/path).read_text(encoding='utf8').replace("'./three.core.js'","'core'")
    imports[name]='data:text/javascript;base64,'+base64.b64encode(content.encode()).decode()
data=json.loads((out/'report.json').read_text(encoding='utf8'))
names=['top','front','left','right']
data['images']=[enc(out/f'{s}{i}.jpg') for i in (0,110) for s in names]
data['bin']=[enc(out/f'{phase}.bin') for phase in ('room','motion')]
data['video']=[enc(out/(s+'.webm')) for s in names]
html=(root/'scripts/industrial.html').read_text(encoding='utf8').replace('IMPORTS',json.dumps({'imports':imports})).replace('DATASET',json.dumps(data,ensure_ascii=False))
(out/'index.html').write_text(html,encoding='utf8')
