import math
from PIL import Image, ImageDraw
LIMBS = [[2,3],[2,6],[3,4],[4,5],[6,7],[7,8],[2,9],[9,10],[10,11],[2,12],[12,13],[13,14],[2,1],[1,15],[15,17],[1,16],[16,18]]
COL = [[255,0,0],[255,85,0],[255,170,0],[255,255,0],[170,255,0],[85,255,0],[0,255,0],[0,255,85],[0,255,170],[0,255,255],[0,170,255],[0,85,255],[0,0,255],[85,0,255],[170,0,255],[255,0,255],[255,0,170],[255,0,85]]
BASE = {0:(0,.085),1:(0,.17),2:(-.085,.18),5:(.085,.18),3:(-.11,.33),6:(.11,.33),4:(-.12,.47),7:(.12,.47),
        8:(-.055,.50),11:(.055,.50),9:(-.06,.71),12:(.06,.71),10:(-.06,.92),13:(.06,.92),14:(-.018,.07),15:(.018,.07),16:(-.04,.08),17:(.04,.08)}
WAVE = {**BASE, 3:(-.15,.13), 4:(-.13,.01)}
HIPS = {**BASE, 3:(-.15,.33), 4:(-.07,.48), 6:(.15,.33), 7:(.07,.48)}
def draw(size, figs, path):
    W, H = size; im = Image.new("RGB", size); d = ImageDraw.Draw(im); h = H * SCALE; top = H * .04
    for cx, kp in figs:
        P = {k: (cx * W + x * h, top + y * h) for k, (x, y) in kp.items()}
        sw = max(4, int(h / 90))
        for i, (a, b) in enumerate(LIMBS):
            (x1, y1), (x2, y2) = P[a-1], P[b-1]
            L = math.hypot(x2-x1, y2-y1); ang = math.atan2(y2-y1, x2-x1); mx, my = (x1+x2)/2, (y1+y2)/2
            pts = [(mx + math.cos(ang)*L/2*math.cos(t) - math.sin(ang)*sw*math.sin(t), my + math.sin(ang)*L/2*math.cos(t) + math.cos(ang)*sw*math.sin(t)) for t in [j*math.pi/18 for j in range(36)]]
            d.polygon(pts, fill=tuple(int(c*.6) for c in COL[i]))
        for k, (x, y) in P.items(): d.ellipse([x-sw, y-sw, x+sw, y+sw], fill=tuple(COL[k]))
    im.save(path)
SCALE = 1.45
draw((1216, 832), [(.34, BASE), (.66, BASE)], "pose_close_duo_stand.png")
draw((1216, 832), [(.34, WAVE), (.66, HIPS)], "pose_close_duo_wave_hips.png")
SCALE = 1.35
draw((1536, 768), [(.24, BASE), (.5, HIPS), (.76, WAVE)], "pose_close_trio.png")
