"""Marks a finished MP4 as AI-made inside the file itself, for networks where Buffer has no AI switch (Facebook).

Meta says it reads the IPTC "digital source type" when it decides on its AI label. The mark is an XMP packet in the
MP4's standard XMP box, added at the end of the file, so picture and sound stay byte for byte the same."""
from __future__ import annotations

import struct
from pathlib import Path

from .common import log

XMP_BOX = bytes.fromhex("BE7ACFCB97A942E89C71999491E3AFAC")      # the box id the XMP standard sets for MP4
SOURCE_TYPE = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
PACKET = f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">
<Iptc4xmpExt:DigitalSourceType>{SOURCE_TYPE}</Iptc4xmpExt:DigitalSourceType>
</rdf:Description></rdf:RDF></x:xmpmeta>
<?xpacket end="r"?>""".encode("utf-8")


def _has_mark(p: Path) -> bool:
    """Walk the file's top-level boxes. Raises ValueError when they don't add up (nothing may be added then)."""
    end, pos, found = p.stat().st_size, 0, False
    with open(p, "rb") as f:
        while pos < end:
            f.seek(pos)
            head = f.read(16)
            if len(head) < 8:
                raise ValueError("cut-off box")
            size, kind, body = struct.unpack(">I", head[:4])[0], head[4:8], 8
            if pos == 0 and kind != b"ftyp":
                raise ValueError("not an MP4")
            if size == 1 and len(head) == 16:
                size, body = struct.unpack(">Q", head[8:])[0], 16
            if size < body or pos + size > end:          # size 0 = "runs to the end of the file": can't add after it
                raise ValueError(f"box {kind!r} has size {size}")
            if kind == b"uuid":
                f.seek(pos + body)
                found = found or f.read(16) == XMP_BOX
            pos += size
    return found


def mark(p: Path) -> bool:
    """Add the AI mark to an MP4. Never stops a post: on any problem the file is left as it was."""
    try:
        if p.suffix.lower() != ".mp4" or _has_mark(p):
            return False
        with open(p, "ab") as f:
            f.write(struct.pack(">I", 24 + len(PACKET)) + b"uuid" + XMP_BOX + PACKET)
        return True
    except (OSError, ValueError) as e:
        log(f"{p.name}: AI mark not added ({e})")
        return False
