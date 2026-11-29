"""Retrospective component regions in clean source pixels, based on synthetic drawing primitives.

Text bounds use the source generator's textBox convention, not a glyph mask or OCR.
Several labels and units share a printed run; do not claim substring localization.
"""

import math
import re
import xml.etree.ElementTree as ET

MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def only(items):
    if len(items) != 1:
        raise ValueError(f"Expected one source primitive; found {len(items)}")
    return items[0]


def rect(node):
    a = node.attrib
    tag = node.tag.rsplit("}", 1)[-1]
    if tag == "text":
        size = float(a["font-size"])
        width = math.ceil(len(node.text) * size * 0.56)
        offset = {"start": 0, "end": 1, "middle": 0.5}[a.get("text-anchor", "start")]
        return [
            math.floor(float(a["x"]) - width * offset),
            math.floor(float(a["y"]) - size * 0.8),
            width,
            math.ceil(size * 1.05),
        ]
    if tag == "circle":
        r = float(a["r"])
        return [float(a["cx"]) - r, float(a["cy"]) - r, 2 * r, 2 * r]
    if tag == "line":
        x1, x2, y1, y2 = (float(a[k]) for k in ["x1", "x2", "y1", "y2"])
        half = float(a["stroke-width"]) / 2
        return [
            min(x1, x2) - half,
            min(y1, y2) - half,
            abs(x2 - x1) + 2 * half,
            abs(y2 - y1) + 2 * half,
        ]
    return [float(a[k]) for k in ["x", "y", "width", "height"]]


def union(boxes):
    x = min(v[0] for v in boxes)
    y = min(v[1] for v in boxes)
    return [
        x,
        y,
        max(v[0] + v[2] for v in boxes) - x,
        max(v[1] + v[3] for v in boxes) - y,
    ]


def annotate(svg, question):
    root = ET.fromstring(svg)
    texts = root.findall("{*}text")

    def exact(value):
        return only([n for n in texts if n.text == value])

    def contains(value):
        return only([n for n in texts if value.lower() in n.text.lower()])

    q = question["text"]
    answer = question["answers"][0]
    regions = {}
    if "bar" in q:
        bars = [
            n
            for n in root.findall("{*}rect")
            if n.get("fill") in {"#7a4f9a", "#3f8f6b"}
        ]
        if len(bars) != 12:
            raise ValueError("Expected twelve monthly bars")
        comparative = "tallest" in q
        month = answer if comparative else re.search(r"the (\w+) bar", q).group(1)
        bar = bars[MONTHS.index(month)]
        # Each template draws bar then numeric annotation in the same month group.
        nodes = list(root)
        number = nodes[nodes.index(bar) + 1]
        if not number.tag.endswith("}text") or not number.text.isdigit():
            raise ValueError("Expected adjacent bar value")
        regions = {
            "month_label": rect(exact(month)),
            "bar_value": rect(number),
            "target_bar": rect(bar),
        }
        if comparative:
            regions["all_bar_extents"] = union([rect(b) for b in bars])
    elif "peak marker" in q:
        peak = only([n for n in root.findall("{*}circle") if n.get("r") == "8"])
        regions = {
            "peak_value_label": rect(contains(answer)),
            "peak_marker": rect(peak),
        }
    elif "dashed line" in q:
        dashed = only([n for n in root.findall("{*}line") if n.get("stroke-dasharray")])
        regions = {"legend_name": rect(exact(answer)), "legend_dash": rect(dashed)}
    elif "line item" in q:
        item = exact(q.split('"')[1])
        number = only(
            [n for n in texts if n.text == answer and n.get("y") == item.get("y")]
        )
        header = only([n for n in texts if n.text in {"Amount", "Line total"}])
        regions = {
            "row_label": rect(item),
            "value": rect(number),
            "column_header": rect(header),
        }
    elif "total amount" in q:
        regions = {
            "field_label": rect(
                only([n for n in texts if n.text in {"Total", "Amount due"}])
            ),
            "value_with_currency": rect(exact(answer)),
        }
    elif (
        "invoice number" in q
        or "room is assigned" in q
        or "last sync" in q
        or "build number" in q
    ):
        regions = {"field_and_value_run": rect(contains(answer))}
    elif "notification badge" in q:
        badge = only([n for n in texts if n.text == answer and float(n.get("y")) < 100])
        disk = only(
            [
                n
                for n in root.findall("{*}circle")
                if n.get("r") == "14" and n.get("fill") in {"#dc2626", "#f59e0b"}
            ]
        )
        regions = {"badge_value": rect(badge), "badge_disk": rect(disk)}
    elif "card" in q:
        label = exact(q.split('"')[1])
        value = only(
            [
                n
                for n in texts
                if n.text == answer
                and n.get("x") == label.get("x")
                and abs(float(n.get("y")) - float(label.get("y"))) < 180
            ]
        )
        regions = {
            "card_label": rect(label),
            ("value_with_unit" if "%" in answer else "value"): rect(value),
        }
    elif "turned on or off" in q:
        label = exact(q.split("Is ")[1].split(" turned")[0])
        state = only(
            [
                n
                for n in texts
                if n.text == "Status: " + answer
                and n.get("x") == label.get("x")
                and abs(float(n.get("y")) - float(label.get("y"))) < 80
            ]
        )
        regions = {"setting_label": rect(label), "state_text": rect(state)}
    else:
        raise ValueError("No registered component mapping for question: " + q)
    return [{"role": k, "rect": v} for k, v in regions.items()]
