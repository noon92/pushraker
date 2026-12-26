"""A "for 3 minutes" that turned false just before an orderly stop is
written at close (it was left "done" on disk: silent after the restart)."""
import json, os, sys, tempfile, time, types, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pushraker import component as comp


class Held:
    def __init__(self, when, done): self.when, self._d = when, done
    def done(self): return self._d


def fake(path, disk, holds):
    f = types.SimpleNamespace(
        _holds_path=path, _holds=holds, _holds_disk=dict(disk),
        _holds_saved_at=time.monotonic(), _holds_tried=dict(disk))
    f._holds_load = lambda: {}
    f.save = lambda **k: comp.PushNotifications._holds_save(f, **k)
    return f


class Closing(unittest.TestCase):
    def test_turned_false_is_written_at_close(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "held.json")
        f = fake(path, {"a": ("w", [0])}, {"a": Held("w", [])})
        f.save()                              # (waits: saved a moment ago)
        self.assertFalse(os.path.exists(path))
        f.save(closing=True)
        self.assertEqual(json.load(open(path)), {})

    def test_folder_gone_is_not_made_again(self):
        d = os.path.join(tempfile.mkdtemp(), "gone")
        f = fake(os.path.join(d, "held.json"), {"a": ("w", [0])}, {})
        f.save(closing=True)
        self.assertFalse(os.path.exists(d))


if __name__ == "__main__":
    unittest.main()
