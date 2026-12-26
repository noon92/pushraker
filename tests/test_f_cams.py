"""A camera put right in Moonraker is asked again at once (fast)."""
import asyncio, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pushraker import component as C

def main():
    cls = next(v for v in vars(C).values() if isinstance(v, type)
               and "_on_webcams_changed" in vars(v))
    calls = []
    async def reload(why): calls.append("reload")
    async def again(): calls.append("again")
    me = types.SimpleNamespace(_ready_once=True, settings={"a": 1}, _closed=False,
                               _reload=reload, _cameras_again=again)
    asyncio.run(cls._on_webcams_changed(me))
    assert calls == ["reload", "again"], calls
    print("ok")

if __name__ == "__main__":
    main()
