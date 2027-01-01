from __future__ import annotations
import sys, time, queue, threading
from collections import defaultdict, deque
class RuntimeTelemetry:
    def __init__(self):
        self.reset()
    def reset(self):
        self.started_at = time.time()
        self.questions = 0
        self.correct = 0
        self.incorrect = 0
        self.ai_retries = 0
        self.blocked_actions = 0
        self.images_sent = 0
        self.last_context = 0
        self.ai_latencies = deque(maxlen=40)
        self.last_decision = {}
        self.last_validation = {}
        self.last_state = {}
        self.action_failures = defaultdict(deque)
    def snapshot(self):
        avg = sum(self.ai_latencies) / len(self.ai_latencies) if self.ai_latencies else 0.0
        return {
            "questions": self.questions, "correct": self.correct, "incorrect": self.incorrect,
            "ai_retries": self.ai_retries, "blocked_actions": self.blocked_actions,
            "images_sent": self.images_sent, "context": self.last_context,
            "avg_latency": round(avg, 1), "uptime_sec": int(time.time()-self.started_at),
        }


def create_diagnostic_bundle(reason: str, state: dict | None = None, decision: dict | None = None,
                             exc: Exception | None = None, page=None) -> Path:
    DIAGNOSTICS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    root = Path(tempfile.mkdtemp(prefix="wiseman_diag_"))
    try:
        safe_state = dict(state or {})
        safe_state.pop("cookies", None)
        (root/"summary.json").write_text(json.dumps({"created": datetime.datetime.now().isoformat(), "reason": reason,
            "telemetry": TELEMETRY.snapshot(), "hardware": detect_hardware_capabilities()}, indent=2), encoding="utf-8")
        (root/"observation.json").write_text(json.dumps(safe_state, indent=2, ensure_ascii=False), encoding="utf-8")
        (root/"decision.json").write_text(json.dumps(decision or TELEMETRY.last_decision, indent=2, ensure_ascii=False), encoding="utf-8")
        memory_summary = load_memory()
        if isinstance(memory_summary, dict):
            memory_summary = {k: ("[REDACTED]" if any(token in k.lower() for token in ("password", "api_key", "secret", "token", "credential")) else v) for k, v in memory_summary.items()}
        (root/"memory-summary.json").write_text(json.dumps(memory_summary, indent=2, ensure_ascii=False), encoding="utf-8")
        if exc:
            (root/"error.txt").write_text("".join(traceback.format_exception(exc)), encoding="utf-8")
        if page:
            # Collect a bounded, read-only DOM snapshot of submission controls.
            # Do not collect inputs' values, cookies, headers, or full page HTML.
            controls = []
            for frame_index, frame in enumerate(page.frames):
                try:
                    data = frame.evaluate(r"""() => [...document.querySelectorAll('button,[role="button"],input[type="submit"],input[type="radio"]')].slice(0,150).map(el => {
                      const r=el.getBoundingClientRect(), cs=getComputedStyle(el);
                      return {tag:el.tagName, type:el.getAttribute('type'), text:(el.innerText||el.getAttribute('aria-label')||'').trim().slice(0,100),
                        id:el.id, className:String(el.className||'').slice(0,160), disabled:!!el.disabled, ariaDisabled:el.getAttribute('aria-disabled'),
                        checked:!!el.checked, visible:r.width>0&&r.height>0&&cs.visibility!=='hidden'&&cs.display!=='none',
                        rect:{x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)},
                        hit:(()=>{let h=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return h?{tag:h.tagName,id:h.id,className:String(h.className||'').slice(0,100)}:null})()};
                    })""")
                    controls.append({"frame":frame_index,"url_path":frame.url.split('?')[0].split('#')[0],"controls":data})
                except Exception as snapshot_error:
                    controls.append({"frame":frame_index,"error":str(snapshot_error)[:250]})
            (root/"submit-controls.json").write_text(json.dumps(controls,indent=2,ensure_ascii=False),encoding="utf-8")
            try: page.screenshot(path=str(root/"current-screen.png"), full_page=False)
            except Exception: pass
        out = DIAGNOSTICS_DIR / f"wiseman-diagnostic-{stamp}.zip"
        shutil.make_archive(str(out.with_suffix("")), "zip", root)
        print(f"[Diagnostics] Exported sanitized bundle: {out}")
        return out
    finally:
        shutil.rmtree(root, ignore_errors=True)


class LogRouter:
    """Routes print() calls safely into both the GUI log queue and the real terminal."""

    def __init__(self, msg_queue: queue.Queue, mirror_stream=None):
        self.msg_queue = msg_queue
        self.mirror_stream = mirror_stream
        self._buf = ""

    def write(self, text: str) -> None:
        if not text:
            return
        if self.mirror_stream is not None:
            try:
                self.mirror_stream.write(text)
                self.mirror_stream.flush()
            except Exception:
                pass
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self.msg_queue.put(("log", line))

    def flush(self) -> None:
        if self.mirror_stream is not None:
            try:
                self.mirror_stream.flush()
            except Exception:
                pass
        if self._buf.strip():
            self.msg_queue.put(("log", self._buf.strip()))
            self._buf = ""


def install_network_audit(context):
    audit_file = BASE_DIR / "network-audit.jsonl"
    lock = threading.Lock()
    seen = set()
    def log(kind, request, response=None):
        try:
            from urllib.parse import urlsplit
            url = urlsplit(request.url)
            if url.scheme not in ("http", "https"):
                return
            if not (url.hostname or "").lower().endswith(("wiseman.com.hk", "wiseman.com")):
                return
            record = {"time": datetime.datetime.now().isoformat(timespec="milliseconds"),
                      "event": kind, "host": url.hostname, "path": url.path,
                      "method": request.method, "resource": request.resource_type}
            if response is not None:
                record["status"] = response.status
            with lock:
                audit_file.parent.mkdir(parents=True, exist_ok=True)
                with audit_file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as exc:
            print(f"[Network Audit] Capture error: {type(exc).__name__}")
    def attach(page):
        if id(page) in seen:
            return
        seen.add(id(page))
        page.on("request", lambda req: log("request", req))
        page.on("response", lambda resp: log("response", resp.request, resp))
    for pg in context.pages:
        attach(pg)
    context.on("page", attach)
    print(f"[Network Audit] Metadata-only capture enabled: {audit_file}")

