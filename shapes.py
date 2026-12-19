"""図形・吹き出し・文字の 道具（PaintCore に つなぐ）

描いて いる 間と 確定 前は、キャンバスの 上の 形（軽い）で 見せる。
確定（Enter・ほかの 所を 押す・道具を 変える・保存）で、描いた 物の 層に 焼く（元に戻すで 消せる）。
"""
import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SHAPES = ("ellipse", "rect", "arrow", "line", "bubble", "text")
BOXED = ("ellipse", "rect", "bubble", "text")
FONT = "C:/Windows/Fonts/BIZ-UDGothicR.ttc"
HANDLE = 6  # つまみの 半分の 大きさ（画面の 点）


def rgba(h, a=255):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def font(px):
    try:
        return ImageFont.truetype(FONT, max(6, int(px)))
    except Exception:
        return ImageFont.load_default()


class Shapes:
    def __init__(self, core):
        self.c = core
        self.obj = None      # 確定 前の 形
        self.drag = None     # ("new"|"move"|"h", 番号, 始めの 点, 始めの obj)
        self.txt = None      # 文字を 打つ 欄
        self.win = None

    # ---- 形の 箱（画像の 座標） ----
    @staticmethod
    def norm(o):
        x0, y0, x1, y1 = o["box"]
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def sx(self, x, y):
        c = self.c
        return c.ox + x * c.z, c.oy + y * c.z

    def handles(self):
        o = self.obj
        if not o:
            return []
        if o["kind"] in ("line", "arrow"):
            x0, y0, x1, y1 = o["box"]
            return [(x0, y0), (x1, y1)]
        x0, y0, x1, y1 = self.norm(o)
        hs = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if o["kind"] == "bubble":
            hs.append(o["tail"])
        return hs

    # ---- マウス ----
    def down(self, e):
        c = self.c
        p = c.to_img(e)
        if self.obj:
            for i, (hx, hy) in enumerate(self.handles()):
                X, Y = self.sx(hx, hy)
                if abs(e.x - X) <= HANDLE + 2 and abs(e.y - Y) <= HANDLE + 2:
                    self.drag = ("h", i, p, dict(self.obj, box=tuple(self.obj["box"])))
                    return
            if self.inside(p):
                self.drag = ("move", 0, p, dict(self.obj, box=tuple(self.obj["box"])))
                return
            self.commit()
        kind = c.tool
        o = {"kind": kind, "box": (p[0], p[1], p[0], p[1]), "color": c.color, "fill": c.fill2,
             "mode": c.fill_mode.get(), "w": max(1, int(c.size.get() or 1)), "fs": max(6, int(c.fsize.get() or 24)), "text": ""}
        if kind == "bubble":
            o["tail"] = p
        self.obj = o
        self.drag = ("new", 0, p, None)
        self.show()

    def inside(self, p):
        o = self.obj
        if o["kind"] in ("line", "arrow"):
            x0, y0, x1, y1 = o["box"]
            dx, dy = x1 - x0, y1 - y0
            L = max(1e-6, dx * dx + dy * dy)
            t = max(0, min(1, ((p[0] - x0) * dx + (p[1] - y0) * dy) / L))
            d = math.hypot(p[0] - (x0 + t * dx), p[1] - (y0 + t * dy))
            return d * self.c.z <= 8
        x0, y0, x1, y1 = self.norm(o)
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

    def move(self, e):
        if not self.drag or not self.obj:
            return
        c = self.c
        p = c.to_img(e)
        how, i, p0, o0 = self.drag
        o = self.obj
        if how == "new":
            x0, y0 = o["box"][:2]
            x1, y1 = p
            if e.state & 0x4 and o["kind"] in ("ellipse", "rect", "bubble"):  # Ctrl：真円・正方形
                s = max(abs(x1 - x0), abs(y1 - y0))
                x1 = x0 + (s if x1 >= x0 else -s)
                y1 = y0 + (s if y1 >= y0 else -s)
            elif e.state & 0x4:  # Ctrl：線は 45 度 ごと
                a = round(math.atan2(y1 - y0, x1 - x0) / (math.pi / 4)) * (math.pi / 4)
                r = math.hypot(x1 - x0, y1 - y0)
                x1, y1 = x0 + r * math.cos(a), y0 + r * math.sin(a)
            o["box"] = (x0, y0, x1, y1)
            if o["kind"] == "bubble":
                bx0, by0, bx1, by1 = self.norm(o)
                o["tail"] = (bx0 + (bx1 - bx0) * 0.25, by1 + (by1 - by0) * 0.6)
        elif how == "move":
            dx, dy = p[0] - p0[0], p[1] - p0[1]
            b = o0["box"]
            o["box"] = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
            if o["kind"] == "bubble":
                o["tail"] = (o0["tail"][0] + dx, o0["tail"][1] + dy)
        else:
            if o["kind"] in ("line", "arrow"):
                b = list(o0["box"])
                b[i * 2], b[i * 2 + 1] = p
                o["box"] = tuple(b)
            elif i == 4:
                o["tail"] = p
            else:
                x0, y0, x1, y1 = self.norm(o0)
                if i in (0, 3):
                    x0 = p[0]
                else:
                    x1 = p[0]
                if i in (0, 1):
                    y0 = p[1]
                else:
                    y1 = p[1]
                o["box"] = (x0, y0, x1, y1)
        self.show()

    def up(self, _e):
        if not self.drag or not self.obj:
            return
        how = self.drag[0]
        self.drag = None
        o = self.obj
        x0, y0, x1, y1 = o["box"]
        if how == "new":
            small = abs(x1 - x0) * self.c.z < 4 and abs(y1 - y0) * self.c.z < 4
            if small:
                if o["kind"] in ("text", "bubble"):  # 押した だけ：決まった 大きさの 箱
                    w, h = o["fs"] * 8, o["fs"] * 2.6
                    o["box"] = (x0, y0, x0 + w, y0 + h)
                else:
                    self.obj = None
                    self.show()
                    return
            if o["kind"] == "bubble":
                bx0, by0, bx1, by1 = self.norm(o)
                o["tail"] = (bx0 + (bx1 - bx0) * 0.25, by1 + (by1 - by0) * 0.6)
            if o["kind"] in ("text", "bubble"):
                self.open_text()
        self.show()

    # ---- 文字を 打つ 欄 ----
    def open_text(self):
        c = self.c
        self.close_text(keep=True)
        o = self.obj
        t = tk.Text(c.cv, wrap="char", relief="flat", bd=0, undo=True, highlightthickness=1,
                    highlightbackground="#f0b848", highlightcolor="#f0b848", insertbackground=o["color"])
        t.insert("1.0", o["text"])
        t.bind("<KeyRelease>", lambda _e: self.take_text())
        t.bind("<Escape>", lambda _e: (self.commit(), "break")[1])
        t.bind("<Control-Return>", lambda _e: (self.commit(), "break")[1])
        self.txt = t
        self.show()
        t.focus_set()

    def take_text(self):
        if self.txt and self.obj:
            self.obj["text"] = self.txt.get("1.0", "end-1c")

    def close_text(self, keep=False):
        if self.txt:
            if not keep:
                self.take_text()
            self.txt.destroy()
            self.txt = None
            self.c.cv.focus_set()

    def text_area(self, o):
        """文字を 置く 箱（画像の 座標）"""
        x0, y0, x1, y1 = self.norm(o)
        if o["kind"] == "bubble":
            m = max(o["w"], 2) + (y1 - y0) * 0.12
            return x0 + m + (x1 - x0) * 0.06, y0 + m, x1 - m - (x1 - x0) * 0.06, y1 - m
        return x0, y0, x1, y1

    # ---- 見せる（キャンバスの 上の 形） ----
    def show(self):
        c = self.c
        c.cv.delete("shape")
        o = self.obj
        if not o:
            if self.txt:
                self.close_text()
            return
        # 本番と 同じ 絵を その 範囲だけ 作って 重ねる（見た目が 確定 後と そろう）
        img, (ix, iy) = self.render(o, with_text=self.txt is None)
        if img is not None:
            w, h = max(1, round(img.width * c.z)), max(1, round(img.height * c.z))
            if w * h <= 6_000_000:
                from PIL import ImageTk
                im = img.resize((w, h), Image.NEAREST if c.z >= 1 else Image.BOX)
                self._tk = ImageTk.PhotoImage(im)
                X, Y = self.sx(ix, iy)
                c.cv.create_image(X, Y, image=self._tk, anchor="nw", tags="shape")
        for hx, hy in self.handles():
            X, Y = self.sx(hx, hy)
            c.cv.create_rectangle(X - HANDLE, Y - HANDLE, X + HANDLE, Y + HANDLE, outline="#1a1424", fill="#f0b848", tags="shape")
        if o["kind"] in BOXED and not self.drag:
            x0, y0, x1, y1 = self.norm(o)
            X0, Y0 = self.sx(x0, y0)
            X1, Y1 = self.sx(x1, y1)
            c.cv.create_rectangle(X0, Y0, X1, Y1, outline="#f0b848", dash=(4, 3), tags="shape")
        if self.txt:
            a = self.text_area(o)
            X0, Y0 = self.sx(a[0], a[1])
            X1, Y1 = self.sx(a[2], a[3])
            fill = "#ffffff" if o["kind"] == "text" else ("#ffffff" if o["mode"] == "line" else o["fill"] if o["mode"] == "both" else o["color"])
            self.txt.config(font=("BIZ UDPGothic", -max(6, int(o["fs"] * c.z))), fg=o["color"] if o["mode"] != "fill" or o["kind"] == "text" else "#ffffff",
                            bg=fill)
            c.cv.create_window(X0, Y0, window=self.txt, anchor="nw", width=max(30, X1 - X0), height=max(20, Y1 - Y0), tags="shape")

    # ---- 絵に する ----
    def render(self, o, with_text=True):
        """形を 描いた 小さな RGBA と、その 左上（画像の 座標）"""
        k = o["kind"]
        w = o["w"]
        pts = [o["box"][:2], o["box"][2:]]
        if k == "bubble":
            pts.append(o["tail"])
        pad = w * 6 + 4
        X0 = math.floor(min(p[0] for p in pts) - pad)
        Y0 = math.floor(min(p[1] for p in pts) - pad)
        X1 = math.ceil(max(p[0] for p in pts) + pad)
        Y1 = math.ceil(max(p[1] for p in pts) + pad)
        if k == "text" or (k == "bubble" and with_text):
            Y1 += o["fs"] * 2
        W, H = X1 - X0, Y1 - Y0
        if W <= 0 or H <= 0 or W * H > 40_000_000:
            return None, (0, 0)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        col = rgba(o["color"])
        fillc = rgba(o["color"]) if o["mode"] == "fill" else rgba(o["fill"])
        line_on = o["mode"] in ("line", "both")
        fill_on = o["mode"] in ("fill", "both")
        L = lambda x, y: (x - X0, y - Y0)
        if k in ("ellipse", "rect"):
            x0, y0, x1, y1 = self.norm(o)
            b = (*L(x0, y0), *L(x1, y1))
            f = d.ellipse if k == "ellipse" else d.rectangle
            f(b, fill=fillc if fill_on else None, outline=col if line_on else None, width=w if line_on else 0)
        elif k in ("line", "arrow"):
            x0, y0, x1, y1 = o["box"]
            a, b = L(x0, y0), L(x1, y1)
            if k == "arrow":
                ang = math.atan2(b[1] - a[1], b[0] - a[0])
                hl = max(8, w * 4)
                hw = hl * 0.55
                bx, by = b[0] - hl * math.cos(ang), b[1] - hl * math.sin(ang)
                d.line([a, (bx, by)], fill=col, width=w)
                d.polygon([b, (bx + hw * math.sin(ang), by - hw * math.cos(ang)), (bx - hw * math.sin(ang), by + hw * math.cos(ang))], fill=col)
            else:
                d.line([a, b], fill=col, width=w)
            r = w / 2
            if w > 2:
                d.ellipse((a[0] - r, a[1] - r, a[0] + r, a[1] + r), fill=col)
                if k == "line":
                    d.ellipse((b[0] - r, b[1] - r, b[0] + r, b[1] + r), fill=col)
        elif k == "bubble":
            x0, y0, x1, y1 = self.norm(o)
            m = Image.new("L", (W, H), 0)
            md = ImageDraw.Draw(m)
            rad = max(2, min(x1 - x0, y1 - y0) * 0.3)
            md.rounded_rectangle((*L(x0, y0), *L(x1, y1)), radius=rad, fill=255)
            # しっぽ：箱の 中心から しっぽの 先へ、付け根の 幅は 箱の 短い 辺の 3 割
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            tx, ty = o["tail"]
            ang = math.atan2(ty - cy, tx - cx)
            bw = max(4, min(x1 - x0, y1 - y0) * 0.18)
            # 付け根は 箱の 中心（必ず 箱の 中。枠との 間に すき間を 作らない）。枠を 出る 所の 幅を 保つため 付け根を 広げる
            fx, fy = cx, cy
            dist = max(1.0, math.hypot(tx - cx, ty - cy))
            # 枠を 出る 所（中心から 枠までの 道のり）
            ex_t = min((x1 - x0) / 2 / max(1e-6, abs(math.cos(ang))), (y1 - y0) / 2 / max(1e-6, abs(math.sin(ang))))
            if dist > ex_t:
                bw = bw * dist / max(1.0, dist - ex_t)  # 枠の 所で 幅 bw に なる
            bw = min(bw, min(x1 - x0, y1 - y0) * 0.9)
            md.polygon([L(tx, ty), L(fx + bw * math.sin(ang), fy - bw * math.cos(ang)), L(fx - bw * math.sin(ang), fy + bw * math.cos(ang))], fill=255)
            if line_on:
                # 輪郭：枠と しっぽを それぞれ 太さ 2w の 線で 描き、あとで 中（枠＋しっぽ）を 抜く。
                # 付け根は 中で 消えるので、外の 線だけが 切れ目なく つながる
                ring = Image.new("L", (W, H), 0)
                rd = ImageDraw.Draw(ring)
                ex = w
                rd.rounded_rectangle((*L(x0 - ex, y0 - ex), *L(x1 + ex, y1 + ex)), radius=rad + ex, outline=255, width=2 * w)
                tri = [L(tx, ty), L(fx + bw * math.sin(ang), fy - bw * math.cos(ang)), L(fx - bw * math.sin(ang), fy + bw * math.cos(ang))]
                rd.line(tri + [tri[0]], fill=255, width=2 * w, joint="curve")
                for px, py in tri:
                    rd.ellipse((px - w, py - w, px + w, py + w), fill=255)
                ring = Image.composite(Image.new("L", (W, H), 0), ring, m)  # 中を 抜く
                im.paste(Image.new("RGBA", (W, H), col), mask=ring)
            if fill_on:
                im.paste(Image.new("RGBA", (W, H), fillc), mask=m)
        if k in ("text", "bubble") and with_text and o["text"]:
            a = self.text_area(o)
            f = font(o["fs"])
            tc = col if (k == "text" or o["mode"] != "fill") else (255, 255, 255, 255)
            y = a[1]
            maxw = max(1, a[2] - a[0])
            for para in o["text"].split("\n"):
                line = ""
                for ch in para:  # 箱の 幅で 折り返す（文字ごと）
                    if line and d.textlength(line + ch, font=f) > maxw:
                        d.text(L(a[0], y), line, font=f, fill=tc)
                        y += o["fs"] * 1.25
                        line = ch
                    else:
                        line += ch
                d.text(L(a[0], y), line, font=f, fill=tc)
                y += o["fs"] * 1.25
        return im, (X0, Y0)

    def commit(self):
        """確定：描いた 物の 層に 焼く（元に戻すで 消せる）"""
        o = self.obj
        if not o:
            return False
        self.take_text()
        self.close_text(keep=True)
        self.obj = None
        self.drag = None
        self.c.cv.delete("shape")
        if o["kind"] == "text" and not o["text"].strip():
            return False
        img, (x, y) = self.render(o)
        if img is None:
            return False
        c = self.c
        c.push_undo()
        layer = Image.new("RGBA", c.ink.size, (0, 0, 0, 0))
        layer.paste(img, (x, y))
        c.ink = Image.alpha_composite(c.ink, layer)
        c.mark_dirty()
        return True

    def cancel(self):
        self.close_text(keep=True)
        self.obj = None
        self.drag = None
        self.show()
