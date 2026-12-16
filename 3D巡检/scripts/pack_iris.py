import base64,json,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root/'data/motion/iris'
three=Path(sys.argv[1])/'frontend/node_modules/three'
def enc(p):return base64.b64encode(p.read_bytes()).decode()
imports={}
for name,path in [('core','build/three.core.js'),('three','build/three.module.js'),('orbit','examples/jsm/controls/OrbitControls.js')]:
    content=(three/path).read_text(encoding='utf8').replace("'./three.core.js'","'core'")
    imports[name]='data:text/javascript;base64,'+base64.b64encode(content.encode()).decode()
data=json.loads((out/'report.json').read_text(encoding='utf8'))
data['images']=[enc(Path(sys.argv[1])/f'data/scenes/iris2-zoneA-plant/keyframes/frame_{i:03}.jpg') for i in range(4)]
data['bin']=[enc(out/f'{phase}.bin') for phase in ('static','cart')]
data['video']=[enc(out/f'cam{i}.webm') for i in range(3)]
html=(root/'scripts/iris.html').read_text(encoding='utf8').replace('IMPORTS',json.dumps({'imports':imports})).replace('DATASET',json.dumps(data,ensure_ascii=False))
(out/'index.html').write_text(html,encoding='utf8')
