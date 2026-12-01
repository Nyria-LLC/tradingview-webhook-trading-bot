"""Renders docs/demo/demo.gif from a live dry-run of the bot.

Run from the repo root after `python -m pip install . pillow`:

    python docs/demo/render_demo.py

It starts the bot on 127.0.0.1:8000 with DRY_RUN=true and a throwaway secret,
posts docs/demo/alert.json to it, and draws the typed commands plus the
bot's real reply as terminal frames.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
ALERT = ROOT / "docs" / "demo" / "alert.json"
OUT = ROOT / "docs" / "demo" / "demo.gif"
PORT = 8000
W, H, PAD, FPS = 1200, 675, 36, 20
BG, FG, PROMPT, KEY, STR = "#1e1e2e", "#cdd6f4", "#a6e3a1", "#89b4fa", "#f9e2af"
FONT_NAMES = ["DejaVuSansMono.ttf", "Menlo.ttc", "consola.ttf", "LiberationMono-Regular.ttf"]


def load_font(size):
    for name in FONT_NAMES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    raise SystemExit("no monospaced font found; set FONT_NAMES")


def live_reply():
    env = dict(os.environ, WEBHOOK_SECRET="demo-secret-local-dry-run", DRY_RUN="true")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "tvbot.app:create_app", "--factory",
         "--host", "127.0.0.1", "--port", str(PORT)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/webhook", data=ALERT.read_bytes(),
            headers={"Content-Type": "application/json"},
        )
        for _ in range(40):
            try:
                with urllib.request.urlopen(req, timeout=2) as resp:
                    return json.dumps(json.load(resp), indent=4)
            except OSError:
                time.sleep(0.25)
        raise SystemExit("bot did not answer")
    finally:
        server.terminate()


def main():
    font = load_font(24)
    line_h = 34
    alert_text = ALERT.read_text().rstrip("\n")
    reply = live_reply()
    cmd1 = "cat docs/demo/alert.json"
    cmd2 = "curl -s localhost:8000/webhook -d @docs/demo/alert.json | python -m json.tool"
    frames = []

    def color_for(line):
        s = line.strip()
        return STR if s.endswith(("true", "false")) or s[:1] in "0123456789" else FG

    def draw(lines, cursor=True):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        y = PAD
        for text, kind in lines:
            if kind == "cmd":
                d.text((PAD, y), "$ ", font=font, fill=PROMPT)
                d.text((PAD + font.getlength("$ "), y), text, font=font, fill=FG)
            else:
                indent = len(text) - len(text.lstrip())
                body = text.lstrip()
                x = PAD + font.getlength(" " * indent)
                if body.startswith('"') and '": ' in body:
                    k, v = body.split('": ', 1)
                    d.text((x, y), k + '"', font=font, fill=KEY)
                    d.text((x + font.getlength(k + '"'), y), ":", font=font, fill=FG)
                    d.text((x + font.getlength(k + '": '), y), v, font=font, fill=STR if v.startswith('"') else FG)
                else:
                    d.text((x, y), body, font=font, fill=FG)
            y += line_h
        if cursor:
            last_text, last_kind = lines[-1] if lines else ("", "cmd")
            cx = PAD + font.getlength(("$ " if last_kind == "cmd" else "") + last_text)
            cy = y - line_h
            d.rectangle([cx + 2, cy + 2, cx + 14, cy + 28], fill=FG)
        frames.append(img.convert("P", palette=Image.ADAPTIVE, colors=32))

    def hold(lines, seconds, cursor=True):
        for _ in range(int(seconds * FPS)):
            draw(lines, cursor)

    def type_cmd(prior, cmd):
        for i in range(0, len(cmd) + 1, 2):
            draw(prior + [(cmd[:i], "cmd")])

    hold([("", "cmd")], 0.8)
    type_cmd([], cmd1)
    hold([(cmd1, "cmd")], 0.4)
    scene1 = [(cmd1, "cmd")] + [(ln, "out") for ln in alert_text.splitlines()]
    hold(scene1, 3.0)
    hold([("", "cmd")], 0.4)
    type_cmd([], cmd2)
    hold([(cmd2, "cmd")], 0.7)
    scene2 = [(cmd2, "cmd")] + [(ln, "out") for ln in reply.splitlines()]
    hold(scene2, 5.5)

    frames[0].save(OUT, save_all=True, append_images=frames[1:], duration=int(1000 / FPS),
                   loop=0, optimize=True, disposal=1)
    print(OUT, OUT.stat().st_size, "bytes", len(frames) / FPS, "s")


if __name__ == "__main__":
    main()
