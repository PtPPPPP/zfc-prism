"""Composable build Plan supporting both full EG builds and WLCP SD-card builds."""

from __future__ import annotations

from .patch import Edit, apply_patch
from .platform.zfc_181 import BASE, DEFAULT_MAX_CAPACITY, FIRMWARE, MODEL, STOCK_EG_SHA256, StockImage


class Plan:
    """Collect edits and an aligned code/data tail against a verified stock EG image."""

    def __init__(
        self,
        source: bytes,
        *,
        tail_base: int | None = None,
        cave_end: int | None = None,
        card: bool = False,
        resident: dict[str, int] | None = None,
        strict: bool = True,
    ):
        self.image = StockImage(source, strict=strict)
        self.source = self.image.data
        self.stock_end = self.image.base + len(self.source) - 2
        self.tail_base = self.stock_end if tail_base is None else tail_base
        if self.tail_base % 4 != 0:
            raise ValueError("Tail base must be 4-byte aligned")
        if cave_end is not None and cave_end <= self.tail_base:
            raise ValueError("cave_end must be greater than tail_base")
        self.cave_end = cave_end
        self.card = card
        self.resident: dict[str, int] = dict(resident or {})
        self.tail = bytearray()
        self.edits: list[Edit] = []
        self.ram_edits: list[tuple[int, bytes, bytes, str]] = []
        self.init_functions: list[int] = []
        self.code_spans: list[tuple[int, int, bool, str]] = []  # (va, len, thumb, name)
        self.features: dict = {}

    @property
    def address(self) -> int:
        return self.tail_base + len(self.tail)

    def alloc(self, data: bytes, *, is_code: bool = False, thumb: bool = True, name: str = "") -> int:
        addr = self.address
        raw = bytes(data)
        pad = (-len(raw)) % 4
        if self.cave_end is not None and addr + len(raw) + pad > self.cave_end:
            raise ValueError(
                f"Allocation '{name or hex(addr)}' ({len(raw) + pad} B) exceeds cave_end {self.cave_end:#x}"
            )
        self.tail.extend(raw)
        self.tail.extend(bytes(pad))
        if is_code and raw:
            for start, end in getattr(data, "thumb_ranges", [(0, len(raw))]):
                self.code_spans.append((addr+start, end-start, thumb, name or f"code@{addr:#x}"))
        return addr

    def put(self, address: int, data: bytes) -> None:
        offset = address - self.tail_base
        if offset < 0 or offset + len(data) > len(self.tail):
            raise ValueError("Write outside owned code/data tail")
        self.tail[offset : offset + len(data)] = data

    def edit(
        self,
        address: int,
        replacement: bytes,
        name: str,
        expected: bytes | None = None,
        *,
        is_code: bool = False,
        thumb: bool = True,
    ) -> None:
        rep = bytes(replacement)
        actual = self.image.read(address, len(rep))
        if expected is not None and actual != expected:
            raise ValueError(f"Unexpected stock bytes at {address:#x} ({name})")
        self.edits.append(
            Edit(
                offset=self.image.rom(address, len(rep)) - self.image.base,
                expected=actual,
                replacement=rep,
                name=name,
                is_code=is_code,
                thumb=thumb,
            )
        )

    def ram_edit(self, address: int, replacement: bytes, expected: bytes, name: str) -> None:
        if not self.card:
            raise ValueError(f"{name}: ram_edit is only valid in SD-card builds")
        rep, exp = bytes(replacement), bytes(expected)
        if not rep or len(rep) != len(exp):
            raise ValueError(f"{name}: RAM edit sizes differ or empty")
        self.ram_edits.append((address, exp, rep, name))

    def on_load(self, function_va: int) -> None:
        if not self.card:
            raise ValueError("on_load is only valid in SD-card builds")
        self.init_functions.append(function_va)

    def copy_table(self, address: int, size: int, patches: tuple[tuple[int, bytes, bytes | None], ...] = ()) -> int:
        data = bytearray(self.image.read(address, size))
        for offset, replacement, expected in patches:
            if expected is not None and data[offset : offset + len(replacement)] != expected:
                raise ValueError(f"Unexpected stock table bytes at {address + offset:#x}")
            data[offset : offset + len(replacement)] = replacement
        return self.alloc(bytes(data))

    def finish(self, *, capacity: int = DEFAULT_MAX_CAPACITY, expected_output_sha256: str | None = None) -> tuple[bytes, dict]:
        if self.tail_base == self.stock_end:
            all_edits = list(self.edits)
            append = bytes(self.tail)
        elif (
            not self.card
            and self.image.base <= self.tail_base
            and self.tail_base + len(self.tail) <= self.stock_end
        ):
            if not self.tail:
                raise ValueError("In-image code cave placement requires non-empty payload")
            if self.cave_end is not None and self.tail_base + len(self.tail) > self.cave_end:
                raise ValueError(
                    f"Cave payload end {self.tail_base + len(self.tail):#x} exceeds cave_end {self.cave_end:#x}"
                )
            stock_slice = self.image.read(self.tail_base, len(self.tail))
            if stock_slice != b"\x00" * len(self.tail):
                raise ValueError(
                    f"Code cave {self.tail_base:#x}..{self.tail_base + len(self.tail):#x} is not all zero in stock EG"
                )
            all_edits = list(self.edits) + [
                Edit(
                    offset=self.tail_base - self.image.base,
                    expected=stock_slice,
                    replacement=bytes(self.tail),
                    name="resident_code_cave",
                    is_code=False,
                )
            ]
            append = b""
        else:
            raise ValueError("Relocated tail cannot be written directly into EG image")
        expected_in = STOCK_EG_SHA256 if self.image.strict else None
        output, report = apply_patch(
            self.source,
            all_edits,
            append,
            expected_sha256=expected_in,
            base=self.image.base,
            capacity=capacity,
            expected_output_sha256=expected_output_sha256,
        )
        report.update(
            model=MODEL,
            firmware=FIRMWARE,
            features=self.features,
            code_spans=[
                {"va": hex(va), "size": ln, "thumb": thumb, "name": name}
                for va, ln, thumb, name in self.code_spans
            ],
            camera_verified=False,
        )
        return output, report
