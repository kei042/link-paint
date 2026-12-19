# リンクペイント：ふつうの ペイントツール（paint_core）＋ Claude 連携（claude_link。既定で オン）。2026-12-10
# 起動：pythonw link_paint.pyw [開く 画像]。2 つ目を 起こすと、動いて いる 方の 窓を 出して（画像が あれば 開いて）終わる。
# 連携が オンの 時、× は 窓を 隠すだけ（裏で Claude の 画像を 待つ）。ファイル → 終了 で 止まる。
import json
import os
import socket
import sys
import threading
import tkinter as tk
from tkinter import messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paint_core import PaintCore  # noqa: E402
from claude_link import ClaudeLink  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "settings.json")
CONFIG = os.path.join(HERE, "config.json")  # 連携の 場所（README の とおり Claude に 書かせる）


def parse_args(argv):
    """[画像] [--config ファイル] [--watch フォルダ] [--save フォルダ] [--marks ファイル]"""
    out, img, i = {}, "", 0
    keys = {"--config": "config", "--watch": "watch_dir", "--save": "save_dir", "--marks": "marks_file"}
    while i < len(argv):
        a = argv[i]
        if a in keys and i + 1 < len(argv):
            out[keys[a]] = argv[i + 1]
            i += 2
            continue
        img = os.path.abspath(a)
        i += 1
    return img, out


def load_json(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}
PORT = 5391
APP_ID = "KeiGames.LinkPaint"  # スタートメニューの リンクペイント.lnk と 同じ


def load_settings():
    try:
        return json.load(open(SETTINGS, encoding="utf-8"))
    except Exception:
        return {}


def main():
    arg, opts = parse_args(sys.argv[1:])
    cfg_path = os.path.abspath(opts.pop("config", CONFIG))
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", PORT))
        lock.listen(4)
    except OSError:
        # もう 動いて いる：窓を 出す よう 頼んで 終わる
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=2) as s:
                s.sendall(("show\n" + arg).encode("utf-8"))
        except OSError:
            pass
        return

    st = load_settings()

    def save_st():
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)

    # タスクバーで python ではなく この アプリの アイコン・名前で 出す
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # tk の 窓を 作る 前に 呼ぶ
    except Exception:
        pass
    root = tk.Tk()
    try:
        root.iconbitmap(default=os.path.join(HERE, "icon.ico"))
        # 大きさごとに 描いた 物を 全部 渡す（Windows が 拡大率に 合う 物を 選ぶ。1 枚だと 縮めて 粗くなる）
        root._icons = [tk.PhotoImage(file=os.path.join(HERE, "icons", f"{z}.png")) for z in (16, 20, 24, 30, 32, 36, 40, 48, 64)]
        root._icons.append(tk.PhotoImage(file=os.path.join(HERE, "icon.png")))
        root.iconphoto(True, *root._icons)
    except Exception:
        pass

    def set_win_icon():
        """タスクバーは 大きい アイコンを 24 点（拡大率 100%）に 縮めて 出すので にじむ。
        ico から 画面の 拡大率に 合う 大きさの 手で 整えた 絵を そのまま 取り出して 窓に 渡す"""
        try:
            import ctypes
            from ctypes import wintypes as W
            u = ctypes.windll.user32
            u.LoadImageW.restype = W.HANDLE
            u.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, ctypes.c_int, ctypes.c_int, W.UINT]
            u.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
            u.SendMessageW.restype = W.LPARAM
            root.update_idletasks()
            hwnd = u.GetAncestor(root.winfo_id(), 2) or root.winfo_id()  # GA_ROOT：外の 窓
            dpi = u.GetDpiForWindow(hwnd) or 96
            ico = os.path.join(HERE, "icon.ico")
            load = lambda z: u.LoadImageW(None, ico, 1, z, z, 0x10)  # IMAGE_ICON・LR_LOADFROMFILE
            big, small = load(round(24 * dpi / 96)), load(round(16 * dpi / 96))
            if big:
                u.SendMessageW(hwnd, 0x80, 1, big)  # WM_SETICON・ICON_BIG
            if small:
                u.SendMessageW(hwnd, 0x80, 0, small)  # ICON_SMALL
            # 窓の 種類（クラス）の アイコンも 同じに（タスクバーが こちらを 使う 時が ある）
            u.SetClassLongPtrW.argtypes = [W.HWND, ctypes.c_int, ctypes.c_void_p]
            u.SetClassLongPtrW.restype = ctypes.c_void_p
            if big:
                u.SetClassLongPtrW(hwnd, -14, big)  # GCLP_HICON
            if small:
                u.SetClassLongPtrW(hwnd, -34, small)  # GCLP_HICONSM
            root._hicons = (big, small)
            # タスクバーの 名前・右クリックの 一番上・ピン留めを「リンクペイント」に（Python と 出さない）
            try:
                from win32com.propsys import propsys, pscon
                import pythoncom
                ps = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
                exe = sys.executable.replace("python.exe", "pythonw.exe")
                for k, v in ((pscon.PKEY_AppUserModel_ID, APP_ID),
                             (pscon.PKEY_AppUserModel_RelaunchCommand, f'"{exe}" "{os.path.join(HERE, "link_paint.pyw")}"'),
                             (pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, "リンクペイント"),
                             (pscon.PKEY_AppUserModel_RelaunchIconResource, os.path.join(HERE, "icon.ico") + ",0")):
                    ps.SetValue(k, propsys.PROPVARIANTType(v, pythoncom.VT_LPWSTR))
                ps.Commit()
            except Exception:
                pass
        except Exception:
            pass
    root.after(50, set_win_icon)
    root.bind("<Map>", lambda e: e.widget is root and root.after(30, set_win_icon), add="+")  # 隠して 出し直した 時も
    root.geometry("1280x820")
    core = PaintCore(root, st, save_st)
    link = ClaudeLink(core)
    cfg = load_json(cfg_path)
    cfg.update(opts)  # 引数が 勝つ

    def save_cfg(c):
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)

    link.save_cfg = save_cfg
    link.apply_cfg(cfg)
    link.set_on(st.get("claude_link", True))

    asks = []

    def serve():
        while True:
            try:
                conn, _ = lock.accept()
                with conn:
                    asks.append(conn.recv(4096).decode("utf-8", "ignore"))
            except OSError:
                return

    threading.Thread(target=serve, daemon=True).start()

    def take_asks():
        while asks:
            msg = asks.pop(0).split("\n", 1)
            root.deiconify()
            root.lift()
            root.focus_force()
            if len(msg) > 1 and msg[1]:
                core.open_path(msg[1])
        root.after(300, take_asks)

    take_asks()

    def quit_app():
        if core.ask_discard():
            root.destroy()

    def on_close():
        if link.on:
            root.withdraw()
        else:
            quit_app()

    fm = core.filemenu
    fm.add_separator()
    fm.add_command(label="終了", command=quit_app)
    root.protocol("WM_DELETE_WINDOW", on_close)
    if arg:
        core.open_path(arg, ask=False)
    elif link.on and link.files:
        link.open(link.files[0][2])
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # 落ちた 時は 理由を 見せる
        with open(os.path.join(HERE, "error.log"), "a", encoding="utf-8") as f:
            import traceback
            f.write(traceback.format_exc())
        messagebox.showerror("リンクペイント", str(ex))
