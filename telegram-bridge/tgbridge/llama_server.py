"""Local summary model on llama.cpp (CUDA build) instead of Ollama (which runs gemma4 on CPU here).

One llama-server process per use: started on the first request, stopped by unload() (process end =
unload; the GPU memory is freed). A lock file keeps two jobs from starting two servers; a second job
sees loaded() == True ("busy") and waits. Interface matches what slack_summary needs:
loaded() / summarize() / unload(). OpenAI-compatible /v1/chat/completions, thinking off.
"""
import json
import logging
import os
import subprocess
import time
import urllib.request

log = logging.getLogger("tgbridge.llama")

TOOLS = os.path.join(os.path.expanduser("~"), ".orca", "bots", "bot", "tools", "llamacpp")
SERVER_EXE = os.path.join(TOOLS, "llama-server.exe")
MODEL_PATH = os.path.join(os.path.expanduser("~"), ".ollama", "models", "blobs",
                          "sha256-bb722270d54346adc198f213851dbe0207e87c3ecf2a0aff4d92262726215391")  # gemma4:12b
LOCK_PATH = os.path.join(TOOLS, "server.lock")
PORT = 8089
LOCK_STALE = 300          # a lock older than this is a crashed job's
START_TIMEOUT = 90        # health check after the process is spawned (the GPU wait is separate)
MIN_FREE_MIB = 11000      # gemma4:12b is ~8 GB; plus KV cache (-c 8192) and CUDA overhead
GPU_POLL = 5              # seconds between GPU free-memory checks
# Longest wait for the GPU to free up. slack_summary claims a message for CLAIM_TTL = 600 s and
# then lets another run take it, so this wait (plus the 30 s busy wait, the 90 s health check and
# the fetch) must stay well under that. 420 s leaves ~60 s of slack. A longer Ollama keep_alive
# (10 min) is covered by the caller's retry: the message is queued and retried every 5 minutes.
GPU_WAIT_MAX = 420


def gpu_free_mib():
    """Free GPU memory in MiB (largest across GPUs) from nvidia-smi, or None when it cannot be read."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return None
        free = []
        for line in r.stdout.strip().splitlines():
            used, total = (float(x) for x in line.split(","))
            free.append(total - used)
        return max(free) if free else None
    except Exception:
        return None


class ModelStartError(Exception):
    """The server could not be started; str() is a short reason fit for a reply."""


class LlamaServerModel:
    model = "gemma4:12b"

    def __init__(self, exe=SERVER_EXE, model_path=MODEL_PATH, port=PORT, lock_path=LOCK_PATH,
                 timeout=90, popen=subprocess.Popen, urlopen=urllib.request.urlopen, now=time.time,
                 gpu_free=gpu_free_mib, sleep=time.sleep, clock=time.monotonic,
                 min_free_mib=MIN_FREE_MIB, gpu_wait_max=GPU_WAIT_MAX, gpu_poll=GPU_POLL):
        self.exe, self.model_path, self.port, self.lock_path = exe, model_path, port, lock_path
        self.timeout, self.popen, self.urlopen, self.now = timeout, popen, urlopen, now
        self.gpu_free, self.sleep, self.clock = gpu_free, sleep, clock
        self.min_free_mib, self.gpu_wait_max, self.gpu_poll = min_free_mib, gpu_wait_max, gpu_poll
        self.proc = None
        self._held = False
        self._done = False

    # --- lock -------------------------------------------------------------------------------
    def _try_lock(self):
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if self.now() - os.path.getmtime(self.lock_path) > LOCK_STALE:
                    os.remove(self.lock_path)
                    return self._try_lock()
            except OSError:
                pass
            return False
        except OSError:
            return False
        with os.fdopen(fd, "w") as f:
            f.write(str(os.getpid()))
        return True

    def _unlock(self):
        try:
            os.remove(self.lock_path)
        except OSError:
            pass

    def _port_answers(self):
        try:
            with self.urlopen("http://127.0.0.1:%d/health" % self.port, timeout=2):
                return True
        except Exception:
            return False

    # --- interface used by slack_summary ---------------------------------------------------------
    def loaded(self):
        """True while the model is busy (someone else holds it). When free, this call takes the lock,
        so the caller owns the model until unload(). After unload() it is always False."""
        if self._done or self._held:
            return False
        if not self._try_lock():
            return True
        if self._port_answers():   # a server we did not start (manual run): do not touch it
            self._unlock()
            return True
        self._held = True
        return False

    def _wait_for_gpu(self):
        """Wait (never touching other models or processes) until min_free_mib of GPU memory is free.
        If the GPU cannot be queried the wait is skipped. Raises ModelStartError after gpu_wait_max."""
        t0 = self.clock()
        while True:
            free = self.gpu_free()
            if free is None or free >= self.min_free_mib:
                return
            if self.clock() - t0 >= self.gpu_wait_max:
                raise ModelStartError("GPU를 다른 모델이 점유 중이라 요약 모델을 시작하지 못함")
            log.info("waiting for GPU memory: %.0f MiB free, need %d", free, self.min_free_mib)
            if self._held:
                try:   # keep our lock fresh so a long wait is not mistaken for a crashed job (LOCK_STALE)
                    os.utime(self.lock_path)
                except OSError:
                    pass
            self.sleep(self.gpu_poll)

    def _start(self):
        if not os.path.isfile(self.exe) or not os.path.isfile(self.model_path):
            raise ModelStartError("모델 서버 파일이 없음")
        self._wait_for_gpu()
        out = subprocess.DEVNULL
        logf = None
        try:   # server output goes to llama-server.log next to the exe; fall back to DEVNULL
            logf = open(os.path.join(os.path.dirname(self.exe), "llama-server.log"), "ab")
            out = logf
        except OSError:
            pass
        try:
            self.proc = self.popen([self.exe, "-m", self.model_path, "-ngl", "99", "-c", "8192",
                                    "--port", str(self.port), "--host", "127.0.0.1", "--no-webui"],
                                   stdout=out, stderr=out, cwd=os.path.dirname(self.exe))
        except OSError as e:
            raise ModelStartError("모델 서버를 실행하지 못함(%s)" % type(e).__name__)
        finally:
            if logf is not None:
                logf.close()
        t0 = self.now()
        while self.now() - t0 < START_TIMEOUT:
            if self.proc.poll() is not None:
                raise ModelStartError("모델 서버가 시작 중 종료됨(코드 %s)" % self.proc.returncode)
            if self._port_answers():
                return
            time.sleep(0.5)
        raise ModelStartError("모델 서버 시작 시간 초과")

    def summarize(self, system, user):
        if not self._held:
            raise ModelStartError("모델을 선점하지 못함")
        if self.proc is None:
            self._start()
        body = {"model": "gemma4", "stream": False, "temperature": 0, "max_tokens": 700,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % self.port,
                                     data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with self.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return (data["choices"][0]["message"].get("content") or "")

    def unload(self):
        """Stop our server (frees the GPU) and release the lock. Verified in unload_ok()."""
        p, self.proc = self.proc, None
        if p is not None:
            p.terminate()
            try:
                p.wait(timeout=15)
            except Exception:
                p.kill()
                p.wait(timeout=15)
        if self._held:
            self._unlock()
        self._held, self._done = False, True
