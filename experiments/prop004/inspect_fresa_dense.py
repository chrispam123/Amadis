from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import imageio_ffmpeg
# Resolve local experiment data from the repository root, regardless of the working directory.
root = Path(__file__).resolve().parents[2]
video = root / 'fresa.mp4'
reader = imageio_ffmpeg.read_frames(str(video), pix_fmt='rgb24')
meta = next(reader)
w, h = meta['size']
selected=[]
i=0
for raw in reader:
    if i % 12 == 0:
        selected.append((i, np.frombuffer(raw, np.uint8).reshape(h,w,3).copy()))
    i += 1
reader.close()
crop=(int(w*.78),int(h*.62),int(w*.995),int(h*.92))
cw,ch=360,270
sheet=Image.new('RGB',(cw*3,(ch+24)*((len(selected)+2)//3)),'white')
d=ImageDraw.Draw(sheet)
for j,(idx,frame) in enumerate(selected):
    x=(j%3)*cw;y=(j//3)*(ch+24)
    d.text((x+4,y+3),f'frame {idx}',fill='black')
    im=Image.fromarray(frame).crop(crop).resize((cw,ch),Image.Resampling.NEAREST)
    sheet.paste(im,(x,y+24))
out=root/'prop004'/'outputs'/'fresa_watermark_samples.png'
sheet.save(out)
print(f'{w}x{h}, fps={meta.get("fps")}, frames={i}, samples={len(selected)}')
print(out)
