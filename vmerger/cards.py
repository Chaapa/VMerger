"""Fixed local title templates. No model or subtitle markup in the filter graph."""

import re

_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
ScaledBorderAndShadow: yes
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: City,Segoe UI,104,&H00FFFAF5,&H00FFFFFF,&H9020150C,&H651B1308,-1,0,0,0,100,100,0,0,1,1.8,2,7,0,0,0,1
Style: Label,Segoe UI,35,&H0085DCFF,&H00FFFFFF,&H70100D07,&H90100D07,-1,0,0,0,100,100,3.8,0,1,1.3,1,7,0,0,0,1
Style: Shape,Arial,48,&H00FFFFFF,&H00FFFFFF,&H00949190,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _stamp(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def draw(path, clip, seconds, style, number):
    if style == "off":
        return False
    events = []

    def line(layer, a, b, font, cmd, label):
        if b - a < 0.6:
            return
        events.append(
            f"Dialogue: {layer},{_stamp(a)},{_stamp(b)},{font},,0,0,0,,"
            + "{"
            + cmd
            + r"\fad(180,240)}"
            + label
        )

    if clip.card and seconds >= 1:
        if not re.fullmatch(r"[a-zA-Zа-яА-ЯЁё0-9 ·–-]{1,38}", clip.card):
            raise ValueError("Invalid title")
        title = clip.card
        stop = min(seconds - 0.09, 3.65)
        if style == "quiet":
            line(2, 0.12, stop, "City", r"\pos(123,876)\fs70", title)
        elif clip.role in ("place", "return"):
            size = min(122, round(1690 / len(title)))
            width = round(max(435, min(1560, len(title) * size * 0.57 + 125)))
            label = ("ВОЗВРАЩЕНИЕ" if clip.role == "return" else "МАРШРУТ") + f"  /  {number:02d}"
            line(
                0,
                0.1,
                stop,
                "Shape",
                r"\pos(108,730)\1c&H1D130B&\alpha&H4D&\p1",
                f"m 0 0 l {width} 0 {width} 211 0 211",
            )
            line(1, 0.1, stop, "Shape", r"\pos(108,730)\1c&H79D9FF&\p1", "m 0 0 l 8 0 8 211 0 211")
            line(2, 0.13, stop, "Label", r"\pos(157,760)", label)
            line(2, 0.2, stop, "City", rf"\move(154,820,154,799,0,370)\fs{size}", title)
        else:
            width = round(135 + len(title) * 32)
            line(
                0,
                0.1,
                stop,
                "Shape",
                r"\pos(108,835)\1c&H1D130B&\alpha&H38&\p1",
                f"m 0 0 l {width} 0 {width} 101 0 101",
            )
            line(1, 0.1, stop, "Shape", r"\pos(108,835)\1c&H79D9FF&\p1", "m 0 0 l 8 0 8 101 0 101")
            line(2, 0.14, stop, "City", r"\pos(150,850)\fs60", title)
    for view in clip.cutaways:
        if view.memory:
            line(3, view.offset, view.offset + view.seconds, "Label", r"\pos(122,100)\bord2.5", "РАНЕЕ")
    if not events:
        return False
    path.write_text(_HEADER + "\n".join(events) + "\n", encoding="utf-8")
    return True
