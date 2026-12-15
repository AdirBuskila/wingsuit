import time
from wingsuit import control
from wingsuit.screen import Eyes
e = Eyes(); e.snapshot()
for _ in range(5):
    s = e.snapshot(); print(s.exe, len(s.elements), "controls", s.took_ms, "ms", len(s.render()), "chars")
print([ (w["exe"], w["min"]) for w in control.windows()])
