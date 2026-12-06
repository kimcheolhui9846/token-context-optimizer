"""Make an offline casebook from the verified replay. Full-resolution images remain local."""

import argparse
import html
import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

NAMES = ("original", "overview", "region")
COLORS = {"gold": "#ff44b4", "component": "#04b6ba"}
LABELS = {"full": "전체", "partial": "일부", "none": "없음", None: "미측정"}


def esc(value):
    return html.escape(str(value), quote=True)


def draw_boxes(im, row, view):
    bounds = view["region"]
    sx, sy = im.width / bounds["width"], im.height / bounds["height"]
    draw = ImageDraw.Draw(im)
    boxes = [(c["rect"], COLORS["component"]) for c in row["components"]]
    boxes.append((row["evidence"], COLORS["gold"]))
    for (x, y, w, h), color in boxes:
        # Draw unclamped edges: rectangles outside the window must not manufacture a border.
        draw.rectangle(
            (
                (x - bounds["left"]) * sx,
                (y - bounds["top"]) * sy,
                (x + w - bounds["left"]) * sx,
                (y + h - bounds["top"]) * sy,
            ),
            outline=color,
            width=max(2, round(im.width / 250)),
        )


def export(plan, replay, scored, out):
    out.mkdir(parents=True, exist_ok=False)
    (out / "images").mkdir()
    (out / "thumbs").mkdir()
    views = {
        r["id"]: r["views"]
        for r in (
            json.loads(line)
            for line in (replay / "views.jsonl").read_bytes().splitlines()
        )
    }
    chunks = []
    summaries = {}
    for row in plan["rows"]:
        key = row["id"]
        s = scored[key]
        panels = []
        small = []
        for name in NAMES:
            view = views[key][name]
            if view["status"] != "ok":
                panels.append(
                    "<figure><figcaption>"
                    + esc(name)
                    + " · "
                    + esc(view.get("code", "error"))
                    + "</figcaption></figure>"
                )
                missing = Image.new("RGB", (320, 160), "#f0f3f4")
                ImageDraw.Draw(missing).text(
                    (12, 65),
                    view.get("code", "error"),
                    fill="#334955",
                    font=ImageFont.load_default(size=18),
                )
                small.append(missing)
                continue
            source = (replay / view["file"]).resolve()
            if replay.resolve() not in source.parents:
                raise ValueError("Invalid asset path")
            raw = out / "images" / source.name
            shutil.copyfile(source, raw)
            with Image.open(raw) as opened:
                img = opened.convert("RGB")
            img.thumbnail((720, 400), Image.Resampling.LANCZOS)
            draw_boxes(img, row, view)
            thumb = "thumbs/" + key + "-" + name + ".jpg"
            img.save(out / thumb, quality=89)
            small.append(ImageOps.pad(img, (320, 160), color="#f0f3f4"))
            panels.append(
                f'<figure><a href="images/{esc(raw.name)}"><img src="{thumb}" alt="{key} {name}"></a>'
                f"<figcaption>{name} · {view['width']} × {view['height']} · {view['kind']}</figcaption></figure>"
            )
        score_line = " · ".join(
            esc(k) + " " + LABELS[v] for k, v in s["componentRegion"].items()
        )
        window = "기록 좌표" if row["region"] else "전체 원본 참조"
        chunks.append(
            f'<section id="{key}"><h2>{key} <small>{esc(row["domain"])} · {esc(row["condition"])}'
            f' · 짝 <a href="#{row["pairedWith"]}">{row["pairedWith"]}</a></small></h2>'
            f"<p>{esc(row['prompt'])} <b>{esc(row['answers'][0])}</b></p>"
            f'<div class="views">{"".join(panels)}</div>'
            f"<p>{window} · 정답 위치 {LABELS[s['goldRegion']]} · {score_line}</p></section>"
        )
        summaries[key] = small
    for group in ("F", "C"):
        for page in range(3):
            sheet = Image.new("RGB", (984, 1154), "white")
            draw = ImageDraw.Draw(sheet)
            font = ImageFont.load_default(size=17)
            for i in range(6):
                key = f"{group}{page * 6 + i + 1:02}"
                y = 8 + 190 * i
                classes = scored[key]
                draw.text(
                    (8, y),
                    f"{key}   Original  |  Overview  |  Caller region    Gold: {classes['goldRegion'] or 'unmeasured'}",
                    font=font,
                    fill="#22333e",
                )
                for j, img in enumerate(summaries[key]):
                    sheet.paste(img, (8 + 324 * j, y + 24))
            sheet.save(out / f"{group}-{page + 1}.jpg", quality=90)
    style = "body{font:16px/1.5 system-ui,sans-serif;max-width:1320px;margin:2em auto;padding:0 1em;color:#192c36} section{border-top:1px solid #ccd5d9;margin-top:2em} .views{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px} figure{margin:0} img{display:block;max-width:100%;height:180px;object-fit:contain} small,figcaption{font-weight:normal;color:#49616b} a{color:#03606c}"
    nav = " ".join(f'<a href="#{k}">{k}</a>' for k in sorted(views))
    body = (
        "<h1>오답 18건과 정답 대조군 18건</h1><p>F는 과거 오답, C는 대응 정답입니다. "
        "분홍색은 기존 정답 근거 영역, 청록색은 이번에 표시한 구성 요소입니다. "
        "이미지를 누르면 표시선을 넣지 않은 실제 출력이 원래 크기로 열립니다. "
        "전체·일부·없음은 좌표상 포함 여부입니다.</p>"
    )
    (out / "index.html").write_text(
        '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><title>B6 사례집</title><style>'
        + style
        + "</style><main>"
        + body
        + "<nav>"
        + nav
        + "</nav>"
        + "".join(chunks)
        + "</main></html>",
        encoding="utf8",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "replay", "scored", "out"):
        ap.add_argument(name, type=Path)
    args = ap.parse_args()
    export(
        json.loads(args.plan.read_bytes()),
        args.replay,
        {r["id"]: r for r in json.loads(args.scored.read_bytes())},
        args.out,
    )
