"""Layer 1 verification: dry-run static & Capstone disassembly gate."""

from __future__ import annotations

from dataclasses import dataclass

from ..assembly import disassemble
from ..platform.zfc_181 import BASE, DEFAULT_MAX_CAPACITY, crc16_ccitt, sha256


@dataclass(frozen=True)
class GateResult:
    passed: bool
    crc_ok: bool
    size: int
    sha256: str
    disassembled_spans: int
    errors: list[str]


def verify_build(
    image: bytes,
    report: dict,
    *,
    capacity: int = DEFAULT_MAX_CAPACITY,
    base: int = BASE,
) -> GateResult:
    """Verify patched EG image integrity and disassemble all declared code spans via Capstone."""
    errors: list[str] = []
    crc_ok = len(image) >= 4 and crc16_ccitt(image) == 0
    if not crc_ok:
        errors.append("Output EG CRC-16 residue is non-zero")
    if len(image) > capacity:
        errors.append(f"Output EG size {len(image)} exceeds capacity {capacity}")
    if len(image) != report.get("size"):
        errors.append(f"Report size mismatch: {len(image)} != {report.get('size')}")
    actual_sha = sha256(image)
    if actual_sha != report.get("sha256"):
        errors.append("Report SHA-256 mismatch")

    disasm_count = 0
    for edit in report.get("edits", []):
        if not edit.get("is_code"):
            continue
        off = int(edit["offset"], 16)
        sz = int(edit["size"])
        thumb = bool(edit.get("thumb", True))
        try:
            disassemble(image[off : off + sz], base + off, thumb=thumb)
            disasm_count += 1
        except Exception as exc:
            errors.append(f"Edit '{edit.get('name')}' failed Capstone decode: {exc}")

    for span in report.get("code_spans", []):
        va = int(span["va"], 16)
        sz = int(span["size"])
        thumb = bool(span.get("thumb", True))
        off = va - base
        if off < 0 or off + sz > len(image) - 2:
            errors.append(f"Code span '{span.get('name')}' out of image bounds")
            continue
        try:
            disassemble(image[off : off + sz], va, thumb=thumb)
            disasm_count += 1
        except Exception as exc:
            errors.append(f"Code span '{span.get('name')}' failed Capstone decode: {exc}")

    return GateResult(
        passed=len(errors) == 0,
        crc_ok=crc_ok,
        size=len(image),
        sha256=actual_sha,
        disassembled_spans=disasm_count,
        errors=errors,
    )
