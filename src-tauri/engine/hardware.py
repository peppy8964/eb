from __future__ import annotations
def _powershell_json(script: str, timeout: int = 8):
    raw = subprocess.check_output(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        text=True, timeout=timeout, errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).strip()
    return json.loads(raw) if raw else None


def _detect_registry_vram(gpu_name: str = "") -> tuple[float, str]:
    script = r"""
$items = Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Control\Video' -Recurse -ErrorAction SilentlyContinue |
  Where-Object { $_.PSChildName -eq '0000' } | ForEach-Object {
    $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
    $raw = $p.'HardwareInformation.qwMemorySize'
    if ($null -ne $raw) {
      if ($raw -is [byte[]]) {
        if ($raw.Length -ge 8) { $bytes=[BitConverter]::ToUInt64($raw,0) }
        elseif ($raw.Length -ge 4) { $bytes=[BitConverter]::ToUInt32($raw,0) }
        else { $bytes=0 }
      } else { $bytes=[uint64]$raw }
      [pscustomobject]@{Name=[string]$p.DriverDesc;Bytes=[uint64]$bytes}
    }
  }
$items | Sort-Object Bytes -Descending | ConvertTo-Json -Compress
"""
    try:
        data=_powershell_json(script)
        rows=data if isinstance(data,list) else ([data] if data else [])
        wanted=(gpu_name or "").lower()
        rows.sort(key=lambda r:int(r.get("Bytes") or 0),reverse=True)
        matches=[r for r in rows if wanted and str(r.get("Name") or "").lower() in wanted]
        row=(matches or rows)[0] if (matches or rows) else None
        value=int((row or {}).get("Bytes") or 0)
        if value >= 1024**3: return round(value/1024**3,1),str((row or {}).get("Name") or "Windows graphics driver")
    except Exception: pass
    return 0.0,""


def _detect_dxdiag_vram(gpu_name: str = "") -> tuple[float, str]:
    tmp=Path(tempfile.gettempdir())/f"wiseman_dxdiag_{os.getpid()}.xml"
    try:
        subprocess.run(["dxdiag","/whql:off","/x",str(tmp)],timeout=18,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        raw=tmp.read_bytes()
        text=raw.decode("utf-16",errors="ignore") if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else raw.decode("utf-8",errors="ignore")
        choices=[]
        for block in re.findall(r"<DisplayDevice>(.*?)</DisplayDevice>",text,re.S|re.I):
            nm=re.search(r"<CardName>(.*?)</CardName>",block,re.S|re.I)
            mm=re.search(r"<DedicatedMemory>([0-9,]+)\s*MB",block,re.I)
            if mm: choices.append((float(mm.group(1).replace(',',''))/1024,(nm.group(1).strip() if nm else "DirectX adapter")))
        wanted=(gpu_name or "").lower(); matches=[x for x in choices if wanted and x[1].lower() in wanted]
        if matches or choices:
            gb,name=max(matches or choices,key=lambda x:x[0]); return round(gb,1),name
    except Exception: pass
    finally:
        try: tmp.unlink(missing_ok=True)
        except Exception: pass
    return 0.0,""


def detect_hardware_capabilities() -> dict:
    info={"os":platform.platform(),"cpu":platform.processor() or "Unknown processor","ram_gb":0.0,"gpu":"Graphics hardware not identified","gpu_vendor":"Unknown","vram_total_gb":0.0,"vram_free_gb":0.0,"recommended_ctx":4096,"source":"Windows system information","warning":""}
    try:
        import psutil; info["ram_gb"]=round(psutil.virtual_memory().total/1024**3,1)
    except Exception: pass
    for exe in ("nvidia-smi",r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
        try:
            out=subprocess.check_output([exe,"--query-gpu=name,memory.total,memory.free","--format=csv,noheader,nounits"],text=True,timeout=6,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).splitlines()[0]
            name,total,free=[x.strip() for x in out.split(',')[:3]]; info.update(gpu=name,gpu_vendor="NVIDIA",vram_total_gb=round(float(total)/1024,1),vram_free_gb=round(float(free)/1024,1),source="NVIDIA driver"); break
        except Exception: pass
    if info["gpu"]=="Graphics hardware not identified":
        try:
            data=_powershell_json("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json -Compress")
            rows=data if isinstance(data,list) else [data]; rows=[r for r in rows if r]
            rows.sort(key=lambda r:(2 if any(x in str(r.get('Name','')).lower() for x in ('radeon','nvidia')) else 1),reverse=True)
            item=rows[0]; name=str(item.get("Name") or "Windows display adapter"); vendor="AMD" if any(x in name.lower() for x in ('amd','radeon')) else "Intel" if 'intel' in name.lower() else "Unknown"; info.update(gpu=name,gpu_vendor=vendor)
            legacy=round(float(item.get("AdapterRAM") or 0)/1024**3,1)
            if 0 < legacy < 3.9: info["vram_total_gb"]=legacy
        except Exception: pass
    if info["vram_total_gb"]<=0:
        gb,name=_detect_registry_vram(info["gpu"])
        if gb: info.update(vram_total_gb=gb,source="AMD/Windows 64-bit driver memory value")
    if info["vram_total_gb"]<=0:
        gb,name=_detect_dxdiag_vram(info["gpu"])
        if gb: info.update(vram_total_gb=gb,source="DirectX diagnostics")
    v=info["vram_total_gb"]; info["recommended_ctx"]=32768 if v>=16 else 16384 if v>=12 else 8192 if v>=8 else 4096
    if not v: info["warning"]="The graphics card was found, but Windows did not provide its dedicated-memory amount."
    elif info["gpu_vendor"]=="AMD" and not info["vram_free_gb"]: info["warning"]="Total AMD graphics memory detected. Windows does not reliably expose live free VRAM for AMD, so no false zero-free value is shown."
    return info


def choose_adaptive_context(prompt: str, images: list[str], requested: int, hardware: dict | None = None) -> int:
    """Choose the smallest useful context. The selected profile remains a hard ceiling."""
    hw = hardware or detect_hardware_capabilities()
    approx_tokens = max(1024, len(prompt) // 4 + len(images) * 900)
    need = 4096 if approx_tokens <= 3000 else 8192 if approx_tokens <= 6500 else 16384 if approx_tokens <= 13000 else 32768 if approx_tokens <= 26000 else 65536
    return max(4096, min(requested, need, int(hw.get("recommended_ctx", requested))))

