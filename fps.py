"""Local game frame rates. No capture runs unless the visible HUD asks for FPS."""
from collections import deque
import atexit
import math
import os
import threading
import time


class FrameRates:
    """Keep separate one-second histories for the game's presentation surfaces."""
    def __init__(self):
        self.chains = {}
        self.latest = 0.

    def present(self,chain,timestamp):
        if not math.isfinite(timestamp) or timestamp < 0:
            return
        if chain not in self.chains:
            if len(self.chains)>=16:
                oldest = min(self.chains,key=lambda k:self.chains[k][-1])
                del self.chains[oldest]
            self.chains[chain] = deque(maxlen=8192)
        frames = self.chains[chain]
        if frames and timestamp <= frames[-1]:
            return
        if frames and timestamp-frames[-1]>1:
            frames.clear()
        frames.append(timestamp)
        self.latest = max(self.latest,timestamp)
        while len(frames)>2 and frames[1]<=timestamp-1:
            frames.popleft()

    def rate(self):
        # Main game and auxiliary windows can share a process. Adding their
        # frames together would overstate FPS. Prefer the most active surface.
        candidates = (frames for frames in self.chains.values()
                      if len(frames)>=3 and frames[-1]>=self.latest-.5
                      and frames[-1]-frames[0]>=.15)
        frames = max(candidates,key=lambda f:(len(f),f[-1]),default=None)
        if not frames:
            return None
        value = round((len(frames)-1)/(frames[-1]-frames[0]))
        return value if 0<value<10000 else None


class Counter:
    """The worker never holds references to Tk widgets or dashboard samples."""
    def __init__(self,target=None):
        self.target = target
        self.stop = threading.Event()
        self.warning = ''
        self.sample = None,0.
        self.thread = threading.Thread(target=self.run,name='Pulse FPS',daemon=True)
        # Also wait for a retiring session if Quit follows a toggle immediately.
        atexit.register(self.close,True)
        self.thread.start()

    def publish(self,value):
        self.sample = value,time.monotonic()

    def read(self):
        value,when = self.sample
        return value if not self.stop.is_set() and time.monotonic()-when<2.2 else None

    def run(self):
        try:
            if os.name=='nt':
                from win_fps import capture
            else:
                from linux_fps import capture
            capture(self.stop,self.publish,self.target)
        except PermissionError as exc:
            self.warning = str(exc) or 'Windows denied frame tracing.'
        except (OSError,ImportError,AttributeError,ValueError) as exc:
            self.warning = (f'Cannot start PresentMon. {exc}' if os.name=='nt'
                            else 'X11 Present is unavailable. Check libxcb-present and your display.')
        finally:
            self.publish(None)
            atexit.unregister(self.close)

    def close(self,wait=False):
        self.stop.set()
        if wait:
            self.thread.join(3)
