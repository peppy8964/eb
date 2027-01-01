"""Pure runtime display and action-signature formatting.

No browser, network, disk, or persistent-state side effects.
"""

def hardware_summary(info: dict) -> str:
    vram=(f"{info['vram_free_gb']:.1f} GB free of {info['vram_total_gb']:.1f} GB" if info.get('vram_free_gb') else f"about {info['vram_total_gb']:.1f} GB" if info.get('vram_total_gb') else "amount unavailable")
    return (f"Graphics: {info.get('gpu','Unknown')}\n"
            f"Graphics memory: {vram}\n"
            f"Computer memory: {info.get('ram_gb',0):.1f} GB\n"
            f"Recommended AI context limit: {info.get('recommended_ctx',4096)//1024}K\n"
            f"Detected using: {info.get('source','system information')}\n"
            f"{info.get('warning','')}").strip()


def _action_signature(state: dict, meta: dict, kind: str, value="") -> str:
    page = state.get("url", "").split("?")[0]
    step = state.get("lesson_progress", {}).get("current_step", "Unknown")
    return f"{page}|{step}|target={meta.get('id')}|{kind}|{meta.get('text','')[:80]}|{value}"
