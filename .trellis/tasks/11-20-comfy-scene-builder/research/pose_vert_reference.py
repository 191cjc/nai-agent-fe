import math, json
from PIL import Image, ImageDraw
LIMBS = [[2,3],[2,6],[3,4],[4,5],[6,7],[7,8],[2,9],[9,10],[10,11],[2,12],[12,13],[13,14],[2,1],[1,15],[15,17],[1,16],[16,18]]
COL = [[255,0,0],[255,85,0],[255,170,0],[255,255,0],[170,255,0],[85,255,0],[0,255,0],[0,255,85],[0,255,170],[0,255,255],[0,170,255],[0,85,255],[0,0,255],[85,0,255],[170,0,255],[255,0,255],[255,0,170],[255,0,85]]
BASE = {0:(0,.085),1:(0,.17),2:(-.085,.18),5:(.085,.18),3:(-.11,.33),6:(.11,.33),4:(-.12,.47),7:(.12,.47),
        8:(-.055,.50),11:(.055,.50),9:(-.06,.71),12:(.06,.71),10:(-.06,.92),13:(.06,.92),14:(-.018,.07),15:(.018,.07),16:(-.04,.08),17:(.04,.08)}
W, H = 832, 1216
def seated(kp):
    kp = dict(kp); kp[9] = (-.075, .57); kp[12] = (.075, .57); kp[10] = (-.08, .80); kp[13] = (.08, .80); return kp
def seiza(kp):
    kp = dict(kp); kp[9] = (-.08, .58); kp[12] = (.08, .58); kp.pop(10); kp.pop(13); return kp
def drop(kp, *ks):
    kp = dict(kp); [kp.pop(k) for k in ks]; return kp
def place(kp, cx, ty, s, flip=False, pivot=None):
    out = {}
    for k, (x, y) in kp.items():
        if flip: out[k] = (cx * W - x * s, pivot - (y - .085) * s)   # upside-down, rotated 180 deg about the nose
        else: out[k] = (cx * W + x * s, ty + y * s)
    return out
P = {}
# A shoulder carry: Heilong (white) carries Bailong (brown) on her shoulders
s = 800; a = dict(BASE); a[3] = (-.16, .30); a[4] = (-.095, .44); a[6] = (.16, .30); a[7] = (.095, .44)
b = dict(BASE); b[9] = (-.12, .55); b[12] = (.12, .55); b[10] = (-.09, .80); b[13] = (.09, .80)
b[3] = (-.16, .10); b[4] = (-.18, -.04); b[6] = (.16, .10); b[7] = (.18, -.04)
P["shoulder"] = ([place(a, .5, 455, s), place(b, .5, 175, s)], "white hair girl below, brown hair girl on top, shoulder carry, sitting on shoulders, carrying, arms up, full body, looking at viewer, smile",
                 ["standing, carrying, holding another's legs, looking up, smile", "sitting on shoulders, arms up, open mouth, smile, looking at viewer"])
# B Heilong seated on chair, Bailong standing behind with hands on her shoulders
s = 1250; a = seated(BASE); a[3] = (-.10, .32); a[4] = (-.03, .45); a[6] = (.10, .32); a[7] = (.03, .45)
b = drop(BASE, 8, 11, 9, 10, 12, 13); b[3] = (-.13, .30); b[4] = (-.085, .43); b[6] = (.13, .30); b[7] = (.085, .43)
P["chair"] = ([place(a, .5, 330, s), place(b, .5, 15, s)], "white hair girl sitting in front, brown hair girl standing behind, sitting, chair, standing behind another, hands on another's shoulders, looking at viewer, smile",
              ["sitting on chair, hands on own lap, looking at viewer, smile", "standing behind, hands on another's shoulders, looking at viewer, smile"])
# C Bailong sits on a high wall, Heilong stands below waving up
s = 730; a = dict(BASE); a[3] = (-.11, .33); a[4] = (-.12, .47); a[6] = (.15, .10); a[7] = (.19, -.03)
b = seated(BASE); b[3] = (-.13, .33); b[4] = (-.16, .49); b[6] = (.13, .33); b[7] = (.16, .49)
P["ledge"] = ([place(a, .36, 515, s), place(b, .64, 125, s)], "white hair girl standing below, brown hair girl sitting above, sitting on wall, legs dangling, stone wall, standing, waving, full body, smile",
              ["standing, waving, arm up, looking up, smile", "sitting on wall, legs dangling, hands on wall, looking down, smile"])
# D Bailong sits on Heilong's lap; Heilong behind with arms around her waist, chin on her shoulder
s = 1100; b = seated(BASE); b[3] = (-.11, .33); b[4] = (-.05, .45); b[6] = (.11, .33); b[7] = (.05, .45)
a = drop(BASE, 8, 11, 9, 10, 12, 13); a[3] = (-.06, .33); a[4] = (.04, .34); a[6] = (.12, .25); a[7] = (.10, .30)
P["lap"] = ([place(a, .40, 205, s), place(b, .56, 40, s)], "brown hair girl sitting on lap of white hair girl, sitting on lap, hug from behind, arms around waist, chin on shoulder, sitting, looking at viewer, smile",
            ["hugging from behind, arms around waist, chin on another's shoulder, looking at viewer, smile", "sitting on lap, being hugged, hands on own thighs, looking at viewer, smile"])
# E Heilong standing pats the head of Bailong kneeling in front
s = 1000; a = dict(BASE); a[6] = (.14, .32); a[7] = (.115, .48)
b = seiza(BASE); b[3] = (-.10, .33); b[4] = (-.05, .47); b[6] = (.10, .33); b[7] = (.05, .47)
P["headpat"] = ([place(a, .44, 60, s), place(b, .58, 515, s)], "white hair girl standing, brown hair girl kneeling, headpat, seiza, looking up, looking down, full body, smile",
                ["standing, headpat, looking down, smile", "seiza, kneeling, being headpatted, looking up, blush, smile"])
# F both lying on their backs head to head, seen from above; Heilong upside-down in the top half
s = 700; a = dict(BASE); a[3] = (-.15, .27); a[4] = (-.13, .12); a[6] = (.15, .30); a[7] = (.19, .44)
b = dict(BASE); b[3] = (-.15, .27); b[4] = (-.13, .12); b[6] = (.15, .30); b[7] = (.19, .44)
P["headtohead"] = ([place(a, .5, 0, s, flip=True, pivot=540), place(b, .5, 590 - .085 * s, s)], "white hair girl on top upside-down, brown hair girl below, lying, on back, head to head, from above, on bed, smile, looking at viewer",
                   ["lying, on back, upside-down, from above, hand near own face, smile, looking at viewer", "lying, on back, from above, hand near own face, smile, looking at viewer"])
meta = {}
for name, (figs, base, acts) in P.items():
    im = Image.new("RGB", (W, H)); d = ImageDraw.Draw(im); boxes = []
    for Pt in figs:
        sw = 7
        for i, (p, q) in enumerate(LIMBS):
            if p-1 not in Pt or q-1 not in Pt: continue
            (x1, y1), (x2, y2) = Pt[p-1], Pt[q-1]
            L = math.hypot(x2-x1, y2-y1); ang = math.atan2(y2-y1, x2-x1); mx, my = (x1+x2)/2, (y1+y2)/2
            pts = [(mx + math.cos(ang)*L/2*math.cos(t) - math.sin(ang)*sw*math.sin(t), my + math.sin(ang)*L/2*math.cos(t) + math.cos(ang)*sw*math.sin(t)) for t in [j*math.pi/18 for j in range(36)]]
            d.polygon(pts, fill=tuple(int(c*.6) for c in COL[i]))
        for k, (x, y) in Pt.items(): d.ellipse([x-sw, y-sw, x+sw, y+sw], fill=tuple(COL[k]))
        ks = [k for k in (0, 1, 2, 5, 8, 11, 9, 12, 14, 16) if k in Pt] or [0]
        xs = [Pt[k][0] / W for k in ks]; ys = [Pt[k][1] / H for k in ks]
        x0, x1 = max(0, min(xs) - .1), min(1, max(xs) + .1); y0, y1 = max(0, min(ys) - .1), min(1, max(ys) + .08)
        boxes.append([round(x0, 3), round(y0, 3), round(x1 - x0, 3), round(y1 - y0, 3)])
    im.save(f"pose_vert_{name}.png"); meta[name] = {"base": base, "acts": acts, "boxes": boxes}
json.dump(meta, open("pose_vert_meta.json", "w"), indent=1)
