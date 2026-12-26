"""Descarga verificada de los pesos principales de MuseTalk en el HDD de FeymanField."""
from pathlib import Path
import hashlib, json, os, subprocess
from concurrent.futures import ThreadPoolExecutor

app = Path(__file__).resolve().parents[2]
root = app / "models/faymanlive"
def verify_disk(path):
    stat = path.stat()
    dev = Path(f"/sys/dev/block/{os.major(stat.st_dev)}:{os.minor(stat.st_dev)}").resolve()
    if (dev/"partition").exists():
        dev = dev.parent
    if (dev/"queue/rotational").read_text().strip() != "1":
        raise RuntimeError(f"Se requiere un HDD para {path}")

verify_disk(root.parent)
root.mkdir(exist_ok=True)
verify_disk(root)
os.environ["TMPDIR"] = str(root)
curl = ["curl","-fsSL","--retry","4","--connect-timeout","20","--speed-limit","1024","--speed-time","60"]
def fetch(spec):
    repo,folder,names = spec
    info=json.loads(subprocess.check_output(curl+["https://huggingface.co/api/models/"+repo+"?blobs=true"]))
    for name in names:
        entry=next(f for f in info["siblings"] if f["rfilename"]==name)
        file=root/folder/name
        file.parent.mkdir(exist_ok=True,parents=True)
        verify_disk(file.parent)
        part=file.with_suffix(file.suffix+".part")
        if part.is_symlink() or file.is_symlink():
            raise RuntimeError("Ruta enlazada")
        if not file.exists():
            print("Descargando",name,entry["size"],flush=True)
            subprocess.run(curl+["-C","-","-o",str(part),f"https://huggingface.co/{repo}/resolve/{info['sha']}/{name}"],check=True)
        src=file if file.exists() else part
        size=src.stat().st_size
        if "lfs" in entry:
            h=hashlib.sha256()
            expected=entry["lfs"]["sha256"]
        else:
            h=hashlib.sha1(f"blob {size}\0".encode())
            expected=entry["blobId"]
        with src.open("rb") as fp:
            for block in iter(lambda:fp.read(4194304),b""):
                h.update(block)
        if size!=entry["size"] or h.hexdigest()!=expected:
            raise RuntimeError(f"Integridad incorrecta {src}")
        if src==part:
            part.rename(file)
        print("Verificado",file.relative_to(root),flush=True)
with ThreadPoolExecutor(3) as pool:
    list(pool.map(fetch,[
        ("TMElyralab/MuseTalk","",["musetalkV15/musetalk.json","musetalkV15/unet.pth"]),
        ("stabilityai/sd-vae-ft-mse","sd-vae",["config.json","diffusion_pytorch_model.bin"]),
        ("openai/whisper-tiny","whisper",["config.json","preprocessor_config.json","pytorch_model.bin"])
    ]))
