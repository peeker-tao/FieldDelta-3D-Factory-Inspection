import sys,uuid,time
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/'scripts'))
import verify_change_demo as v
v.OUT_DIR=Path('data/motion/rh20t').resolve()
v.PROFILE_DIR=Path('data').resolve()/uuid.uuid4().hex
v.ROOT=Path.cwd()
v.PORT=9357
proc=v.launch_chrome()
try:
 b=v.CDP(v.get_ws_url())
 for k in ['Page','Runtime','Log','Network']:b.call(k+'.enable')
 b.call('Emulation.setDeviceMetricsOverride',dict(width=1280,height=900,deviceScaleFactor=1,mobile=False))
 b.call('Page.navigate',dict(url=(v.OUT_DIR/'index.html').as_uri()))
 time.sleep(5)
 print(str(b.exceptions)[:220],str(b.console_errors)[:220],b.evaluate("document.querySelector('#tag').textContent"))
 for name,sel in [('overview',''),('measured','nav button:nth-child(7)'),('filled','nav button:nth-child(7)'),('front','nav button:nth-child(3)'),('near','nav button:nth-child(1)'),('top','nav button:nth-child(2)'),('side','nav button:nth-child(4)'),('guard','article button:nth-child(2)'),('cam','#cams button:nth-child(3)'),('match','#nav button:nth-child(5)')]:
  if sel:b.evaluate("document.querySelector('"+sel+"').click()")
  time.sleep(.5);b.screenshot(name+'.png')
 print(b.evaluate("document.querySelector('#state').textContent"))
 b.evaluate("document.querySelector('#play').click()")
 time.sleep(1.5)
 print(b.evaluate("document.querySelector('#state').textContent"))
 assert not b.exceptions
finally:proc.terminate()





