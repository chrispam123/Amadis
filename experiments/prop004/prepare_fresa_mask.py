from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import imageio_ffmpeg
# Resolve local experiment data from the repository root, regardless of the working directory.
root = Path(__file__).resolve().parents[2]
video=root/'prop004'/'inputs'/'fresa'/'fresa.mp4'
mask_path=root/'prop004'/'inputs'/'fresa'/'mark_mask.png'
w,h=1280,720
mask=Image.new('L',(w,h),0)
d=ImageDraw.Draw(mask)
# Fixed union rectangle, manually sized to include observed watermark size/position changes.
d.rectangle((1110,550,1210,650),fill=255)
mask.save(mask_path)
reader=imageio_ffmpeg.read_frames(str(video),pix_fmt='rgb24')
meta=next(reader)
w,h=meta['size']
sample_ids={0,24,48,60,72,96,120,132,144,168,192,216,239}
frames=[];i=0
for raw in reader:
    if i in sample_ids:
        frames.append((i,np.frombuffer(raw,np.uint8).reshape(h,w,3).copy()))
    i+=1
reader.close()
# Zoomed preview with the proposed mask highlighted in red.
crop=(int(w*.78),int(h*.62),w,int(h*.94))
tilew,tileh=360,270
cols=3;rows=(len(frames)+cols-1)//cols
sheet=Image.new('RGB',(tilew*cols,(tileh+24)*rows),'white');dr=ImageDraw.Draw(sheet)
for j,(idx,frame) in enumerate(frames):
    x=(j%cols)*tilew;y=(j//cols)*(tileh+24)
    dr.text((x+4,y+3),f'frame {idx}',fill='black')
    im=Image.fromarray(frame).crop(crop).resize((tilew,tileh),Image.Resampling.NEAREST).convert('RGBA')
    overlay=Image.new('RGBA',(w,h),(0,0,0,0));od=ImageDraw.Draw(overlay)
    od.rectangle((1110,550,1210,650),fill=(255,0,0,70),outline=(255,0,0,255),width=3)
    overlay=overlay.crop(crop).resize((tilew,tileh),Image.Resampling.NEAREST)
    im=Image.alpha_composite(im,overlay)
    sheet.paste(im.convert('RGB'),(x,y+24))
out=root/'prop004'/'outputs'/'fresa'/'mask_coverage_preview.png'
sheet.save(out)
print(f'Mask: {mask_path} ({mask.size[0]}x{mask.size[1]})')
print(f'Preview: {out}; sampled {len(frames)} frames from {i} total')
