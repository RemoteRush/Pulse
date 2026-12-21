"""Temporary Direct3D 11 swap chain to validate both counters on our own PID."""
import ctypes as c
import os
import struct
import subprocess
import sys
import time
import tkinter as tk

I, U, P = c.c_int32, c.c_uint32, c.c_void_p


def method(ptr,index,result,*args):
    table = c.cast(ptr,c.POINTER(c.POINTER(P))).contents
    return c.WINFUNCTYPE(result,P,*args)(table[index])


def device(root):
    root.update()
    hwnd = int(root.wm_frame(),0)
    desc = struct.pack("<12IQ4I",240,140,0,1,28,0,0,1,0,32,2,0,hwnd,1,4,0,0)
    swap,dev,ctx = P(),P(),P()
    fn = c.windll.d3d11.D3D11CreateDeviceAndSwapChain
    fn.argtypes = P,U,P,U,P,U,U,P,P,P,P,P
    result = fn(None,1,None,0,None,0,7,desc,c.byref(swap),c.byref(dev),None,c.byref(ctx))
    if result:
        raise OSError("D3D11 startup failed "+hex(result&0xffffffff))
    return swap,dev,ctx


def main():
    root = tk.Tk()
    root.title("Pulse Lite FPS check")
    root.geometry("120x75+10+10")
    swap,dev,ctx = device(root)
    present = method(swap,8,I,U,U)
    try:
        if sys.argv[1]=="--fixture":
            print(os.getpid(),int(root.wm_frame(),0),flush=True)
            deadline=time.monotonic()+6
            while time.monotonic()<deadline:
                root.update()
                if present(swap,0,0)!=0:
                    return 1
                time.sleep(1/96)
            return 0
        check = subprocess.Popen([sys.argv[1],str(os.getpid()),str(int(root.wm_frame(),0)),os.path.basename(sys.executable)],creationflags=subprocess.CREATE_NO_WINDOW,
                                 stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        stamp = last = time.monotonic()
        frames = 0
        while time.monotonic()-stamp<24 and check.poll() is None:
            root.update()
            # Keep the same window alive during a long simulated loading screen.
            if 5 <= time.monotonic()-stamp < 13:
                last=time.monotonic()
                frames=0
                time.sleep(.02)
                continue
            if present(swap,0,0)!=0:
                break
            frames += 1
            now = time.monotonic()
            if now-last>=1:
                print("Submitted",round(frames/(now-last),1),"FPS",flush=True)
                frames=0
                last=now
            time.sleep(1/96)
        output,_=check.communicate(timeout=15)
        print(output)
        return check.returncode
    finally:
        for ptr in (ctx,dev,swap):
            if ptr:
                method(ptr,2,U)(ptr)
        root.destroy()


if __name__=="__main__":
    if sys.argv[1]=="--cycles":
        with subprocess.Popen([sys.argv[2],os.path.basename(sys.executable)],stdin=subprocess.PIPE,
                              text=True,creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as check:
            for _ in range(2):
                with subprocess.Popen([sys.executable,__file__,"--fixture"],stdout=subprocess.PIPE,text=True) as game:
                    check.stdin.write(game.stdout.readline())
                    check.stdin.flush()
                    if game.wait(timeout=12):
                        raise RuntimeError("Renderer exited early")
                if check.poll() is not None:
                    break
            print(check.communicate(timeout=10)[0])
            raise SystemExit(check.returncode)
    raise SystemExit(main())
