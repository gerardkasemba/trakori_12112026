"""TraKoRi-Connect for a Mac: a signed script, a .pkg installer, and a .dmg disk image.

The packages are built on the office PC. macOS still has to allow an installer
that was not signed with an Apple developer account.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import struct
import time
import zlib
from xml.sax.saxutils import escape

from . import clientsign
from .config import port as configured_port


def _sh(value: str) -> str:
    return "'" + str(value).replace("'", "'\\''") + "'"


def mac_script(host: str, port: int, queues: list[tuple[str, str]]) -> str:
    """The signed script. It adds each shared printer, then exits."""
    lines = [
        "#!/bin/bash",
        "set -e",
        f"HOST={_sh(host)}",
        f"PORT={int(port)}",
        "added=0",
        "kept=0",
    ]
    for share, label in queues:
        uri = f"ipp://{host}:631/printers/{share}"
        quoted = _sh(share)
        lines.append(f"current=$(lpstat -v {quoted} 2>/dev/null || true)")
        lines.append(f'if [ -n "$current" ] && ! printf %s "$current" | grep -F -q {_sh(uri)}; then')
        lines.append("  kept=$((kept + 1))")
        lines.append("else")
        lines.append(
            "  lpadmin -p "
            + quoted
            + " -D "
            + _sh(label)
            + " -E -v "
            + _sh(uri)
            + " -m everywhere"
        )
        lines.append("  added=$((added + 1))")
        lines.append("fi")
    lines.append('if [ "$added" -eq 0 ] && [ "$kept" -eq 0 ]; then')
    lines.append(
        "osascript -e 'display dialog \"No shared printer is ready on the TraKoRi host yet.\" "
        "buttons {\"OK\"} default button \"OK\" with title \"TraKoRi\"'"
    )
    lines.append('elif [ "$kept" -gt 0 ] && [ "$added" -gt 0 ]; then')
    lines.append(
        "osascript -e 'display dialog \"TraKoRi added the new shared printers. "
        "A printer that was already on this Mac with the same name was left as it is. "
        "It does not stay running.\" "
        "buttons {\"OK\"} default button \"OK\" with title \"TraKoRi\"'"
    )
    lines.append('elif [ "$kept" -gt 0 ]; then')
    lines.append(
        "osascript -e 'display dialog \"TraKoRi left a printer that was already on this Mac with the same name. "
        "It does not stay running.\" "
        "buttons {\"OK\"} default button \"OK\" with title \"TraKoRi\"'"
    )
    lines.append("else")
    lines.append(
        "osascript -e 'display dialog \"TraKoRi added the shared printers. It does not stay running.\" "
        "buttons {\"OK\"} default button \"OK\" with title \"TraKoRi\"'"
    )
    lines.append("fi")
    lines.append("")
    return "\n".join(lines)


def mac_launcher(host: str, port: int) -> str:
    """The file inside the installer. It checks the office signature, then runs the script."""
    pem = clientsign.public_pem().strip()
    code = clientsign.short_code()
    url = f"http://{host}:{int(port)}/api/client/TraKoRi-Connect-mac.sh"
    return f"""#!/bin/bash
set -e
HOST={_sh(host)}
PORT={int(port)}
CODE={_sh(code)}
TRUST="/Library/Application Support/TraKoRi/trust"
mkdir -p "$TRUST"
cat > "$TRUST/public.pem" <<'EOF'
{pem}
EOF
osascript -e "display dialog \\"Compare this code with the TraKoRi office PC. They must match.\\n\\n$CODE\\n\\nChoose OK only if they match.\\" buttons {{\\"Cancel\\", \\"OK\\"}} default button \\"OK\\" with title \\"TraKoRi\\"" >/dev/null
tmp=$(mktemp -d /tmp/trakori-connect.XXXXXX)
trap 'rm -rf "$tmp"' EXIT
curl -fsS -D "$tmp/headers" -o "$tmp/script.sh" {_sh(url)}
sig=$(grep -i '^X-TraKoRi-Signature:' "$tmp/headers" | head -1 | cut -d' ' -f2- | tr -d '\\r')
if [ -z "$sig" ]; then
  osascript -e 'display dialog "The office PC did not sign this file." buttons {{"OK"}} default button "OK" with title "TraKoRi"'
  exit 1
fi
printf '%s' "$sig" | base64 -D > "$tmp/sig"
if ! openssl dgst -sha256 -verify "$TRUST/public.pem" -signature "$tmp/sig" "$tmp/script.sh" >/dev/null 2>&1; then
  osascript -e 'display dialog "TraKoRi refused this file. It was not signed by the office PC." buttons {{"OK"}} default button "OK" with title "TraKoRi"'
  exit 1
fi
chmod 755 "$tmp/script.sh"
bash "$tmp/script.sh"
"""


def _queues(shown: list[dict]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for printer in shown:
        if str(printer.get("status") or "") not in {"ONLINE", "PROVISIONED"}:
            continue
        share = str(printer.get("shared_name") or "").strip()
        if not share or share in seen:
            continue
        seen.add(share)
        label = f"{printer.get('brand') or ''} {printer.get('model') or ''}".strip() or share
        found.append((share, label))
    return found


def connect_files(host: str, port: int | None, shown: list[dict]) -> tuple[str, str]:
    listen = configured_port() if port is None else int(port)
    return mac_script(host, listen, _queues(shown)), mac_launcher(host, listen)


def _both16(value: int) -> bytes:
    return struct.pack("<H", value) + struct.pack(">H", value)


def _both32(value: int) -> bytes:
    return struct.pack("<I", value) + struct.pack(">I", value)


def _pad(name: str, width: int) -> bytes:
    raw = name.encode("ascii", "replace")[:width]
    return raw + b" " * (width - len(raw))


def _dir_record(name: bytes, extent: int, size: int, flags: int) -> bytes:
    """One ISO9660 directory entry. The length byte is first, then the extra-attribute length."""
    body = bytearray()
    body.append(0)
    body.append(0)
    body += _both32(extent)
    body += _both32(size)
    body += bytes((70, 1, 1, 0, 0, 0, 0))
    body.append(flags)
    body.append(0)
    body.append(0)
    body += _both16(1)
    body.append(len(name))
    body += name
    if len(body) % 2 == 1:
        body.append(0)
    body[0] = len(body)
    return bytes(body)


def _iso_with_pkg(pkg: bytes) -> bytes:
    """A CD image whose one file is the installer. macOS opens this inside a disk image."""
    name = b"TRAKORI.PKG;1"
    file_sectors = max(1, (len(pkg) + 2047) // 2048)
    root_extent = 20
    file_extent = 21
    path_l = 18
    path_m = 19
    volume_sectors = file_extent + file_sectors
    root = _dir_record(b"\x00", root_extent, 2048, 2)
    parent = _dir_record(b"\x01", root_extent, 2048, 2)
    item = _dir_record(name, file_extent, len(pkg), 0)
    directory = root + parent + item
    directory += b"\x00" * (2048 - len(directory))

    def path_table(big: bool) -> bytes:
        order = ">H" if big else "<H"
        extent = struct.pack(">I" if big else "<I", root_extent)
        table = bytes((1, 0)) + extent + struct.pack(order, 1) + b"\x00"
        return table + b"\x00" * (2048 - len(table))

    pvd = bytearray(2048)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[8:40] = _pad("", 32)
    pvd[40:72] = _pad("TRAKORI", 32)
    pvd[80:88] = _both32(volume_sectors)
    pvd[120:124] = _both16(1)
    pvd[124:128] = _both16(1)
    pvd[128:132] = _both16(2048)
    pvd[132:140] = _both32(len(path_table(False).rstrip(b"\x00")) or 10)
    # path table size is the unpadded table. Recompute exactly.
    raw_path = bytes((1, 0)) + struct.pack("<I", root_extent) + struct.pack("<H", 1) + b"\x00"
    if len(raw_path) % 2:
        raw_path += b"\x00"
    pvd[132:140] = _both32(len(raw_path))
    pvd[140:144] = struct.pack("<I", path_l)
    pvd[148:152] = struct.pack(">I", path_m)
    pvd[156:156 + len(root)] = root
    pvd[881] = 1
    end = bytearray(2048)
    end[0] = 255
    end[1:6] = b"CD001"
    end[6] = 1
    image = bytearray()
    image += b"\x00" * (16 * 2048)
    image += pvd
    image += end
    image += path_table(False)
    image += path_table(True)
    image += directory
    image += pkg
    if len(image) % 2048:
        image += b"\x00" * (2048 - (len(image) % 2048))
    return bytes(image)


def _mish(sectors: int, data_bytes: int) -> bytes:
    header = struct.pack(
        ">IIQQQIIIIII",
        0x6D697368,
        1,
        0,
        sectors,
        0,
        sectors,
        2,
        0, 0, 0, 0,
    )
    # reserved is 6 uint32 in the layout above? I packed 4 reserved after descriptors.
    # Rebuild explicitly so the chunk count sits at offset 200.
    blob = bytearray(204)
    struct.pack_into(">I", blob, 0, 0x6D697368)
    struct.pack_into(">I", blob, 4, 1)
    struct.pack_into(">Q", blob, 8, 0)
    struct.pack_into(">Q", blob, 16, sectors)
    struct.pack_into(">Q", blob, 24, 0)
    struct.pack_into(">I", blob, 32, sectors)
    struct.pack_into(">I", blob, 36, 2)
    struct.pack_into(">I", blob, 200, 2)
    raw = struct.pack(">IIQQQQ", 1, 0, 0, sectors, 0, data_bytes)
    end = struct.pack(">IIQQQQ", 0xFFFFFFFF, 0, sectors, 0, 0, 0)
    return bytes(blob) + raw + end


def dmg_file_names(image: bytes) -> list[str]:
    """The names a Mac shows in the disk image. Used to prove the installer is listed."""
    if image[-512:-508] != b"koly":
        return []
    data_offset, data_length = struct.unpack_from(">QQ", image, len(image) - 512 + 24)
    disk = image[data_offset:data_offset + data_length]
    if len(disk) < 17 * 2048 or disk[16 * 2048 + 1:16 * 2048 + 6] != b"CD001":
        return []
    root = disk[16 * 2048 + 156:16 * 2048 + 190]
    extent = struct.unpack_from("<I", root, 2)[0]
    size = struct.unpack_from("<I", root, 10)[0]
    directory = disk[extent * 2048:extent * 2048 + size]
    names = []
    pos = 0
    while pos + 1 < len(directory) and directory[pos] != 0:
        record = directory[pos:pos + directory[pos]]
        if len(record) < 34:
            break
        name_length = record[32]
        raw = record[33:33 + name_length]
        if raw not in (b"\x00", b"\x01"):
            names.append(raw.split(b";", 1)[0].decode("ascii", "replace"))
        pos += directory[pos]
    return names


def build_dmg(pkg: bytes) -> bytes:
    """A disk image whose data is the installer package."""
    import base64
    disk = _iso_with_pkg(pkg)
    if len(disk) % 512:
        disk += b"\x00" * (512 - (len(disk) % 512))
    sectors = len(disk) // 512
    table = _mish(sectors, len(disk))
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        "<plist version=\"1.0\"><dict><key>resource-fork</key><dict><key>blkx</key><array><dict>"
        "<key>Attributes</key><string>0x0050</string>"
        "<key>CFName</key><string>whole disk</string>"
        "<key>Data</key><data>" + base64.b64encode(table).decode("ascii") + "</data>"
        "<key>ID</key><string>-1</string>"
        "<key>Name</key><string>whole disk</string>"
        "</dict></array></dict></dict></plist>\n"
    ).encode("utf-8")
    trailer = bytearray(512)
    struct.pack_into(">4sIII", trailer, 0, b"koly", 4, 512, 1)
    struct.pack_into(">Q", trailer, 24, 0)
    struct.pack_into(">Q", trailer, 32, len(disk))
    struct.pack_into(">II", trailer, 56, 1, 1)
    struct.pack_into(">Q", trailer, 216, len(disk))
    struct.pack_into(">Q", trailer, 224, len(xml))
    struct.pack_into(">I", trailer, 488, 1)
    struct.pack_into(">Q", trailer, 492, sectors)
    return disk + xml + bytes(trailer)


def _cpio_odc(files: list[tuple[str, bytes, int]]) -> bytes:
    out = bytearray()
    for index, (name, data, mode) in enumerate(files, start=1):
        raw_name = name.encode("utf-8") + b"\x00"
        header = (
            f"{0o070707:06o}{0:06o}{index:06o}{mode:06o}{0:06o}{0:06o}{1:06o}{0:06o}"
            f"{0:011o}{len(raw_name):06o}{len(data):011o}"
        ).encode("ascii")
        out += header + raw_name + data
    trailer = b"TRAILER!!!\x00"
    out += (
        f"{0o070707:06o}{0:06o}{0:06o}{0:06o}{0:06o}{0:06o}{1:06o}{0:06o}"
        f"{0:011o}{len(trailer):06o}{0:011o}"
    ).encode("ascii")
    out += trailer
    return bytes(out)


def _gzip(data: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as handle:
        handle.write(data)
    return buf.getvalue()


def _bom(path_chain: list[tuple[str, int, int, int]]) -> bytes:
    """Apple bill of materials for one chain of folders ending in the connect script."""
    blocks: list[bytes] = [b""]
    now = int(time.time()) & 0xFFFFFFFF

    def add_block(data: bytes) -> int:
        blocks.append(data)
        return len(blocks) - 1

    def path_info(kind: int, mode: int, size: int) -> bytes:
        return struct.pack(">BBHHIIIIBII", kind, 1, 3, mode & 0xFFFF, 0, 80, now, size, 1, 0, 0)

    indices = bytearray()
    for number, (name, mode, size, parent) in enumerate(path_chain, start=1):
        kind = 2 if mode & 0o170000 == 0o040000 else 1
        info2 = path_info(kind, mode & 0xFFFF, size)
        info1 = struct.pack(">II", number, add_block(info2))
        file_rec = struct.pack(">I", parent) + name.encode("utf-8") + b"\x00"
        indices += struct.pack(">II", add_block(info1), add_block(file_rec))
    leaf = struct.pack(">HHII", 1, len(path_chain), 0, 0) + bytes(indices)
    tree = struct.pack(">4sIIIIB", b"tree", 1, add_block(leaf), 4096, len(path_chain), 0)
    empty = struct.pack(">HHII", 1, 0, 0, 0)
    empty_id = add_block(empty)
    hl = struct.pack(">4sIIIIB", b"tree", 1, empty_id, 4096, 0, 0)
    size_tree = struct.pack(">4sIIIIB", b"tree", 1, add_block(empty), 4096, 0, 0)
    vtree = struct.pack(">4sIIIIB", b"tree", 1, add_block(empty), 128, 0, 0)
    vindex = struct.pack(">IIIB", 1, add_block(vtree), 0, 0)
    info = struct.pack(">III", 1, len(path_chain) + 1, 1) + struct.pack(">IIII", 0, 0, 0, 0)
    names = {
        "BomInfo": info,
        "Paths": tree,
        "HLIndex": hl,
        "VIndex": vindex,
        "Size64": size_tree,
    }
    # The trees above captured block ids. Appending the named blocks must not shift those ids,
    # so the named values are stored as variables pointing at new blocks, which is correct.
    variables = bytearray(struct.pack(">I", len(names)))
    for name, data in names.items():
        raw = name.encode("ascii")
        variables += struct.pack(">IB", add_block(data), len(raw)) + raw
    entries = b"".join(blocks[1:])
    offsets = []
    cursor = 0
    for data in blocks:
        offsets.append(cursor)
        cursor += len(data)
    header = bytearray(512)
    header[:8] = b"BOMStore"
    struct.pack_into(
        ">IIIIII",
        header,
        8,
        1,
        len(blocks) - 1,
        512 + len(variables) + len(entries),
        4 + len(blocks) * 8 + 4 + 16,
        512,
        len(variables),
    )
    table = struct.pack(">I", len(blocks))
    base = 512 + len(variables)
    for index, data in enumerate(blocks):
        address = 0 if index == 0 else base + offsets[index]
        table += struct.pack(">II", address, len(data) if index else 0)
    free = struct.pack(">III", 0, 0, 0) + struct.pack(">II", 0, 0)
    # free list is count plus two empty pointers: 4 + 16 bytes. The pack above is short.
    free = struct.pack(">I", 0) + struct.pack(">II", 0, 0) + struct.pack(">II", 0, 0)
    return bytes(header) + bytes(variables) + entries + table + free


def _xar(parts: list[tuple[str, bytes]]) -> bytes:
    files = []
    heap = bytearray(20)
    for index, (name, data) in enumerate(parts, start=1):
        digest = hashlib.sha1(data).hexdigest()
        files.append(
            f'<file id="{index}"><name>{escape(name)}</name><type>file</type><data>'
            f"<length>{len(data)}</length><offset>{len(heap)}</offset><size>{len(data)}</size>"
            f'<encoding style="application/octet-stream"/>'
            f'<archived-checksum style="sha1">{digest}</archived-checksum>'
            f'<extracted-checksum style="sha1">{digest}</extracted-checksum>'
            f"</data></file>"
        )
        heap += data
    toc = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<xar><toc>'
        '<checksum style="sha1"><offset>0</offset><size>20</size></checksum>'
        + "".join(files)
        + "</toc></xar>"
    ).encode("utf-8")
    heap[:20] = hashlib.sha1(toc).digest()
    compressed = zlib.compress(toc)
    header = struct.pack(">4sHHQQI", b"xar!", 28, 1, len(compressed), len(toc), 1)
    return header + compressed + bytes(heap)


def build_pkg(launcher: str) -> bytes:
    """A flat installer that puts one file in TraKoRi's folder and runs it once.

    The payload is only that file. It does not include / or /Library, so the
    installer cannot change those folders.
    """
    script = launcher.encode("utf-8")
    payload_files = [
        ("./TraKoRi-Connect.command", script, 0o100755),
    ]
    payload = _gzip(_cpio_odc(payload_files))
    post = b"#!/bin/bash\n\"/Library/Application Support/TraKoRi/TraKoRi-Connect.command\"\n"
    scripts = _gzip(_cpio_odc([("./postinstall", post, 0o100755)]))
    chain = [
        (".", 0o040755, 0, 0),
        ("TraKoRi-Connect.command", 0o100755, len(script), 1),
    ]
    bom = _bom(chain)
    info = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<pkg-info format-version="2" identifier="com.trakori.connect" version="1.0" '
        'install-location="/Library/Application Support/TraKoRi" auth="root">\n'
        f'  <payload installKBytes="{max(1, (len(script) + 1023) // 1024)}" numberOfFiles="{len(chain)}"/>\n'
        "  <scripts><postinstall file=\"./postinstall\"/></scripts>\n"
        "</pkg-info>\n"
    ).encode("utf-8")
    return _xar([
        ("PackageInfo", info),
        ("Bom", bom),
        ("Payload", payload),
        ("Scripts", scripts),
    ])


def build_pkg_and_dmg(host: str, port: int | None, shown: list[dict]) -> tuple[bytes, bytes]:
    _script, launcher = connect_files(host, port, shown)
    pkg = build_pkg(launcher)
    return pkg, build_dmg(pkg)
