# リンクペイントの 本体（ふつうの ペイントツール。2026-12-10）
# 下地（開いた 画像・新しい 白い 紙）と、描いた 物の 層（ink）を 分けて 持つ。保存は 重ねた 物。
#   ペン・消しゴム・塗りつぶしは ink だけを 変える（消しゴムは 自分で 描いた 物だけを 消す＝元の 画像は 傷つけない）。
# 拡大は ドットの まま（NEAREST）。元に戻す・やり直しは ink の 写し。
import os
try:
    import ctypes
except Exception:
    ctypes = None
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog

from PIL import Image, ImageDraw, ImageFont, ImageTk
from shapes import Shapes, SHAPES

BG = "#15121c"
PANE = "#1e1a28"
TEXT = "#ece6f4"
SUB = "#9a90ac"
ACC = "#f0b848"
BTN = dict(bg="#2a2438", fg=TEXT, activebackground=ACC, activeforeground="#1a1424", relief="flat", padx=8, takefocus=0)
PALETTE = ["#000000", "#ffffff", "#7f7f7f", "#c3c3c3", "#ff2828", "#ff8a1e", "#ffe14a", "#3fbf4a",
           "#1fb5c8", "#2d6cdf", "#7a3fd1", "#ff6fb5", "#7a4a26", "#b97a57", "#22303c", "#f4e2c8"]
FILETYPES = [("画像", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"), ("すべて", "*.*")]
UNDO_MAX = 40
MEMO_R = 9  # メモの 印の 半径（画面の 点。拡大率に よらない）
MEMO_BG = (240, 184, 72, 255)
# ショートカット：id → (名前, 既定の キー)。一般的な お絵かきソフトに 合わせる。設定 → キー設定 で 変えられる
ACTIONS = {
    "pen": ("ペン", "B"), "erase": ("消しゴム", "E"), "fill": ("塗りつぶし", "G"), "pick": ("スポイト", "I"),
    "hand": ("手のひら", "H"), "undo": ("元に戻す", "Ctrl+Z"), "redo": ("やり直し", "Ctrl+Y"),
    "zoom_in": ("拡大", "+"), "zoom_out": ("縮小", "-"), "fit": ("ぴったり", "0"), "z1": ("1倍", "1"),
    "size_up": ("太く", "]"), "size_down": ("細く", "["),
    "new": ("新規", "Ctrl+N"), "open": ("開く", "Ctrl+O"), "save": ("保存", "Ctrl+S"), "save_as": ("別名で保存", "Ctrl+Shift+S"),
    "ellipse": ("円", "O"), "rect": ("長方形", "R"), "arrow": ("矢印", "A"), "line": ("直線", "L"),
    "memo": ("メモ", "M"),  # 吹き出し・文字は 外した（12-10。メモで コメントを 付ける）
    "mode_line": ("輪郭だけ", "Ctrl+1"), "mode_fill": ("塗りだけ", "Ctrl+2"), "mode_both": ("輪郭＋塗り", "Ctrl+3"),
}
MODES = (("line", "輪郭だけ"), ("fill", "塗りだけ"), ("both", "輪郭＋塗り"))
SYM = {"plus": "+", "minus": "-", "equal": "=", "bracketleft": "[", "bracketright": "]", "KP_Add": "+", "KP_Subtract": "-",
       "semicolon": ";", "colon": ":", "comma": ",", "period": ".", "slash": "/", "asciicircum": "^", "at": "@"}


IME_AUTO = [True]  # 設定「メモの時だけ日本語入力」（オフなら 日本語 入力を さわらない）


def set_ime(widget, on, force=False):
    """日本語 入力を 入れる／切る（Windows の imm32。その 部品の 窓に 対して）"""
    if not IME_AUTO[0] and not force:
        return
    try:
        import ctypes
        from ctypes import wintypes as W
        imm = ctypes.windll.imm32
        imm.ImmGetContext.argtypes = [W.HWND]
        imm.ImmGetContext.restype = W.HANDLE
        imm.ImmSetOpenStatus.argtypes = [W.HANDLE, W.BOOL]
        imm.ImmNotifyIME.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD]
        imm.ImmReleaseContext.argtypes = [W.HWND, W.HANDLE]
        h = widget.winfo_id()
        c = imm.ImmGetContext(h)
        if c:
            if not on:
                imm.ImmNotifyIME(c, 0x15, 4, 0)  # 打ちかけの 字は 捨てる
            if on is not None:
                imm.ImmSetOpenStatus(c, bool(on))
            imm.ImmReleaseContext(h, c)
    except Exception:
        pass


def ime_vk(widget):
    """日本語 入力が 受けた キーの 本当の キー（VK）。分からなければ 0"""
    try:
        import ctypes
        from ctypes import wintypes as W
        ctypes.windll.imm32.ImmGetVirtualKey.argtypes = [W.HWND]
        vk = ctypes.windll.imm32.ImmGetVirtualKey(widget.winfo_id()) or 0
        if vk and vk != 229:
            return vk
        # 分からなければ、今 押されて いる 英字・数字の キー（この 知らせの 時の キーの 状態）
        gks = ctypes.windll.user32.GetKeyState
        for v in list(range(65, 91)) + list(range(48, 58)):
            if gks(v) & 0x8000:
                return v
        return 0
    except Exception:
        return 0


PEN_CUR = "@" + os.path.join(os.path.dirname(os.path.abspath(__file__)), "pen.cur").replace("\\", "/")  # 先が左上のペン（12-10 ケイさん）

class NativeEdit:
    """Windows の 本物の 入力欄（RichEdit 50W）を Tk の 枠の 中に 置く 部品（2026-12-10）。
    Tk 8.6 は 日本語の 変換中の 字を 自分で 描けず 白い 別窓に 出るので、変換中の 字も 欄の 中に 同じ 字体で 出る
    Windows の 部品を 使う。tk.Text の 代わりに：get()・set()・clear()・has_focus()・focus()・pack()／grid()（枠）。
    窓の 知らせの 中から Tk は 呼べない（_tkinter の 鍵で 止まる）ので、キーと 出入りは 印に 置き、Tk の after で 拾う"""
    _lib = [None]

    def __init__(self, parent, width=56, height=3, bg="#15121c", fg=TEXT, font=("BIZ UDPGothic", 11),
                 on_ctrl_enter=None, on_escape=None, on_focus=None):
        import ctypes
        from ctypes import wintypes as W
        self.ct, self.W = ctypes, W
        u = self.u = ctypes.windll.user32
        u.CreateWindowExW.restype = W.HWND
        u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
        u.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        u.SendMessageW.restype = W.LPARAM
        u.MoveWindow.argtypes = [W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.BOOL]
        u.GetFocus.restype = W.HWND
        u.SetFocus.argtypes = [W.HWND]
        u.GetKeyState.restype = ctypes.c_short
        u.GetWindowTextLengthW.argtypes = [W.HWND]
        u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
        u.SetWindowTextW.argtypes = [W.HWND, W.LPCWSTR]
        u.DestroyWindow.argtypes = [W.HWND]
        g = ctypes.windll.gdi32
        g.CreateFontW.restype = W.HFONT
        g.CreateFontW.argtypes = [ctypes.c_int] * 5 + [W.DWORD] * 8 + [W.LPCWSTR]
        g.DeleteObject.argtypes = [W.HGDIOBJ]
        self.g = g
        cc = self.cc = ctypes.windll.comctl32
        self.PROC = ctypes.WINFUNCTYPE(W.LPARAM, W.HWND, W.UINT, W.WPARAM, W.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
        cc.SetWindowSubclass.argtypes = [W.HWND, self.PROC, ctypes.c_size_t, ctypes.c_size_t]
        cc.RemoveWindowSubclass.argtypes = [W.HWND, self.PROC, ctypes.c_size_t]
        cc.DefSubclassProc.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        cc.DefSubclassProc.restype = W.LPARAM
        if not NativeEdit._lib[0]:
            ctypes.windll.kernel32.LoadLibraryW.restype = W.HMODULE
            NativeEdit._lib[0] = ctypes.windll.kernel32.LoadLibraryW("msftedit.dll")
            if not NativeEdit._lib[0]:
                raise OSError("msftedit.dll を 読めない")
        self.on_ctrl_enter, self.on_escape, self.on_focus = on_ctrl_enter, on_escape, on_focus
        # 大きさは 今までの tk.Text（同じ 設定）と 同じに：仮に 作って 求める 大きさを 測る
        probe = tk.Text(parent, width=width, height=height, relief="flat", wrap="char", font=font)
        rw, rh = probe.winfo_reqwidth(), probe.winfo_reqheight()
        probe.destroy()
        self.frame = tk.Frame(parent, bg=bg, width=rw, height=rh, takefocus=0)
        self.frame.update_idletasks()
        WS = 0x40000000 | 0x10000000 | 0x00200000 | 0x0004 | 0x0040 | 0x1000  # CHILD・VISIBLE・VSCROLL・MULTILINE・AUTOVSCROLL・WANTRETURN
        self.hwnd = u.CreateWindowExW(0, "RICHEDIT50W", "", WS, 0, 0, rw, rh, self.frame.winfo_id(), None, None, None)
        if not self.hwnd:
            raise OSError("RichEdit を 作れない")
        S = u.SendMessageW
        S(self.hwnd, 0x0400 + 89, 1 | 4, 0)  # EM_SETTEXTMODE：TM_PLAINTEXT・TM_MULTILEVELUNDO（Ctrl+Z）
        S(self.hwnd, 0x0400 + 82, 100, 0)  # EM_SETUNDOLIMIT
        # 字体：Tk と 同じ 点の 大きさ（Tk の 拡大率で 点 → 画面の 点）
        px = round(abs(font[1]) * float(parent.tk.call("tk", "scaling"))) if font[1] > 0 else abs(font[1])
        self.hfont = g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, font[0])  # 普通の 太さ・CLEARTYPE
        S(self.hwnd, 0x0030, self.hfont, 1)  # WM_SETFONT
        S(self.hwnd, 0x0400 + 225, 4, 3)  # EM_SETZOOM：字を 4/3 倍（12-10 ケイさん「だいぶ小さい」）
        S(self.hwnd, 0x0400 + 67, 0, self._colorref(bg))  # EM_SETBKGNDCOLOR
        self._set_color(fg)
        S(self.hwnd, 0x00D3, 0x3, (2 << 16) | 2)  # EM_SETMARGINS 左右 2（tk.Text の 内側の 余白と 同じ くらい）
        self._evts = []  # 窓の 知らせ → Tk へ 渡す 印
        self._had = False
        self._proc = self.PROC(self._wndproc)
        cc.SetWindowSubclass(self.hwnd, self._proc, 1, 0)
        self.frame.bind("<Configure>", lambda e: u.MoveWindow(self.hwnd, 0, 0, e.width, e.height, True))
        self.frame.bind("<Destroy>", self._destroy)
        self._alive = True
        self.frame.after(30, self._poll)

    def _colorref(self, c):
        r, g_, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
        return r | (g_ << 8) | (b << 16)

    def _set_color(self, fg):
        ct, W = self.ct, self.W

        class CF2(ct.Structure):
            _fields_ = [("cbSize", W.UINT), ("dwMask", W.DWORD), ("dwEffects", W.DWORD), ("yHeight", W.LONG),
                        ("yOffset", W.LONG), ("crTextColor", W.DWORD), ("bCharSet", W.BYTE), ("bPitchAndFamily", W.BYTE),
                        ("szFaceName", W.WCHAR * 32), ("wWeight", W.WORD), ("sSpacing", ct.c_short),
                        ("crBackColor", W.DWORD), ("lcid", W.LCID), ("dwReserved", W.DWORD), ("sStyle", ct.c_short),
                        ("wKerning", W.WORD), ("bUnderlineType", W.BYTE), ("bAnimation", W.BYTE),
                        ("bRevAuthor", W.BYTE), ("bUnderlineColor", W.BYTE)]
        cf = CF2()
        cf.cbSize = ct.sizeof(CF2)
        cf.dwMask = 0x40000000  # CFM_COLOR
        cf.crTextColor = self._colorref(fg)
        for flag in (0, 4):  # SCF_DEFAULT・SCF_ALL
            self.u.SendMessageW(self.hwnd, 0x0400 + 68, flag, ct.addressof(cf))  # EM_SETCHARFORMAT

    def _wndproc(self, h, msg, wp, lp, _id, _ref):
        try:
            ctrl = self.u.GetKeyState(0x11) < 0
            if msg == 0x0100:  # WM_KEYDOWN
                if wp == 0x0D and ctrl:
                    self._evts.append("send")
                    return 0
                if wp == 0x1B:
                    self._evts.append("esc")
                    return 0
            elif msg == 0x0102 and (wp == 0x1B or (ctrl and wp in (0x0A, 0x0D))):  # WM_CHAR：上の キーの 字は 入れない
                return 0
            elif msg == 0x0082:  # WM_NCDESTROY
                self.cc.RemoveWindowSubclass(h, self._proc, 1)
        except Exception:
            pass
        return self.cc.DefSubclassProc(h, msg, wp, lp)

    def _poll(self):
        """Tk の 側で 印を 拾う（キー・出入り）"""
        if not self._alive:
            return
        ev, self._evts = self._evts, []
        has = self.has_focus()
        if has != self._had:
            self._had = has
            if self.on_focus:
                self.on_focus(has)
        for e in ev:
            f = self.on_ctrl_enter if e == "send" else self.on_escape
            if f:
                f()
        if self._alive:
            self.frame.after(30, self._poll)

    def _destroy(self, e):
        if e.widget is self.frame and self._alive:
            self._alive = False
            try:
                self.g.DeleteObject(self.hfont)
            except Exception:
                pass

    # tk.Text の 代わりの 呼び方
    def winfo_id(self):
        return self.hwnd  # set_ime が この 窓に 効く

    def after(self, *a):
        return self.frame.after(*a)

    def pack(self, **kw):
        self.frame.pack(**kw)

    def get(self):
        n = self.u.GetWindowTextLengthW(self.hwnd)
        b = self.ct.create_unicode_buffer(n + 1)
        self.u.GetWindowTextW(self.hwnd, b, n + 1)
        return b.value.replace("\r\n", "\n").replace("\r", "\n")

    def set(self, text):
        self.u.SetWindowTextW(self.hwnd, text.replace("\r\n", "\n").replace("\n", "\r\n"))
        self.u.SendMessageW(self.hwnd, 0x00B1, -1, -1)  # EM_SETSEL：カーソルを 最後へ

    def clear(self):
        self.u.SetWindowTextW(self.hwnd, "")
        self.u.SendMessageW(self.hwnd, 0x0400 + 84, 0, 0)  # EM_EMPTYUNDOBUFFER

    def has_focus(self):
        return bool(self._alive and self.u.GetFocus() == self.hwnd)

    def focus(self):
        self.u.SetFocus(self.hwnd)

    def unfocus(self, widget):
        """欄から 抜けて Tk の 部品へ（Tk に 任せず 窓の 鍵も 移す）"""
        self.u.SetFocus(widget.winfo_id())
        widget.focus_set()


def key_name(e):
    """押した キーを「Ctrl+Shift+S」の 形に。修飾キー だけなら 空"""
    k = e.keysym
    # 保険：日本語 入力が 入って いても 物理キー（keycode）で 決める
    vk = e.keycode
    if vk == 229:  # 日本語 入力が 受けた キー
        vk = ime_vk(e.widget)
        if vk:
            # 設定が オンなら 半角へ。オフなら 打ちかけの 字だけ 捨てる（日本語 入力の オン・オフは そのまま）
            if IME_AUTO[0]:
                set_ime(e.widget, False)
            else:
                set_ime(e.widget, None, force=True)
    if (65 <= vk <= 90 or 48 <= vk <= 57) and not (len(k) == 1 and k.isalnum()):
        k = chr(vk).lower() if vk >= 65 else chr(vk)
    if k in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Caps_Lock", "Win_L", "Win_R"):
        return ""
    sym = SYM.get(k)
    if sym is None and k.startswith("KP_") and k[3:].isdigit():
        sym = k[3:]
    name = sym or (k.upper() if len(k) == 1 else k)
    mods = []
    if e.state & 0x4:
        mods.append("Ctrl")
    if e.state & 0x20000:
        mods.append("Alt")
    if e.state & 0x1 and (sym is None and len(k) == 1 and k.isalpha() or len(k) > 1 and sym is None):
        mods.append("Shift")  # 記号は Shift を 数えない（+ は Shift が 要る 配列が ある）
    return "+".join(mods + [name])


# 新しい キャンバスの 背景。足す 時は ここに 1 行（名前, 塗る 色 RGBA）
BACKGROUNDS = {
    "white": ("白", (255, 255, 255, 255)),
    "clear": ("透明", (0, 0, 0, 0)),
}


def checker(w, h, cell=8):
    """透明な 所に 見せる 市松"""
    a, b = (205, 205, 210, 255), (150, 150, 158, 255)
    tile = Image.new("RGBA", (cell * 2, cell * 2), a)
    d = ImageDraw.Draw(tile)
    d.rectangle((cell, 0, cell * 2 - 1, cell - 1), fill=b)
    d.rectangle((0, cell, cell - 1, cell * 2 - 1), fill=b)
    out = Image.new("RGBA", (w, h))
    for y in range(0, h, cell * 2):
        for x in range(0, w, cell * 2):
            out.paste(tile, (x, y))
    return out


def hex_rgba(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


class PaintCore:
    """ふつうの ペイントツール。left には 横の 欄（連携など）を 足せる。hooks で 保存などを 差しかえられる"""

    def __init__(self, root, settings, save_settings):
        self.r = root
        self.st = settings
        self.save_st = save_settings
        self.base = None
        self.ink = None
        self.path = None
        self.dirty = False
        self.undo_s, self.redo_s = [], []
        self.z, self.ox, self.oy, self.fitmode = 1.0, 0.0, 0.0, "fit"
        self.tool = "pen"
        self.color = self.st.get("color", "#ff2828")
        self.size = tk.IntVar(value=int(self.st.get("size", 3)))
        self.last = None
        self.pan = None
        self.drawing = False
        self.pts = []
        self.tkimg = None
        # 連携が 差しこむ 所（None なら ふつうの 動き）
        self.on_save_hook = None  # (core) -> True なら 保存は 済んだ
        self.on_open_hook = None  # (core, path)
        self.title_extra = lambda: ""

        root.configure(bg=BG)
        self.menu = tk.Menu(root)
        fm = tk.Menu(self.menu, tearoff=0)
        fm.add_command(label="新規", accelerator="Ctrl+N", command=self.new_doc)
        fm.add_command(label="開く", accelerator="Ctrl+O", command=self.open_dialog)
        fm.add_separator()
        fm.add_command(label="保存", accelerator="Ctrl+S", command=self.save)
        fm.add_command(label="別名で保存", accelerator="Ctrl+Shift+S", command=self.save_as)
        self.menu.add_cascade(label="ファイル", menu=fm)
        self.filemenu = fm
        em = tk.Menu(self.menu, tearoff=0)
        em.add_command(label="元に戻す", accelerator="Ctrl+Z", command=self.do_undo)
        em.add_command(label="やり直し", accelerator="Ctrl+Y", command=self.do_redo)
        em.add_command(label="描いた物を全部消す", command=self.clear_ink)
        self.menu.add_cascade(label="編集", menu=em)
        vm = tk.Menu(self.menu, tearoff=0)
        for label, m in [("ぴったり", "fit"), ("1倍", 1), ("2倍", 2), ("4倍", 4), ("8倍", 8), ("16倍", 16)]:
            vm.add_command(label=label, command=lambda m=m: self.set_zoom(m))
        self.menu.add_cascade(label="表示", menu=vm)
        self.setm = tk.Menu(self.menu, tearoff=0)
        self.smooth = tk.BooleanVar(value=self.st.get("smooth", True))
        self.setm.add_checkbutton(label="なめらか（ペン・消しゴム）", variable=self.smooth,
                                  command=lambda: (self.st.__setitem__("smooth", self.smooth.get()), self.save_st()))
        self.menu.add_cascade(label="設定", menu=self.setm)
        root.config(menu=self.menu)

        bar = tk.Frame(root, bg=PANE)
        bar.pack(side="top", fill="x")
        self.tb = {}
        self.keys = {a: self.st.get("keys", {}).get(a, d) for a, (_n, d) in ACTIONS.items()}
        self.kbtn = {}  # キーを 名前の 後ろに 出す ボタン
        for t in ("pen", "erase", "fill", "pick", "hand"):
            b = tk.Button(bar, command=lambda t=t: self.set_tool(t), **BTN)
            b.pack(side="left", padx=2, pady=5)
            self.tb[t] = b
            self.kbtn[t] = b
        tk.Label(bar, text="太さ", bg=PANE, fg=SUB).pack(side="left", padx=(10, 2))
        tk.Spinbox(bar, from_=1, to=64, width=3, textvariable=self.size, bg=BG, fg=TEXT, buttonbackground=PANE, relief="flat",
                   command=self.keep_settings).pack(side="left")
        self.sw = tk.Label(bar, text="  ", bg=self.color, width=3, relief="solid", bd=1, cursor="hand2")
        self.sw.pack(side="left", padx=(10, 4))
        self.sw.bind("<Button-1>", lambda e: self.choose_color())
        pal = tk.Frame(bar, bg=PANE)
        pal.pack(side="left")
        for i, c in enumerate(PALETTE):
            l = tk.Label(pal, bg=c, width=2, height=1, relief="solid", bd=1, cursor="hand2")
            l.grid(row=i // 8, column=i % 8, padx=1, pady=1)
            l.bind("<Button-1>", lambda e, c=c: self.set_color(c))
        self.kbtn["undo"] = tk.Button(bar, command=self.do_undo, **BTN)
        self.kbtn["undo"].pack(side="left", padx=(12, 2))
        self.kbtn["redo"] = tk.Button(bar, command=self.do_redo, **BTN)
        self.kbtn["redo"].pack(side="left", padx=2)
        self.zl = tk.Label(bar, text="", bg=PANE, fg=ACC, width=6)
        self.zl.pack(side="right", padx=6)
        for label, m in [("8倍", 8), ("4倍", 4), ("2倍", 2), ("1倍", 1), ("ぴったり", "fit")]:
            b = tk.Button(bar, text=label, command=lambda m=m: self.set_zoom(m), **BTN)
            b.pack(side="right", padx=1)
            if m == "fit":
                self.kbtn["fit"] = b
            elif m == 1:
                self.kbtn["z1"] = b
        # 図形の 段：図形の 道具・輪郭と 塗りの 切りかえ・塗りの 色・字の 大きさ
        sbar = tk.Frame(root, bg=PANE)
        sbar.pack(side="top", fill="x")
        for t in ("ellipse", "rect", "arrow", "line", "memo"):
            b = tk.Button(sbar, command=lambda t=t: self.set_tool(t), **BTN)
            b.pack(side="left", padx=2, pady=(0, 5))
            self.tb[t] = b
            self.kbtn[t] = b
        self.fill_mode = tk.StringVar(value=self.st.get("fill_mode", "line"))
        self.mbtn = {}
        tk.Label(sbar, text="", bg=PANE).pack(side="left", padx=6)
        for m, _n in MODES:
            b = tk.Button(sbar, command=lambda m=m: self.set_mode(m), **BTN)
            b.pack(side="left", padx=1, pady=(0, 5))
            self.mbtn[m] = b
            self.kbtn["mode_" + m] = b
        self.fill2 = self.st.get("fill2", "#ffffff")
        tk.Label(sbar, text="塗りの色", bg=PANE, fg=SUB).pack(side="left", padx=(10, 2))
        self.sw2 = tk.Label(sbar, text="  ", bg=self.fill2, width=3, relief="solid", bd=1, cursor="hand2")
        self.sw2.pack(side="left", padx=(0, 4))
        self.sw2.bind("<Button-1>", lambda e: self.choose_fill2())
        self.fsize = tk.IntVar(value=int(self.st.get("fsize", 24)))  # 字の 道具は 外した（欄も 出さない）
        self.set_mode(self.fill_mode.get(), keep=False)
        self.shp = Shapes(self)
        self.show_keys()
        # 道具の 段の 下に、連携の 段を 入れる 場所
        self.extra_bar = tk.Frame(root, bg=PANE)
        self.extra_bar.pack(side="top", fill="x")

        self.body = tk.PanedWindow(root, orient="horizontal", bg=BG, sashwidth=4, bd=0)
        self.body.pack(fill="both", expand=True)
        self.cv = tk.Canvas(self.body, bg="#0c0a10", highlightthickness=0)
        self.body.add(self.cv)
        self.status = tk.Label(root, text="", bg=PANE, fg=SUB, anchor="w")
        self.status.pack(side="bottom", fill="x")

        cv = self.cv
        cv.bind("<Configure>", lambda e: self.set_zoom(self.fitmode) if self.fitmode else self.draw())
        cv.bind("<MouseWheel>", self.on_wheel)
        self.r.after(300, lambda: set_ime(self.cv, False))  # 起動 時は 半角
        cv.tag_bind("memo", "<Enter>", lambda e: self.memo_tip(True))
        cv.tag_bind("memo", "<Leave>", lambda e: self.memo_tip(False))
        cv.tag_bind("memo", "<Double-Button-1>", lambda e: (lambda n: n and self.edit_memo(n))(self.memo_at()))
        cv.bind("<ButtonPress-1>", self.on_down)
        cv.bind("<B1-Motion>", self.on_move)
        cv.bind("<ButtonRelease-1>", self.on_up)
        cv.bind("<Motion>", self.on_hover)
        for b in ("2", "3"):
            cv.bind(f"<ButtonPress-{b}>", lambda e: setattr(self, "pan", (e.x - self.ox, e.y - self.oy)))
            cv.bind(f"<B{b}-Motion>", self.on_pan)
            cv.bind(f"<ButtonRelease-{b}>", self.end_pan)
        # キーは 1 か所で 受ける（設定で 変えられる）。Space・Shift を 押して いる 間は 一時的な 手のひら
        self.temp_hand = False
        self.held = set()
        root.bind("<FocusOut>", lambda e: self.held.clear(), add="+")
        self.pan_job = None
        root.bind("<KeyPress>", self.on_key)
        root.bind("<KeyRelease>", self.on_key_up)
        self.setm.add_command(label="キー設定…", command=self.key_dialog)
        self.ime_auto = tk.BooleanVar(value=self.st.get("ime_memo", True))
        IME_AUTO[0] = self.ime_auto.get()

        def keep_ime():
            IME_AUTO[0] = self.ime_auto.get()
            self.st["ime_memo"] = IME_AUTO[0]
            self.save_st()
        self.setm.add_checkbutton(label="メモの時だけ日本語入力", variable=self.ime_auto, command=keep_ime)
        self.set_tool("pen")
        self.new_doc(ask=False, size=(320, 180))

    def key_ok(self, e):
        return e.widget.winfo_class() not in ("Entry", "Spinbox", "Text")

    # ---- 図形の 設定 ----
    def set_mode(self, m, keep=True):
        self.fill_mode.set(m)
        for k, b in self.mbtn.items():
            on = k == m
            b.config(bg=ACC if on else "#2a2438", fg="#1a1424" if on else TEXT)
        if keep:
            self.keep_shape_settings()
        o = getattr(self, "shp", None) and self.shp.obj
        if o and o["kind"] in ("ellipse", "rect", "bubble"):  # 選んで いる 形にも 効く
            o["mode"] = m
            self.shp.show()

    def choose_fill2(self):
        c = colorchooser.askcolor(self.fill2, parent=self.r)[1]
        if c:
            self.fill2 = c
            self.sw2.config(bg=c)
            self.keep_shape_settings()
            o = self.shp.obj
            if o:
                o["fill"] = c
                self.shp.show()

    def keep_shape_settings(self):
        self.st["fill_mode"] = self.fill_mode.get()
        self.st["fill2"] = self.fill2
        try:
            self.st["fsize"] = int(self.fsize.get())
        except Exception:
            pass
        self.save_st()

    def keep_settings(self):
        self.st["color"] = self.color
        try:
            self.st["size"] = int(self.size.get())
        except Exception:
            pass
        self.save_st()

    # ---- 文書 ----
    def ask_discard(self):
        """ほかへ 移る 前：まだ 保存して いない 変更が あれば 聞く"""
        if self.drawing:
            return False
        self.shp.commit()
        if not self.dirty:
            return True
        a = self.ask3()
        if a == "cancel":
            return False
        if a == "save":
            return self.save() is True
        return True

    def center(self, d):
        """小さい 窓を 親の 窓の 真ん中に 出す（全部の 窓で これを 使う）。
        組み立てて 大きさが 決まってから 置き、置いて から 見せる（左上に 一瞬 出ない）"""
        d.withdraw()
        d.update_idletasks()
        w, h = d.winfo_reqwidth(), d.winfo_reqheight()
        r = self.r
        r.update_idletasks()
        if r.state() == "normal" and r.winfo_rootx() > -10000:
            x = r.winfo_rootx() + (r.winfo_width() - w) // 2
            y = r.winfo_rooty() + (r.winfo_height() - h) // 2
        else:  # 親が 隠れて いる 時は 画面の 真ん中
            x, y = (d.winfo_screenwidth() - w) // 2, (d.winfo_screenheight() - h) // 2
        x = max(r.winfo_vrootx(), min(x, r.winfo_vrootx() + r.winfo_vrootwidth() - w))
        y = max(r.winfo_vrooty(), min(y, r.winfo_vrooty() + r.winfo_vrootheight() - h - 40))
        # 窓の 枠（題名の 帯）の ぶんを 引いて、中身の 真ん中を 親の 真ん中に そろえる（見えない まま 測る）
        d.attributes("-alpha", 0.0)
        d.geometry(f"+{x}+{y}")
        d.deiconify()
        d.update_idletasks()
        fx, fy = d.winfo_rootx() - d.winfo_x(), d.winfo_rooty() - d.winfo_y()
        if fx or fy:
            d.geometry(f"+{x - fx}+{y - fy}")
            d.update_idletasks()
        d.attributes("-alpha", 1.0)

    def ask3(self):
        """「保存」「保存しない」「やめる」（Enter＝保存、Esc＝やめる）"""
        d = tk.Toplevel(self.r, bg=PANE)
        d.title("リンクペイント")
        d.transient(self.r)
        d.resizable(False, False)
        tk.Label(d, text="保存していない変更があります。保存しますか？", bg=PANE, fg=TEXT, padx=20, pady=14).pack()
        res = {"v": "cancel"}
        def done(v):
            res["v"] = v
            d.destroy()
        b = tk.Frame(d, bg=PANE)
        b.pack(pady=(0, 12))
        tk.Button(b, text="保存  Enter", command=lambda: done("save"), bg=ACC, fg="#1a1424", relief="flat", padx=14).pack(side="left", padx=4)
        tk.Button(b, text="保存しない", command=lambda: done("discard"), **BTN).pack(side="left", padx=4)
        tk.Button(b, text="やめる  Esc", command=lambda: done("cancel"), **BTN).pack(side="left", padx=4)
        d.bind("<Return>", lambda _e: done("save"))
        d.bind("<Escape>", lambda _e: done("cancel"))
        self.center(d)
        d.attributes("-topmost", True)  # 必ず 手前に
        d.lift()
        d.focus_force()
        d.grab_set()
        self.ask_dlg = d
        self.r.wait_window(d)
        return res["v"]

    def set_doc(self, base, path):
        self.base = base.convert("RGBA")
        self.ink = Image.new("RGBA", self.base.size, (0, 0, 0, 0))
        self.path = path
        self.dirty = False
        self.undo_s, self.redo_s = [], []
        self.memos = []
        if getattr(self, "shp", None):
            self.shp.cancel()
        if hasattr(self, "on_doc_change"):
            self.on_doc_change()
        self.set_zoom("fit")
        self.update_title()

    def new_doc(self, ask=True, size=None, bg=None):
        if ask and not self.ask_discard():
            return
        if size is None:
            got = self.new_dialog()
            if not got:
                return
            size, bg = got
        bg = bg or self.st.get("new_bg", "white")
        self.set_doc(Image.new("RGBA", size, BACKGROUNDS.get(bg, BACKGROUNDS["white"])[1]), None)

    def new_dialog(self):
        """大きさと 背景を 選ぶ 窓。(大きさ, 背景) か None"""
        d = tk.Toplevel(self.r, bg=PANE)
        d.title("新規")
        d.transient(self.r)
        d.resizable(False, False)
        tk.Label(d, text="大きさ（横×縦）", bg=PANE, fg=TEXT).grid(row=0, column=0, padx=10, pady=(12, 4), sticky="w")
        sv = tk.StringVar(value=self.st.get("new_size", "320x180"))
        e = tk.Entry(d, textvariable=sv, width=12, bg=BG, fg=TEXT, insertbackground=TEXT, relief="flat")
        e.grid(row=0, column=1, padx=10, pady=(12, 4))
        tk.Label(d, text="背景", bg=PANE, fg=TEXT).grid(row=1, column=0, padx=10, pady=4, sticky="w")
        bv = tk.StringVar(value=self.st.get("new_bg", "white"))
        f = tk.Frame(d, bg=PANE)
        f.grid(row=1, column=1, padx=10, pady=4, sticky="w")
        for k, (label, _c) in BACKGROUNDS.items():
            tk.Radiobutton(f, text=label, value=k, variable=bv, bg=PANE, fg=TEXT, selectcolor=BG,
                           activebackground=PANE, activeforeground=ACC).pack(side="left")
        res = {}

        def ok(_e=None):
            try:
                w, h = [max(1, min(8192, int(v))) for v in sv.get().lower().replace("×", "x").split("x")]
            except Exception:
                messagebox.showerror("リンクペイント", "「320x180」の形で入力", parent=d)
                return
            self.st["new_size"], self.st["new_bg"] = f"{w}x{h}", bv.get()
            self.save_st()
            res["v"] = ((w, h), bv.get())
            d.destroy()

        b = tk.Frame(d, bg=PANE)
        b.grid(row=2, column=0, columnspan=2, pady=(8, 12))
        tk.Button(b, text="作る", command=ok, bg=ACC, fg="#1a1424", relief="flat", padx=14).pack(side="left", padx=4)
        tk.Button(b, text="やめる", command=d.destroy, **BTN).pack(side="left", padx=4)
        d.bind("<Return>", ok)
        d.bind("<Escape>", lambda _e: d.destroy())
        self.center(d)
        e.focus_set()
        e.select_range(0, "end")
        d.grab_set()
        self.r.wait_window(d)
        return res.get("v")

    def open_dialog(self):
        if not self.ask_discard():
            return
        p = filedialog.askopenfilename(filetypes=FILETYPES, parent=self.r)
        if p:
            self.open_path(p, ask=False)

    def open_path(self, p, ask=True):
        if ask and not self.ask_discard():
            return False
        try:
            im = Image.open(p)
            im.load()
        except Exception as ex:
            messagebox.showerror("リンクペイント", f"開けない画像\n{ex}", parent=self.r)
            return False
        self.set_doc(im, p)
        if self.on_open_hook:
            self.on_open_hook(self, p)
        return True

    def composite(self, memos=False):
        """下地＋描いた 層。memos＝メモの 番号の 印も 焼く（保存 する 時）"""
        out = Image.alpha_composite(self.base, self.ink)
        if memos and getattr(self, "memos", None):
            out = out.copy()
            d = ImageDraw.Draw(out)
            r = max(8, round(MEMO_R / max(self.z, 1e-6)))  # 保存した 時の 見た目と 同じ 大きさ（小さい 画像でも 読める 8 点 以上）
            try:
                f = ImageFont.truetype("C:/Windows/Fonts/BIZ-UDGothicB.ttc", max(8, round(r * 1.25)))
            except OSError:
                f = ImageFont.load_default()
            for m in self.memos:
                x, y = m["x"], m["y"]
                d.ellipse((x - r, y - r, x + r, y + r), fill=MEMO_BG, outline=(0, 0, 0, 255), width=max(1, r // 6))
                d.text((x, y), str(m["n"]), font=f, fill=(0, 0, 0, 255), anchor="mm")
        return out

    def save(self):
        """保存できたら True。やめたら False"""
        self.shp.commit()
        h = self.on_save_hook(self) if self.on_save_hook else False
        if h == "cancel":
            return False
        if h:
            return True
        if not self.path:
            return self.save_as()
        return self.write(self.path)

    def save_as(self):
        p = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg")],
                                         initialfile=os.path.basename(self.path) if self.path else "無題.png", parent=self.r)
        return self.write(p) if p else False

    def write(self, p):
        out = self.composite(memos=True)
        if p.lower().endswith((".jpg", ".jpeg")):
            out = out.convert("RGB")
        out.save(p)
        self.write_done(p)
        self.flash(f"保存：{os.path.basename(p)}")
        return True

    def write_done(self, p):
        # 保存した 物を 新しい 下地に（描いた 層は 空に。表示の 倍率は そのまま）
        self.base = self.composite()
        self.ink = Image.new("RGBA", self.base.size, (0, 0, 0, 0))
        self.undo_s, self.redo_s = [], []
        self.path, self.dirty = p, False
        self.update_title()
        self.draw()

    def update_title(self):
        name = os.path.basename(self.path) if self.path else "無題"
        self.r.title(f"{'*' if self.dirty else ''}{name} - リンクペイント{self.title_extra()}")
        if self.base:
            self.status.config(text=f"{self.base.width}×{self.base.height}  {self.path or ''}")

    def flash(self, msg):
        self.status.config(text=msg, fg="#7de08a")
        self.r.after(2500, lambda: (self.status.config(fg=SUB), self.update_title()))

    # ---- 元に戻す ----
    # ---- メモ（押した 所に 番号の 印。字は 印に 付けて Claude へ 字で 届ける） ----
    def memo_undo(self):
        self.undo_s.append(("memos", [dict(m) for m in self.memos]))
        del self.undo_s[:-UNDO_MAX]
        self.redo_s.clear()

    def add_memo(self, e):
        x, y = self.to_img(e)
        if not (0 <= x < self.base.width and 0 <= y < self.base.height):
            return
        X, Y = e.x, e.y
        self.cv.create_oval(X - MEMO_R, Y - MEMO_R, X + MEMO_R, Y + MEMO_R, outline=ACC, width=2, tags="memonew")
        t = self.text_dialog("メモ", "", ok="付ける", label="メモ（Claude に伝えること）")
        self.cv.delete("memonew")
        if t is None or not t.strip():
            return
        self.memo_undo()
        n = max([m["n"] for m in self.memos] + [0]) + 1
        self.memos.append({"n": n, "x": int(x), "y": int(y), "text": t})
        self.mark_dirty()

    def edit_memo(self, n):
        m = next((m for m in self.memos if m["n"] == n), None)
        if not m:
            return
        t = self.text_dialog(f"メモ {n}", m["text"], ok="付ける", label="メモ（空にすると消す）")
        if t is None or t == m["text"]:
            return
        self.memo_undo()
        if t.strip():
            m["text"] = t
        else:
            self.memos.remove(m)
        self.mark_dirty()

    def memo_at(self):
        for i in self.cv.find_withtag("current"):
            for tg in self.cv.gettags(i):
                if tg.startswith("memo_"):
                    return int(tg[5:])
        return None

    def draw_memos(self):
        self.cv.delete("memo")
        for m in getattr(self, "memos", []):
            X, Y = self.ox + (m["x"] + 0.5) * self.z, self.oy + (m["y"] + 0.5) * self.z
            tg = ("memo", f"memo_{m['n']}")
            self.cv.create_oval(X - MEMO_R, Y - MEMO_R, X + MEMO_R, Y + MEMO_R, fill="#f0b848", outline="#000000", width=1, tags=tg)
            self.cv.create_text(X, Y, text=str(m["n"]), fill="#000000", font=("BIZ UDPGothic", 9, "bold"), tags=tg)

    def memo_tip(self, show):
        self.cv.delete("memotip")
        n = self.memo_at() if show else None
        m = next((m for m in self.memos if m["n"] == n), None) if n else None
        if not m:
            return
        X, Y = self.ox + (m["x"] + 0.5) * self.z + MEMO_R + 6, self.oy + (m["y"] + 0.5) * self.z - MEMO_R
        t = self.cv.create_text(X + 6, Y + 4, text=f"{n}：{m['text']}", fill=TEXT, anchor="nw", width=320,
                                font=("BIZ UDPGothic", 10), tags="memotip")
        x0, y0, x1, y1 = self.cv.bbox(t)
        self.cv.tag_lower(self.cv.create_rectangle(x0 - 6, y0 - 4, x1 + 6, y1 + 4, fill=PANE, outline=ACC, tags="memotip"), t)

    def text_dialog(self, title, text="", ok="送る", label="コメント（空でも可）"):
        """字を 打つ 窓（保存の「送る」と メモで 同じ 部品）。複数行・改行 そのまま。Ctrl+Enter で 決める、Esc で やめる（None）"""
        d = tk.Toplevel(self.r, bg=PANE)
        d.title(title)
        d.transient(self.r)
        tk.Label(d, text=label, bg=PANE, fg=TEXT, anchor="w").pack(fill="x", padx=12, pady=(10, 2))
        res = {}

        def done(_e=None):
            res["v"] = t.get()
            d.destroy()
            return "break"
        # 入力欄は Windows の 本物の 部品（変換中の 字も 欄の 中に 出る。12-10）
        t = NativeEdit(d, width=56, height=7, on_ctrl_enter=done, on_escape=lambda: d.destroy())
        t.pack(padx=12, pady=4, fill="x")
        d.resizable(True, False)
        t.set(text)
        b = tk.Frame(d, bg=PANE)
        b.pack(pady=(4, 10))
        tk.Button(b, text=f"{ok}  Ctrl+Enter", command=done, bg=ACC, fg="#1a1424", relief="flat", padx=14).pack(side="left", padx=4)
        tk.Button(b, text="やめる  Esc", command=d.destroy, **BTN).pack(side="left", padx=4)
        d.bind("<Escape>", lambda _e: d.destroy())
        self.center(d)
        d.grab_set()
        d.after(30, t.focus)
        self.tdlg = d
        d.after(80, lambda: set_ime(t, True))  # 打つ 時だけ 日本語
        self.r.wait_window(d)
        # 閉じたら 半角に 戻して 絵の 窓へ（ショートカットが そのまま 効く）
        set_ime(self.cv, False)
        self.r.focus_force()  # 絵の 窓を 前に（キーが ほかの 窓へ 行かない）
        self.cv.focus_force()
        self.r.after(60, lambda: set_ime(self.cv, False))
        return res.get("v")

    def push_undo(self):
        self.undo_s.append(self.ink.copy())
        del self.undo_s[:-UNDO_MAX]
        self.redo_s.clear()

    def do_undo(self):
        # 確定 前の 図形・吹き出し・文字が 出て いれば、まず それを 消す（1 回で 1 つ）
        if getattr(self, "shp", None) and self.shp.obj:
            self.shp.cancel()
            return
        if self.undo_s:
            it = self.undo_s.pop()
            if isinstance(it, tuple):  # メモの 変化
                self.redo_s.append(("memos", self.memos))
                self.memos = it[1]
            else:
                self.redo_s.append(self.ink)
                self.ink = it
            self.mark_dirty()

    def do_redo(self):
        if self.redo_s:
            it = self.redo_s.pop()
            if isinstance(it, tuple):
                self.undo_s.append(("memos", self.memos))
                self.memos = it[1]
            else:
                self.undo_s.append(self.ink)
                self.ink = it
            self.mark_dirty()

    def clear_ink(self):
        if self.ink and self.ink.getbbox():
            self.push_undo()
            self.ink = Image.new("RGBA", self.base.size, (0, 0, 0, 0))
            self.mark_dirty()

    def mark_dirty(self):
        self.dirty = bool(self.undo_s) or bool(self.ink.getbbox())
        self.update_title()
        self.draw()

    # ---- 道具 ----
    # ---- キー ----
    def run_action(self, a):
        z = lambda f: (setattr(self, "fitmode", ""), self.zoom_at(f))
        {"pen": lambda: self.set_tool("pen"), "erase": lambda: self.set_tool("erase"), "fill": lambda: self.set_tool("fill"),
         "pick": lambda: self.set_tool("pick"), "hand": lambda: self.set_tool("hand"), "undo": self.do_undo, "redo": self.do_redo,
         "zoom_in": lambda: z(1.25), "zoom_out": lambda: z(0.8), "fit": lambda: self.set_zoom("fit"), "z1": lambda: self.set_zoom(1),
         "size_up": lambda: self.bump_size(1), "size_down": lambda: self.bump_size(-1),
         "new": self.new_doc, "open": self.open_dialog, "save": self.save, "save_as": self.save_as,
         **{t: (lambda t=t: self.set_tool(t)) for t in SHAPES if t in ACTIONS}, "memo": lambda: self.set_tool("memo"),
         "mode_line": lambda: self.set_mode("line"), "mode_fill": lambda: self.set_mode("fill"), "mode_both": lambda: self.set_mode("both")}[a]()

    def on_key(self, e):
        if e.keysym in ("Shift_L", "Shift_R", "space"):
            # 押しっぱなしの くり返しは 一番 先で 捨てる（移動の 知らせを 止めない）
            if e.keysym in self.held:
                return "break"
            self.held.add(e.keysym)
        if e.keysym in ("Shift_L", "Shift_R"):
            # Shift は 押して いるかを マウスの 知らせ（e.state）で 決める。ここは 形を 変える だけ（くり返しでは 何も しない）
            if not self.drawing and not self.pan and self.cv.cget("cursor") != "fleur":
                self.cv.config(cursor="fleur")
            return None
        if e.keysym == "space":
            if self.key_ok(e):
                if not self.temp_hand and not self.drawing:
                    self.temp_hand = True
                    self.cv.config(cursor="fleur")
                return "break"
            return None
        # 字を 打つ 欄（コメント欄 など）の 日本語 入力は さわらない（key_name の 保険で 日本語が 切れて いた。12-10）
        if not self.key_ok(e) and e.keycode == 229:
            return None
        name = key_name(e)
        if not name:
            return None
        if self.shp.obj and self.key_ok(e) and name in ("Return", "Delete", "Escape"):
            self.shp.commit() if name == "Return" else self.shp.cancel()
            return "break"
        if not self.key_ok(e) and not name.startswith("Ctrl"):
            return None
        for a, k in self.keys.items():
            if k == name:
                if a in ("undo", "redo") and not self.key_ok(e):
                    return None  # 字を 打つ 欄の 中は その 欄の 元に戻す だけ（絵は 戻さない）
                self.run_action(a)
                return "break"
        return None

    def on_key_up(self, e):
        self.held.discard(e.keysym)
        if e.keysym == "space":
            self.temp_hand = False
        if e.keysym in ("space", "Shift_L", "Shift_R") and not self.pan:
            # 動かして いる 途中は 形を 戻さない（離した 時に 戻す）
            self.r.after(40, self.restore_cursor)

    def restore_cursor(self):
        shift = ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000 if ctypes else 0
        if not self.pan and not self.temp_hand and not shift:
            self.set_tool(self.tool)

    def zoom_at(self, f):
        if not self.base:
            return
        cx, cy = self.cv.winfo_width() / 2, self.cv.winfo_height() / 2
        nz = max(0.05, min(64.0, self.z * f))
        self.ox = cx - (cx - self.ox) * nz / self.z
        self.oy = cy - (cy - self.oy) * nz / self.z
        self.z = nz
        self.draw()

    def bump_size(self, d):
        self.size.set(max(1, min(64, int(self.size.get() or 1) + d)))
        self.keep_settings()

    def show_keys(self):
        for a, b in self.kbtn.items():
            b.config(text=f"{ACTIONS[a][0]}  {self.keys[a]}")

    def key_dialog(self):
        """キー設定：「変える」を 押して キーを 押す。重なりは 赤で 知らせる"""
        d = tk.Toplevel(self.r, bg=PANE)
        d.title("キー設定")
        d.transient(self.r)
        keys = dict(self.keys)
        labs = {}
        note = tk.Label(d, text="", bg=PANE, fg="#ff6b6b")
        wait = {"a": None}

        def refresh():
            dup = {}
            for a, k in keys.items():
                dup.setdefault(k, []).append(a)
            bad = [v for v in dup.values() if len(v) > 1]
            for a, l in labs.items():
                on = wait["a"] == a
                l.config(text="キーを押す…" if on else keys[a], fg=ACC if on else ("#ff6b6b" if len(dup[keys[a]]) > 1 else TEXT))
            note.config(text="重なり：" + "、".join("・".join(ACTIONS[x][0] for x in v) for v in bad) if bad else "")
            ok_b.config(state="disabled" if bad else "normal")

        for i, (a, (name, _dk)) in enumerate(ACTIONS.items()):
            r_, c_ = i % 10, (i // 10) * 3
            tk.Label(d, text=name, bg=PANE, fg=TEXT, anchor="w", width=10).grid(row=r_, column=c_, padx=(12, 2), pady=2, sticky="w")
            labs[a] = tk.Label(d, text="", bg="#15121c", fg=TEXT, width=14)
            labs[a].grid(row=r_, column=c_ + 1, pady=2)
            tk.Button(d, text="変える", command=lambda a=a: (wait.__setitem__("a", a), refresh()), **BTN).grid(row=r_, column=c_ + 2, padx=(2, 12))
        note.grid(row=10, column=0, columnspan=9, padx=12, sticky="w")
        tk.Label(d, text="一時的な手のひら：Space か Shift を押している間（変えられない）。図形は Ctrl で真円・正方形・45 度", bg=PANE, fg=SUB).grid(row=11, column=0, columnspan=9, padx=12, sticky="w")

        def grab_key(e):
            if not wait["a"]:
                return None
            if e.keysym == "Escape":
                wait["a"] = None
            else:
                n = key_name(e)
                if not n or e.keysym in ("space",):
                    return "break"
                keys[wait["a"]] = n
                wait["a"] = None
            refresh()
            return "break"
        d.bind("<KeyPress>", grab_key)

        def ok():
            self.keys = keys
            self.st["keys"] = {a: k for a, k in keys.items() if k != ACTIONS[a][1]}
            self.save_st()
            self.show_keys()
            d.destroy()

        def reset():
            keys.update({a: dk for a, (_n, dk) in ACTIONS.items()})
            refresh()
        b = tk.Frame(d, bg=PANE)
        b.grid(row=12, column=0, columnspan=9, pady=10)
        ok_b = tk.Button(b, text="保存", command=ok, bg=ACC, fg="#1a1424", relief="flat", padx=14, takefocus=0)
        ok_b.pack(side="left", padx=4)
        tk.Button(b, text="初めに戻す", command=reset, **BTN).pack(side="left", padx=4)
        tk.Button(b, text="やめる", command=d.destroy, **BTN).pack(side="left", padx=4)
        refresh()
        self.center(d)
        d.focus_set()
        d.grab_set()
        self.keydlg = d

    def set_tool(self, t):
        if getattr(self, "shp", None) and self.shp.obj and t != self.tool:
            self.shp.commit()
        self.tool = t
        for k, b in self.tb.items():
            on = k == t
            b.config(bg=ACC if on else "#2a2438", fg="#1a1424" if on else TEXT)
        self.cv.config(cursor={"pen": PEN_CUR, "erase": "dotbox", "fill": "spraycan", "pick": "tcross", "hand": "fleur", "text": "xterm", "memo": "question_arrow"}.get(t, "crosshair"))
        return True

    def set_color(self, c):
        self.color = c
        self.sw.config(bg=c)
        self.keep_settings()
        if self.tool in ("erase", "pick", "hand"):
            self.set_tool("pen")

    def choose_color(self):
        c = colorchooser.askcolor(self.color, parent=self.r)[1]
        if c:
            self.set_color(c)

    def to_img(self, e):
        return ((e.x - self.ox) / self.z, (e.y - self.oy) / self.z)

    def stamp(self, a, b):
        d = ImageDraw.Draw(self.ink)
        col = (0, 0, 0, 0) if self.tool == "erase" else hex_rgba(self.color)
        w = max(1, int(self.size.get() or 1))
        if w == 1:
            d.line([tuple(map(int, a)), tuple(map(int, b))], fill=col, width=1)
            return
        # 線は 同じ 形の 点を 1 ドットずつ 押して いく（太い 線の はみ出しが 出ない）。太さ 1・2 は 四角、3 から 丸
        ax, ay, bx, by = int(a[0]), int(a[1]), int(b[0]), int(b[1])
        n = max(abs(bx - ax), abs(by - ay), 1)
        k0 = (w - 1) // 2
        for t in range(n + 1):
            x = round(ax + (bx - ax) * t / n)
            y = round(ay + (by - ay) * t / n)
            box = (x - k0, y - k0, x - k0 + w - 1, y - k0 + w - 1)
            (d.rectangle if w <= 2 else d.ellipse)(box, fill=col)

    def on_down(self, e):
        if not self.base:
            return
        p = self.to_img(e)
        if self.memo_at() is not None and not (e.state & 0x1) and not self.temp_hand:
            return  # メモの 印の 上：描かない（ダブルクリックで 直す）
        if self.tool == "memo" and not (e.state & 0x1) and not self.temp_hand:
            self.add_memo(e)
            return
        if self.tool == "hand" or self.temp_hand or (e.state & 0x1):  # Shift は マウスの 知らせで 見る。動かし方は H と 同じ
            self.pan = (e.x - self.ox, e.y - self.oy)
        elif self.tool in SHAPES:
            self.shp.down(e)
        elif self.tool in ("pen", "erase"):
            # 描いて いる 間は 点を 全部 ためて、画面には 軽い 線だけ。仕上げは 離した 時
            self.push_undo()
            self.drawing = True
            self.last = p
            self.pts = [p]
            self.spts = [e.x, e.y]
            w = max(1, int(self.size.get() or 1)) * self.z
            kw = dict(width=max(1, w), capstyle="round", joinstyle="round")
            if self.tool == "erase":
                kw.update(fill="#ffffff", stipple="gray50")
            else:
                kw.update(fill=self.color)
            self.live = self.cv.create_line(e.x, e.y, e.x + 0.01, e.y, smooth=self.smooth.get(), **kw)
        elif self.tool == "fill":
            self.fill_at(p)
        elif self.tool == "pick":
            x, y = int(p[0]), int(p[1])
            if 0 <= x < self.base.width and 0 <= y < self.base.height:
                r, g, b, _a = self.composite().getpixel((x, y))
                self.set_color(f"#{r:02x}{g:02x}{b:02x}")

    def on_move(self, e):
        if self.pan:
            self.on_pan(e)
        elif self.tool in SHAPES:
            self.shp.move(e)
        elif self.tool in ("pen", "erase") and self.last:
            p = self.to_img(e)
            self.pts.append(p)
            self.spts += [e.x, e.y]
            self.last = p
            self.cv.coords(self.live, *self.spts)

    # ---- なめらかな 線（中点を 使った 2 次ベジェ・丸い 端と 角・アンチエイリアス） ----
    SS = 4  # 細かく 描いて 縮める 倍率（アンチエイリアス）

    @staticmethod
    def curve(pts):
        """点を 中点で つなぐ 2 次ベジェで 細かい 点の 列に"""
        if len(pts) < 3:
            return list(pts)
        mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        out = [pts[0]]
        start = pts[0]
        for i in range(1, len(pts) - 1):
            end = mid(pts[i], pts[i + 1])
            ctl = pts[i]
            n = max(2, int((abs(end[0] - start[0]) + abs(end[1] - start[1])) * 2))
            for k in range(1, n + 1):
                t = k / n
                u = 1 - t
                out.append((u * u * start[0] + 2 * u * t * ctl[0] + t * t * end[0],
                            u * u * start[1] + 2 * u * t * ctl[1] + t * t * end[1]))
            start = end
        out.append(pts[-1])
        return out

    def render_stroke(self):
        """筆の 始まりの 絵（元に戻すの 写し）に、今の 線 全体を 描き 直す（線の 範囲だけ）"""
        snap = self.undo_s[-1]
        w = max(1, int(self.size.get() or 1))
        pts = self.curve(self.pts)
        pad = w / 2 + 2
        x0 = max(0, int(min(p[0] for p in pts) - pad))
        y0 = max(0, int(min(p[1] for p in pts) - pad))
        x1 = min(snap.width, int(max(p[0] for p in pts) + pad) + 1)
        y1 = min(snap.height, int(max(p[1] for p in pts) + pad) + 1)
        if x1 <= x0 or y1 <= y0:
            return
        S = self.SS
        mask = Image.new("L", ((x1 - x0) * S, (y1 - y0) * S), 0)
        d = ImageDraw.Draw(mask)
        # ドットの 中心（+0.5）に 合わせる
        sp = [((x - x0 + 0.5) * S, (y - y0 + 0.5) * S) for x, y in pts]
        r = w * S / 2
        if len(sp) > 1:
            d.line(sp, fill=255, width=max(1, round(w * S)), joint="curve")
        for x, y in (sp[0], sp[-1]) if len(sp) > 1 else sp:
            d.ellipse((x - r, y - r, x + r, y + r), fill=255)
        mask = mask.resize((x1 - x0, y1 - y0), Image.BOX)
        box = (x0, y0, x1, y1)
        part = snap.crop(box)
        if self.tool == "erase":
            a = part.getchannel("A")
            a = Image.composite(Image.new("L", a.size, 0), a, mask)
            part.putalpha(a)
        else:
            layer = Image.new("RGBA", part.size, hex_rgba(self.color)[:3] + (0,))
            layer.putalpha(mask)
            part = Image.alpha_composite(part, layer)
        self.ink.paste(part, box)

    def on_up(self, _e):
        if self.tool in SHAPES and not self.pan:
            self.shp.up(_e)
        if self.pan:
            self.end_pan()
            self.r.after(40, self.restore_cursor)
        if getattr(self, "drawing", False):
            self.drawing = False
            if self.smooth.get():
                self.render_stroke()
            else:
                for a, b in zip(self.pts, self.pts[1:] or self.pts):
                    self.stamp(a, b)
            self.pts = []
            self.mark_dirty()  # 画面を 描き 直す（軽い 線は 消える）
        self.last = None
        self.pan = None

    def fill_at(self, p):
        x, y = int(p[0]), int(p[1])
        if not (0 <= x < self.base.width and 0 <= y < self.base.height):
            return
        # 見えて いる 色（下地＋描いた 物）で 同じ 色の かたまりを 探し、描いた 物の 層に 塗る
        comp = self.composite()
        probe = comp.copy()
        mark = (1, 2, 3, 4) if comp.getpixel((x, y)) != (1, 2, 3, 4) else (5, 6, 7, 8)
        ImageDraw.floodfill(probe, (x, y), mark, thresh=0)
        # mark の 色に なった 所＝塗る 所
        mask = None
        for ch, v in zip(probe.split(), mark):
            m = ch.point(lambda q, v=v: 255 if q == v else 0)
            mask = m if mask is None else Image.composite(m, Image.new("L", probe.size, 0), mask)
        self.push_undo()
        self.ink.paste(Image.new("RGBA", self.ink.size, hex_rgba(self.color)), mask=mask)
        self.mark_dirty()

    # ---- 表示 ----
    def set_zoom(self, m):
        if not self.base:
            return True
        cw, ch = max(1, self.cv.winfo_width()), max(1, self.cv.winfo_height())
        self.fitmode = m
        self.z = min(cw / self.base.width, ch / self.base.height) if m == "fit" else float(m)
        self.ox = (cw - self.base.width * self.z) / 2
        self.oy = (ch - self.base.height * self.z) / 2
        self.draw()
        return True

    def on_wheel(self, e):
        if not self.base:
            return
        nz = max(0.05, min(64.0, self.z * (1.25 if e.delta > 0 else 0.8)))
        self.ox = e.x - (e.x - self.ox) * nz / self.z
        self.oy = e.y - (e.y - self.oy) * nz / self.z
        self.z = nz
        self.fitmode = ""
        self.draw()

    def on_pan(self, e):
        """動かして いる 間は 絵を 描き 直さず、表示の 位置 だけを 動かす（周りは 先に 描いて おく）"""
        if not self.pan:
            return
        self.ox, self.oy = e.x - self.pan[0], e.y - self.pan[1]
        if not self.pan_job:  # 続けて 来た 移動は 1 回に まとめて 映す
            self.pan_job = self.r.after_idle(self.pan_show)

    def pan_show(self):
        self.pan_job = None
        if not self.pan or not self.base:
            return
        d = getattr(self, "drawn", None)
        if d and getattr(self, "pan_ready", False) and self.base:
            ix0, iy0, ix1, iy1, item = d
            x0, y0, x1, y1 = self.view_box()
            inside = (x0 >= ix0 or ix0 == 0) and (y0 >= iy0 or iy0 == 0) and                      (x1 <= ix1 or ix1 == self.base.width) and (y1 <= iy1 or iy1 == self.base.height)
            if inside:
                self.cv.coords(item, self.ox + ix0 * self.z, self.oy + iy0 * self.z)
                self.draw_memos()
                if self.shp.obj:
                    self.shp.show()
                return
        self.draw(margin=0.6)  # 周りも 描いて おく
        self.pan_ready = True

    def end_pan(self, _e=None):
        if self.pan_job:
            self.r.after_cancel(self.pan_job)
            self.pan_job = None
        if self.pan or getattr(self, "pan_ready", False):
            self.pan = None
            self.pan_ready = False
            self.draw()

    def on_hover(self, e):
        if self.base:
            x, y = self.to_img(e)
            if 0 <= x < self.base.width and 0 <= y < self.base.height:
                self.zl.config(text=f"{round(self.z * 100)}%")
                self.status.config(text=f"{self.base.width}×{self.base.height}  ({int(x)}, {int(y)})  {self.path or ''}")

    def view_box(self, margin=0.0):
        """見えて いる 所（画像の 座標）。margin は 画面の 何倍 ぶん 外まで 足すか"""
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        mx, my = cw * margin, ch * margin
        return (max(0.0, (-self.ox - mx) / self.z), max(0.0, (-self.oy - my) / self.z),
                min(self.base.width, (cw - self.ox + mx) / self.z), min(self.base.height, (ch - self.oy + my) / self.z))

    def draw(self, margin=0.0):
        self.cv.delete("all")
        self.drawn = None
        self.zl.config(text=f"{round(self.z * 100)}%")
        if not self.base:
            return
        x0, y0, x1, y1 = self.view_box(margin)
        if x1 <= x0 or y1 <= y0:
            return
        ix0, iy0 = int(x0), int(y0)
        ix1, iy1 = min(self.base.width, int(x1) + 1), min(self.base.height, int(y1) + 1)
        box = (ix0, iy0, ix1, iy1)
        crop = Image.alpha_composite(self.base.crop(box), self.ink.crop(box))
        # 透明な 所は 市松（透けが 分かる）
        w = max(1, round((ix1 - ix0) * self.z))
        h = max(1, round((iy1 - iy0) * self.z))
        crop = crop.resize((w, h), Image.NEAREST if self.z >= 1 else Image.BOX)
        if crop.getextrema()[3][0] < 255:
            crop = Image.alpha_composite(checker(w, h), crop)
        self.tkimg = ImageTk.PhotoImage(crop)
        item = self.cv.create_image(self.ox + ix0 * self.z, self.oy + iy0 * self.z, image=self.tkimg, anchor="nw")
        self.drawn = (ix0, iy0, ix1, iy1, item)
        self.draw_memos()
        if getattr(self, "shp", None) and self.shp.obj:
            self.shp.show()
