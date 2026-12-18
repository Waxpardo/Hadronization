"""Export, normalize and verify publication PDF and PNG pairs."""

import hashlib
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

from .files import regular_file, sha_bytes, sha_file


IMAGE_LAYOUT = {"pdf": "pdfs", "png": "pngs"}


PNG_POLICY = {"policy": "final_pdf_full_page_rgb_opaque_white_v1", "dpi": 300,
              "device": "png16m", "text_antialias_bits": 4,
              "graphics_antialias_bits": 4, "background": "#FFFFFF"}


def canonical_root_pdf(payload, filename):
    """Normalize ROOT's single-page classic PDF without touching drawing streams.

    ROOT uses an A4 MediaBox even for a canvas-sized CropBox. Make both physical
    bounds agree, remove private staging paths and timestamps, and rebuild the
    classic cross-reference table from its authenticated object boundaries.
    Unexpected PDF framing is refused rather than guessed.
    """
    ending = re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", payload)
    if not ending:
        raise ValueError("ROOT PDF classic framing differs")
    offset = int(ending.group(1))
    table = payload[offset:].splitlines()
    if table[0] != b"xref" or not re.fullmatch(rb"0 \d+", table[1]):
        raise ValueError("ROOT PDF xref framing differs")
    count = int(table[1].split()[1])
    entries = table[2:2+count]
    if len(entries) != count or entries[0].split() != [b"0000000000", b"65535", b"f"]:
        raise ValueError("ROOT PDF xref count differs")
    positions = []
    for object_id, entry in enumerate(entries[1:], 1):
        if not re.fullmatch(rb"\d{10} 00000 n ?", entry):
            raise ValueError("ROOT PDF object reference differs")
        positions.append((int(entry.split()[0]), object_id))
    positions.sort()
    output = bytearray(payload[:positions[0][0]])
    rewritten = {}; page_count = 0; info_count = 0
    for index, (start, object_id) in enumerate(positions):
        end = positions[index+1][0] if index+1 < len(positions) else offset
        obj = payload[start:end]
        if not obj.startswith((str(object_id)+" 0 obj\n").encode("ascii")):
            raise ValueError("ROOT PDF object offset differs")
        if re.search(rb"/Type /Page\s", obj):
            crop = re.search(rb"/CropBox (\[[^\]]+\])", obj)
            if crop is None:
                raise ValueError("ROOT PDF canvas bounds missing")
            obj, changed = re.subn(rb"/MediaBox \[[^\]]+\]", b"/MediaBox "+crop.group(1), obj)
            if changed != 1:
                raise ValueError("ROOT PDF media bounds differ")
            page_count += 1
        if b"/CreationDate " in obj:
            obj = re.sub(rb"/(CreationDate|ModDate) \([^\n]*\)",
                         rb"/\1 (D:20000101000000Z)", obj)
            obj, changed = re.subn(rb"/Title \([^\n]*\)",
                                  b"/Title ("+filename.encode("ascii")+b")", obj)
            if changed != 1:
                raise ValueError("ROOT PDF document title differs")
            info_count += 1
        rewritten[object_id] = len(output); output.extend(obj)
    if page_count != 1 or info_count != 1:
        raise ValueError("ROOT PDF single-page metadata differs")
    new_offset = len(output)
    output.extend(("xref\n0 {}\n0000000000 65535 f \n".format(count)).encode("ascii"))
    for object_id in range(1, count):
        output.extend(("{:010d} 00000 n \n".format(rewritten[object_id])).encode("ascii"))
    trailer = b"\n".join(table[2+count:])
    trailer = re.sub(rb"startxref\s+\d+", b"startxref\n"+str(new_offset).encode("ascii"), trailer)
    output.extend(trailer+b"\n")
    return bytes(output)


def pdf_export_runtime():
    """Check the external vector exporter before creating an output stage."""
    for executable in ('gs', 'pdffonts', 'pdfinfo'):
        if shutil.which(executable) is None:
            raise ValueError('PDF export requires '+executable+' on PATH')
    version=subprocess.run(['gs','--version'],check=True,capture_output=True,text=True).stdout.strip()
    if re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?',version) is None:
        raise ValueError('Ghostscript version response differs')
    return {'policy':'vector_pdf_embedded_fonts_v1', 'ghostscript_version':version}


def verify_pdf_fonts(path):
    """Refuse missing or unembedded fonts in the actual exported PDF."""
    completed=subprocess.run(['pdffonts',str(path)],check=True,
                             capture_output=True,text=True)
    rows=completed.stdout.splitlines()[2:]
    if not rows:
        raise ValueError('PDF has no inspectable font records: '+path.name)
    for row in rows:
        fields=row.split()
        # The five trailing fields are emb, sub, uni, object ID and generation.
        if len(fields)<8 or fields[-5]!='yes':
            raise ValueError('PDF contains an unembedded font: '+path.name)
    return len(rows)


def canonical_export_pdf(payload, identity):
    """Normalize only an optional classic-PDF trailer ID from older exporters."""
    ending=re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$",payload)
    if ending is None or re.fullmatch(r'[0-9a-f]{32}',identity) is None:
        raise ValueError('exported PDF identity framing differs')
    offset=int(ending.group(1))
    if payload[offset:offset+5]!=b'xref\n':
        raise ValueError('exported PDF classic xref differs')
    marker=payload.find(b'\ntrailer\n',offset)
    if marker<0:
        raise ValueError('exported PDF trailer missing')
    trailer=payload[marker:]
    # Ghostscript can encode a 16-byte ID as hex or an escaped literal string.
    token=rb'(?:<[0-9A-Fa-f]{32}>|\((?:\\(?:[0-7]{1,3}|[nrtbf()\\])|[^\\()\r\n])*\))'
    pattern=rb'/ID\s*\[\s*('+token+rb')\s*('+token+rb')\s*\]'
    def replace_id(match):
        for value in match.groups():
            if value.startswith(b'('):
                body=value[1:-1]
                decoded=re.sub(rb'\\([0-7]{1,3}|[nrtbf()\\])',
                    lambda m: bytes([int(m[1],8) & 255]) if m[1][:1] in b'01234567'
                    else {b'n':b'\n',b'r':b'\r',b't':b'\t',b'b':b'\b',b'f':b'\f',
                          b'(':b'(',b')':b')',b'\\':b'\\'}[m[1]],body)
                if len(decoded)!=16:
                    raise ValueError('exported PDF trailer ID length differs')
        return b'/ID [<'+identity.encode()+b'><'+identity.encode()+b'>]'
    fixed,count=re.subn(pattern,replace_id,trailer)
    if count>1 or b'/ID' in re.sub(pattern,b'',trailer):
        raise ValueError('exported PDF trailer ID differs')
    # Only trailer bytes change. Object offsets and startxref stay unchanged.
    return payload[:marker]+fixed


def publication_pdf(path):
    """Embed fonts without rasterizing the scientific drawing."""
    canonical_pdf=canonical_root_pdf(path.read_bytes(),path.name)
    digest=hashlib.sha256(canonical_pdf).hexdigest()
    document_uuid='-'.join((digest[:8],digest[8:12],digest[12:16],
                            digest[16:20],digest[20:32]))
    with tempfile.TemporaryDirectory(prefix='.pdf-export-',dir=str(path.parent)) as tmp:
        source=Path(tmp)/'input.pdf'; output=Path(tmp)/'output.pdf'
        source.write_bytes(canonical_pdf)
        subprocess.run(['gs','-q','-dSAFER','-dBATCH','-dNOPAUSE',
            '-sDEVICE=pdfwrite','-dCompatibilityLevel=1.4',
            '-dEmbedAllFonts=true','-dSubsetFonts=true','-dAutoRotatePages=/None',
            '-dOmitID=true','-dOmitXMP=true',
            '-sDocumentUUID='+document_uuid,
            '-sOutputFile='+str(output),
            '-c','<</NeverEmbed []>> setdistillerparams','-f',str(source),
            '-c','[ /CreationDate (D:20000101000000Z) '
                 '/ModDate (D:20000101000000Z) /DOCINFO pdfmark'],
            check=True,capture_output=True,text=True)
        output.write_bytes(canonical_export_pdf(output.read_bytes(),digest[:32]))
        verify_pdf_fonts(output)
        # This is a private output stage. Final publication still uses the
        # existing no-replace directory operation.
        path.write_bytes(output.read_bytes())


def png_export_runtime(pdf_export):
    return {**PNG_POLICY, "exporter": {
        "name": "Ghostscript", "version": pdf_export["ghostscript_version"],
        "binary_sha256": sha_file(Path(shutil.which("gs")).resolve())}}


def verify_png_export(export):
    if not isinstance(export, dict) or set(export) != set(PNG_POLICY) | {"exporter"}:
        raise ValueError("PNG export receipt differs")
    if any(export[key] != value for key, value in PNG_POLICY.items()):
        raise ValueError("PNG raster policy differs")
    exporter = export["exporter"]
    if (not isinstance(exporter, dict) or
            set(exporter) != {"name", "version", "binary_sha256"} or
            exporter["name"] != "Ghostscript" or
            re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", str(exporter["version"])) is None or
            re.fullmatch(r"[0-9a-f]{64}", str(exporter["binary_sha256"])) is None):
        raise ValueError("PNG exporter identity differs")


def pdf_page_geometry(path):
    """Read one complete PDF page before raster export."""
    regular_file(path, "PDF page")
    response = subprocess.run(["pdfinfo", "-box", str(path)], check=True,
                              capture_output=True, text=True,
                              env={**os.environ, "LC_ALL": "C"}).stdout
    pages = re.search(r"^Pages:\s+(\d+)\s*$", response, re.M)
    size = re.search(r"^Page size:\s+([0-9.]+) x ([0-9.]+) pts", response, re.M)
    rotation = re.search(r"^Page rot:\s+(-?\d+)\s*$", response, re.M)
    if pages is None or int(pages[1]) != 1:
        raise ValueError("raster export requires exactly one PDF page")
    if size is None or rotation is None or int(rotation[1]) % 90:
        raise ValueError("PDF page geometry differs")
    width, height = float(size[1]), float(size[2])
    if not all(math.isfinite(v) and v > 0 for v in (width, height)):
        raise ValueError("PDF page geometry differs")
    if int(rotation[1]) % 180:
        width, height = height, width
    return {"width_points": width, "height_points": height}


def png_info(path, geometry):
    """Check RGB PNG framing, CRCs, density and complete scanline decoding."""
    regular_file(path, "PNG page")
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG signature differs")
    offset, chunks, compressed, density = 8, [], [], None
    display_metadata = hashlib.sha256()
    width = height = None
    while offset < len(data):
        if offset + 12 > len(data):
            raise ValueError("truncated PNG chunk")
        length, kind = struct.unpack(">I4s", data[offset:offset+8])
        end = offset + 12 + length
        if end > len(data):
            raise ValueError("truncated PNG payload")
        body = data[offset+8:end-4]
        if zlib.crc32(kind + body) & 0xffffffff != struct.unpack(">I", data[end-4:end])[0]:
            raise ValueError("PNG chunk CRC differs")
        if not re.fullmatch(rb"[A-Za-z]{4}", kind):
            raise ValueError("PNG chunk type differs")
        if not chunks and kind != b"IHDR":
            raise ValueError("PNG header missing")
        if kind == b"IHDR":
            if chunks or length != 13:
                raise ValueError("PNG header differs")
            width, height, depth, color, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", body)
            if not width or not height or (depth, color, compression, filtering, interlace) != (8, 2, 0, 0, 0):
                raise ValueError("PNG must be opaque noninterlaced eight-bit RGB")
            # pdfinfo rounds physical dimensions. Allow one output-pixel rounding unit.
            if (abs(width - geometry["width_points"] * 300 / 72) > 1 or
                    abs(height - geometry["height_points"] * 300 / 72) > 1):
                raise ValueError("PNG dimensions differ from the full PDF page at 300 dpi")
        elif kind == b"IDAT":
            if b"IDAT" in chunks and chunks[-1] != b"IDAT":
                raise ValueError("PNG image chunks are not consecutive")
            compressed.append(body)
        elif kind == b"pHYs":
            if density is not None or length != 9:
                raise ValueError("PNG density record differs")
            density = struct.unpack(">IIB", body)
        elif kind == b"IEND":
            if length or end != len(data) or not compressed:
                raise ValueError("PNG end framing differs")
        elif kind in (b"tRNS", b"acTL", b"fcTL", b"fdAT") or not kind[0] & 32:
            raise ValueError("PNG transparency, animation or critical chunk differs")
        if kind not in (b"IDAT", b"IEND", b"tEXt", b"zTXt", b"iTXt"):
            display_metadata.update(kind + body)
        chunks.append(kind)
        offset = end
    if not chunks or chunks[-1] != b"IEND" or density != (11811, 11811, 1):
        raise ValueError("PNG end or 300 dpi density differs")
    size = height * (width * 3 + 1)
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(b"".join(compressed), size + 1)
    except zlib.error as error:
        raise ValueError("PNG image stream is corrupt") from error
    if (len(raw) != size or not decoder.eof or decoder.unused_data or
            decoder.unconsumed_tail or any(value > 4 for value in raw[::width*3+1])):
        raise ValueError("PNG scanline decoding differs")
    return {"width": width, "height": height,
            "pixels_per_meter": [11811, 11811],
            "scanline_sha256": sha_bytes(raw),
            "display_metadata_sha256": display_metadata.hexdigest()}


def rasterize_pdf(pdf, png):
    """Rasterize the final vector PDF without cropping or separate drawing."""
    if os.path.lexists(png):
        raise ValueError("no-overwrite PNG export collision")
    geometry = pdf_page_geometry(pdf)
    completed = subprocess.run([
        "gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=png16m",
        "-r300", "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4",
        "-dBackgroundColor=16#FFFFFF", "-sOutputFile=" + str(png),
        "-f", str(pdf)], capture_output=True, text=True)
    if completed.returncode or completed.stdout.strip() or completed.stderr.strip():
        raise ValueError("PNG raster export failed: " + (completed.stderr or completed.stdout))
    return png_info(png, geometry)


def image_pair_records(directory):
    records = []
    for pdf in sorted((directory / "pdfs").glob("*.pdf")):
        png = directory / "pngs" / (pdf.stem + ".png")
        records.append({"pdf": "pdfs/" + pdf.name, "png": "pngs/" + png.name,
                        "pdf_sha256": sha_file(pdf),
                        **png_info(png, pdf_page_geometry(pdf))})
    return records


def verify_page_images(directory, work_dir):
    """Recreate each PNG from its paired final PDF and compare scanlines."""
    with tempfile.TemporaryDirectory(prefix='png-verify-', dir=str(work_dir)) as temporary:
        for path in sorted((directory / 'pdfs').glob('*.pdf')):
            verify_pdf_fonts(path)
            actual = png_info(directory / 'pngs' / (path.stem + '.png'), pdf_page_geometry(path))
            expected = rasterize_pdf(path, Path(temporary) / (path.stem + '.png'))
            if actual != expected:
                raise ValueError('PNG raster differs from the final PDF: ' + path.name)


def export_page_images(pages, filenames):
    if (not filenames or len(filenames) != len(set(filenames)) or
            {p.name for p in pages.glob("*.pdf")} != set(filenames) or
            any(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.pdf", name) is None
                for name in filenames)):
        raise ValueError("native PDF page coverage differs")
    (pages / "pdfs").mkdir()
    (pages / "pngs").mkdir()
    for name in sorted(filenames):
        source = pages / name
        publication_pdf(source)
        pdf = pages / "pdfs" / name
        source.rename(pdf)
        rasterize_pdf(pdf, pages / "pngs" / (pdf.stem + ".png"))
