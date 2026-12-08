def chunk_text(text: str, max_chars: int = 1000, overlap: int = 150) -> list[str]:
    units: list[str] = []
    for para in (x.strip() for x in text.replace("\r", "").split("\n")):
        if not para:
            continue
        while len(para) > max_chars:  # ligne géante : fenêtres avec recouvrement
            units.append(para[:max_chars])
            para = para[max_chars - overlap:]
        units.append(para)
    chunks, cur = [], ""
    for u in units:
        if cur and len(cur) + len(u) + 1 > max_chars:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n{u}" if cur else u
    if cur:
        chunks.append(cur)
    return chunks
