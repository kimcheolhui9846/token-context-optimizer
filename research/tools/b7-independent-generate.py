import argparse, hashlib, json, os, random, sys
from PIL import Image, ImageDraw, ImageFont

SEED = 20261204
W, H = 960, 880
SITES = ["CEDAR", "MAPLE", "BIRCH", "ASPEN", "ELM", "PINE"]
PINS = {"bundleSha256": "0623ed89223f7abe671e3fc0395ffb4bd9faccc5d9715e84ed094c8aa8a64c8e",
        "langSha256": "5dc5d8d640a212c9d6184921ba103b186f50e0fed9ee716c53e6b312b400d747",
        "selectorSha256": "a489824ffdffe2df115c8211698d8bf5996bddde250f4e188550f82b87b77db9"}
NOTES = ["held pending QA release", "carrier pickup moved to Thursday", "short-shipped, balance on backorder",
         "recount requested by site lead", "cleared for early dispatch", "damaged pallet set aside",
         "reserved for contractor order", "awaiting customs paperwork", "returned stock, re-inspected",
         "priority restock for east yard", "label reprint needed before loading", "partial delivery confirmed"]
HEAD = [("Purchase order", "approved by site office"), ("Dispatch ref", "for morning truck run"),
        ("Customer account", "billed monthly"), ("Work order", "opened by maintenance"),
        ("Contract no.", "covers spring season"), ("Invoice", "sent to accounts"),
        ("Delivery slip", "signed at gate"), ("Booking ref", "confirmed with carrier"),
        ("Requisition", "raised by foreman"), ("Supplier code", "on preferred list"),
        ("Route plan", "assigned to north loop"), ("Billing code", "charged to project")]
UNITS = ["units", "pcs", "cartons", "crates", "boxes", "pallets"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Page:
    def __init__(self, fontpath, bg):
        self.img = Image.new("RGB", (W, H), bg)
        self.d = ImageDraw.Draw(self.img)
        self.fp, self.fonts, self.boxes = fontpath, {}, []

    def font(self, size):
        if size not in self.fonts:
            self.fonts[size] = ImageFont.truetype(self.fp, size)
        return self.fonts[size]

    def text(self, x, y, s, size, fill):
        """Draw text at baseline y; measure tight ink box on an isolated mask."""
        f = self.font(size)
        self.d.text((x, y), s, font=f, fill=fill, anchor="ls")
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).text((x, y), s, font=f, fill=255, anchor="ls")
        b = m.getbbox()  # half-open (left, top, right, bottom)
        assert b and b[0] >= 16 and b[2] <= W - 16 and b[1] >= 0 and b[3] <= H - 4, (s, b)
        for o in self.boxes:
            if b[0] < o[2] + 1 and o[0] < b[2] + 1 and b[1] < o[3] + 1 and o[1] < b[3] + 1:
                raise RuntimeError("text overlap: " + s)
        self.boxes.append(b)
        return list(b), x + f.getlength(s)

    def words(self, x, y, s, size, fill):
        f, out = self.font(size), []
        for w in s.split():
            b, x = self.text(x, y, w, size, fill)
            x += f.getlength(" ")
            out.append({"text": w, "box": b})
        return out, x


def render(fp, layout, cls, target, order, qty, note, unit, head, num, rng):
    A = layout == "A"
    P = Page(fp, (250, 247, 238) if A else (228, 236, 244))
    d = P.d
    rec = {"noteWords": [], "annotation": None, "noteBox": None, "headerSiteBox": None,
           "headerNumberBox": None, "headerNumber": None}
    ink = (30, 30, 40) if A else (18, 52, 86)
    grey = (70, 70, 70)
    if A:
        P.text(48, 72, "Regional Yard Stock Summary", 34, (35, 40, 60))
        P.text(48, 104, "Weekly count of stock held at six sites", 20, (90, 90, 90))
        d.line((48, 122, 912, 122), fill=(35, 40, 60), width=3)
        d.rectangle((48, 142, 912, 214), outline=(120, 110, 90), width=2, fill=(255, 253, 246))
        P.text(66, 164, "DISPATCH NOTE", 16, (130, 100, 60))
        hx, hy, hs = 66, 200, 28
        y0, rh = 292, 82
        d.rectangle((48, 236, 912, 280), fill=(35, 40, 60))
        P.text(70, 265, "SITE", 20, (255, 255, 255))
        P.text(330, 265, "COUNT AND REMARKS", 20, (255, 255, 255))
        P.text(48, 836, "Figures reflect close-of-shift counts.", 18, (100, 100, 100))
    else:
        d.rectangle((0, 0, W, 112), fill=(18, 52, 86))
        P.text(40, 64, "Site Inventory Snapshot", 36, (255, 255, 255))
        P.text(40, 94, "Operations desk overview", 18, (170, 200, 225))
        d.rectangle((40, 134, 920, 222), fill=(255, 255, 255))
        d.rectangle((40, 134, 48, 222), fill=(230, 126, 34))
        P.text(70, 162, "Cover note", 17, (200, 100, 20))
        hx, hy, hs = 70, 204, 26
        d.rectangle((40, 244, 920, 836), fill=(255, 255, 255))
        d.rectangle((40, 244, 920, 290), fill=(36, 110, 120))
        P.text(80, 274, "SITE", 19, (255, 255, 255))
        P.text(300, 274, "COUNT & NOTES", 19, (255, 255, 255))
        P.text(40, 864, "Prepared for the morning planning meeting.", 18, (90, 100, 110))
        y0, rh = 290, 90
    # header / cover block
    if cls == "business":
        sb, ex = P.text(hx, hy, target, hs, ink)
        ann = f"{head[0]} {num} {head[1]}"
        ws, _ = P.words(ex + 22, hy, ann, 21, grey)
        rec.update(headerSiteBox=sb, headerNumber=num, annotation=ann, noteWords=ws,
                   headerNumberBox=ws[len(head[0].split())]["box"],
                   noteBox=[min(w["box"][0] for w in ws), min(w["box"][1] for w in ws),
                            max(w["box"][2] for w in ws), max(w["box"][3] for w in ws)])
    else:
        msg = ("Stock counts below were reported by yard supervisors at close of shift." if A
               else "Stock counts compiled from yard sheets for this week.")
        P.text(hx, hy, msg, 21, grey)
    # table rows
    for r, s in enumerate(order):
        top = y0 + r * rh
        cy = top + rh // 2
        if A:
            d.line((48, top + rh, 912, top + rh), fill=(190, 180, 160), width=1)
        elif r % 2:
            d.rectangle((40, top, 920, top + rh), fill=(240, 245, 250))
        j = lambda a=3: rng.randint(-a, a)
        if A:
            sb, _ = P.text(70 + rng.randint(-4, 6), cy + 10 + j(), s, 28, ink)
            qb, qe = P.text(330 + rng.randint(-4, 6), cy + 10 + j(), str(qty[s]), 28, ink)
            last, usz, nsz = qe, 22, 20
        else:
            d.ellipse((58, cy - 5, 68, cy + 5), fill=(230, 126, 34))
            sb, _ = P.text(80 + rng.randint(-3, 6), cy + 9 + j(), s, 26, ink)
            d.rounded_rectangle((286, cy - 22, 408, cy + 22), 22, fill=(214, 232, 238))
            wq = P.font(26).getlength(str(qty[s]))
            qb, qe = P.text(286 + int((122 - wq) / 2) + rng.randint(-5, 5), cy + 9 + j(2), str(qty[s]), 26, ink)
            last, usz, nsz = 408, 20, 20
        ub = None
        if unit:
            ub, last = P.text(last + 14, cy + 9 + j(2), unit, usz, grey)
        if s == target:
            rec["siteBox"], rec["unitsBox"], rec["unitBox"] = sb, qb, ub
            if cls == "quantity":
                ws, _ = P.words(last + (30 if A else 26) + rng.randint(0, 6), cy + 8 + j(), note, nsz, grey)
                rec.update(noteWords=ws, annotation=note,
                           noteBox=[min(w["box"][0] for w in ws), min(w["box"][1] for w in ws),
                                    max(w["box"][2] for w in ws), max(w["box"][3] for w in ws)])
    return P.img, rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if os.path.exists(a.out):
        sys.exit("error: output path already exists: " + a.out)
    fbytes = open(a.font, "rb").read()
    fsha = sha(fbytes)
    if fsha != "edfbd22a3d088fc2f5d7c79b8c9c732df6dc878a60f0a80be0f92a3c7a634404":
        print("warning: font hash differs from expected Arial", file=sys.stderr)
    rng = random.Random(SEED)
    combos = [(l, c, s) for l in "AB" for c in ("quantity", "business") for s in SITES]
    rng.shuffle(combos)
    pos = {}
    for l in "AB":
        for c in ("quantity", "business"):
            perm = list(range(6))
            rng.shuffle(perm)
            for k, s in enumerate(SITES):
                pos[(l, c, s)] = perm[k]
    unit_of = {}
    uw = UNITS[:]
    rng.shuffle(uw)
    for l in "AB":
        for s in rng.sample(SITES, 3):
            unit_of[(l, s)] = uw.pop()
    qcombos = [c for c in combos if c[1] == "quantity"]
    bcombos = [c for c in combos if c[1] == "business"]
    notes = NOTES[:]
    rng.shuffle(notes)
    heads = HEAD[:]
    rng.shuffle(heads)
    note_of = {c: notes[i] for i, c in enumerate(qcombos)}
    head_of = {c: heads[i] for i, c in enumerate(bcombos)}

    os.makedirs(os.path.join(a.out, "public", "images"))
    mpages, gpages = [], []
    for i, combo in enumerate(combos):
        layout, cls, site = combo
        pid = "p%02d" % (i + 1)
        others = [s for s in SITES if s != site]
        rng.shuffle(others)
        p = pos[combo]
        order = others[:p] + [site] + others[p:]
        vals = rng.sample(range(101, 990), 6)
        qty = dict(zip(SITES, vals))
        num = rng.choice([n for n in range(101, 990) if n not in vals]) if cls == "business" else None
        unit = unit_of.get((layout, site)) if cls == "quantity" else None
        img, rec = render(a.font, layout, cls, site, order, qty, note_of.get(combo), unit,
                          head_of.get(combo), num, rng)
        rel = "images/%s.png" % pid
        path = os.path.join(a.out, "public", rel)
        img.save(path, format="PNG")
        psha = sha(open(path, "rb").read())
        q1, q2 = "q%03d" % (2 * i + 1), "q%03d" % (2 * i + 2)
        mpages.append({"id": pid, "file": rel, "sha256": psha, "width": W, "height": H,
                       "questions": [{"id": q1, "text": f"How many units are listed for {site}?"},
                                     {"id": q2, "text": "What is the total number of units?"}]})
        gpages.append({"id": q1, "pageId": pid, "totalQid": q2, "site": site, "units": qty[site],
                       "class": cls, "qualified": cls == "quantity" and unit is not None,
                       "layout": "ledger" if layout == "A" else "card",
                       "siteBox": rec["siteBox"], "unitsBox": rec["unitsBox"],
                       "rows": [{"site": s, "units": qty[s]} for s in order],
                       "total": sum(vals), "sourceSha256": psha, "unitText": unit,
                       "unitBox": rec["unitBox"], "annotation": rec["annotation"],
                       "annotationKind": "row" if cls == "quantity" else "header",
                       "noteBox": rec["noteBox"], "noteWords": rec["noteWords"],
                       "headerSiteBox": rec["headerSiteBox"], "headerNumber": rec["headerNumber"],
                       "headerNumberBox": rec["headerNumberBox"]})
    with open(os.path.join(a.out, "public", "manifest.json"), "w") as f:
        json.dump({"schema": 1, "pins": PINS, "pages": mpages}, f, indent=1)
    with open(os.path.join(a.out, "gold.json"), "w") as f:
        json.dump({"seed": SEED, "fontSha256": fsha, "pages": gpages}, f, indent=1)


if __name__ == "__main__":
    main()
