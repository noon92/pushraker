"""Connection lost was sent after 10 min; the owner raises reconnect_minutes
to 30 (or the clock steps back) while the printer is away; it answers after
20 min: Connection restored must still follow."""
import asyncio, sys
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "src"))
from pushraker import component as m
cls = next(v for v in vars(m).values()
           if isinstance(v, type) and "_on_reconnected" in vars(v))
class S:
    _lost_task = None; _lost_announced = True; _closed = False
    _ready_once = True; _lost_kept = 1000.; reconnect_minutes = 30
    out = []; kept = "unchanged"
    def _low_load(self): pass
    def _spawn(self, c): self.out.append(1); c.close()
    def _send_restored(self, s, since): return asyncio.sleep(0)
    def _lost_keep(self, v): self.kept = v
s = S()
asyncio.run(cls._on_reconnected(s, 1200.))
print("restored sent:", bool(s.out), "kept:", s.kept)
sys.exit(0 if s.out else 1)
