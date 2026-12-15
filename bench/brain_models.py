"""Times one realistic request per model without touching the PC: actions are recorded, not run."""
import statistics as st, sys, threading, time
from wingsuit.actions import Result
from wingsuit.brain import Brain
from wingsuit.screen import Element, Snapshot

GMAIL = [("button","Compose"),("edit","Search mail"),("link","Inbox"),("link","Starred"),("link","Sent"),("link","Drafts"),
 ("row","Dana Levi, Lunch on Thursday?, 10:42"),("row","GitHub, [repo] CI failed on main, 09:15"),
 ("row","Bank, Your monthly statement, Dec 14"),("button","Archive"),("button","Refresh"),("button","Settings"),("button","Older")]
CASES = [("Open the email from Dana", lambda s: any(x.get("id") == 6 for x in s)),
 ("Search my mail for invoices from last month", lambda s: any(x.get("do") == "type" and "invoice" in x.get("text","").lower() for x in s)),
 ("Open Notepad and write a two line poem about rain", lambda s: s[0]["do"] == "open" and any(x.get("do") == "type" for x in s))]

class FakeHands:
    def __init__(self): self.abort, self.seen = threading.Event(), []
    def run(self, steps, snap): self.seen += steps; return Result(done=[s["do"] for s in steps])

def snap():
    return Snapshot(1, "Inbox - Gmail - Google Chrome", "chrome",
        [Element(i, k, n, (20, 30*i, 300, 30*i+24)) for i, (k, n) in enumerate(GMAIL)], ["Spotify", "Discord"])

for model, effort in [a.split(":") for a in sys.argv[1:]]:
    h = FakeHands(); b = Brain(h, model, effort); b.eyes.settled = lambda *a, **k: snap()
    t = time.perf_counter(); b.start(); print(f"\n{model} {effort}: connect {time.perf_counter()-t:.1f}s {b.problem}", flush=True)
    if b.problem: continue
    first, total = [], []
    for rnd in range(1):
        for text, good in CASES:
            h.seen = []; r = b.ask(text, snap())
            ok = bool(h.seen) and good(h.seen)
            first.append(r.first_action_ms); total.append(r.total_ms)
            print(f"  {'ok ' if ok else 'BAD'} first {r.first_action_ms:5} total {r.total_ms:5} calls {r.calls} | {text} -> {[ {k:v for k,v in s.items()} for s in h.seen]} | {r.text} {r.error} ${r.cost:.5f}", flush=True)
            time.sleep(1.5)
    print(f"  median first {st.median(first):.0f} ms, total {st.median(total):.0f} ms", flush=True)
