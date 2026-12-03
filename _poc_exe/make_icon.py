"""生成 MoAn.exe 图标：墨绿底 + 米白'墨'字，多尺寸 ICO。"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent / "moan.ico"
SIZES = [16, 24, 32, 48, 64, 128, 256]
BG = (46, 84, 68)      # rgb(46,84,68) 墨绿
FG = (245, 242, 235)   # rgb(245,242,235) 米白

def font_for(size: int):
    # 优先系统中文字体
    for name in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc"):
        if Path(name).exists():
            try:
                return ImageFont.truetype(name, int(size * 0.62))
            except Exception:
                pass
    return ImageFont.load_default()

imgs = []
for s in SIZES:
    # 用 4x 超采样画，再缩到目标尺寸，边缘更干净
    scale = 4
    im = Image.new("RGBA", (s * scale, s * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = int(s * 0.18 * scale)
    d.rounded_rectangle([0, 0, s * scale - 1, s * scale - 1], radius=r, fill=BG)
    f = font_for(s * scale)
    text = "墨"
    box = d.textbbox((0, 0), text, font=f)
    tw, th = box[2] - box[0], box[3] - box[1]
    d.text(((s * scale - tw) / 2 - box[0], (s * scale - th) / 2 - box[1] - s * scale * 0.02),
           text, font=f, fill=FG)
    im = im.resize((s, s), Image.Resampling.LANCZOS)
    imgs.append(im)

# ICO 保存：必须用 256x256 那张作为主图，sizes 列全部尺寸
imgs[-1].save(OUT, format="ICO", sizes=[(s, s) for s in SIZES])
# 同时导出 png 供预览
imgs[-1].save(Path(__file__).parent / "moan_preview.png")
print(f"saved {OUT} ({OUT.stat().st_size} bytes)")
