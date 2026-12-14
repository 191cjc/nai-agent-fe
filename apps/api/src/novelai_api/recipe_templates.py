"""Operator-approved starting recipe: balanced adult women and compatible pose bundles.

This is repository-owned vocabulary, not content copied from a private dataset. All
choices, quotas and cleanup rules remain editable in the ordinary recipe editor.
"""

import copy
from typing import Any

from .recipe_engine import DEFAULT_PARTITION_GROUPS, DatasetRecipe


def _o(id: str, label: str, tags: str, weight: float = 1, **extra: Any) -> dict:
    return {"id": id, "label": label, "tags": tags, "weight": weight, **extra}


def _colored(
    id: str, label: str, tags: str, *targets: str, **extra: Any,
) -> dict:
    return _o(id, label, tags,
              attributes=[{"slot": "color", "target": target} for target in targets], **extra)


def _none(label: str, weight: float = 1, **extra: Any) -> dict:
    return {"id": "none", "none": True, "label": label, "weight": weight, **extra}


def _p(id: str, label: str, options: list[dict], **extra: Any) -> dict:
    return {"id": id, "label": label, "options": options, **extra}


def _state(key: str, *values: str) -> dict:
    return {"state": key, "in": list(values)}


def _not(condition: dict) -> dict:
    return {"not": condition}


def _pose(
    id: str, label: str, tags: str, group: str, *, floor: bool = False, hide_face: bool = False,
    occupied_hands: bool = False,
) -> dict:
    complex_pose = group != "ordinary"
    effects: dict[str, Any] = {"set": {"ground-pose": "yes" if floor else "no"}}
    if complex_pose or occupied_hands:
        effects["consume"] = {"hands": 2}
        tags += ", hands and feet in frame" if complex_pose else ", hands in frame"
    if hide_face:
        effects["hide"] = ["face"]
    return _o(id, label, tags, when=_state("pose-group", group), effects=effects,
              **({"needs": ["hands"]} if occupied_hands else {}),
              **({"size": "landscape"} if group in {"lying", "fold", "ground"} else {}))


COLORS = [
    ("white", "white", "白色"), ("black", "black", "黑色"),
    ("red", "red", "红色"), ("navy", "navy blue", "藏青色"),
    ("light-blue", "light blue", "天蓝色"), ("pink", "pink", "粉色"),
    ("purple", "purple", "紫色"), ("green", "green", "绿色"),
]
HAIR_COLORS = [
    ("red", "red hair", "红发"), ("blue", "blue hair", "蓝发"),
    ("dark-blue", "dark blue hair", "深蓝发"),
    ("light-blue", "light blue hair", "天蓝发"),
    ("white", "white hair", "白发"), ("black", "black hair", "黑发"),
    ("blonde", "blonde hair", "金黄发"), ("pink", "pink hair", "粉发"),
]
HAIRSTYLES = [
    ("short-straight", "短直发", "short hair, straight hair"),
    ("bob", "波波头", "short hair, bob cut"),
    ("short-curly", "短卷发", "short hair, curly hair"),
    ("short-wavy", "短波浪发", "short hair, wavy hair"),
    ("medium-straight", "中长直发", "medium hair, straight hair"),
    ("long-straight", "长直发", "long hair, straight hair"),
    ("long-wavy", "长卷发", "long hair, wavy hair"),
    ("high-ponytail", "高马尾", "long hair, high ponytail"),
    ("low-ponytail", "低马尾", "long hair, low ponytail"),
    ("side-ponytail", "侧马尾", "long hair, side ponytail"),
    ("twintails", "双马尾", "long hair, twintails"),
    ("braid", "单辫", "long hair, single braid"),
    ("twin-braids", "双辫", "long hair, twin braids"),
    ("updo", "盘发", "hair up, hair bun"),
    ("double-bun", "双丸子头", "hair up, double bun"),
]
BANGS = [
    ("blunt", "齐刘海", "blunt bangs"), ("parted", "中分", "parted bangs"),
    ("swept", "斜刘海", "swept bangs"),
    ("asymmetrical", "不对称刘海", "asymmetrical bangs"),
    ("crossed", "交叉刘海", "crossed bangs"),
    ("double-parted", "双分刘海", "double-parted bangs"),
    ("long", "长刘海", "long bangs"), ("short", "短刘海", "short bangs"),
    ("between-eyes", "眼间刘海", "hair between eyes"),
    ("over-one-eye", "遮单眼", "hair over one eye"),
]
EYE_COLORS = ["blue", "green", "brown", "red", "yellow", "purple", "grey", "amber"]
EYE_TAGS = [
    *(f"{color} eyes" for color in [*EYE_COLORS, "aqua", "light blue", "pink", "gold", "orange"]),
    "detailed eyes", "beautiful detailed eyes", "beautiful eyes", "sparkling eyes",
    "glowing eyes", "expressive eyes", "wide eyes", "open eyes", "pupils", "iris", "irises",
    "eye highlights", "bright pupils", "constricted pupils", "dilated pupils", "slit pupils",
    "heart-shaped pupils", "star-shaped pupils", "cross-shaped pupils", "heterochromia",
]
GAZE_TAGS = ["looking at viewer", "looking away", "looking up", "looking down", "looking ahead"]
FOOTWEAR_TAGS = [
    "shoes", "boots", "sneakers", "loafers", "sandals", "geta", "zori", "flats",
    "high heels",
    *(f"{color} {kind}" for _id, color, _label in COLORS
      for kind in ["boots", "sneakers", "loafers", "sandals", "flats"]),
    "armored boots", "low heels",
]
SOCK_TAGS = ["socks", "white socks", "black socks", "tabi"]
SHOE_TAGS = [*FOOTWEAR_TAGS, *SOCK_TAGS]
BUNNY_ACCESSORIES = {
    "head": ["rabbit ears", "fake animal ears"],
    "upper": ["detached collar", "bowtie"],
    "hands": ["wrist cuffs"],
    "lower": ["rabbit tail", "black pantyhose"],
}
COSTUME_HEADWEAR = [
    "maid headdress", "bonnet", "witch hat", "nurse cap", "nun veil", "wimple", "hair covered",
    "beret", "hair ribbon",
]
COSTUME_DETAILS = {
    "maid": {"upper": ["white apron", "frilled sleeves"]},
    "miko": {"lower": ["red hakama"]},
    "bikini": {
        region: [tag, *(f"{color} {tag}" for _id, color, _label in COLORS)]
        for region, tag in [("upper", "bikini top"), ("lower", "bikini bottom")]
    },
    "gothic-lolita": {"upper": ["lace trim", "frills"], "lower": ["petticoat"]},
    "tracksuit": {"lower": ["track pants", *(f"{color} track pants"
                                             for _id, color, _label in COLORS)]},
    "nurse": {"lower": ["nurse pants", *(f"{color} nurse pants"
                                         for _id, color, _label in COLORS)]},
    "knight": {
        "upper": ["breastplate", "pauldrons"], "hands": ["gauntlets"],
        "lower": ["armored skirt", "greaves"],
    },
}
HAIR_TAGS = list(dict.fromkeys([
    *(tag.strip() for _id, _label, tags in HAIRSTYLES for tag in tags.split(",")),
    *(tag for _id, _label, tag in BANGS),
    *(tag for _id, tag, _label in HAIR_COLORS),
    "hair ribbon",
]))
SWIMWEAR_CLEANUP = [
    "skirt", "pleated skirt", "pelvic curtain", "harem pants",
    "socks", "white socks", "black socks", "pantyhose", "black pantyhose",
    "white pantyhose", "thighhighs", "fishnet pantyhose", "garter belt", "tabi",
]
EAR_TAGS = ["pointy ears", "long ears", "elf ears"]
HORN_TAGS = ["horns", "demon horns"]
MOUTH_TAGS = ["open mouth", "tongue out", "teeth", "detailed mouth", "detailed tongue"]
SUNLIGHT_TAGS = ["sunlight", "dappled sunlight", "sunlight filtering through trees"]
FOREHEAD_TAGS = ["forehead mark", "forehead markings", "red forehead markings"]
BODY_TAGS = ["large breasts", "small breasts", "medium breasts", "flat chest"]
ORDINARY = _state("pose-group", "ordinary")
SHOD = _state("footwear", "shod")
OUTDOOR = _state("place", "outdoor")
ADULT = _state("age", "adult")
BUNNY = _state("outfit-family", "bunny-girl")
PRAYING = {"any": [{"chosen": f"pose.{id}"} for id in
                   ["standing-prayer", "kneeling-prayer", "palms-together-prayer"]]}

POSES = [
    _pose("standing", "自然站立", "standing", "ordinary"),
    _pose("relaxed-standing", "单腿承重站姿", "standing, weight on one leg", "ordinary"),
    _pose("walking", "行走", "walking", "ordinary"),
    _pose("chair-sitting", "椅坐", "sitting, on chair", "ordinary"),
    _pose("floor-sitting", "地坐", "sitting, on floor", "ordinary", floor=True),
    _pose("seiza", "跪坐", "seiza", "ordinary", floor=True),
    _pose("squatting", "蹲姿", "squatting", "ordinary"),
    _pose("standing-prayer", "站立交握祷告",
          "standing, praying, hands clasped at chest, interlaced fingers", "ordinary",
          occupied_hands=True),
    _pose("kneeling-prayer", "跪姿交握祷告",
          "kneeling, praying, hands clasped at chest, interlaced fingers", "ordinary",
          floor=True, occupied_hands=True),
    _pose("palms-together-prayer", "站立合掌祷告",
          "standing, praying, palms together at chest", "ordinary", occupied_hands=True),
    _pose("tree", "树式", "yoga, standing on one leg, sole against inner calf, hands together",
          "yoga"),
    _pose("warrior-one", "战士一式",
          "yoga, lunging, front knee bent, back leg extended, arms up", "yoga"),
    _pose("warrior-two", "战士二式",
          "yoga, feet apart, arms out, front knee bent", "yoga"),
    _pose("triangle", "三角伸展",
          "yoga, triangle pose, legs straight, one hand near ankle, other arm up", "yoga"),
    _pose("downward-dog", "下犬式",
          "yoga, downward-facing dog pose, hips raised, hands and feet grounded, "
          "palms spread, spine lengthened, legs straight", "yoga", floor=True),
    _pose("child-pose", "婴儿式",
          "yoga, balasana, child's pose, kneeling, sitting on heels, torso folded forward, "
          "forehead on floor, arms extended forward", "yoga", floor=True, hide_face=True),
    _pose("extended-puppy", "小狗伸展式",
          "yoga, extended puppy pose, knees under hips, hips raised, chest lowered, "
          "arms extended forward, palms on floor", "yoga", floor=True),
    _pose("dolphin", "海豚式",
          "yoga, dolphin pose, forearms on floor, elbows under shoulders, hips raised, "
          "legs straight, feet grounded, spine lengthened", "yoga", floor=True),
    _pose("one-legged-downward-dog", "单腿下犬式",
          "yoga, one-legged downward-facing dog pose, palms on floor, hips raised, "
          "one foot grounded, other leg extended upward, spine lengthened", "yoga", floor=True),
    _pose("cat", "猫式",
          "yoga, cat pose, all fours, palms under shoulders, knees under hips, "
          "back rounded upward, chin tucked", "yoga", floor=True),
    _pose("cow", "牛式",
          "yoga, cow pose, all fours, palms under shoulders, knees under hips, "
          "back arched downward, chest lifted, head raised", "yoga", floor=True),
    _pose("cobra", "眼镜蛇式",
          "yoga, lying, on stomach, palms beneath shoulders, chest raised", "yoga", floor=True),
    _pose("bridge", "桥式",
          "yoga, lying, on back, knees bent, feet on floor, hips raised", "yoga", floor=True),
    _pose("seated-twist", "坐姿扭转",
          "yoga, sitting, seated twist, one knee bent, torso turned", "yoga", floor=True),
    _pose("gate", "门闩式",
          "yoga, kneeling, one leg extended to side, leaning to side, one arm overhead", "yoga"),
    _pose("dancer-two-hands", "双手后抓脚舞王式",
          "yoga, natarajasana, dancer pose, standing on one leg, one foot grounded, "
          "other knee bent, raised foot behind back, both hands holding the same raised foot, "
          "arms reaching behind, chest lifted, backbend, balancing", "yoga"),
    _pose("fighting-ready", "格斗准备",
          "fighting stance, feet apart, knees bent, fists raised", "combat"),
    _pose("punch", "出拳",
          "punching, one fist extended, other fist near chest, torso turned", "combat"),
    _pose("block", "格挡", "fighting stance, blocking, crossed forearms, knees bent", "combat"),
    _pose("side-kick", "侧踢", "kicking, leg extended to side, arms out, balancing", "combat"),
    _pose("high-kick", "高踢", "high kick, one leg raised, arms out, balancing", "combat"),
    _pose("combat-lunge", "弓步", "fighting stance, lunging, front knee bent, fists raised",
          "combat"),
    _pose("dodge", "闪避", "dodging, lunging to side, torso lowered, arms bent", "combat"),
    _pose("low-guard", "低位蹲守", "crouching, one knee near ground, hands raised", "combat"),
    _pose("prone", "俯卧", "lying, on stomach, head raised, elbows on floor", "lying", floor=True),
    _pose("supine", "仰卧", "lying, on back, arms out", "lying", floor=True),
    _pose("side-lying", "侧卧", "lying, on side, supported on elbow, knees bent", "lying",
          floor=True),
    _pose("bent-knee-lying", "屈膝仰卧", "lying, on back, knees bent, feet on floor", "lying",
          floor=True),
    _pose("seated-fold", "坐位体前屈",
          "sitting, seated forward fold, legs extended, feet together, hands reaching for toes",
          "fold", floor=True),
    _pose("seated-reach", "坐姿尝试碰脚尖",
          "sitting, legs extended, leaning forward, fingertips near toes", "fold", floor=True),
    _pose("single-leg-fold", "单腿前屈",
          "sitting, one leg extended, other knee bent, hands reaching for toes",
          "fold", floor=True),
    _pose("standing-fold", "站立前屈",
          "standing, bent over, legs straight, hands reaching for toes", "fold"),
    _pose("ankle-reach", "手触脚踝",
          "sitting, seated forward fold, legs extended, hands holding ankles", "fold", floor=True),
    _pose("all-fours", "四肢着地",
          "all fours, palms under shoulders, knees under hips, back straight",
          "ground", floor=True),
    _pose("crawling", "爬行", "crawling, opposite hand and knee forward", "ground", floor=True),
    _pose("one-hand-reach", "单手前伸支撑",
          "all fours, one hand reaching forward, knees on floor", "ground", floor=True),
    _pose("plank", "平板支撑", "plank, palms under shoulders, legs extended, back straight",
          "ground", floor=True),
    _pose("side-plank", "侧平板支撑",
          "side plank, supported on one hand, legs extended, other arm up", "ground", floor=True),
    _pose("reverse-plank", "反向平板",
          "reverse plank, face up, palms on floor behind torso, arms straight, legs extended, "
          "heels grounded, hips raised, torso aligned with legs", "ground", floor=True),
]

PARTITIONS = [
    _p("subject", "主体", [_o("woman", "成年女性", "1girl, solo, adult woman",
                             effects={"set": {"gender": "female", "age": "adult"}})], quota=True),
    _p("pose-group", "动作类别", [
        _o("yoga", "瑜伽", "yoga", 43.75, effects={"set": {"pose-group": "yoga"}}),
        _o("combat", "战斗姿态", "fighting stance", 26.25,
           effects={"set": {"pose-group": "combat"}}),
        _o("ordinary", "普通姿态", "solo", 12.5,
           effects={"set": {"pose-group": "ordinary"}}),
        _o("lying", "卧姿", "lying", 5, effects={"set": {"pose-group": "lying"}}),
        _o("fold", "前屈与碰脚尖", "stretching", 7.5,
           effects={"set": {"pose-group": "fold"}}),
        _o("ground", "四肢与支撑", "exercise", 5,
           effects={"set": {"pose-group": "ground"}}),
    ], quota=True),
    _p("framing", "景别", [
        _o("close-up", "脸部特写", "close-up, 3::face focus::", when=ORDINARY,
           effects={"hide": ["upper", "lower", "hands"]}),
        _o("portrait", "肖像", "portrait", when=ORDINARY,
           effects={"hide": ["lower", "hands"]}),
        _o("upper-body", "上半身", "upper body", when=ORDINARY,
           effects={"hide": ["lower"]}),
        _o("cowboy-shot", "七分身", "cowboy shot", when=ORDINARY,
           effects={"hide": ["feet"]}, size="portrait"),
        _o("full-body", "全身", "full body", size="portrait"),
        _o("wide-shot", "远景全身", "full body, wide shot", when=ORDINARY,
           effects={"hide": ["eyes"]}, size="landscape"),
    ], quota=True),
    _p("pose", "具体动作", POSES, quota=True),
    _p("direction", "观察方向", [
        _o("front", "正面", "front view", effects={"set": {"view": "front"}}),
        _o("front-left", "左前斜侧", "three-quarter view, facing left",
           effects={"set": {"view": "front"}}),
        _o("front-right", "右前斜侧", "three-quarter view, facing right",
           effects={"set": {"view": "front"}}),
        _o("left", "左侧面", "from side, profile, facing left",
           effects={"set": {"view": "side"}}),
        _o("right", "右侧面", "from side, profile, facing right",
           effects={"set": {"view": "side"}}),
        _o("back-left", "左后斜侧", "from behind, rear three-quarter view, facing left",
           effects={"hide": ["face"], "set": {"view": "back"}, "remove_tags": ["face focus"]}),
        _o("back-right", "右后斜侧", "from behind, rear three-quarter view, facing right",
           effects={"hide": ["face"], "set": {"view": "back"}, "remove_tags": ["face focus"]}),
        _o("back", "背面", "from behind",
           effects={"hide": ["face"], "set": {"view": "back"}, "remove_tags": ["face focus"]}),
    ], quota=True),
    _p("elevation", "机位高度", [
        _none("平视"), _o("above", "轻俯视", "from above"),
        _o("overhead", "强俯视", "from above, overhead view"),
        _o("below", "轻仰视", "from below", when=_not(_state("ground-pose", "yes"))),
        _o("low", "强仰视", "from below, foreshortening",
           when=_not(_state("ground-pose", "yes"))),
    ], quota=True),
    _p("roll", "镜头倾斜", [_none("正常镜头", 90),
                         _o("dutch", "倾斜构图", "dutch angle", 10)], quota=True),
    _p("fantasy", "异形特征", [
        _none("普通外貌", 80, effects={"set": {"fantasy": "ordinary"}}),
        _o("long-ears", "精灵长尖耳", "pointy ears, long ears", 10,
           effects={"set": {"fantasy": "elf"}, "style_remove": ["round ears"]}),
        _o("demon-horns", "恶魔角", "demon horns", 10,
           effects={"set": {"fantasy": "horns"}}),
    ], quota=True, needs=["head"]),
    _p("hairstyle", "发型", [_o(id, label, tags) for id, label, tags in HAIRSTYLES],
       quota=True, needs=["hair"]),
    _p("bangs", "刘海", [
        _o(id, label, f"6::{tag}::", effects={
            "set": {"eye-view": "one" if id == "over-one-eye" else "both"},
            **({"hide": ["forehead"]} if id not in {"parted", "double-parted"} else {}),
        }) for id, label, tag in BANGS
    ], quota=True, needs=["face", "hair"]),
    _p("hair-color", "发色", [
        _o(id, label, tag if id in {"white", "black"} else f"3::{tag}::",
           effects={"style_remove": [other for _id, other, _label in HAIR_COLORS if other != tag]})
        for id, tag, label in HAIR_COLORS
    ], quota=True, needs=["hair"]),
    _p("skin", "肤色", [_none("不填肤色", 90, effects={
        "style_remove": ["dark skin", "dark-skinned female"],
    }), _o("dark", "深色肤色", "dark skin", 10)],
       quota=True),
    _p("body-type", "体型", [
        _o(id, label, tag, weight,
           effects={"style_remove": [other for other in BODY_TAGS if other != tag]})
        for id, label, tag, weight in [
            ("large-breasts", "较大胸型", "large breasts", 80),
            ("medium-breasts", "中等胸型", "medium breasts", 10),
            ("small-breasts", "较小胸型", "small breasts", 10),
        ]
    ], quota=True, needs=["upper"], when=_state("age", "adult")),
    _p("expression", "表情", [
        _o("smile", "微笑", "smile, closed mouth", effects={"hide": ["mouth-interior"]}),
        _o("light-smile", "浅笑", "light smile, closed mouth",
           effects={"hide": ["mouth-interior"]}),
        _o("laughing", "大笑", "laughing, open mouth"),
        _o("serious", "严肃", "serious, closed mouth", effects={"hide": ["mouth-interior"]}),
        _o("calm", "平静", "calm, closed mouth", effects={"hide": ["mouth-interior"]}),
        _o("relaxed", "放松", "relaxed expression, closed mouth",
           effects={"hide": ["mouth-interior"]}),
        _o("surprised", "惊讶", "surprised, open mouth"),
        _o("angry", "生气", "angry, closed mouth", effects={"hide": ["mouth-interior"]}),
        _o("sad", "难过", "sad, closed mouth", effects={"hide": ["mouth-interior"]}),
        _o("smirk", "得意笑", "smirk, closed mouth", effects={"hide": ["mouth-interior"]}),
        _o("expressionless", "面无表情", "expressionless, closed mouth",
           effects={"hide": ["mouth-interior"]}),
        _o("closed-eyes", "闭眼微笑", "closed eyes, smile, closed mouth", effects={
            "hide": ["eyes", "mouth-interior"], "remove_partitions": ["eye-color", "gaze"],
            "set": {"eye-view": "closed"},
        }),
        _o("wink", "眨眼", "wink, smile, closed mouth", effects={
            "hide": ["mouth-interior"], "set": {"eye-view": "one"},
        }),
    ], quota=True, needs=["face"]),
    _p("eye-color", "瞳色", [_o(color, f"{color} 瞳色", f"{color} eyes")
                            for color in EYE_COLORS], quota=True, needs=["eyes"]),
    _p("gaze", "视线", [
        _o("viewer", "看镜头", "looking at viewer", when=_state("view", "front")),
        _o("away", "看别处", "looking away"), _o("up", "向上看", "looking up"),
        _o("down", "向下看", "looking down"), _o("ahead", "看前方", "looking ahead"),
    ], quota=True, needs=["eyes"]),
    _p("outfit-family", "服装类别", [
        *[_o(id, label, tag, effects={"set": {"outfit-family": id}})
          for id, label, tag in [
              ("kimono", "和服", "kimono"), ("chinese", "中国服装", "chinese clothes"),
              ("dress", "连衣裙", "dress"), ("arabian", "阿拉伯服装", "harem outfit"),
              ("school", "校服", "school uniform"), ("cheer", "啦啦队服", "cheerleader"),
              ("maid", "女仆装", "maid"), ("miko", "巫女服", "miko"),
              ("gothic-lolita", "哥特洛丽塔", "gothic lolita"),
              ("business-suit", "职业套装", "business suit"),
              ("tracksuit", "运动套装", "tracksuit"), ("witch", "魔女服", "witch"),
              ("knight", "轻甲骑士", "knight"), ("nurse", "护士服", "nurse"),
              ("nun", "修女服", "nun"),
          ]],
        *[_o(id, label, tag, when=ADULT, effects={"set": {"outfit-family": id}})
          for id, label, tag in [
              ("bikini", "比基尼", "bikini"),
              ("slingshot-swimsuit", "吊带泳衣", "slingshot swimsuit"),
              ("bunny-girl", "兔女郎", "playboy bunny"),
          ]],
    ], quota=True, needs=["upper"]),
    _p("outfit", "服装款式", [
        _colored("kimono", "和服", "kimono, obi", "kimono",
                 when=_state("outfit-family", "kimono"),
                 effects={"consume": {"top": 1, "bottom": 1},
                          "allow_options": {"shoes": ["geta", "zori"]},
                          "remove_partitions": ["bottom"]}),
        _colored("hanfu", "汉服", "hanfu", "hanfu", when=_state("outfit-family", "chinese"),
                 effects={"consume": {"top": 1, "bottom": 1},
                          "remove_partitions": ["bottom"]}),
        _colored("china-dress", "旗袍", "china dress", "china dress",
                 when=_state("outfit-family", "chinese"),
                 slots={"color": {"exclude": ["green"]}},
                 effects={"consume": {"top": 1, "bottom": 1}, "remove_partitions": ["bottom"]}),
        *[_colored(id, label, tags, target, when=_state("outfit-family", "dress"),
                   effects={"consume": {"top": 1, "bottom": 1},
                            "remove_partitions": removed})
          for id, label, tags, target, removed in [
              ("dress", "连衣裙", "dress", "dress", ["bottom"]),
              ("long-dress", "长连衣裙", "dress, long dress", "dress", ["bottom"]),
              ("sundress", "吊带连衣裙", "sundress", "sundress", ["bottom"]),
          ]],
        *[_colored(id, label, tag, tag, when=_state("outfit-family", family),
                   slots={"color": {"set_state": "top-color"}},
                   effects={"consume": {"top": 1}, "allow_options": {"bottom": bottoms}})
          for id, label, tag, family, bottoms in [
              ("arabian", "阿拉伯风格上装", "harem outfit", "arabian",
               ["pelvic-curtain", "harem-pants"]),
              ("serafuku", "水手服", "serafuku", "school", ["pleated-skirt"]),
              ("school-shirt", "校服衬衫", "collared shirt", "school", ["pleated-skirt"]),
              ("cheer", "啦啦队服", "cheerleader uniform", "cheer", ["pleated-skirt"]),
          ]],
        _colored("bikini", "比基尼上装", "bikini top", "bikini top",
                 when={"all": [_state("outfit-family", "bikini"), ADULT]},
                 slots={"color": {"set_state": "top-color"}},
                 effects={"consume": {"top": 1}, "remove_partitions": ["legwear"],
                          "allow_options": {"bottom": ["bikini-bottom"], "shoes": ["sandals"]},
                          "style_remove": SWIMWEAR_CLEANUP}),
        _colored("slingshot-swimsuit", "吊带泳衣", "slingshot swimsuit", "slingshot swimsuit",
                 when={"all": [_state("outfit-family", "slingshot-swimsuit"), ADULT]},
                 effects={"consume": {"top": 1, "bottom": 1},
                          "remove_partitions": ["bottom", "legwear"],
                          "allow_options": {"shoes": ["sandals"]},
                          "style_remove": SWIMWEAR_CLEANUP}),
        _colored("bunny-girl", "兔女郎连体服", "leotard", "leotard",
                 when={"all": [BUNNY, ADULT]},
                 effects={"consume": {"top": 1, "bottom": 1},
                          "remove_partitions": ["bottom", "legwear"],
                          "remove_options": ["accessory.ribbon", "accessory.beret"],
                          "allow_options": {"shoes": ["high-heels"]},
                          "style_remove": ["bikini", "slingshot swimsuit", "swimsuit",
                                           "beret", "hair ribbon", "socks", "white socks",
                                           "black socks"]}),
        _colored("maid", "女仆连衣裙与围裙", "maid dress, white apron, frilled sleeves",
                 "maid dress", when=_state("outfit-family", "maid"),
                 effects={"consume": {"top": 1, "bottom": 1},
                          "remove_partitions": ["bottom"],
                          "remove_options": ["accessory.ribbon", "accessory.beret"]}),
        _o("miko", "巫女白色小袖上衣", "white kosode, wide sleeves",
           when=_state("outfit-family", "miko"),
           effects={"consume": {"top": 1},
                    "allow_options": {"bottom": ["red-hakama"], "shoes": ["geta", "zori"],
                                      "legwear": ["none", "tabi"]}}),
        _colored("gothic-lolita", "哥特洛丽塔连衣裙", "lolita dress, lace trim, frills, petticoat",
                 "lolita dress", when=_state("outfit-family", "gothic-lolita"),
                 effects={"consume": {"top": 1, "bottom": 1}, "remove_partitions": ["bottom"],
                          "remove_options": ["accessory.ribbon", "accessory.beret"]}),
        _colored("business-suit", "西装外套与衬衫", "suit jacket, white shirt", "suit jacket",
                 when=_state("outfit-family", "business-suit"),
                 effects={"consume": {"top": 1},
                          "allow_options": {"bottom": ["pencil-skirt", "trousers"]}},
                 slots={"color": {"set_state": "top-color"}}),
        _colored("tracksuit", "运动外套", "tracksuit jacket", "tracksuit jacket",
                 when=_state("outfit-family", "tracksuit"),
                 slots={"color": {"set_state": "top-color"}},
                 effects={"consume": {"top": 1},
                          "allow_options": {"bottom": ["track-pants"], "shoes": ["sneakers"]}}),
        *[_colored(id, label, tag, tag, when=_state("outfit-family", "witch"),
                   effects={"consume": {"top": 1, "bottom": 1}, "remove_partitions": removed,
                            "remove_options": ["accessory.ribbon", "accessory.beret"]})
          for id, label, tag, removed in [
              ("witch-dress", "魔女连衣裙", "witch dress", ["bottom"]),
              ("witch-robe", "魔女长袍", "robe", ["bottom"]),
          ]],
        _colored("knight", "轻甲", "light armor", "light armor",
                 when=_state("outfit-family", "knight"),
                 effects={"consume": {"top": 1}, "remove_partitions": ["legwear"],
                          "allow_options": {"bottom": ["armored-skirt"],
                                            "shoes": ["armored-boots"]}}),
        _colored("nurse-dress", "护士连衣裙", "nurse dress", "nurse dress",
                 when=_state("outfit-family", "nurse"),
                 effects={"consume": {"top": 1, "bottom": 1}, "remove_partitions": ["bottom"],
                          "allow_options": {"shoes": ["flats", "low-heels"]},
                          "remove_options": ["accessory.ribbon", "accessory.beret"]}),
        _colored("nurse-separates", "护士上衣", "nurse shirt", "nurse shirt",
                 when=_state("outfit-family", "nurse"),
                 slots={"color": {"set_state": "top-color"}},
                 effects={"consume": {"top": 1},
                          "allow_options": {"bottom": ["nurse-pants"],
                                            "shoes": ["flats", "low-heels"]},
                          "remove_options": ["accessory.ribbon", "accessory.beret"]}),
        _colored("nun", "修女长袍", "nun habit, long sleeves", "nun habit",
                 when=_state("outfit-family", "nun"),
                 effects={"consume": {"top": 1, "bottom": 1},
                          "remove_partitions": ["bottom"],
                          "remove_options": ["accessory.ribbon", "accessory.beret"]}),
    ], quota=True, needs=["upper"]),
    _p("costume-headwear", "服饰配套头饰", [
        _o("maid-headdress", "女仆头饰", "maid headdress", when=_state("outfit-family", "maid")),
        _o("lolita-bonnet", "洛丽塔软帽", "bonnet", when=_state("outfit-family", "gothic-lolita"),
           effects={"hide": ["forehead"]}),
        _o("witch-hat", "魔女帽", "witch hat", when=_state("outfit-family", "witch"),
           effects={"hide": ["forehead"]}),
        _none("不加可选帽饰", when=_state("outfit-family", "gothic-lolita", "witch")),
        _o("nurse-cap", "护士帽", "nurse cap", when=_state("outfit-family", "nurse")),
        _o("nun-veil", "遮发修女头纱与围巾", "nun veil, wimple, hair covered",
           when=_state("outfit-family", "nun"), effects={"hide": ["hair", "forehead", "ears"]}),
    ], when={"all": [_state("outfit-family", "maid", "gothic-lolita", "witch", "nurse", "nun"),
                     _not(_state("fantasy", "horns"))]}, needs=["head"]),
    _p("costume-details", "服饰配套护甲与披风", [
        _o("light-armor", "胸甲、肩甲与护手",
           ", ".join(tag for region, tags in COSTUME_DETAILS["knight"].items()
                     if region != "lower" for tag in tags),
           when=_state("outfit-family", "knight")),
        _o("witch-cape", "魔女披风", "cape", when=_state("outfit-family", "witch")),
        _none("不加披风", when=_state("outfit-family", "witch")),
    ], when=_state("outfit-family", "knight", "witch"), needs=["upper"]),
    _p("bunny-accessories", "兔女郎配饰", [
        _o("classic", "兔耳、领结领圈、袖口、兔尾与裤袜",
           ", ".join(tag for tags in BUNNY_ACCESSORIES.values() for tag in tags),
           when=_not(_state("fantasy", "horns"))),
        _o("horn-compatible", "保留角，搭配领结领圈、袖口、兔尾与裤袜",
           ", ".join(tag for region, tags in BUNNY_ACCESSORIES.items()
                     if region != "head" for tag in tags),
           when=_state("fantasy", "horns"),
           effects={"style_remove": BUNNY_ACCESSORIES["head"]}),
    ], when={"all": [BUNNY, ADULT]}, needs=["upper"]),
    _p("bottom", "下装", [
        *[_colored(id, label, tag, tag, effects={"consume": {"bottom": 1}},
                   slots={"color": {"exclude_state": "top-color"}})
          for id, label, tag in [
              ("pleated-skirt", "百褶裙", "pleated skirt"),
              ("pelvic-curtain", "帘状裙", "pelvic curtain"),
              ("harem-pants", "灯笼裤", "harem pants"),
              ("pencil-skirt", "铅笔裙", "pencil skirt"),
              ("trousers", "西装长裤", "trousers"),
          ]],
        _o("red-hakama", "巫女红袴", "red hakama", when=_state("outfit-family", "miko"),
           effects={"consume": {"bottom": 1}}),
        *[_colored(id, label, tag, tag,
                   when={"all": [{"chosen": f"outfit.{top}"}, ADULT]}
                   if id == "bikini-bottom" else {"chosen": f"outfit.{top}"},
                   slots={"color": {"match_state": "top-color"}},
                   effects={"consume": {"bottom": 1}})
          for id, label, tag, top in [
              ("bikini-bottom", "配套比基尼下装", "bikini bottom", "bikini"),
              ("track-pants", "同色运动长裤", "track pants", "tracksuit"),
              ("nurse-pants", "同色护士长裤", "nurse pants", "nurse-separates"),
          ]],
        _o("armored-skirt", "骑士甲裙与护胫", ", ".join(COSTUME_DETAILS["knight"]["lower"]),
           when=_state("outfit-family", "knight"), effects={"consume": {"bottom": 1}}),
    ], quota=True, needs=["lower"]),
    _p("footwear-status", "鞋袜状态", [
        _o("barefoot", "赤脚", "barefoot", 56,
           when=_not(_state("outfit-family", "bunny-girl", "knight")), effects={
               "set": {"footwear": "barefoot"}, "remove_partitions": ["shoes", "legwear"],
           }),
        _o("no-shoes", "不穿鞋子（可穿袜）", "no shoes", 14,
           when=_not(_state("outfit-family", "bunny-girl", "knight")), effects={
               "set": {"footwear": "shoeless"}, "remove_partitions": ["shoes"],
           }),
        _none("穿鞋", 30, when=_not(_state("outfit-family", "bunny-girl", "knight")),
              effects={"set": {"footwear": "shod"}}),
        _o("bunny-heels", "兔女郎配套高跟鞋", "high heels", when=BUNNY,
           effects={"set": {"footwear": "shod"}}),
        _o("armor-boots", "骑士配套护甲靴", "armored boots",
           when=_state("outfit-family", "knight"), effects={"set": {"footwear": "shod"}}),
    ], quota=True, needs=["feet"]),
    _p("shoes", "鞋子", [
        _o("geta", "木屐", "geta", when=_state("outfit-family", "kimono", "miko")),
        _o("zori", "草履", "zori", when=_state("outfit-family", "kimono", "miko")),
        _o("high-heels", "高跟鞋", "high heels", when=BUNNY),
        _o("armored-boots", "护甲靴", "armored boots", when=_state("outfit-family", "knight")),
        _o("low-heels", "低跟鞋", "low heels", when=_state("outfit-family", "nurse")),
        *[_colored(id, label, tag, tag,
                   when=_not(_state("outfit-family", "kimono", "miko", "bunny-girl", "knight")))
          for id, label, tag in [
              ("loafers", "乐福鞋", "loafers"), ("sneakers", "运动鞋", "sneakers"),
              ("sandals", "凉鞋", "sandals"), ("boots", "短靴", "boots"),
              ("flats", "平底鞋", "flats"),
          ]],
    ], quota=True, needs=["feet"], when=SHOD),
    _p("legwear", "袜子", [
        _none("不写袜子"), _o("white-socks", "白袜", "white socks"),
        _o("black-socks", "黑袜", "black socks"),
        _o("tabi", "足袋", "tabi", when=_state("outfit-family", "kimono", "miko")),
    ], quota=True, needs=["feet"], when=_state("footwear", "shod", "shoeless")),
    _p("hands", "额外手部动作", [
        _none("不加手势", 4),
        _o("waving", "挥手", "waving", effects={"consume": {"hands": 1}}),
        _o("together", "双手合拢", "hands together", effects={"consume": {"hands": 2}}),
        _o("hips", "双手叉腰", "hands on own hips", effects={"consume": {"hands": 2}}),
        _o("cup", "拿杯子", "holding cup", effects={"consume": {"hands": 1}}),
    ], mode="fill", max_draws=2, needs=["hands"],
       when={"all": [ORDINARY, _not(PRAYING)]}),
    _p("accessory", "饰品", [
        _none("无饰品", 4), _colored("ribbon", "发带", "hair ribbon", "hair ribbon",
                                    needs=["hair"]),
        _o("earrings", "耳环", "earrings", needs=["ears"]),
        _o("glasses", "眼镜", "glasses", needs=["face"]),
        _colored("beret", "贝雷帽", "beret", "beret",
                 when=_not(_state("fantasy", "horns")), effects={"hide": ["forehead"]}),
        _o("cross", "十字架项链", "cross necklace", when=_state("outfit-family", "nun"),
           needs=["upper"]),
    ], needs=["head"]),
    _p("forehead-mark", "额头印记", [
        _none("不加印记", 90, effects={"style_remove": FOREHEAD_TAGS}),
        _o("red-mark", "红色额头印记", "forehead mark, red forehead markings", 10),
    ], quota=True, needs=["forehead"]),
    _p("scene", "背景", [
        _o("simple", "纯色背景", "simple background", effects={"set": {"place": "none"}}),
        *[_o(id, label, tags, effects={"set": {"place": place}}) for id, label, tags, place in [
            ("japanese-garden", "日式庭院", "japanese garden, outdoors", "outdoor"),
            ("chinese-garden", "中式庭院", "chinese courtyard, outdoors", "outdoor"),
            ("classroom", "教室", "classroom, indoors", "indoor"),
            ("library", "图书馆", "library, indoors", "indoor"),
            ("cafe", "咖啡馆", "cafe, indoors", "indoor"),
            ("studio", "练习室", "practice room, indoors", "indoor"),
            ("street", "城市街道", "street, outdoors", "outdoor"),
            ("park", "公园", "park, outdoors", "outdoor"),
            ("forest", "森林", "forest, outdoors", "outdoor"),
            ("beach", "海边", "beach, outdoors", "outdoor"),
            ("desert", "沙漠庭院", "desert courtyard, outdoors", "outdoor"),
        ]],
    ], quota=True),
    _p("time", "时间", [
        _o("day", "白昼", "day", effects={"set": {"time": "day"}}),
        _o("sunset", "黄昏", "sunset", effects={"set": {"time": "sunset"}}),
        _o("night", "夜晚", "night", effects={"set": {"time": "night"}}),
    ], quota=True, when=_not(_state("place", "none"))),
    _p("weather", "天气", [
        _none("不写天气", 3), _o("rain", "下雨", "rain", when=OUTDOOR),
        _o("snow", "下雪", "snow", when=OUTDOOR),
        _o("petals", "樱花", "cherry blossoms", when=OUTDOOR),
    ], when=OUTDOOR),
]

# The selected costume supplies its own headwear; remove the generic accessories
# that the template would otherwise permit. Costume hats share one partition.
for _partition in PARTITIONS:
    if _partition["id"] == "outfit":
        for _option in _partition["options"]:
            if _option["id"] in {
                "maid", "gothic-lolita", "witch-dress", "witch-robe", "nurse-dress",
                "nurse-separates", "nun",
            }:
                _option["effects"].setdefault("style_remove", []).extend(["beret", "hair ribbon"])

REGIONS = [
    {"id": "person", "label": "人物"},
    {"id": "head", "label": "头部", "parent": "person"},
    {"id": "hair", "label": "头发", "parent": "head"},
    {"id": "face", "label": "脸", "parent": "head"},
    {"id": "forehead", "label": "额头", "parent": "face"},
    {"id": "eyes", "label": "眼球", "parent": "face"},
    {"id": "mouth-interior", "label": "口腔内部", "parent": "face"},
    {"id": "ears", "label": "耳朵", "parent": "head"},
    {"id": "horns", "label": "角", "parent": "head"},
    {"id": "upper", "label": "上身", "parent": "person"},
    {"id": "lower", "label": "下身", "parent": "person"},
    {"id": "feet", "label": "脚", "parent": "lower"},
    {"id": "hands", "label": "手", "parent": "person"},
]
# Costume coverage must be known before hair and bangs are selected.
COSTUME_ORDER = ["outfit-family", "outfit", "costume-headwear"]
DRAW_ORDER = [part["id"] for part in PARTITIONS if part["id"] not in COSTUME_ORDER]
DRAW_ORDER[DRAW_ORDER.index("hairstyle"):DRAW_ORDER.index("hairstyle")] = COSTUME_ORDER
PROMPT_ORDER = [
    "subject", "framing", "direction", "elevation", "roll", "fantasy", "hairstyle", "bangs",
    "hair-color", "skin", "body-type", "forehead-mark", "expression", "eye-color", "gaze",
    "outfit-family", "outfit", "costume-headwear", "costume-details", "bunny-accessories", "bottom",
    "footwear-status", "shoes", "legwear", "pose-group", "pose", "hands", "accessory", "scene",
    "time", "weather",
]

# Bind only details that require the actual visible part. Eyelashes, eyebrows, glasses
# and the closed-eyes instruction itself deliberately do not depend on visible eyeballs.
STYLE_TAGS = [
    *[{"tag": tag, "needs": "eyes"} for tag in [*EYE_TAGS, *GAZE_TAGS]],
    *[{"tag": tag, "needs": "face"}
      for tag in ["detailed face", "beautiful detailed face", "relaxed expression"]],
    *[{"tag": tag, "needs": "forehead"} for tag in FOREHEAD_TAGS],
    *[{"tag": tag, "needs": "upper"} for tag in BODY_TAGS],
    *[{"tag": tag, "needs": "mouth-interior"} for tag in MOUTH_TAGS],
    *[{"tag": tag, "needs": "hands"}
      for tag in ["detailed hands", "beautiful hands", "nail polish"]],
    *[{"tag": tag, "needs": "feet"}
      for tag in ["detailed feet", "toes", "toenail polish", "barefoot", "no shoes", *SHOE_TAGS]],
    *[{"tag": tag, "needs": "ears"} for tag in EAR_TAGS],
    *[{"tag": tag, "needs": "horns"} for tag in HORN_TAGS],
    {"tag": "earrings", "needs": "ears"},
]

GLOSSARY = {
    "long ears": "长耳", "round ears": "圆耳", "exercise": "支撑动作", "stretching": "拉伸",
    "facing left": "朝左", "facing right": "朝右", "overhead view": "正上方俯视",
    "harem outfit": "阿拉伯风格服装", "harem pants": "灯笼裤", "hanfu": "汉服",
    "cheerleader uniform": "啦啦队服", "long dress": "长连衣裙", "flats": "平底鞋",
    "bikini": "比基尼", "bikini top": "比基尼上装", "bikini bottom": "比基尼下装",
    "slingshot swimsuit": "吊带泳衣", "playboy bunny": "兔女郎", "no shoes": "不穿鞋子",
    "leotard": "连体紧身衣", "rabbit ears": "兔耳", "fake animal ears": "仿制兽耳发箍",
    "detached collar": "独立领圈", "bowtie": "领结", "wrist cuffs": "腕部袖口",
    "rabbit tail": "兔尾", "black pantyhose": "黑色裤袜",
    "high heels": "高跟鞋",
    "maid": "女仆", "maid dress": "女仆连衣裙", "white apron": "白围裙",
    "maid headdress": "女仆头饰", "frilled sleeves": "荷叶边袖子", "miko": "巫女",
    "white kosode": "白色小袖上衣", "red hakama": "红袴", "wide sleeves": "宽袖",
    "gothic lolita": "哥特洛丽塔", "lolita dress": "洛丽塔连衣裙", "bonnet": "软帽",
    "lace trim": "蕾丝饰边", "frills": "褶边", "petticoat": "衬裙",
    "business suit": "职业套装", "suit jacket": "西装外套", "white shirt": "白衬衫",
    "pencil skirt": "铅笔裙", "trousers": "西装长裤", "tracksuit": "运动套装",
    "tracksuit jacket": "运动外套", "track pants": "运动长裤", "witch": "魔女",
    "witch dress": "魔女连衣裙", "robe": "长袍", "witch hat": "魔女帽", "cape": "披风",
    "knight": "骑士", "light armor": "轻甲", "breastplate": "胸甲",
    "pauldrons": "肩甲", "gauntlets": "护手", "armored skirt": "甲裙", "greaves": "护胫",
    "armored boots": "护甲靴", "nurse": "护士", "nurse dress": "护士连衣裙",
    "nurse shirt": "护士上衣", "nurse pants": "护士长裤", "nurse cap": "护士帽",
    "low heels": "低跟鞋", "nun": "修女", "nun habit": "修女长袍",
    "nun veil": "修女头纱", "wimple": "修女围巾", "hair covered": "遮住头发",
    "cross necklace": "十字架项链", "tabi": "足袋", "zori": "草履",
    "praying": "祷告", "hands clasped at chest": "胸前双手交握",
    "interlaced fingers": "十指交扣", "palms together at chest": "胸前合掌",
    "hands in frame": "双手入镜", "natarajasana": "舞王式", "dancer pose": "舞王式",
    "other knee bent": "另一侧膝盖弯曲", "raised foot behind back": "抬起的脚在背后",
    "both hands holding the same raised foot": "双手抓住同一只抬起的脚",
    "arms reaching behind": "双臂向后伸", "backbend": "后弯", "balancing": "保持平衡",
    "practice room": "练习室", "japanese garden": "日式庭院",
    "chinese courtyard": "中式庭院", "desert courtyard": "沙漠庭院",
    "detailed eyes": "精细眼睛", "beautiful detailed eyes": "精致眼睛",
    "detailed face": "精细面部", "detailed hands": "精细手部", "detailed feet": "精细脚部",
    "open eyes": "睁眼", "short bangs": "短刘海", "hair up": "盘起头发",
    "high ponytail": "高马尾", "low ponytail": "低马尾", "single braid": "单辫",
    "double bun": "双丸子头", "heterochromia": "异色瞳", "grey eyes": "灰瞳",
    "beautiful detailed face": "精致面部", "beautiful eyes": "美丽眼睛",
    "beautiful hands": "美丽双手", "detailed mouth": "精细嘴部",
    "detailed tongue": "精细舌部", "dilated pupils": "扩张瞳孔", "elf ears": "精灵耳",
    "expressive eyes": "传神眼睛", "eye highlights": "眼部高光", "wide eyes": "睁大眼睛",
    "iris": "虹膜", "irises": "虹膜", "pupils": "瞳孔",
    "adult woman": "成年女性", "relaxed expression": "放松表情",
    "large breasts": "较大胸型", "small breasts": "较小胸型",
    "medium breasts": "中等胸型", "flat chest": "平胸",
    "forehead mark": "额头印记", "forehead markings": "额头印记",
    "red forehead markings": "红色额头印记", "rear three-quarter view": "后侧四分之三视角",
    "downward-facing dog pose": "下犬式", "hands and feet grounded": "双手双脚着地",
    "palms spread": "手掌展开", "spine lengthened": "脊柱伸展",
    "balasana": "婴儿式", "child's pose": "婴儿式", "sitting on heels": "坐在脚跟上",
    "torso folded forward": "躯干前折", "forehead on floor": "额头贴地",
    "arms extended forward": "双臂前伸", "extended puppy pose": "小狗伸展式",
    "chest lowered": "胸部下沉", "dolphin pose": "海豚式",
    "forearms on floor": "前臂着地", "elbows under shoulders": "肘部位于肩下",
    "feet grounded": "双脚着地", "one-legged downward-facing dog pose": "单腿下犬式",
    "one foot grounded": "单脚着地", "other leg extended upward": "另一腿向上伸展",
    "cat pose": "猫式", "back rounded upward": "背部向上拱起", "chin tucked": "收下巴",
    "cow pose": "牛式", "back arched downward": "背部向下弯曲", "chest lifted": "抬胸",
    "reverse plank": "反向平板", "face up": "面朝上", "heels grounded": "脚跟着地",
    "palms on floor behind torso": "双手在躯干后方撑地", "arms straight": "双臂伸直",
    "torso aligned with legs": "躯干与双腿保持直线",
    **{f"{color} {kind}": f"{label}{zh}" for _id, color, label in COLORS
       for kind, zh in [("boots", "靴子"), ("sneakers", "运动鞋"), ("loafers", "乐福鞋"),
                        ("sandals", "凉鞋"), ("flats", "平底鞋"), ("bikini", "比基尼"),
                        ("bikini top", "比基尼上装"), ("bikini bottom", "比基尼下装"),
                        ("slingshot swimsuit", "吊带泳衣"), ("leotard", "连体紧身衣"),
                        ("maid dress", "女仆连衣裙"), ("lolita dress", "洛丽塔连衣裙"),
                        ("suit jacket", "西装外套"), ("pencil skirt", "铅笔裙"),
                        ("trousers", "西装长裤"), ("tracksuit jacket", "运动外套"),
                        ("track pants", "运动长裤"), ("witch dress", "魔女连衣裙"),
                        ("robe", "长袍"), ("light armor", "轻甲"), ("nurse dress", "护士连衣裙"),
                        ("nurse shirt", "护士上衣"), ("nurse pants", "护士长裤"),
                        ("nun habit", "修女长袍")]},
}

BASIC_TEMPLATE: dict[str, Any] = {
    "version": 1, "regions": REGIONS, "resources": {"hands": 2, "top": 1, "bottom": 1},
    "states": {
        "gender": "性别", "age": "年龄", "pose-group": "动作类别", "ground-pose": "地面动作",
        "view": "朝向", "fantasy": "异形特征", "eye-view": "眼睛可见状态",
        "outfit-family": "服装类别", "top-color": "上衣颜色", "footwear": "鞋袜状态",
        "place": "场所", "time": "时间",
    },
    "slots": [{"id": "color", "label": "颜色", "values": [
        {"id": id, "tag": tag, "label": label, "weight": 1} for id, tag, label in COLORS
    ]}],
    "style_tags": STYLE_TAGS, "glossary": GLOSSARY, "draw_order": DRAW_ORDER,
    "prompt_order": PROMPT_ORDER, "partitions": PARTITIONS,
    # Cleanup rules are last so ordinary additions cannot reintroduce forbidden details.
    "rules": [
        {"id": "ordinary-features", "label": "普通外貌移除长耳与角",
         "when": _state("fantasy", "ordinary"),
         "effects": {"remove_tags": [*EAR_TAGS, *HORN_TAGS],
                     "style_remove": [*EAR_TAGS, *HORN_TAGS]}},
        {"id": "elf-features", "label": "长耳外貌移除角",
         "when": _state("fantasy", "elf"),
         "effects": {"remove_tags": HORN_TAGS, "style_remove": HORN_TAGS}},
        {"id": "horn-features", "label": "有角外貌移除长耳",
         "when": _state("fantasy", "horns"),
         "effects": {"remove_tags": EAR_TAGS, "style_remove": EAR_TAGS}},
        {"id": "covered-hair", "label": "头发被完全遮挡时移除发型发色与刘海",
         "when": _not({"visible": "hair"}),
         "effects": {"remove_tags": HAIR_TAGS, "style_remove": HAIR_TAGS}},
        {"id": "one-eye", "label": "单眼可见时不描述双眼特征",
         "when": {"any": [_state("eye-view", "one"), _state("view", "side")]},
         "effects": {"remove_tags": ["heterochromia"], "style_remove": ["heterochromia"]}},
        {"id": "closed-eyes", "label": "闭眼时移除眼球与视线描述",
         "when": {"chosen": "expression.closed-eyes"},
         "effects": {"remove_tags": [*EYE_TAGS, *GAZE_TAGS]}},
        {"id": "closed-mouth", "label": "闭嘴时移除口腔细节",
         "when": {"not": {"visible": "mouth-interior"}},
         "effects": {"remove_tags": MOUTH_TAGS, "style_remove": MOUTH_TAGS}},
        {"id": "barefoot", "label": "赤脚时移除鞋袜",
         "when": _state("footwear", "barefoot"),
         "effects": {"remove_partitions": ["shoes", "legwear"],
                     "remove_tags": SHOE_TAGS, "style_remove": SHOE_TAGS}},
        {"id": "shod", "label": "穿鞋时移除赤脚与脚趾细节",
         "when": SHOD,
         "effects": {"remove_tags": ["barefoot", "no shoes", "toes", "toenail polish"],
                     "style_remove": ["barefoot", "no shoes", "toes", "toenail polish"]}},
        {"id": "shoeless", "label": "不穿鞋时保留袜子并移除鞋类",
         "when": _state("footwear", "shoeless"),
         "effects": {"remove_tags": [*FOOTWEAR_TAGS, "barefoot"],
                     "style_remove": [*FOOTWEAR_TAGS, "barefoot"]}},
        {"id": "socked-feet", "label": "穿袜时移除脚趾与趾甲细节",
         "when": {"any": [{"chosen": f"legwear.{id}"}
                          for id in ["white-socks", "black-socks", "tabi"]]},
         "effects": {"remove_tags": ["barefoot", "toes", "toenail polish"],
                     "style_remove": ["barefoot", "toes", "toenail polish"]}},
        {"id": "bunny-front-tail", "label": "正面不描述背后的兔尾",
         "when": {"all": [BUNNY, _state("view", "front")]},
         "effects": {"remove_tags": ["rabbit tail"], "style_remove": ["rabbit tail"]}},
        {"id": "bunny-back-bowtie", "label": "背面不描述胸前领结",
         "when": {"all": [BUNNY, _state("view", "back")]},
         "effects": {"remove_tags": ["bowtie"], "style_remove": ["bowtie"]}},
        *[{"id": f"bunny-hidden-{region['id']}",
           "label": f"{region['label']}不入镜时移除兔女郎配饰",
           "when": {"all": [BUNNY, _not({"visible": region["id"]})]},
           "effects": {"remove_tags": BUNNY_ACCESSORIES[region["id"]],
                       "style_remove": BUNNY_ACCESSORIES[region["id"]]}}
          for region in REGIONS if region["id"] in BUNNY_ACCESSORIES],
        *[{"id": f"{family}-hidden-{region}",
           "label": f"{family}配套细节不入镜时移除",
           "when": {"all": [_state("outfit-family", family), _not({"visible": region})]},
           "effects": {"remove_tags": tags, "style_remove": tags}}
          for family, regions in COSTUME_DETAILS.items() for region, tags in regions.items()],
        *[{"id": f"unselected-costume-hidden-{region}",
           "label": "身体不入镜时移除基础画风里的服饰部件",
           "when": {"all": [_not({"partition_drawn": "outfit-family"}),
                            _not({"visible": region})]},
           "effects": {"remove_tags": tags, "style_remove": tags}}
          for region, tags in {
              "upper": COSTUME_DETAILS["bikini"]["upper"],
              "lower": [tag for details in COSTUME_DETAILS.values()
                        for tag in details.get("lower", [])],
          }.items()],
        {"id": "nun-back-cross", "label": "背面不描述胸前十字架项链",
         "when": {"all": [_state("outfit-family", "nun"), _state("view", "back")]},
         "effects": {"remove_tags": ["cross necklace"], "style_remove": ["cross necklace"]}},
        {"id": "night-no-sunlight", "label": "夜晚移除阳光",
         "when": _state("time", "night"),
         "effects": {"remove_tags": SUNLIGHT_TAGS,
                     "style_remove": SUNLIGHT_TAGS}},
    ],
}


def basic_template() -> DatasetRecipe:
    return DatasetRecipe.model_validate(BASIC_TEMPLATE)


_IDENTITY_PARTITIONS = frozenset(
    pid for pid, grp in DEFAULT_PARTITION_GROUPS.items() if grp == "identity"
)
_IDENTITY_STATES = frozenset({"age", "gender", "fantasy", "eye-view"})


def _prune_identity_condition(cond: dict[str, Any] | None) -> dict[str, Any] | None:
    if cond is None:
        return None
    if "all" in cond:
        children = [c for c in (_prune_identity_condition(x) for x in cond["all"]) if c is not None]
        if not children:
            return None
        return children[0] if len(children) == 1 else {"all": children}
    if "any" in cond:
        children = [c for c in (_prune_identity_condition(x) for x in cond["any"]) if c is not None]
        if not children:
            return None
        return children[0] if len(children) == 1 else {"any": children}
    if "not" in cond:
        inner = _prune_identity_condition(cond["not"])
        return None if inner is None else {"not": inner}
    if "state" in cond and cond["state"] in _IDENTITY_STATES:
        return None
    if "chosen" in cond and cond["chosen"].split(".", 1)[0] in _IDENTITY_PARTITIONS:
        return None
    if "partition_drawn" in cond and cond["partition_drawn"] in _IDENTITY_PARTITIONS:
        return None
    return cond


def character_drawing_template() -> DatasetRecipe:
    """Random drawing template for a fixed character (ComfyUI LoRA / fixed OC).

    Omits innate identity partitions (hair, eyes, skin, body type, fantasy traits) while
    keeping framing, pose, direction, expression, outfit, footwear, accessories and scene.
    """
    data = copy.deepcopy(BASIC_TEMPLATE)
    data["states"] = {k: v for k, v in data["states"].items() if k not in _IDENTITY_STATES}
    data["draw_order"] = [p for p in data["draw_order"] if p not in _IDENTITY_PARTITIONS]
    data["prompt_order"] = [p for p in data["prompt_order"] if p not in _IDENTITY_PARTITIONS]

    partitions: list[dict[str, Any]] = []
    for part in data["partitions"]:
        if part["id"] in _IDENTITY_PARTITIONS:
            continue
        part["group"] = DEFAULT_PARTITION_GROUPS.get(part["id"], "other")
        part["when"] = _prune_identity_condition(part.get("when"))
        for opt in part["options"]:
            opt["when"] = _prune_identity_condition(opt.get("when"))
            mods = []
            for mod in opt.get("weight_mods", []):
                cleaned = _prune_identity_condition(mod.get("when"))
                if cleaned is not None:
                    mod["when"] = cleaned
                    mods.append(mod)
            opt["weight_mods"] = mods
            eff = opt.get("effects") or {}
            if "remove_partitions" in eff:
                eff["remove_partitions"] = [
                    p for p in eff["remove_partitions"] if p not in _IDENTITY_PARTITIONS
                ]
            if "remove_options" in eff:
                eff["remove_options"] = [
                    r for r in eff["remove_options"]
                    if r.split(".", 1)[0] not in _IDENTITY_PARTITIONS
                ]
            if "allow_options" in eff:
                eff["allow_options"] = {
                    k: v for k, v in eff["allow_options"].items()
                    if k not in _IDENTITY_PARTITIONS
                }
        partitions.append(part)
    data["partitions"] = partitions

    rules: list[dict[str, Any]] = []
    for rule in data["rules"]:
        cleaned = _prune_identity_condition(rule.get("when"))
        if cleaned is None:
            continue
        rule["when"] = cleaned
        eff = rule.get("effects") or {}
        if "remove_partitions" in eff:
            eff["remove_partitions"] = [
                p for p in eff["remove_partitions"] if p not in _IDENTITY_PARTITIONS
            ]
        rules.append(rule)
    data["rules"] = rules
    return DatasetRecipe.model_validate(data)
