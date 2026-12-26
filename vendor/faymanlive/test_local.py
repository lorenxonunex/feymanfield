"""Offline test of the model pipeline with synthetic pixels and a short tone."""
from pathlib import Path
import tempfile
import wave
import json
import sys
import subprocess
import numpy as np
from render import root, render, samples, ffmpeg, cv2, portrait

with tempfile.TemporaryDirectory(dir=root) as temp:
    folder=Path(temp)
    path=folder/"tone.wav"
    with wave.open(str(path),"wb") as fp:
        fp.setparams((1,2,16000,0,"NONE","not compressed"))
        fp.writeframes((np.sin(np.arange(3200)*2*np.pi*440/16000)*5000).astype("<i2").tobytes())
    data=samples(path)
    assert len(data)==3200
    pixels=np.full((352,352,3),128,dtype=np.uint8)
    cv2.imwrite(str(folder/"blank.png"),pixels)
    try:
        portrait(folder/"blank.png")
    except ValueError as exc:
        assert "rostro" in str(exc)
    else:
        raise AssertionError("Se aceptó una foto vacía")
    if "--prepare" in sys.argv:
        from transformers import WhisperModel,WhisperFeatureExtractor
        import torch
        torch.set_num_threads(4)
        with torch.inference_mode():
            features=WhisperFeatureExtractor.from_pretrained(root/"whisper",local_files_only=True)(data,sampling_rate=16000,return_tensors="pt").input_features
            encoded=WhisperModel.from_pretrained(root/"whisper",local_files_only=True).encoder(features,output_hidden_states=True)
            print(len(encoded.hidden_states),encoded.last_hidden_state.shape)
        sys.exit(0)
    out=folder/"test.mp4"
    render(pixels,(48,48,304,304),data,out,"cuda" if "--gpu" in sys.argv else "cpu")
    result=subprocess.check_output([ffmpeg,"-v","error","-i",str(out),"-map","0:a","-ar","16000","-f","f32le","-"])
    assert len(result)>=3200*4
    video=cv2.VideoCapture(str(out))
    assert video.get(cv2.CAP_PROP_FRAME_COUNT)==5 and video.read()[0]
    print("MP4 correcto: 5 fotogramas y pista de audio",out.stat().st_size)
    video.release()
