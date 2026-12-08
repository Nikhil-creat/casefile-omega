"""Regenerate icons and social share images (needs Pillow)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WEB = Path(__file__).resolve().parents[1] / "web"
SERIF = str(WEB / "fonts" / "instrument-serif-latin-400-normal.woff")
GOLD, CYAN, INK = (216, 181, 108), (111, 227, 214), (7, 8, 12)


def mark(size: int) -> Image.Image:
    s = 512
    img = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s, s], 112, fill=(12, 14, 21))
    d.arc([160, 152, 352, 344], 125, 55, fill=GOLD, width=40)
    for a, b in ([(144, 376), (216, 376)], [(216, 376), (200, 328)], [(296, 376), (368, 376)], [(296, 376), (312, 328)]):
        d.line([a, b], fill=GOLD, width=40)
    d.ellipse([228, 220, 284, 276], fill=CYAN)
    return img.resize((size, size), Image.LANCZOS)


def share(name: str, headline: str, sub: str) -> None:
    img = Image.new("RGB", (1200, 630), INK)
    d = ImageDraw.Draw(img)
    for x in range(0, 1200, 60):
        d.line([(x, 0), (x, 630)], fill=(18, 20, 28))
    for y in range(0, 630, 60):
        d.line([(0, y), (1200, y)], fill=(18, 20, 28))
    for r in range(80, 421, 68):
        d.ellipse([1080 - r, 90 - r, 1080 + r, 90 + r], outline=(66, 56, 36), width=2)
    img.paste(mark(96), (80, 72), mark(96))
    d.text((200, 92), "Casefile Omega", font=ImageFont.truetype(SERIF, 46), fill=(233, 230, 223))
    d.text((80, 270), headline, font=ImageFont.truetype(SERIF, 82), fill=GOLD)
    d.text((82, 400), sub, font=ImageFont.truetype(SERIF, 36), fill=(180, 182, 195))
    d.line([(80, 520), (420, 520)], fill=CYAN, width=3)
    d.text((80, 540), "Built by Nikhil Chary Sriramoju", font=ImageFont.truetype(SERIF, 30), fill=CYAN)
    img.save(WEB / "assets" / "og" / f"{name}.png", optimize=True)


def main() -> None:
    (WEB / "assets" / "og").mkdir(exist_ok=True)
    mark(180).save(WEB / "assets" / "apple-touch-icon.png")
    mark(64).save(WEB / "assets" / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    share("home", "Evidence, then a signature.", "Auditable multi-agent auto claims adjudication")
    share("command-center", "Walk through any claim.", "Execution path, budget meter, Grad-CAM, what-if")
    share("architecture", "How a claim moves.", "Agents, rules engine, data stores and tracing")
    share("ship-gates", "Seven gates before shipping.", "Replay, ceilings, signed approval, privacy")
    share("about", "Nikhil Chary Sriramoju", "CSE student: data analytics and applied AI")


if __name__ == "__main__":
    main()
