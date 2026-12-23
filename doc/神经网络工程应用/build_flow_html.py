from flow_atlas import html_atlas
from pathlib import Path
import numpy as np,json
from mouse_flow_demo import example
import os
os.chdir(Path(__file__).resolve().parent)
rng=np.random.default_rng(23)
_,_,p,_,_=example()
data=dict(frames=rng.integers(0,256,(2,34,34)).reshape(2,-1).tolist(),params=[w.flatten().tolist() for w in p])
Path("鼠标光流CNN交互图解.html").write_text(Path("flow_template.txt").read_text(encoding="utf-8-sig").replace("__ATLAS__",html_atlas()).replace("__DATA__",json.dumps(data,separators=(",",":"))),encoding="utf-8")

