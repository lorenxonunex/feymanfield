from pathlib import Path
import subprocess, json, hashlib, os
import numpy as np
import cv2
import onnxruntime as ort
import sys
root=Path(__file__).resolve().parents[2]/"models/faymanlive"
if subprocess.check_output(["lsblk","-dn","-o","ROTA",subprocess.check_output(["findmnt","-n","-T",str(root),"-o","SOURCE"],text=True).strip()],text=True).strip()!="1":
    raise RuntimeError("Solo HDD")
repo="onnx-community/depth-anything-v2-small"
url="https://huggingface.co/"
info=json.loads(subprocess.check_output(["curl","-fsSL",url+"api/models/"+repo+"?blobs=true"]))
name="onnx/model.onnx"
sha=next(x["lfs"]["sha256"] for x in info["siblings"] if x["rfilename"]==name)
model=root/"depth-small.onnx"
if not model.exists():
    temp=model.with_suffix(".part")
    subprocess.run(["curl","-fsSL","--retry","3",url+repo+"/resolve/"+info["sha"]+"/"+name,"-o",str(temp)],check=True)
    assert hashlib.sha256(temp.read_bytes()).hexdigest()==sha
    temp.rename(model)
assert hashlib.sha256(model.read_bytes()).hexdigest()==sha
options=ort.SessionOptions()
options.intra_op_num_threads=4
session=ort.InferenceSession(str(model),options,providers=["CPUExecutionProvider"])
frame=cv2.imread(sys.argv[1])
im=cv2.resize(frame,(518,644),interpolation=cv2.INTER_AREA)[:,:,::-1]/255.
x=((im-[.485,.456,.406])/[.229,.224,.225]).transpose(2,0,1)[None].astype("float32")
depth=session.run(None,{session.get_inputs()[0].name:x})[0].squeeze()
depth=cv2.GaussianBlur(cv2.resize(depth,(193,241)),(7,7),1.5)
depth=(depth-depth.min())/(depth.max()-depth.min())
print(depth.min(),depth.max(),depth[115,102],depth[80,70],depth[175,100],depth[30,3])
Path(sys.argv[2]).write_bytes((depth*255).round().astype("uint8").tobytes())
