"""Section id as stored in `raw`: the engine's tuple joined with "/", with 10-K405 folded to 10-K."""

SectionId = tuple[str, ...]


def section_id_text(section_id: SectionId) -> str:
    """("10-K405", "1A") -> "10-K/1A"; ("10-Q", "II", "1A") -> "10-Q/II/1A"."""
    if isinstance(section_id, str):
        raise TypeError(f"Section id must be a tuple, got {section_id!r}")
    form, *rest = section_id
    return "/".join(("10-K" if form == "10-K405" else form, *rest))
