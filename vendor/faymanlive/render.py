"""MuseTalk 1.5 for a single frontal portrait and short reply."""
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2] / "models/faymanlive"
os.environ.update(HF_HUB_OFFLINE="1", HF_HOME=str(root/"cache"), TORCH_HOME=str(root/"cache"),
                  XDG_CACHE_HOME=str(root/"cache"), TMPDIR=str(root), OPENCV_IO_MAX_IMAGE_PIXELS="16777216")
import cv2
import numpy as np
import imageio_ffmpeg

ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

def portrait(path):
    frame = cv2.imread(str(path))
    if frame is None:
        raise ValueError("Selecciona una foto JPG o PNG.")
    h,w = frame.shape[:2]
    scale = min(1, 960/max(h,w))
    w,h = int(w*scale)//2*2,int(h*scale)//2*2
    frame = cv2.resize(frame,(w,h),interpolation=cv2.INTER_AREA)
    finder = cv2.CascadeClassifier(cv2.data.haarcascades+"haarcascade_frontalface_default.xml")
    faces = finder.detectMultiScale(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),1.1,5,minSize=(80,80))
    if len(faces)!=1:
        raise ValueError("Usa una foto bien iluminada con un solo rostro frontal y grande.")
    x,y,a,b = map(int,faces[0])
    return frame,(x,y,x+a,min(h,y+int(1.12*b)))

def samples(path):
    # Read only the uploaded audio, never a URL or playlist.
    data=subprocess.check_output([ffmpeg,"-v","error","-protocol_whitelist","pipe","-f","wav","-i","pipe:0",
        "-t","30.1","-ar","16000","-ac","1","-f","f32le","pipe:1"],input=path.read_bytes(),timeout=20)
    wave=np.frombuffer(data,dtype="<f4").copy()
    if not 3200<=len(wave)<=480000:
        raise ValueError("El audio debe durar entre 0.2 y 30 segundos. Pide respuestas más cortas.")
    return wave

def render(frame,box,wave,out,device):
    import torch
    from diffusers import AutoencoderKL, UNet2DConditionModel
    from transformers import WhisperModel, WhisperFeatureExtractor
    torch.set_num_threads(min(6,os.cpu_count() or 1))
    dtype=torch.float32 if device=="cpu" else torch.float16
    if device!="cpu" and torch.cuda.mem_get_info()[0]<4*1024**3:
        raise ValueError("Se necesitan 4 GB libres en la GPU. Espera a que termine el trabajo actual.")
    def load(model,file):
        model.load_state_dict(torch.load(root/file,map_location="cpu",weights_only=True))
        return model.eval().to(device=device,dtype=dtype)
    x,y,r,b=box
    crop=cv2.resize(frame[y:b,x:r],(256,256))
    with torch.inference_mode():
        feature=WhisperFeatureExtractor.from_pretrained(root/"whisper",local_files_only=True)
        speech=WhisperModel.from_pretrained(root/"whisper",local_files_only=True).encoder.eval()
        mel=feature(wave,sampling_rate=16000,return_tensors="pt").input_features
        states=speech(mel,output_hidden_states=True).hidden_states
        features=torch.stack(states,dim=2)[:,:len(wave)//320]
        del speech,states
        features=torch.nn.functional.pad(features,(0,0,0,0,4,12))
        count=(len(wave)+639)//640
        context=torch.cat([features[:,2*i:2*i+10].flatten(1,2) for i in range(count)])
        phase=torch.arange(context.size(1))[:,None]*torch.exp(-np.log(10000.)*torch.arange(0,384,2)/384)
        context[:,:,0::2]+=phase.sin()
        context[:,:,1::2]+=phase.cos()
        vae=AutoencoderKL.from_pretrained(root/"sd-vae", local_files_only=True, use_safetensors=False, torch_dtype=dtype).eval().to(device)
        net=load(UNet2DConditionModel.from_config(json.loads((root/"musetalkV15/musetalk.json").read_text())),"musetalkV15/unet.pth")
        rgb=torch.from_numpy(crop[:,:,::-1].copy()).permute(2,0,1).to(device,dtype)/127.5-1
        pair=torch.stack([rgb,rgb])
        pair[0,:,128:]=-1
        latent=vae.encode(pair).latent_dist.mode().reshape(1,8,32,32)*vae.config.scaling_factor
        alpha=np.zeros((256,256),np.float32)
        cv2.ellipse(alpha,(128,173),(72,44),0,0,360,1,-1)
        alpha=cv2.resize(cv2.GaussianBlur(alpha,(0,0),9),(r-x,b-y))[:,:,None]
        original=frame[y:b,x:r].astype(np.float32)
        h,w=frame.shape[:2]
        cmd=[ffmpeg,"-loglevel","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{w}x{h}","-r","25","-i","pipe:0",
             "-f","f32le","-ar","16000","-ac","1","-i",str(out.with_suffix(".raw")),"-c:v","libx264","-preset","veryfast",
             "-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",str(out)]
        wave.tofile(out.with_suffix(".raw"))
        batch=2 if device!="cpu" else 1
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as process:
            for group in context.split(batch):
                prediction=net(latent.expand(len(group),-1,-1,-1),0,encoder_hidden_states=group.to(device,dtype)).sample
                pixels=vae.decode(prediction/vae.config.scaling_factor).sample
                images=((pixels/2+0.5).clamp(0,1)*255).permute(0,2,3,1).byte().cpu().numpy()
                for image in images:
                    generated=cv2.resize(image[:,:,::-1],(r-x,b-y))
                    frame[y:b,x:r]=original*(1-alpha)+generated*alpha
                    process.stdin.write(frame.tobytes())
        if process.returncode:
            raise RuntimeError("ffmpeg")

if __name__=="__main__":
    folder=Path(sys.argv[1])
    try:
        image,box=portrait(folder/"face")
        if sys.argv[2]!="check":
            render(image,box,samples(folder/"audio.wav"),folder/"result.mp4",sys.argv[2])
    except ValueError as exc:
        print(str(exc)[:180],file=sys.stderr)
        sys.exit(2)
