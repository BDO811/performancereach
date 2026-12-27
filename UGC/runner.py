#!/usr/bin/env python3
# UGC render runner - posts a ComfyUI workflow to the local ComfyUI and saves the final mp4.
# Usage: python3 runner.py ugc_workflow.json firstframe.png --seconds 10 --aspect 9:16
import argparse, json, mimetypes, os, sys, time, urllib.request, urllib.parse, uuid

COMFY = os.environ.get("UGC_COMFY", "http://127.0.0.1:8188")
OUT_DIR = os.environ.get("UGC_OUTPUT", os.path.expanduser("~/ComfyUI/output"))

def post(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else b""
    req = urllib.request.Request(COMFY + path, data=data, headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())

def get(path):
    req = urllib.request.Request(COMFY + path)
    return json.loads(urllib.request.urlopen(req, timeout=60).read())

def upload_image(path):
    boundary = uuid.uuid4().hex
    fname = os.path.basename(path)
    mime = mimetypes.guess_type(fname)[0] or "image/png"
    data = open(path, "rb").read()
    head = ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n" % (boundary, fname, mime)).encode() + data + ("\r\n--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(COMFY + "/upload/image", data=head, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    return json.loads(urllib.request.urlopen(req, timeout=120).read())

def patch(wf, image, text, frames, width, height, prefix, seed):
    texts = []
    for nid in sorted(wf.keys(), key=lambda x: int(x) if x.isdigit() else 0):
        node = wf[nid]
        ct = node.get("class_type")
        ins = node.get("inputs", {})
        if ct == "LoadImage":
            ins["image"] = image
        elif ct == "Wan22ImageToVideoLatent":
            ins["width"] = width; ins["height"] = height; ins["num_frames"] = frames
        elif ct == "CLIPTextEncode":
            texts.append((nid, ins))
        elif ct == "KSampler":
            ins["seed"] = seed; ins["steps"] = 20
        elif ct == "SaveVideo":
            ins["filename_prefix"] = prefix
    if texts:
        texts[0][1]["text"] = text
    return wf

def wait(pid, timeout=3600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        h = get("/history/" + pid)
        if h:
            return h
        time.sleep(10)
    raise SystemExit("timeout waiting for render")

def find_output(pid, prefix):
    h = get("/history/" + pid)
    if not h:
        return None
    entry = h[0] if isinstance(h, list) else list(h.values())[-1]
    outputs = entry.get("outputs", {}) or entry.get("output", {}) or {}
    for nid, out in outputs.items():
        for vid in out.get("videos", []) or out.get("files", []) or []:
            return os.path.join(OUT_DIR, vid.get("subfolder", ""), vid.get("filename", ""))
    return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workflow"); ap.add_argument("image")
    ap.add_argument("--seconds", type=int, default=10)
    ap.add_argument("--aspect", default="9:16", choices=["9:16","16:9"])
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--out", default=".")
    args = ap.parse_args()
    wf = json.load(open(args.workflow))
    aspect916 = args.aspect == "9:16"
    frames = args.seconds * 24 + 1
    width, height = (704, 1280) if aspect916 else (1280, 704)
    prefix = "ugc_local"
    for nid in sorted(wf.keys(), key=lambda x: int(x) if x.isdigit() else 0):
        node = wf[nid]
        if node.get("class_type") == "SaveVideo":
            prefix = node["inputs"].get("filename_prefix", prefix)
    text = None
    for nid in sorted(wf.keys(), key=lambda x: int(x) if x.isdigit() else 0):
        node = wf[nid]
        if node.get("class_type") == "CLIPTextEncode":
            text = node["inputs"].get("text", text)
    up = upload_image(args.image)
    print("uploaded:", up.get("name"))
    patched = patch(wf, up.get("name", args.image), text or "", frames, width, height, prefix, args.seed or 123456789012345)
    res = post("/prompt", {"prompt": patched})
    pid = res.get("prompt_id")
    print("queued:", pid)
    wait(pid)
    out = find_output(pid, prefix)
    if not out:
        print("no output found in history; check", OUT_DIR)
        sys.exit(1)
    dest = os.path.join(args.out, os.path.basename(out))
    import shutil; shutil.copy(out, dest)
    print("saved:", dest)

if __name__ == "__main__":
    main()
