import json
import os
import tempfile
import unittest

from tgbridge.llama_server import LlamaServerModel, ModelStartError


class Proc:
    def __init__(self):
        self.alive, self.returncode = True, None

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        pass

    kill = terminate


class Resp:
    def __init__(self, body=b"{}"):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


class LlamaServer(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.exe = os.path.join(self.d.name, "s.exe")
        self.mp = os.path.join(self.d.name, "m.gguf")
        for p in (self.exe, self.mp):
            open(p, "w").close()
        self.lock = os.path.join(self.d.name, "l.lock")
        self.procs = []

    def model(self, up=True, **kw):
        def popen(*a, **k):
            p = Proc()
            self.procs.append(p)
            return p

        def urlopen(req, timeout=None):
            if isinstance(req, str) and "/health" in req:
                if not (up and self.procs):
                    raise OSError("down")
                return Resp()
            return Resp(json.dumps({"choices": [{"message": {"content": "요약"}}]}).encode())
        kw.setdefault("gpu_free", lambda: None)  # never query the real GPU in tests
        return LlamaServerModel(self.exe, self.mp, 1, self.lock, popen=popen, urlopen=urlopen, **kw)

    def test_start_summarize_unload_releases_lock(self):
        m = self.model()
        self.assertFalse(m.loaded())
        self.assertTrue(os.path.exists(self.lock))
        self.assertEqual(m.summarize("s", "u"), "요약")
        m.unload()
        self.assertFalse(self.procs[0].alive)
        self.assertFalse(os.path.exists(self.lock))
        self.assertFalse(m.loaded())  # verified free after unload

    def test_second_job_sees_busy(self):
        a, b = self.model(), self.model()
        self.assertFalse(a.loaded())
        self.assertTrue(b.loaded())
        a.unload()
        self.assertFalse(b.loaded())
        b.unload()

    def test_start_failure_has_reason(self):
        m = self.model(up=False)
        m.loaded()
        m.popen = lambda *a, **k: (_ for _ in ()).throw(OSError("x"))
        with self.assertRaises(ModelStartError):
            m.summarize("s", "u")
        m.unload()

    def gpu_model(self, readings, wait_max=60):
        """readings: free-MiB values returned in turn (last one repeats); fake clock advances on sleep."""
        t = [0.0]
        slept = []
        calls = []

        def gpu():
            calls.append(1)
            v = readings[min(len(calls) - 1, len(readings) - 1)]
            if isinstance(v, Exception):
                raise v
            return v

        def sleep(s):
            slept.append(s)
            t[0] += s
        m = self.model(gpu_free=gpu, sleep=sleep, clock=lambda: t[0], gpu_wait_max=wait_max, gpu_poll=5)
        return m, slept, calls

    def test_gpu_free_starts_immediately(self):
        m, slept, _ = self.gpu_model([16000])
        m.loaded()
        self.assertEqual(m.summarize("s", "u"), "요약")
        self.assertEqual(slept, [])
        self.assertEqual(len(self.procs), 1)
        m.unload()

    def test_gpu_busy_then_freed_waits_then_starts(self):
        m, slept, _ = self.gpu_model([1000, 1000, 12000])
        m.loaded()
        self.assertEqual(m.summarize("s", "u"), "요약")
        self.assertEqual(slept, [5, 5])
        self.assertEqual(len(self.procs), 1)
        m.unload()

    def test_gpu_busy_past_cap_raises_without_spawning(self):
        m, slept, _ = self.gpu_model([1000], wait_max=20)
        m.loaded()
        with self.assertRaises(ModelStartError) as cm:
            m.summarize("s", "u")
        self.assertIn("GPU", str(cm.exception))
        self.assertEqual(self.procs, [])
        self.assertEqual(sum(slept), 20)
        m.unload()

    def test_gpu_query_failure_falls_back_to_start(self):
        m, slept, _ = self.gpu_model([None])
        m.loaded()
        self.assertEqual(m.summarize("s", "u"), "요약")
        self.assertEqual(slept, [])
        self.assertEqual(len(self.procs), 1)
        m.unload()

    def test_default_gpu_query_failure_returns_none(self):
        import tgbridge.llama_server as ls
        orig = ls.subprocess.run
        ls.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("nvidia-smi"))
        try:
            self.assertIsNone(ls.gpu_free_mib())
        finally:
            ls.subprocess.run = orig

    def test_missing_files(self):
        os.remove(self.exe)
        m = self.model()
        m.loaded()
        with self.assertRaises(ModelStartError):
            m.summarize("s", "u")
        m.unload()


if __name__ == "__main__":
    unittest.main()
