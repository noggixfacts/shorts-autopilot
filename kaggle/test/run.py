# Noggix Facts: free-GPU video test on Kaggle. Animates one real planned frame with two open video models
# (LTX-Video and Wan 2.2 TI2V-5B, image-to-video), times them, and saves the clips + results.json to
# /kaggle/working for the GitHub workflow to collect. No keys are used or needed here.
import json, os, subprocess, sys, time, traceback, urllib.request

OUT = "/kaggle/working"
RES = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}


def save():
    with open(f"{OUT}/results.json", "w") as f:
        json.dump(RES, f, indent=1)


def sh(cmd):
    print("+", cmd, flush=True)
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)


RES["gpu"] = sh("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader").stdout.strip()
RES["ram_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
save()
r = sh(f"{sys.executable} -m pip install -q -U diffusers transformers accelerate sentencepiece imageio imageio-ffmpeg ftfy")
RES["pip"] = (r.stdout + r.stderr)[-600:]
save()

import torch  # noqa: E402
from PIL import Image  # noqa: E402
from diffusers.utils import export_to_video  # noqa: E402

IMG = "https://raw.githubusercontent.com/noggixfacts/shorts-autopilot/media/20261217-plan-c886a747b27c84.png"
urllib.request.urlretrieve(IMG, "/tmp/frame.png")
frame = Image.open("/tmp/frame.png").convert("RGB")
PROMPT = ("3D animated film style, cinematic moody lighting, deep teal sea and warm amber lamplight. A young woman "
          "with wavy copper-red hair in a yellow raincoat stands on wet black rocks at night, looking out at a sea "
          "glowing with blue light; her hair and coat move in the wind, the glowing water ripples and shimmers. "
          "She is the only person in the shot. The camera slowly pushes in. Smooth and cinematic, no text.")
NEG = "text, watermark, extra people, crowd, deformed, blurry, static, low quality"
DT = torch.float16


def test_ltx():
    from diffusers import LTXImageToVideoPipeline
    t0 = time.time()
    pipe = LTXImageToVideoPipeline.from_pretrained("Lightricks/LTX-Video", torch_dtype=DT)
    pipe.enable_model_cpu_offload()
    pipe.vae.enable_tiling()
    RES["ltx_load_s"] = round(time.time() - t0)
    save()
    img = frame.resize((512, 896))
    t0 = time.time()
    video = pipe(image=img, prompt=PROMPT, negative_prompt=NEG, width=512, height=896, num_frames=97,
                 num_inference_steps=30, generator=torch.Generator("cpu").manual_seed(7)).frames[0]
    RES["ltx_gen_s"] = round(time.time() - t0)
    export_to_video(video, f"{OUT}/ltx.mp4", fps=24)
    del pipe
    torch.cuda.empty_cache()


def test_wan():
    from diffusers import AutoencoderKLWan, WanImageToVideoPipeline
    t0 = time.time()
    mid = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
    vae = AutoencoderKLWan.from_pretrained(mid, subfolder="vae", torch_dtype=torch.float32)
    pipe = WanImageToVideoPipeline.from_pretrained(mid, vae=vae, torch_dtype=DT)
    pipe.enable_model_cpu_offload()
    RES["wan_load_s"] = round(time.time() - t0)
    save()
    img = frame.resize((480, 832))
    t0 = time.time()
    video = pipe(image=img, prompt=PROMPT, negative_prompt=NEG, width=480, height=832, num_frames=49,
                 num_inference_steps=25, guidance_scale=5.0,
                 generator=torch.Generator("cpu").manual_seed(7)).frames[0]
    RES["wan_gen_s"] = round(time.time() - t0)
    export_to_video(video, f"{OUT}/wan.mp4", fps=16)
    del pipe
    torch.cuda.empty_cache()


for name, fn in (("ltx", test_ltx), ("wan", test_wan)):
    try:
        fn()
        RES[f"{name}_ok"] = True
    except Exception as e:  # noqa: BLE001
        RES[f"{name}_ok"] = False
        RES[f"{name}_error"] = (repr(e) + "\n" + traceback.format_exc())[-1500:]
    save()
RES["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
save()
print(json.dumps(RES, indent=1))
