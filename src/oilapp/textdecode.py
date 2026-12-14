"""CID to Unicode via embedded font cmap (pdfminer + fontTools).

Not implemented. Open work item 1: per-glyph verification on Sechaun pages 6-8.
Record for each glyph: CID, font, chosen cmap entry, resulting Unicode; U+FFFD listed separately for the text memory.
"""


def decode_cid(font, cid: int) -> str:
    raise NotImplementedError("Persian per-glyph check not done (work item 1)")
