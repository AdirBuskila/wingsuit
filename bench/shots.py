"""Holds the real hotkey and photographs the overlay. Run while the app runs with WINGSUIT_SHOW_IN_CAPTURE=1."""
import ctypes, sys, time
import mss, mss.tools
u = ctypes.windll.user32
def key(up): u.keybd_event(0xA3, 0x1D, 1 | (2 if up else 0), 0)
def shot(name):
    with mss.MSS() as s:
        m = s.monitors[1]; box = {"left": m["width"] // 2 - 420, "top": m["height"] - 330, "width": 840, "height": 330}
        im = s.grab(box); mss.tools.to_png(im.rgb, im.size, output=f"{sys.argv[1]}/{name}.png")
shot("idle"); key(False); time.sleep(0.6); shot("listening"); key(True); time.sleep(0.5); shot("after")
