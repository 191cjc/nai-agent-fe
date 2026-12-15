import math, json
from PIL import Image, ImageDraw
LIMBS = [[2,3],[2,6],[3,4],[4,5],[6,7],[7,8],[2,9],[9,10],[10,11],[2,12],[12,13],[13,14],[2,1],[1,15],[15,17],[1,16],[16,18]]
COL = [[255,0,0],[255,85,0],[255,170,0],[255,255,0],[170,255,0],[85,255,0],[0,255,0],[0,255,85],[0,255,170],[0,255,255],[0,170,255],[0,85,255],[0,0,255],[85,0,255],[170,0,255],[255,0,255],[255,0,170],[255,0,85]]
BASE = {0:(0,.085),1:(0,.17),2:(-.085,.18),5:(.085,.18),3:(-.11,.33),6:(.11,.33),4:(-.12,.47),7:(.12,.47),
        8:(-.055,.50),11:(.055,.50),9:(-.06,.71),12:(.06,.71),10:(-.06,.92),13:(.06,.92),14:(-.018,.07),15:(.018,.07),16:(-.04,.08),17:(.04,.08)}
W, H, SCALE = 1216, 832, 1.45
h = H * SCALE; top = H * .04
def head(kp, dx, dy=0):  # move head keypoints (tilt/lean)
    for k in (0, 14, 15, 16, 17):
        if k in kp: x, y = kp[k]; kp[k] = (x + dx, y + dy)
def profile(facing):  # facing=+1 -> facing image right: keep nose, one eye/ear, narrow shoulders/hips
    kp = dict(BASE); s = facing
    kp[0] = (.035 * s, .09); kp[14] = (.015 * s, .072); kp[16] = (-.02 * s, .08)
    for k in (15, 17): kp.pop(k)
    kp[2] = (-.03, .18); kp[5] = (.03, .18); kp[8] = (-.025, .50); kp[11] = (.025, .50)
    return kp
P = {}
# 1 side hug, cheek to cheek, arms around each other
a = dict(BASE); b = dict(BASE); head(a, .03, .01); head(b, -.03, .01)
a[6] = (.12, .36); a[7] = (.25, .45)            # Heilong left arm around Bailong's waist
b[3] = (-.10, .25); b[4] = (-.25, .19)           # Bailong right arm around Heilong's shoulders
b[6] = (.12, .34); b[7] = (.06, .26)             # Bailong free hand: peace sign near chest
P["sidehug"] = ((.41, a), (.59, b), "hug, cheek-to-cheek, arm around waist, arm around shoulder, standing, cowboy shot, looking at viewer, smile",
                ["hugging, arm around waist, cheek-to-cheek, looking at viewer, smile", "hugging, arm around shoulder, v, cheek-to-cheek, looking at viewer, smile"])
# 2 face-to-face tight hug
a = profile(+1); b = profile(-1)
a[3] = (.06, .25); a[4] = (.15, .22); a[6] = (.09, .30); a[7] = (.16, .34)
b[6] = (-.06, .27); b[7] = (-.15, .24); b[3] = (-.09, .32); b[4] = (-.16, .36)
P["facehug"] = ((.445, a), (.555, b), "hug, face-to-face, tight hug, embrace, from side, standing, cowboy shot, eyes closed, smile",
                ["hugging, face-to-face, profile, from side, eyes closed, smile", "hugging, face-to-face, profile, from side, eyes closed, smile"])
# 3 hug from behind: Bailong behind Heilong, chin on her shoulder
a = dict(BASE); b = dict(BASE); head(b, -.02, -.01)
b[2] = (-.10, .19); b[3] = (-.13, .33); b[4] = (-.02, .42)   # Bailong arms wrap around Heilong's waist (Heilong is on the left)
b[5] = (.07, .19); b[6] = (.0, .34); b[7] = (-.09, .43)
a[3] = (-.09, .32); a[4] = (-.0, .40); a[6] = (.09, .32); a[7] = (.06, .42)  # Heilong hands on Bailong's arms
P["backhug"] = ((.44, a), (.56, b), "hug from behind, arms around waist, head on another's shoulder, standing, cowboy shot, looking at viewer, smile",
                ["being hugged from behind, hands on another's arms, looking at viewer, smile", "hugging from behind, arms around waist, head on another's shoulder, looking at viewer, smile"])
# 4 piggyback: Bailong on Heilong's back (behind, higher)
a = dict(BASE); b = dict(BASE)
a[3] = (-.15, .36); a[4] = (-.22, .50); a[6] = (.15, .36); a[7] = (.22, .50)   # Heilong hands holding Bailong's legs
for k in list(b): x, y = b[k]; b[k] = (x * .95, y - .07)
head(b, -.02)
b[3] = (-.05, .22); b[4] = (-.13, .24); b[6] = (.13, .20); b[7] = (.04, .19)      # arms around Heilong's neck
b[8] = (-.05, .40); b[11] = (.05, .40); b[9] = (-.17, .48); b[10] = (-.20, .65); b[12] = (.17, .48); b[13] = (.20, .65)
P["piggyback"] = ((.47, a), (.53, b), "piggyback, carrying, arms around neck, cowboy shot, looking at viewer, smile, open mouth",
                  ["carrying, piggyback, looking at viewer, smile", "piggyback, being carried, arms around neck, looking at viewer, smile, open mouth"])
# 5 sitting together, head on shoulder
def sit(kp):
    kp = dict(kp); kp[9] = (kp[8][0] - .03, .62); kp[12] = (kp[11][0] + .03, .62); kp[10] = (kp[8][0] - .05, .90); kp[13] = (kp[11][0] + .05, .90); return kp
a = sit(BASE); b = sit(BASE); head(b, -.045, .035)
a[6] = (.12, .33); a[7] = (.15, .46); b[3] = (-.12, .33); b[4] = (-.15, .46)   # inner hands meet: holding hands
P["sitlean"] = ((.38, a), (.62, b), "sitting, side-by-side, head on another's shoulder, holding hands, leaning on person, cowboy shot, smile",
                ["sitting, holding hands, looking at viewer, smile", "sitting, head on another's shoulder, leaning on person, holding hands, closed eyes, smile"])
# 6 forehead to forehead, holding both hands
a = profile(+1); b = profile(-1); head(a, .02, .015); head(b, -.02, .015)
a[3] = (.04, .33); a[4] = (.11, .40); a[6] = (.07, .33); a[7] = (.12, .44)
b[6] = (-.04, .33); b[7] = (-.11, .40); b[3] = (-.07, .33); b[4] = (-.12, .44)
P["forehead"] = ((.425, a), (.575, b), "forehead-to-forehead, facing another, holding hands, interlocked fingers, from side, standing, cowboy shot, smile, closed eyes",
                 ["profile, forehead-to-forehead, holding hands, closed eyes, smile", "profile, forehead-to-forehead, holding hands, closed eyes, smile"])
meta = {}
for name, (fa, fb, base, acts) in P.items():
    im = Image.new("RGB", (W, H)); d = ImageDraw.Draw(im); boxes = []
    for cx, kp in (fa, fb):
        Pt = {k: (cx * W + x * h, top + y * h) for k, (x, y) in kp.items()}; sw = max(4, int(h / 90))
        for i, (p, q) in enumerate(LIMBS):
            if p-1 not in Pt or q-1 not in Pt: continue
            (x1, y1), (x2, y2) = Pt[p-1], Pt[q-1]
            L = math.hypot(x2-x1, y2-y1); ang = math.atan2(y2-y1, x2-x1); mx, my = (x1+x2)/2, (y1+y2)/2
            pts = [(mx + math.cos(ang)*L/2*math.cos(t) - math.sin(ang)*sw*math.sin(t), my + math.sin(ang)*L/2*math.cos(t) + math.cos(ang)*sw*math.sin(t)) for t in [j*math.pi/18 for j in range(36)]]
            d.polygon(pts, fill=tuple(int(c*.6) for c in COL[i]))
        for k, (x, y) in Pt.items(): d.ellipse([x-sw, y-sw, x+sw, y+sw], fill=tuple(COL[k]))
        xs = [Pt[k][0] for k in (0, 1, 2, 5, 8, 11, 14, 16) if k in Pt]   # body + head bbox (not reaching arms)
        x0 = max(0, min(xs) / W - .07); x1 = min(1, max(xs) / W + .07); boxes.append((round(x0, 3), round(x1 - x0, 3)))
    im.save(f"pose_hug_{name}.png"); meta[name] = {"base": base, "acts": acts, "boxes": boxes}
json.dump(meta, open("pose_hug_meta.json", "w"), indent=1)
