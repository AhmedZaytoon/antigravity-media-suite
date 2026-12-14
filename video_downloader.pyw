import os
import sys
import re
import io
import glob
import time
import base64
import struct
import hashlib
import shutil
import subprocess
import threading
import datetime
import tempfile
import urllib.parse
import webbrowser
import ctypes
from ctypes import wintypes
from tkinter import messagebox, filedialog
import customtkinter as ctk
from PIL import Image

# Import dedicated Story & Post Engine
sys.path.append(os.path.dirname(__file__))
import story_engine

# -------------------------------------------------------------
# WINDOWS LOW-LEVEL SHARED FILE ACCESS (BYPASSES LOCKS)
# -------------------------------------------------------------
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

CreateFileW = ctypes.windll.kernel32.CreateFileW
CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
    wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE
]
CreateFileW.restype = wintypes.HANDLE

ReadFile = ctypes.windll.kernel32.ReadFile
ReadFile.argtypes = [
    wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID
]
ReadFile.restype = wintypes.BOOL

CloseHandle = ctypes.windll.kernel32.CloseHandle

SetFilePointerEx = ctypes.windll.kernel32.SetFilePointerEx
SetFilePointerEx.argtypes = [
    wintypes.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD
]
SetFilePointerEx.restype = wintypes.BOOL

GetFileSizeEx = ctypes.windll.kernel32.GetFileSizeEx
GetFileSizeEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_longlong)]
GetFileSizeEx.restype = wintypes.BOOL

def open_file_shared(file_path):
    """Opens a shared read-only Windows file handle bypassing write locks."""
    h = CreateFileW(
        file_path, GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None
    )
    if not h or h == INVALID_HANDLE_VALUE or h == 0xFFFFFFFF:
        return None
    return h

def read_handle_slice(h, offset, length):
    """Reads up to length bytes starting at offset from an open shared handle."""
    new_pos = ctypes.c_longlong(0)
    if not SetFilePointerEx(h, int(offset), ctypes.byref(new_pos), 0):
        return b""
    chunks = []
    remaining = int(length)
    while remaining > 0:
        to_read = min(remaining, 262144)
        buf = ctypes.create_string_buffer(to_read)
        read_bytes = wintypes.DWORD(0)
        if not ReadFile(h, buf, to_read, ctypes.byref(read_bytes), None) or read_bytes.value == 0:
            break
        chunks.append(buf.raw[:read_bytes.value])
        remaining -= read_bytes.value
    return b"".join(chunks)

def get_handle_size(h):
    """Returns exact byte size of an open file handle."""
    fsz = ctypes.c_longlong(0)
    if GetFileSizeEx(h, ctypes.byref(fsz)):
        return fsz.value
    return 0

def read_file_shared(file_path, max_bytes=128, offset=0):
    """Safely reads file bytes even if locked by WhatsApp or another process."""
    h = open_file_shared(file_path)
    if h is None:
        return None
    try:
        if offset == 0:
            buf = ctypes.create_string_buffer(max_bytes)
            read_bytes = wintypes.DWORD(0)
            if ReadFile(h, buf, max_bytes, ctypes.byref(read_bytes), None):
                return buf.raw[:read_bytes.value]
            return None
        return read_handle_slice(h, offset, max_bytes)
    finally:
        CloseHandle(h)

def copy_file_shared(src_path, dst_path, offset=0, length=None):
    """Safely copies a full file or exact byte range even if locked by WhatsApp."""
    h = open_file_shared(src_path)
    if h is None:
        if offset == 0 and length is None:
            try:
                shutil.copy2(src_path, dst_path)
                return True
            except Exception:
                return False
        return False

    CHUNK_SIZE = 64 * 1024
    try:
        if offset > 0:
            new_pos = ctypes.c_longlong(0)
            if not SetFilePointerEx(h, int(offset), ctypes.byref(new_pos), 0):
                return False
        remaining = int(length) if length is not None else None
        with open(dst_path, 'wb') as dst:
            while remaining is None or remaining > 0:
                to_read = CHUNK_SIZE if remaining is None else min(CHUNK_SIZE, remaining)
                buf = ctypes.create_string_buffer(to_read)
                read_bytes = wintypes.DWORD(0)
                ok = ReadFile(h, buf, to_read, ctypes.byref(read_bytes), None)
                if not ok or read_bytes.value == 0:
                    break
                dst.write(buf.raw[:read_bytes.value])
                if remaining is not None:
                    remaining -= read_bytes.value
        return True
    except Exception:
        return False
    finally:
        CloseHandle(h)

# -------------------------------------------------------------
# THEME & CONFIGURATION
# -------------------------------------------------------------
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# Tool Paths
YTDLP_PATHS = [
    os.path.expanduser(r"~/.local/bin/yt-dlp.exe"),
    shutil.which("yt-dlp"),
    os.path.expanduser(r"~/AppData/Local/Microsoft/WinGet/Packages/yt-dlp/yt-dlp.exe")
]
YTDLP_BIN = next((p for p in YTDLP_PATHS if p and os.path.exists(p)), "yt-dlp")

FFMPEG_DIRS = [
    os.path.expanduser(r"~/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0.2-full_build/bin"),
    os.path.expanduser(r"~/AppData/Local/Microsoft/WinGet/Links"),
]
FFMPEG_DIR = next((d for d in FFMPEG_DIRS if d and os.path.exists(d)), None)
FFMPEG_BIN = os.path.join(FFMPEG_DIR, "ffmpeg.exe") if FFMPEG_DIR and os.path.exists(os.path.join(FFMPEG_DIR, "ffmpeg.exe")) else "ffmpeg"

DEFAULT_SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads")
WA_STATUS_DIR = os.path.join(DEFAULT_SAVE_DIR, "حالات_الواتساب")
BROWSER_MEDIA_DIR = os.path.join(DEFAULT_SAVE_DIR, "ميديا_الفيسبوك_والمتصفح")

DEFAULT_COOKIES_PATHS = [
    os.path.expanduser(r"~/AppData/Roaming/yt-dlp/cookies.txt"),
    os.path.join(DEFAULT_SAVE_DIR, "cookies.txt"),
]
DEFAULT_COOKIES_FILE = next((p for p in DEFAULT_COOKIES_PATHS if os.path.exists(p)), "")

# WhatsApp & Chrome Paths
WA_PKG_ROOT = os.path.expandvars(r"%LOCALAPPDATA%\Packages\5319275A.WhatsAppDesktop_cv1g1gvanyjgm")
CHROME_CACHE = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Cache\Cache_Data")

# -------------------------------------------------------------
# THUMBNAIL CACHE ENGINE
# -------------------------------------------------------------
THUMB_CACHE_DIR = os.path.join(tempfile.gettempdir(), "antigravity_thumbs")
os.makedirs(THUMB_CACHE_DIR, exist_ok=True)

def copy_wa_item_to_file(item, dst_path):
    """Extracts a WhatsApp cache slice or full transfer file into dst_path."""
    return copy_file_shared(
        item['path'], dst_path,
        offset=item.get('offset', 0),
        length=item.get('length')
    )

def get_or_create_thumbnail(file_path, ext, size=(72, 72), offset=0, length=None):
    """Generate or retrieve a thumbnail for an image or video file (full or byte-slice)."""
    try:
        cache_sig = hashlib.md5(f"{file_path}|{offset}|{length}|{ext}".encode("utf-8", "ignore")).hexdigest()[:16]
        thumb_file = os.path.join(THUMB_CACHE_DIR, f"thumb_{cache_sig}.png")

        if os.path.exists(thumb_file):
            img = Image.open(thumb_file)
            return ctk.CTkImage(light_image=img, dark_image=img, size=size)

        if ext in ['.jpg', '.jpeg', '.png', '.webp']:
            h = open_file_shared(file_path)
            raw_bytes = None
            if h is not None:
                try:
                    read_len = length if length is not None else get_handle_size(h) - offset
                    if read_len > 0:
                        raw_bytes = read_handle_slice(h, offset, read_len)
                finally:
                    CloseHandle(h)
            if not raw_bytes:
                return None
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.thumbnail(size)
                img.save(thumb_file, "PNG")
            img = Image.open(thumb_file)
            return ctk.CTkImage(light_image=img, dark_image=img, size=size)

        elif ext in ['.mp4', '.mov', '.webm'] and os.path.exists(FFMPEG_BIN):
            temp_copy = os.path.join(THUMB_CACHE_DIR, f"thumb_src_{cache_sig}{ext}")
            if not copy_file_shared(file_path, temp_copy, offset=offset, length=length):
                return None
            cmd = [
                FFMPEG_BIN, "-y", "-ss", "00:00:00.2", "-i", temp_copy,
                "-vframes", "1", "-vf", f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease",
                thumb_file
            ]
            startupinfo = None
            if os.name == 'nt':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            subprocess.run(cmd, capture_output=True, startupinfo=startupinfo, timeout=5)

            try:
                os.remove(temp_copy)
            except Exception:
                pass

            if os.path.exists(thumb_file):
                img = Image.open(thumb_file)
                return ctk.CTkImage(light_image=img, dark_image=img, size=size)
    except Exception:
        pass
    return None

# -------------------------------------------------------------
# ENGINE: WHATSAPP WINDOWS EXCLUSIVE STATUS SCANNER
# -------------------------------------------------------------
_SC_ENTRY_MAGIC = 0xFCFB6D1BA7725C30
_SC_EOF_BYTES = b'\xd8\x41\x0d\x97\x45\x6f\xfa\xf4'
_WA_LRU_PREFIX = 'https://_media_cache_v2_.whatsapp.com/lru-media-array-buffer-cache_'
_B64_SHA256_RE = re.compile(rb'([A-Za-z0-9+/]{43}=)')
_UTF16_STATUS_JID = b'\x00s\x00t\x00a\x00t\x00u\x00s\x00@\x00b'
_LEVELDB_FOOTER_MAGIC = b'\x57\xfb\x80\x8b\x24\x75\x47\xdb'

def _get_varint(buf, pos):
    """Decodes an unsigned LEB128 varint from buf starting at pos."""
    res, shift, n = 0, 0, len(buf)
    while pos < n:
        byte = buf[pos]
        pos += 1
        res |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return res, pos
        shift += 7
    return res, pos

def _snappy_decompress(data):
    """Fast pure-Python Snappy block decompressor for LevelDB SSTable blocks."""
    out = bytearray()
    _, pos = _get_varint(data, 0)
    n_len = len(data)
    while pos < n_len:
        tag = data[pos]
        pos += 1
        t = tag & 3
        if t == 0:
            n = tag >> 2
            if n < 60:
                length = n + 1
            else:
                nb = n - 59
                length = int.from_bytes(data[pos:pos + nb], 'little') + 1
                pos += nb
            out.extend(data[pos:pos + length])
            pos += length
        else:
            if t == 1:
                length = ((tag >> 2) & 7) + 4
                off = ((tag >> 5) << 8) | data[pos]
                pos += 1
            elif t == 2:
                length = (tag >> 2) + 1
                off = int.from_bytes(data[pos:pos + 2], 'little')
                pos += 2
            else:
                length = (tag >> 2) + 1
                off = int.from_bytes(data[pos:pos + 4], 'little')
                pos += 4
            if off <= 0 or off > len(out):
                return b""
            if off >= length:
                start = len(out) - off
                out.extend(out[start:start + length])
            else:
                pat = out[-off:]
                q, r = divmod(length, off)
                out.extend(pat * q + pat[:r])
    return bytes(out)

def _extract_status_hashes_from_blob(blob, out_set):
    """Collects 44-char Base64 SHA-256 media hashes located near status@broadcast records."""
    for m in re.finditer(rb'status@broadcast', blob):
        ctx = blob[max(0, m.start() - 1500):m.end() + 2500]
        for h_match in _B64_SHA256_RE.findall(ctx):
            out_set.add(h_match.decode('ascii', 'ignore'))

def _discover_wa_message_prefixes(idb_dir):
    """Resolves IndexedDB ObjectStore prefixes for WhatsApp's 'message' store."""
    found = set()
    for fn in sorted(glob.glob(os.path.join(idb_dir, '*.ldb'))):
        h = open_file_shared(fn)
        if h is None:
            continue
        try:
            n = get_handle_size(h)
            if n < 48:
                continue
            ft = read_handle_slice(h, n - 48, 48)
            if len(ft) < 48 or ft[-8:] != _LEVELDB_FOOTER_MAGIC:
                continue
            p = 0
            _, p = _get_varint(ft[:40], p)
            _, p = _get_varint(ft[:40], p)
            io_off, p = _get_varint(ft[:40], p)
            isz, p = _get_varint(ft[:40], p)
            ibr = read_handle_slice(h, io_off, isz + 1)
            if len(ibr) < isz + 1:
                continue
            ib = _snappy_decompress(ibr[:isz]) if ibr[isz] == 1 else ibr[:isz]
            if len(ib) < 4:
                continue
            nr = struct.unpack_from('<I', ib, len(ib) - 4)[0]
            p2, ee, prev_k = 0, len(ib) - 4 - 4 * nr, b''
            while p2 < ee:
                sh, p2 = _get_varint(ib, p2)
                un, p2 = _get_varint(ib, p2)
                vl, p2 = _get_varint(ib, p2)
                k = prev_k[:sh] + ib[p2:p2 + un]
                p2 += un
                val = ib[p2:p2 + vl]
                p2 += vl
                if len(k) >= 5 and k[2:5] == b'\x00\x00\xc8':
                    vp = 0
                    bo, vp = _get_varint(val, vp)
                    bs, vp = _get_varint(val, vp)
                    br = read_handle_slice(h, bo, bs + 1)
                    if len(br) >= bs + 1:
                        blk = _snappy_decompress(br[:bs]) if br[bs] == 1 else br[:bs]
                        idx_m = blk.find(b'\x00m\x00e\x00s\x00s\x00a\x00g\x00e')
                        if idx_m != -1 and len(k) > 5:
                            found.add(bytes([k[0], k[1], k[5], 1]))
                prev_k = k
        except Exception:
            continue
        finally:
            CloseHandle(h)
    return list(found) if found else [b'\x00\x03\x08\x01']

def _scan_wa_status_hashes():
    """Scans WhatsApp Desktop IndexedDB WAL + SSTable index blocks for status@broadcast filehashes."""
    st_hashes = set()
    if not os.path.exists(WA_PKG_ROOT):
        return st_hashes

    idb_dirs = glob.glob(os.path.join(WA_PKG_ROOT, "LocalCache", "EBWebView", "*", "IndexedDB", "https_web.whatsapp.com_*.indexeddb.leveldb"))
    for idb_dir in idb_dirs:
        if not os.path.isdir(idb_dir):
            continue

        # 1. Active WAL (*.log) catches statuses viewed seconds ago
        for log_fn in glob.glob(os.path.join(idb_dir, '*.log')):
            h = open_file_shared(log_fn)
            if h is None:
                continue
            try:
                sz = get_handle_size(h)
                if 0 < sz <= 64 * 1024 * 1024:
                    blob = read_handle_slice(h, 0, sz)
                    _extract_status_hashes_from_blob(blob, st_hashes)
            except Exception:
                pass
            finally:
                CloseHandle(h)

        # 2. Index-guided SSTable (*.ldb) seek scan (~3s for entire DB)
        msg_prefixes = (b'\x00\x03\x08\x01',)
        ldb_files = glob.glob(os.path.join(idb_dir, '*.ldb'))
        matched_any_pref = False
        for pass_prefixes in (msg_prefixes, None):
            if pass_prefixes is None:
                if matched_any_pref:
                    break
                pass_prefixes = tuple(_discover_wa_message_prefixes(idb_dir))
                if pass_prefixes == msg_prefixes:
                    break

            for fn in ldb_files:
                h = open_file_shared(fn)
                if h is None:
                    continue
                try:
                    n = get_handle_size(h)
                    if n < 48:
                        continue
                    ft = read_handle_slice(h, n - 48, 48)
                    if len(ft) < 48 or ft[-8:] != _LEVELDB_FOOTER_MAGIC:
                        continue
                    p = 0
                    _, p = _get_varint(ft[:40], p)
                    _, p = _get_varint(ft[:40], p)
                    io_off, p = _get_varint(ft[:40], p)
                    isz, p = _get_varint(ft[:40], p)
                    ibr = read_handle_slice(h, io_off, isz + 1)
                    if len(ibr) < isz + 1:
                        continue
                    ib = _snappy_decompress(ibr[:isz]) if ibr[isz] == 1 else ibr[:isz]
                    if len(ib) < 4:
                        continue
                    nr = struct.unpack_from('<I', ib, len(ib) - 4)[0]
                    p2, ee, prev_k = 0, len(ib) - 4 - 4 * nr, b''
                    want_ranges = []
                    while p2 < ee:
                        sh, p2 = _get_varint(ib, p2)
                        un, p2 = _get_varint(ib, p2)
                        vl, p2 = _get_varint(ib, p2)
                        k = prev_k[:sh] + ib[p2:p2 + un]
                        p2 += un
                        val = ib[p2:p2 + vl]
                        p2 += vl
                        if any(k.startswith(mp) or prev_k.startswith(mp) for mp in pass_prefixes):
                            matched_any_pref = True
                            if _UTF16_STATUS_JID in k or _UTF16_STATUS_JID in prev_k:
                                vp = 0
                                bo, vp = _get_varint(val, vp)
                                bs, vp = _get_varint(val, vp)
                                want_ranges.append((bo, bs))
                        prev_k = k

                    if want_ranges:
                        min_o = min(o for o, _ in want_ranges)
                        max_e = max(o + s + 1 for o, s in want_ranges)
                        sl = read_handle_slice(h, min_o, max_e - min_o)
                        for bo, bs in want_ranges:
                            ro = bo - min_o
                            if ro + bs >= len(sl):
                                continue
                            blk = sl[ro:ro + bs]
                            if sl[ro + bs] == 1:
                                blk = _snappy_decompress(blk)
                            if b'status@broadcast' in blk:
                                _extract_status_hashes_from_blob(blk, st_hashes)
                except Exception:
                    continue
                finally:
                    CloseHandle(h)

    return st_hashes

def _find_wa_lru_cache_dirs():
    """Finds Chromium Service Worker CacheStorage lru-media-array-buffer-cache directory paths."""
    dirs = []
    if not os.path.exists(WA_PKG_ROOT):
        return dirs
    pattern = os.path.join(WA_PKG_ROOT, "LocalCache", "EBWebView", "*", "Service Worker", "CacheStorage", "*", "index.txt")
    for idx_txt in glob.glob(pattern):
        try:
            raw = read_file_shared(idx_txt, max_bytes=65536)
            if not raw:
                continue
            m = re.search(rb'lru-media-array-buffer-cache.{0,16}?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})', raw, re.DOTALL)
            if m:
                cand = os.path.join(os.path.dirname(idx_txt), m.group(1).decode('ascii'))
                if os.path.isdir(cand):
                    dirs.append(cand)
        except Exception:
            continue
    return dirs

def _identify_strict_media_header(head):
    """Identifies strict image/video media starting at byte 0 of head, rejecting docs/HTML/voice notes."""
    if not head or len(head) < 12:
        return None, None
    if head.startswith(b'%PDF-') or head.startswith(b'<') or head.startswith(b'OggS'):
        return None, None
    if len(head) >= 8 and head[4:8] in (b'ftyp', b'moov'):
        return ".mp4", "فيديو (Video MP4)"
    if head.startswith(b'\x1a\x45\xdf\xa3'):
        return ".webm", "فيديو (Video WebM)"
    if head.startswith(b'\xff\xd8\xff'):
        return ".jpg", "صورة (Photo JPG)"
    if head.startswith(b'\x89PNG'):
        return ".png", "صورة (Photo PNG)"
    if head.startswith(b'RIFF') and b'WEBP' in head[:16]:
        return ".webp", "صورة (Photo WEBP)"
    return None, None

def _validate_image_bytes(raw_bytes, ext):
    """Validates image readability & filters out stickers/small UI icons."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img_obj:
            w, h = img_obj.size
            if ext == '.webp' and w == 512 and h == 512:
                return None
            if max(w, h) < 200 or min(w, h) < 100:
                return None
            return f"{w}x{h}"
    except Exception:
        return None

def _format_rel_time(mtime, now):
    diff_sec = max(0, int(now - mtime))
    if diff_sec < 60:
        return f"منذ {diff_sec} ثانية"
    if diff_sec < 3600:
        return f"منذ {diff_sec // 60} دقيقة"
    if diff_sec < 86400:
        return f"منذ {diff_sec // 3600} ساعة"
    return f"منذ {diff_sec // 86400} يوم"

def _parse_simple_cache_media(fp, st, min_size, status_hashes):
    """Parses a Chromium Simple Cache *_0 entry for WhatsApp decrypted status/chat media."""
    h = open_file_shared(fp)
    if h is None:
        return None
    try:
        hdr = read_handle_slice(h, 0, 512)
        if len(hdr) < 24:
            return None
        magic, _, klen, _, _ = struct.unpack_from('<QIIII', hdr, 0)
        if magic != _SC_ENTRY_MAGIC or klen <= 0 or klen > 450 or len(hdr) < 24 + klen + 12:
            return None

        key = hdr[24:24 + klen].decode('utf-8', 'ignore')
        if not key.startswith(_WA_LRU_PREFIX) or key.endswith('-1-seconds'):
            return None

        pay_off = 24 + klen
        ext, kind = _identify_strict_media_header(hdr[pay_off:pay_off + 32])
        if not ext:
            return None

        tail_sz = min(4096, st.st_size - pay_off)
        tail = read_handle_slice(h, st.st_size - tail_sz, tail_sz)
        tail_base = st.st_size - len(tail)
        pos_eof2 = tail.rfind(_SC_EOF_BYTES)
        if pos_eof2 == -1:
            return None
        pos_eof1 = tail.rfind(_SC_EOF_BYTES, 0, pos_eof2)
        if pos_eof1 == -1:
            return None

        pay_len = (tail_base + pos_eof1) - pay_off
        if pay_len < min_size:
            return None

        dims_str = ""
        if ext in ('.jpg', '.png', '.webp'):
            img_bytes = read_handle_slice(h, pay_off, pay_len)
            dims_str = _validate_image_bytes(img_bytes, ext)
            if dims_str is None:
                return None

        b64_hash = urllib.parse.unquote(key.split('lru-media-array-buffer-cache_', 1)[1])
        is_status = b64_hash in status_hashes
        source_tag = "🟢 حالة واتساب مؤكدة (Status)" if is_status else "💬 وسائط واتساب (محادثات/قنوات)"

        return {
            'path': fp,
            'offset': pay_off,
            'length': pay_len,
            'filename': os.path.basename(fp),
            'ext': ext,
            'kind': kind,
            'dims': dims_str,
            'size_mb': pay_len / (1024 * 1024),
            'size_bytes': pay_len,
            'mtime': st.st_mtime,
            'b64_hash': b64_hash,
            'is_status': is_status,
            'source': source_tag,
        }
    finally:
        CloseHandle(h)

def scan_whatsapp_windows_exclusive(hours_limit=72, min_size=5000):
    """
    Scans exclusively WhatsApp Desktop's own internal storage on Windows (NO %TEMP%, NO Chrome, NO Facebook):
    1. Service Worker CacheStorage ('lru-media-array-buffer-cache'): decrypted status & chat photos/videos
    2. IndexedDB ('status@broadcast'): exact status classification vs chat media
    3. LocalState/sessions/*/transfers: saved WhatsApp Desktop media transfers
    """
    now = datetime.datetime.now().timestamp()
    cutoff = (now - (hours_limit * 3600)) if hours_limit > 0 else 0

    status_hashes = _scan_wa_status_hashes()
    lru_dirs = _find_wa_lru_cache_dirs()

    items = []
    seen_hashes = set()

    # 1. WhatsApp Desktop Service Worker Media Cache (Primary source for viewed statuses)
    for lru_dir in lru_dirs:
        for fp in glob.glob(os.path.join(lru_dir, '*_0')):
            try:
                st = os.stat(fp)
                if st.st_size < min_size or (cutoff > 0 and st.st_mtime < cutoff):
                    continue
                item = _parse_simple_cache_media(fp, st, min_size, status_hashes)
                if not item:
                    continue
                if item['b64_hash'] in seen_hashes:
                    continue
                seen_hashes.add(item['b64_hash'])
                item['rel_time'] = _format_rel_time(st.st_mtime, now)
                items.append(item)
            except Exception:
                continue

    # 2. WhatsApp Desktop Saved Transfers (deduplicated against CacheStorage by SHA-256)
    ls_sessions = os.path.join(WA_PKG_ROOT, "LocalState", "sessions")
    if os.path.exists(ls_sessions):
        for root, _, files in os.walk(ls_sessions):
            if "transfers" not in root:
                continue
            for f in files:
                fp = os.path.join(root, f)
                try:
                    st = os.stat(fp)
                    if st.st_size < min_size or (cutoff > 0 and st.st_mtime < cutoff):
                        continue
                    head = read_file_shared(fp, 32)
                    ext, kind = _identify_strict_media_header(head)
                    if not ext:
                        continue
                    h = open_file_shared(fp)
                    if h is None:
                        continue
                    try:
                        raw = read_handle_slice(h, 0, st.st_size)
                    finally:
                        CloseHandle(h)
                    if len(raw) != st.st_size:
                        continue
                    dims_str = ""
                    if ext in ('.jpg', '.png', '.webp'):
                        dims_str = _validate_image_bytes(raw, ext)
                        if dims_str is None:
                            continue
                    b64_hash = base64.b64encode(hashlib.sha256(raw).digest()).decode('ascii')
                    if b64_hash in seen_hashes:
                        continue
                    seen_hashes.add(b64_hash)
                    is_status = b64_hash in status_hashes
                    items.append({
                        'path': fp,
                        'offset': 0,
                        'length': st.st_size,
                        'filename': f,
                        'ext': ext,
                        'kind': kind,
                        'dims': dims_str,
                        'size_mb': st.st_size / (1024 * 1024),
                        'size_bytes': st.st_size,
                        'mtime': st.st_mtime,
                        'rel_time': _format_rel_time(st.st_mtime, now),
                        'b64_hash': b64_hash,
                        'is_status': is_status,
                        'source': "🟢 حالة واتساب مؤكدة (Status)" if is_status else "📥 وسائط واتساب المحفوظة (Transfers)",
                    })
                except Exception:
                    continue

    items.sort(key=lambda x: x['mtime'], reverse=True)
    return items

# -------------------------------------------------------------
# ENGINE: CHROME / BROWSER MEDIA SCANNER
# -------------------------------------------------------------
def scan_browser_cache(hours_limit=72, min_size=40000):
    items = []
    if not os.path.exists(CHROME_CACHE):
        return items

    now = time.time()
    cutoff = (now - (hours_limit * 3600)) if hours_limit > 0 else 0

    try:
        for f in os.listdir(CHROME_CACHE):
            if f.startswith('data_') or f.startswith('index'):
                continue
            fp = os.path.join(CHROME_CACHE, f)
            try:
                st = os.stat(fp)
                if st.st_size < min_size or (cutoff > 0 and st.st_mtime < cutoff):
                    continue

                with open(fp, 'rb') as f_in:
                    head = f_in.read(16)

                ext = None
                kind = None
                if len(head) >= 8 and head[4:8] in [b'ftyp', b'moov']:
                    ext = ".mp4"
                    kind = "فيديو (Video MP4)"
                elif head.startswith(b'\xff\xd8\xff'):
                    ext = ".jpg"
                    kind = "صورة (Photo JPG)"
                elif head.startswith(b'\x89PNG'):
                    ext = ".png"
                    kind = "صورة (PNG)"
                elif head.startswith(b'RIFF') and b'WEBP' in head:
                    ext = ".webp"
                    kind = "صورة (WEBP)"

                if ext:
                    diff_sec = int(now - st.st_mtime)
                    if diff_sec < 60:
                        rel_time = f"منذ {diff_sec} ثانية"
                    elif diff_sec < 3600:
                        rel_time = f"منذ {diff_sec // 60} دقيقة"
                    elif diff_sec < 86400:
                        rel_time = f"منذ {diff_sec // 3600} ساعة"
                    else:
                        rel_time = f"منذ {diff_sec // 86400} يوم"

                    items.append({
                        'path': fp,
                        'filename': f,
                        'ext': ext,
                        'kind': kind,
                        'dims': '',
                        'size_mb': st.st_size / (1024 * 1024),
                        'size_bytes': st.st_size,
                        'mtime': st.st_mtime,
                        'rel_time': rel_time,
                        'source': 'كاش المتصفح (Chrome)'
                    })
            except Exception:
                continue
    except Exception:
        pass

    items.sort(key=lambda x: x['mtime'], reverse=True)
    return items

# -------------------------------------------------------------
# MODAL DIALOG: INTERACTIVE FACEBOOK STORY PICKER
# -------------------------------------------------------------
class FacebookStoryPickerWindow(ctk.CTkToplevel):
    def __init__(self, parent, save_dir, on_saved_cb=None):
        super().__init__(parent)
        self.save_dir = save_dir
        self.on_saved_cb = on_saved_cb

        self.title("🎯 اختيار وتحديد ستوري فيسبوك بالمعاينة (بدون تخمين)")
        self.geometry("780x620")
        self.minsize(680, 520)
        self.attributes("-topmost", True)

        header = ctk.CTkFrame(self, fg_color="#1e293b", corner_radius=10)
        header.pack(fill="x", padx=14, pady=(12, 6))

        ctk.CTkLabel(
            header,
            text="🎯 نافذة المعاينة التفاعلية لستوريات فيسبوك",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="e", padx=14, pady=(8, 2))

        ctk.CTkLabel(
            header,
            text="💡 افتح الستوري في متصفح Chrome وشاهدها لثوانٍ معدودة، ثم اضغط 'تحديث' هنا لتظهر لك بالصورة والمعاينة وتختار حفظها بدقة 100%!",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#cbd5e1"
        ).pack(anchor="e", padx=14, pady=(0, 8))

        act_bar = ctk.CTkFrame(self, fg_color="transparent")
        act_bar.pack(fill="x", padx=14, pady=6)

        refresh_btn = ctk.CTkButton(
            act_bar,
            text="🔄 تحديث القائمة الآن",
            font=ctk.CTkFont(weight="bold"),
            fg_color="#0284c7",
            hover_color="#0369a1",
            width=140,
            height=34,
            command=self._refresh_items
        )
        refresh_btn.pack(side="right", padx=4)

        open_dir_btn = ctk.CTkButton(
            act_bar,
            text="📂 فتح مجلد التنزيلات",
            fg_color="#334155",
            hover_color="#475569",
            height=34,
            command=lambda: os.startfile(self.save_dir)
        )
        open_dir_btn.pack(side="right", padx=4)

        self.status_lbl = ctk.CTkLabel(act_bar, text="", text_color="#4ade80", font=ctk.CTkFont(size=11))
        self.status_lbl.pack(side="left", padx=10)

        self.scroll_area = ctk.CTkScrollableFrame(self, corner_radius=10, fg_color="#090d16")
        self.scroll_area.pack(fill="both", expand=True, padx=14, pady=(4, 12))

        self._refresh_items()

    def _refresh_items(self):
        for w in self.scroll_area.winfo_children():
            w.destroy()

        items = story_engine.grab_latest_facebook_stories(max_age_minutes=45, min_size=40000)
        self.status_lbl.configure(text=f"تم العثور على {len(items)} ملف ميديا تم عرضه في المتصفح مؤخراً")

        if not items:
            lbl = ctk.CTkLabel(
                self.scroll_area,
                text="لا توجد ستوريات معروضة حالياً في كاش المتصفح خلال آخر 45 دقيقة.\nشاهد الستوري في متصفح Chrome ثم اضغط 'تحديث القائمة الآن'.",
                font=ctk.CTkFont(size=12),
                text_color="#94a3b8"
            )
            lbl.pack(pady=40)
            return

        for idx, it in enumerate(items[:20]):
            card = ctk.CTkFrame(self.scroll_area, corner_radius=10, fg_color="#151e32", border_width=1, border_color="#1e293b")
            card.pack(fill="x", padx=6, pady=4)

            save_btn = ctk.CTkButton(
                card,
                text="💾 حفظ هذا الملف",
                width=110,
                height=34,
                fg_color="#0284c7",
                hover_color="#0369a1",
                font=ctk.CTkFont(weight="bold"),
                command=lambda item=it: self._save_item(item)
            )
            save_btn.pack(side="left", padx=6, pady=8)

            play_btn = ctk.CTkButton(
                card,
                text="▶️ معاينة / تشغيل",
                width=100,
                height=34,
                fg_color="#16a34a",
                hover_color="#15803d",
                font=ctk.CTkFont(weight="bold"),
                command=lambda item=it, i=idx: self._preview_item(item, i)
            )
            play_btn.pack(side="left", padx=4, pady=8)

            thumb = get_or_create_thumbnail(it['path'], it['ext'], size=(64, 48))
            if thumb:
                thumb_lbl = ctk.CTkLabel(card, text="", image=thumb)
                thumb_lbl.pack(side="left", padx=8, pady=4)

            dt_str = datetime.datetime.fromtimestamp(it['mtime']).strftime('%I:%M %p')
            info_txt = f"{it['kind']}  ｜  الحجم: {it['size_mb']:.2f} MB  ｜  التوقيت: {dt_str} ({it['rel_time']})"
            lbl = ctk.CTkLabel(card, text=info_txt, font=ctk.CTkFont(size=12, weight="bold"), text_color="#f8fafc")
            lbl.pack(side="right", padx=14, pady=10)

    def _preview_item(self, item, idx):
        ext = item['ext']
        temp_view = os.path.join(tempfile.gettempdir(), f"fb_story_preview_{idx}{ext}")
        try:
            copy_file_shared(item['path'], temp_view)
            os.startfile(temp_view)
        except Exception as e:
            messagebox.showerror("خطأ", f"تعذر فتح المعاينة: {e}")

    def _save_item(self, item):
        dt_str = datetime.datetime.fromtimestamp(item['mtime']).strftime('%Y%m%d_%H%M%S')
        dst_name = f"ستوري_فيسبوك_{dt_str}{item['ext']}"
        dst = os.path.join(self.save_dir, dst_name)
        try:
            copy_file_shared(item['path'], dst)
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass
            messagebox.showinfo("تم الحفظ بنجاح", f"تم حفظ الستوري بنجاح في مجلد التنزيلات:\n{dst_name}")
            if self.on_saved_cb:
                self.on_saved_cb(dst)
        except Exception as e:
            messagebox.showerror("خطأ", f"تعذر حفظ الملف: {e}")

# -------------------------------------------------------------
# MAIN APPLICATION
# -------------------------------------------------------------
class ModernMediaApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Antigravity Media Suite Pro 2026")
        self.geometry("960x840")
        self.minsize(900, 750)

        # Variables
        self.save_dir = ctk.StringVar(value=DEFAULT_SAVE_DIR)
        self.cookies_file = ctk.StringVar(value=DEFAULT_COOKIES_FILE)
        self.use_cookies = ctk.BooleanVar(value=bool(DEFAULT_COOKIES_FILE))
        self.is_downloading = False
        self.current_process = None

        self.wa_items = []
        self.wa_scope_filter = "🟢 الحالات فقط"
        self.wa_filter = "🌟 الكل"
        self.wa_time_filter = "🗓️ كل الحالات"
        self._wa_scanning = False

        self.browser_items = []
        self.browser_filter = "🌟 الكل"
        self.browser_time_filter = "📅 آخر 3 أيام"

        self._build_modern_ui()
        self._check_clipboard()

    def _build_modern_ui(self):
        # 1. Top Header Frame
        header = ctk.CTkFrame(self, corner_radius=12, fg_color="#0f172a", border_width=1, border_color="#1e293b")
        header.pack(fill="x", padx=16, pady=(12, 6))

        h_top = ctk.CTkFrame(header, fg_color="transparent")
        h_top.pack(fill="x", padx=16, pady=(10, 2))

        ver_lbl = ctk.CTkLabel(h_top, text="v4.5 Pro Edition", font=ctk.CTkFont(size=11, weight="bold"), text_color="#38bdf8", fg_color="#1e293b", corner_radius=6)
        ver_lbl.pack(side="left", padx=4, pady=2)

        title_lbl = ctk.CTkLabel(
            h_top,
            text="⚡ Antigravity Media Suite Pro 2026",
            font=ctk.CTkFont(family="Segoe UI", size=21, weight="bold"),
            text_color="#38bdf8"
        )
        title_lbl.pack(side="right")

        sub_lbl = ctk.CTkLabel(
            header,
            text="مُحمّل الفيديوهات والبوستات والكاروسيل والستوريات (Instagram Posts & Carousels & Stories, FB Reels & Stories, YouTube, TikTok) ｜ ساحب حالات واتساب ويندوز الحصري",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#94a3b8"
        )
        sub_lbl.pack(anchor="e", padx=16, pady=(0, 10))

        # 2. Main Tabview
        self.tabview = ctk.CTkTabview(
            self,
            corner_radius=12,
            fg_color="#0f172a",
            segmented_button_selected_color="#0284c7",
            segmented_button_selected_hover_color="#0369a1",
            segmented_button_unselected_color="#1e293b",
            segmented_button_fg_color="#090d16"
        )
        self.tabview.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        self.tab_downloader = self.tabview.add("🎬 مُحمّل الروابط والبوستات والستوريات")
        self.tab_whatsapp = self.tabview.add("🟢 حالات واتساب ويندوز (WhatsApp Desktop)")
        self.tab_browser = self.tabview.add("🌐 ميديا الفيسبوك والمتصفح")

        self._build_tab_downloader()
        self._build_tab_whatsapp()
        self._build_tab_browser()

    # ---------------------------------------------------------
    # TAB 1: MEDIA & STORY DOWNLOADER (UNIVERSAL ENGINE)
    # ---------------------------------------------------------
    def _build_tab_downloader(self):
        parent = self.tab_downloader

        # URL Input Card
        url_card = ctk.CTkFrame(parent, corner_radius=10, fg_color="#1e293b")
        url_card.pack(fill="x", padx=12, pady=6)

        lbl = ctk.CTkLabel(url_card, text=":رابط الفيديو أو البوست أو الألبوم (Carousel) أو الستوري", font=ctk.CTkFont(size=12, weight="bold"), text_color="#38bdf8")
        lbl.pack(anchor="e", padx=12, pady=(8, 4))

        input_row = ctk.CTkFrame(url_card, fg_color="transparent")
        input_row.pack(fill="x", padx=12, pady=(0, 10))

        self.url_entry = ctk.CTkEntry(
            input_row,
            placeholder_text="الصق الرابط هنا (Instagram Posts & Carousels & Stories, FB Reels & Stories, YouTube, TikTok, X)...",
            font=ctk.CTkFont(size=12),
            height=40,
            corner_radius=8,
            border_color="#334155",
            fg_color="#0f172a"
        )
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        paste_btn = ctk.CTkButton(input_row, text="📋 لصق", width=75, height=40, fg_color="#0284c7", hover_color="#0369a1", font=ctk.CTkFont(weight="bold"), command=self._paste_clipboard)
        paste_btn.pack(side="left", padx=4)

        clear_btn = ctk.CTkButton(input_row, text="✖", width=40, height=40, fg_color="#334155", hover_color="#475569", command=lambda: self.url_entry.delete(0, 'end'))
        clear_btn.pack(side="left", padx=2)

        # Settings Card (Quality & Cookies)
        settings_card = ctk.CTkFrame(parent, corner_radius=10, fg_color="#1e293b")
        settings_card.pack(fill="x", padx=12, pady=6)

        # Quality Selection
        q_row = ctk.CTkFrame(settings_card, fg_color="transparent")
        q_row.pack(fill="x", padx=12, pady=8)

        ctk.CTkLabel(q_row, text=":الجودة المطلوبة", font=ctk.CTkFont(size=12, weight="bold")).pack(side="right", padx=10)

        self.quality_seg = ctk.CTkSegmentedButton(
            q_row,
            values=["🌟 أعلى جودة (Best)", "📺 1080p FHD", "📱 720p HD", "⚡ 480p SD", "🎵 صوت MP3 (عالي)", "🎵 صوت MP3 (متوسط)"],
            selected_color="#0284c7",
            selected_hover_color="#0369a1",
            unselected_color="#0f172a",
            fg_color="#090d16"
        )
        self.quality_seg.set("🌟 أعلى جودة (Best)")
        self.quality_seg.pack(side="right", fill="x", expand=True, padx=6)

        # Cookies Card Row
        cookie_frame = ctk.CTkFrame(settings_card, fg_color="#151e32", corner_radius=8)
        cookie_frame.pack(fill="x", padx=12, pady=(2, 8))

        c_top = ctk.CTkFrame(cookie_frame, fg_color="transparent")
        c_top.pack(fill="x", padx=8, pady=4)

        help_cookies_btn = ctk.CTkButton(
            c_top,
            text="❓ كيف أستخرج الكوكيز؟",
            width=140,
            height=28,
            fg_color="#334155",
            hover_color="#475569",
            font=ctk.CTkFont(size=11),
            command=self._show_cookies_help
        )
        help_cookies_btn.pack(side="left", padx=4)

        browse_cookies_btn = ctk.CTkButton(
            c_top,
            text="📂 تحديد ملف cookies.txt...",
            width=160,
            height=28,
            fg_color="#1e293b",
            hover_color="#334155",
            font=ctk.CTkFont(size=11),
            command=self._browse_cookies_file
        )
        browse_cookies_btn.pack(side="left", padx=4)

        self.cookie_sw = ctk.CTkSwitch(
            c_top,
            text="🔐 تفعيل كوكيز الحساب المسجلة (مطلوبة للستوريات والبوستات الخاصة)",
            variable=self.use_cookies,
            progress_color="#0284c7",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._on_cookie_sw_toggle
        )
        self.cookie_sw.pack(side="right", padx=6)

        self.cookie_status_lbl = ctk.CTkLabel(
            cookie_frame,
            text=self._get_cookie_status_text(),
            font=ctk.CTkFont(size=10),
            text_color="#4ade80" if bool(self.cookies_file.get()) else "#94a3b8"
        )
        self.cookie_status_lbl.pack(anchor="e", padx=12, pady=(0, 4))

        # Save Destination Row
        dest_card = ctk.CTkFrame(parent, corner_radius=10, fg_color="#1e293b")
        dest_card.pack(fill="x", padx=12, pady=6)

        dest_row = ctk.CTkFrame(dest_card, fg_color="transparent")
        dest_row.pack(fill="x", padx=12, pady=8)

        browse_btn = ctk.CTkButton(dest_row, text="تغيير المجلد...", width=95, height=32, fg_color="#334155", hover_color="#475569", command=self._browse_dir)
        browse_btn.pack(side="left", padx=(0, 8))

        dest_ent = ctk.CTkEntry(dest_row, textvariable=self.save_dir, height=32, state="readonly", fg_color="#0f172a", border_color="#334155")
        dest_ent.pack(side="left", fill="x", expand=True, padx=(0, 10))

        ctk.CTkLabel(dest_row, text=":مجلد الحفظ", font=ctk.CTkFont(size=12, weight="bold")).pack(side="right")

        # Action Buttons
        btn_row = ctk.CTkFrame(parent, fg_color="transparent")
        btn_row.pack(fill="x", padx=12, pady=8)

        self.dl_btn = ctk.CTkButton(
            btn_row,
            text="⬇️ بدء التحميل الآن",
            font=ctk.CTkFont(size=14, weight="bold"),
            height=44,
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self._start_download
        )
        self.dl_btn.pack(side="right", fill="x", expand=True, padx=4)

        self.cancel_btn = ctk.CTkButton(
            btn_row,
            text="⏹ إلغاء",
            font=ctk.CTkFont(size=12),
            height=44,
            width=80,
            fg_color="#dc2626",
            hover_color="#b91c1c",
            state="disabled",
            command=self._cancel_download
        )
        self.cancel_btn.pack(side="right", padx=4)

        open_btn = ctk.CTkButton(
            btn_row,
            text="📂 فتح مجلد التنزيلات",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=44,
            fg_color="#16a34a",
            hover_color="#15803d",
            command=self._open_downloads
        )
        open_btn.pack(side="right", padx=4)

        # Progress bar & Status
        self.prog_bar = ctk.CTkProgressBar(parent, height=10, progress_color="#38bdf8", fg_color="#1e293b")
        self.prog_bar.set(0)
        self.prog_bar.pack(fill="x", padx=12, pady=(4, 4))

        self.status_lbl = ctk.CTkLabel(
            parent,
            text="جاهز للتحميل... الصق رابط الفيديو أو البوست أو الستوري واضغط 'بدء التحميل'",
            font=ctk.CTkFont(size=11),
            text_color="#38bdf8"
        )
        self.status_lbl.pack(pady=2)

        # Terminal Live Log
        self.log_box = ctk.CTkTextbox(
            parent,
            height=95,
            corner_radius=8,
            fg_color="#090d16",
            text_color="#94a3b8",
            font=ctk.CTkFont(family="Consolas", size=10)
        )
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(4, 8))

    def _get_cookie_status_text(self):
        c_path = self.cookies_file.get()
        if c_path and os.path.exists(c_path):
            return f"🟢 ملف الكوكيز جاهز ومفعل: {os.path.basename(c_path)} ({os.path.getsize(c_path)//1024} KB)"
        return "⚪ لم يتم تحديد ملف cookies.txt (التحميل المباشر مفعل للروابط العامة كاليوتيوب والريلز)"

    def _on_cookie_sw_toggle(self):
        if self.use_cookies.get() and not self.cookies_file.get():
            self._browse_cookies_file()
        self.cookie_status_lbl.configure(text=self._get_cookie_status_text())

    def _browse_cookies_file(self):
        f = filedialog.askopenfilename(
            title="اختر ملف cookies.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
            initialdir=DEFAULT_SAVE_DIR
        )
        if f:
            self.cookies_file.set(f)
            self.use_cookies.set(True)
            self.cookie_status_lbl.configure(
                text=f"🟢 تم تحديد الملف: {os.path.basename(f)} ({os.path.getsize(f)//1024} KB)",
                text_color="#4ade80"
            )

    def _show_cookies_help(self):
        msg = (
            "📌 كيف تستخرج وتحدث ملف cookies.txt لتحميل الستوريات والمحتوى الخاص؟\n\n"
            "1. افتح متصفح Chrome وثبّت الإضافة المجانية:\n"
            "   'Get cookies.txt LOCALLY' من متجر Chrome.\n\n"
            "2. ادخل على موقع إنستجرام وفيسبوك بحسابك.\n\n"
            "3. اضغط على أيقونة الإضافة في شريط المتصفح واختر Export لحفظ ملف cookies.txt.\n\n"
            "4. اضغط في البرنامج على 'تحديد ملف cookies.txt' واختر الملف المحفوظ.\n\n"
            "💡 ملاحظة: بوستات وستوريات إنستجرام تعمل مباشرة وتدعم الألبومات بالكامل!\n"
            "وستوريات فيسبوك تفتح لك نافذة اختيار تفاعلية بالمعاينة بدون أي تخمين!"
        )
        messagebox.showinfo("طريقة استخراج الكوكيز", msg)

    # ---------------------------------------------------------
    # TAB 2: WHATSAPP WINDOWS EXCLUSIVE STATUS SAVER
    # ---------------------------------------------------------
    def _build_tab_whatsapp(self):
        parent = self.tab_whatsapp

        guide_card = ctk.CTkFrame(parent, corner_radius=10, fg_color="#064e3b")
        guide_card.pack(fill="x", padx=12, pady=6)

        ctk.CTkLabel(
            guide_card,
            text="🟢 ساحب حالات تطبيق واتساب ويندوز الحصري (WhatsApp Desktop)",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#4ade80"
        ).pack(anchor="e", padx=14, pady=(8, 2))

        ctk.CTkLabel(
            guide_card,
            text="💡 يقرأ حصرياً من كاش وذاكرة تطبيق واتساب ويندوز فقط (بدون أي خلط مع كروم أو فيسبوك أو ملفات النظام المؤقتة).\nافتح الحالات داخل تطبيق واتساب على الكمبيوتر (وشغّل الفيديو حتى يكتمل تحميله)، ثم اضغط 'فحص وتحديث حالات الواتساب' لمعاينتها وحفظها بجودتها الأصلية.",
            font=ctk.CTkFont(size=11),
            text_color="#d1fae5"
        ).pack(anchor="e", padx=14, pady=(0, 8))

        # Control Bar (Action buttons)
        top_row = ctk.CTkFrame(parent, fg_color="transparent")
        top_row.pack(fill="x", padx=12, pady=(6, 2))

        self.scan_wa_btn = ctk.CTkButton(
            top_row,
            text="🔄 فحص وتحديث حالات الواتساب",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
            fg_color="#22c55e",
            hover_color="#16a34a",
            command=self._scan_wa_items
        )
        self.scan_wa_btn.pack(side="right", padx=4)

        self.save_all_wa_btn = ctk.CTkButton(
            top_row,
            text="💾 حفظ المعروض في Downloads",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=38,
            fg_color="#0284c7",
            hover_color="#0369a1",
            state="disabled",
            command=self._save_all_wa
        )
        self.save_all_wa_btn.pack(side="right", padx=4)

        open_wa_btn = ctk.CTkButton(
            top_row,
            text="📁 فتح مجلد الحالات",
            height=38,
            fg_color="#334155",
            hover_color="#475569",
            command=self._open_wa_dir
        )
        open_wa_btn.pack(side="right", padx=4)

        # Scope Filter (Verified Statuses vs All WhatsApp Desktop Media)
        self.wa_scope_seg = ctk.CTkSegmentedButton(
            top_row,
            values=["🟢 الحالات فقط", "📱 كل وسائط واتساب"],
            selected_color="#16a34a",
            selected_hover_color="#15803d",
            unselected_color="#1e293b",
            command=self._on_wa_scope_changed
        )
        self.wa_scope_seg.set("🟢 الحالات فقط")
        self.wa_scope_seg.pack(side="left", padx=4)

        # Second Filter Bar (Media Type & Time)
        filter_row = ctk.CTkFrame(parent, fg_color="transparent")
        filter_row.pack(fill="x", padx=12, pady=(2, 4))

        self.wa_filter_seg = ctk.CTkSegmentedButton(
            filter_row,
            values=["🌟 الكل", "🎬 الفيديوهات فقط", "🖼️ الصور فقط"],
            selected_color="#22c55e",
            selected_hover_color="#16a34a",
            unselected_color="#1e293b",
            command=self._on_wa_filter_changed
        )
        self.wa_filter_seg.set("🌟 الكل")
        self.wa_filter_seg.pack(side="right", padx=4)

        self.wa_time_seg = ctk.CTkSegmentedButton(
            filter_row,
            values=["🗓️ كل الحالات", "📅 آخر 7 أيام", "🕒 آخر 24 ساعة"],
            selected_color="#0284c7",
            selected_hover_color="#0369a1",
            unselected_color="#1e293b",
            command=self._on_wa_time_changed
        )
        self.wa_time_seg.set("🗓️ كل الحالات")
        self.wa_time_seg.pack(side="left", padx=4)

        self.wa_status_lbl = ctk.CTkLabel(parent, text="اضغط 'فحص وتحديث حالات الواتساب' للبدء...", text_color="#94a3b8", font=ctk.CTkFont(size=11))
        self.wa_status_lbl.pack(anchor="e", padx=16, pady=2)

        # Scrollable Status Container
        self.wa_scroll = ctk.CTkScrollableFrame(parent, corner_radius=10, fg_color="#090d16")
        self.wa_scroll.pack(fill="both", expand=True, padx=12, pady=(4, 8))

    # ---------------------------------------------------------
    # TAB 3: BROWSER & FACEBOOK MEDIA SNIFFER
    # ---------------------------------------------------------
    def _build_tab_browser(self):
        parent = self.tab_browser

        b_guide = ctk.CTkFrame(parent, corner_radius=10, fg_color="#1e293b")
        b_guide.pack(fill="x", padx=12, pady=6)

        ctk.CTkLabel(
            b_guide,
            text="🌐 قسم استخراج ميديا الفيسبوك والستوريات والمتصفح (Chrome Cache)",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="e", padx=14, pady=(8, 2))

        ctk.CTkLabel(
            b_guide,
            text="💡 الفيديوهات والستوريات والصور التي تشاهدها على فيسبوك تُحفظ تلقائياً في ذاكرة المتصفح.\nيمكنك من هنا استخراجها أو استخدام نافذة الاختيار التفاعلية لمعاينتها وحفظ ما تريده بدقة بدون أي تخمين عشوائي!",
            font=ctk.CTkFont(size=11),
            text_color="#cbd5e1"
        ).pack(anchor="e", padx=14, pady=(0, 8))

        # Control Bar
        b_row = ctk.CTkFrame(parent, fg_color="transparent")
        b_row.pack(fill="x", padx=12, pady=6)

        scan_b_btn = ctk.CTkButton(
            b_row,
            text="🔍 استخراج ميديا المتصفح",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self._scan_browser_items
        )
        scan_b_btn.pack(side="right", padx=4)

        picker_btn = ctk.CTkButton(
            b_row,
            text="🎯 نافذة المعاينة لستوري فيسبوك",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=38,
            fg_color="#8b5cf6",
            hover_color="#7c3aed",
            command=self._open_facebook_story_picker
        )
        picker_btn.pack(side="right", padx=4)

        self.save_all_b_btn = ctk.CTkButton(
            b_row,
            text="💾 حفظ كل المعروض",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=38,
            fg_color="#16a34a",
            hover_color="#15803d",
            state="disabled",
            command=self._save_all_browser
        )
        self.save_all_b_btn.pack(side="right", padx=4)

        open_b_btn = ctk.CTkButton(
            b_row,
            text="📁 فتح المجلد",
            height=38,
            fg_color="#334155",
            hover_color="#475569",
            command=self._open_browser_dir
        )
        open_b_btn.pack(side="right", padx=4)

        self.b_filter_seg = ctk.CTkSegmentedButton(
            b_row,
            values=["🌟 الكل", "🎬 الفيديوهات فقط", "🖼️ الصور فقط"],
            selected_color="#0284c7",
            unselected_color="#1e293b",
            command=self._on_b_filter_changed
        )
        self.b_filter_seg.set("🌟 الكل")
        self.b_filter_seg.pack(side="left", padx=4)

        self.b_time_seg = ctk.CTkSegmentedButton(
            b_row,
            values=["🕒 آخر ساعة", "📅 آخر 24 ساعة", "🗓️ آخر 3 أيام"],
            selected_color="#0284c7",
            unselected_color="#1e293b",
            command=self._on_b_time_changed
        )
        self.b_time_seg.set("📅 آخر 24 ساعة")
        self.b_time_seg.pack(side="left", padx=4)

        self.b_status_lbl = ctk.CTkLabel(parent, text="اضغط 'استخراج ميديا المتصفح' للبدء...", text_color="#94a3b8", font=ctk.CTkFont(size=11))
        self.b_status_lbl.pack(anchor="e", padx=16, pady=2)

        self.b_scroll = ctk.CTkScrollableFrame(parent, corner_radius=10, fg_color="#090d16")
        self.b_scroll.pack(fill="both", expand=True, padx=12, pady=(4, 8))

    # ---------------------------------------------------------
    # TAB 1 LOGIC & ROUTER (REELS, STORIES, POSTS, CAROUSELS)
    # ---------------------------------------------------------
    def _paste_clipboard(self):
        try:
            txt = self.clipboard_get().strip()
            if txt:
                self.url_entry.delete(0, 'end')
                self.url_entry.insert(0, txt)
        except Exception:
            pass

    def _check_clipboard(self):
        try:
            clip = self.clipboard_get().strip()
            domains = ["youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "fb.watch", "x.com", "twitter.com"]
            if clip and any(d in clip.lower() for d in domains):
                self.url_entry.delete(0, 'end')
                self.url_entry.insert(0, clip)
        except Exception:
            pass

    def _browse_dir(self):
        d = filedialog.askdirectory(initialdir=self.save_dir.get())
        if d:
            self.save_dir.set(d)

    def _open_downloads(self):
        target = self.save_dir.get()
        if os.path.exists(target):
            os.startfile(target)

    def _append_log(self, text):
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")

    def _set_status(self, text, color="#38bdf8"):
        self.status_lbl.configure(text=text, text_color=color)

    def _cancel_download(self):
        if self.current_process and self.is_downloading:
            try:
                self.current_process.terminate()
                self._append_log(">>> تم إيقاف عملية التحميل بواسطة المستخدم.")
                self._set_status("تم إلغاء التحميل.", "#f87171")
            except Exception as e:
                self._append_log(f"خطأ أثناء الإلغاء: {e}")
        self._finish_download_state()

    def _finish_download_state(self):
        self.is_downloading = False
        self.dl_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")

    def _start_download(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("تنبيه", "يرجى لصق رابط الفيديو أو الستوري أو المنشور أولاً!")
            return

        self.is_downloading = True
        self.dl_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.prog_bar.set(0)
        self.log_box.delete("1.0", "end")

        # INTELLIGENT ROUTING:
        if "instagram.com/stories/" in url:
            self._set_status("🎯 تم اكتشاف رابط ستوري إنستجرام... جارٍ الاستخراج المباشر...", "#38bdf8")
            thread = threading.Thread(target=self._run_instagram_story, args=(url,), daemon=True)
            thread.start()

        elif "instagram.com/p/" in url or "instagram.com/reel/" in url:
            self._set_status("🎯 تم اكتشاف منشور إنستجرام (صور / فيديو / ألبوم كاروسيل)... جارٍ المعالجة...", "#38bdf8")
            thread = threading.Thread(target=self._run_instagram_post, args=(url,), daemon=True)
            thread.start()

        elif "facebook.com/photo" in url:
            self._set_status("🎯 تم اكتشاف صورة فيسبوك... جارٍ التنزيل بالجودة الأصلية...", "#38bdf8")
            thread = threading.Thread(target=self._run_facebook_photo, args=(url,), daemon=True)
            thread.start()

        elif "facebook.com/stories/" in url:
            self._set_status("🎯 تم اكتشاف رابط ستوري فيسبوك... فتح نافذة المعاينة التفاعلية...", "#38bdf8")
            self._handle_facebook_story(url)

        else:
            self._set_status("جارٍ فحص الرابط وتجهيز محرك التحميل...", "#38bdf8")
            thread = threading.Thread(target=self._run_ytdlp, args=(url,), daemon=True)
            thread.start()

    # ---------------------------------------------------------
    # SPECIAL ENGINE: INSTAGRAM STORIES
    # ---------------------------------------------------------
    def _run_instagram_story(self, url):
        self._append_log("⚡ تشغيل محرك ستوريات إنستجرام المدمج...")
        cookie_path = self.cookies_file.get() if self.use_cookies.get() else DEFAULT_COOKIES_FILE

        def prog_cb(pct, msg):
            self.after(0, self._update_progress, pct, msg)

        def log_cb(msg):
            self.after(0, self._append_log, msg)

        try:
            ok, result = story_engine.download_instagram_story(
                url=url,
                save_dir=self.save_dir.get(),
                cookie_path=cookie_path,
                progress_cb=prog_cb,
                log_cb=log_cb
            )
            if ok:
                count = len(result) if isinstance(result, list) else 1
                self.after(0, self._on_story_success, count)
            else:
                self.after(0, self._on_error, result)
        except Exception as ex:
            self.after(0, self._on_error, str(ex))
        finally:
            self.after(0, self._finish_download_state)

    # ---------------------------------------------------------
    # SPECIAL ENGINE: INSTAGRAM POSTS & CAROUSELS (ALBUMS)
    # ---------------------------------------------------------
    def _run_instagram_post(self, url):
        self._append_log("⚡ تشغيل محرك منشورات إنستجرام (يدعم الصور، الفيديوهات، وألبومات الكاروسيل بالكامل)...")
        cookie_path = self.cookies_file.get() if self.use_cookies.get() else DEFAULT_COOKIES_FILE

        def prog_cb(pct, msg):
            self.after(0, self._update_progress, pct, msg)

        def log_cb(msg):
            self.after(0, self._append_log, msg)

        try:
            ok, result = story_engine.download_instagram_post(
                url=url,
                save_dir=self.save_dir.get(),
                cookie_path=cookie_path,
                progress_cb=prog_cb,
                log_cb=log_cb
            )
            if ok:
                count = len(result) if isinstance(result, list) else 1
                self.after(0, self._on_post_success, count)
            else:
                self._append_log(f"⚠️ ملاحظة من محرك الصور: {result}")
                self._append_log("🔄 جارٍ التحويل لمحرك الفيديو الاحتياطي (yt-dlp)...")
                self._run_ytdlp(url)
                return
        except Exception as ex:
            self._append_log(f"⚠️ خطأ أثناء المعالجة: {ex}، تجربة التحميل الاحتياطي...")
            self._run_ytdlp(url)
            return
        finally:
            self.after(0, self._finish_download_state)

    def _on_post_success(self, count):
        self.prog_bar.set(1.0)
        self._set_status(f"تم تحميل وحفظ {count} ملف بنجاح من منشور إنستجرام! 🎉", "#4ade80")
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass
        messagebox.showinfo("نجاح التحميل", f"تم تحميل وحفظ {count} ملف (صور/فيديوهات) بنجاح!\nتجد الملفات الآن في مجلد التنزيلات.")

    # ---------------------------------------------------------
    # SPECIAL ENGINE: FACEBOOK PHOTOS
    # ---------------------------------------------------------
    def _run_facebook_photo(self, url):
        self._append_log("⚡ تشغيل محرك صور فيسبوك عالية الدقة...")
        cookie_path = self.cookies_file.get() if self.use_cookies.get() else DEFAULT_COOKIES_FILE

        def prog_cb(pct, msg):
            self.after(0, self._update_progress, pct, msg)

        def log_cb(msg):
            self.after(0, self._append_log, msg)

        try:
            ok, result = story_engine.download_facebook_photo(
                url=url,
                save_dir=self.save_dir.get(),
                cookie_path=cookie_path,
                progress_cb=prog_cb,
                log_cb=log_cb
            )
            if ok:
                self.after(0, self._on_success)
            else:
                self.after(0, self._on_error, result)
        except Exception as ex:
            self.after(0, self._on_error, str(ex))
        finally:
            self.after(0, self._finish_download_state)

    # ---------------------------------------------------------
    # INTERACTIVE FACEBOOK STORY HANDLER
    # ---------------------------------------------------------
    def _handle_facebook_story(self, url):
        self._append_log("🌐 فتح رابط الستوري في متصفح Chrome...")
        webbrowser.open(url)
        self._append_log("🎯 فتح نافذة المعاينة التفاعلية لاختيار الستوري وحفظها...")
        self.after(1000, self._open_facebook_story_picker)
        self._finish_download_state()

    def _open_facebook_story_picker(self):
        FacebookStoryPickerWindow(self, self.save_dir.get(), on_saved_cb=lambda path: self._append_log(f"✅ تم حفظ ستوري فيسبوك: {os.path.basename(path)}"))

    def _on_story_success(self, count):
        self.prog_bar.set(1.0)
        self._set_status(f"تم تحميل وحفظ {count} ستوري بنجاح في مجلد التنزيلات! 🎉", "#4ade80")
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass
        messagebox.showinfo("نجاح التحميل", f"تم تحميل وحفظ {count} ستوري بنجاح!\nتجد الملفات الآن في مجلد التنزيلات.")

    # ---------------------------------------------------------
    # GENERAL YT-DLP ENGINE (YOUTUBE, REELS, TIKTOK, X)
    # ---------------------------------------------------------
    def _run_ytdlp(self, url):
        save_folder = self.save_dir.get()
        out_template = os.path.join(save_folder, "%(title)s.%(ext)s")

        clean_url = url
        if "instagram.com/reel/" in url or "facebook.com/reel/" in url:
            clean_url = url.split("?")[0]

        cmd = [YTDLP_BIN, "--newline", "--no-colors", "-o", out_template]

        if FFMPEG_DIR and os.path.exists(FFMPEG_DIR):
            cmd.extend(["--ffmpeg-location", FFMPEG_DIR])

        c_file = self.cookies_file.get()
        cookies_used = False
        if self.use_cookies.get() and c_file and os.path.exists(c_file):
            cmd.extend(["--cookies", c_file])
            cookies_used = True
            self._append_log(f"تم تفعيل ملف الكوكيز بنجاح: {os.path.basename(c_file)}")

        choice = self.quality_seg.get()
        if "صوت MP3 (عالي)" in choice:
            cmd.extend(["-x", "--audio-format", "mp3", "--audio-quality", "0"])
        elif "صوت MP3 (متوسط)" in choice:
            cmd.extend(["-x", "--audio-format", "mp3", "--audio-quality", "2"])
        elif "1080p" in choice:
            cmd.extend(["-f", "bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4"])
        elif "720p" in choice:
            cmd.extend(["-f", "bv*[height<=720]+ba/b[height<=720]", "--merge-output-format", "mp4"])
        elif "480p" in choice:
            cmd.extend(["-f", "bv*[height<=480]+ba/b[height<=480]", "--merge-output-format", "mp4"])
        else: # Best
            cmd.extend(["-f", "bv*+ba/b", "--merge-output-format", "mp4"])

        cmd.extend(["--no-check-certificates", "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"])
        cmd.append(clean_url)

        self._append_log(f"جارٍ الاتصال بالرابط: {clean_url[:65]}...")

        try:
            startupinfo = None
            if os.name == 'nt':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

            self.current_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                startupinfo=startupinfo
            )

            progress_regex = re.compile(r"\[download\]\s+(\d+\.?\d*)%\s+of\s+~?([^\s]+)\s+at\s+([^\s]+)\s+ETA\s+([^\s]+)")
            captured_output = []

            for line in self.current_process.stdout:
                line_clean = line.strip()
                if not line_clean:
                    continue

                captured_output.append(line_clean)
                self.after(0, self._append_log, line_clean)

                prog_match = progress_regex.search(line_clean)
                if prog_match:
                    pct = float(prog_match.group(1)) / 100.0
                    size = prog_match.group(2)
                    speed = prog_match.group(3)
                    eta = prog_match.group(4)
                    status_msg = f"جارٍ التحميل: {pct*100:.1f}% من {size} (السرعة: {speed} - المتبقي: {eta})"
                    self.after(0, self._update_progress, pct, status_msg)
                elif "100%" in line_clean or "has already been downloaded" in line_clean:
                    self.after(0, self._update_progress, 1.0, "جارٍ دمج ومعالجة الملف النهائي...")

            self.current_process.wait()
            ret_code = self.current_process.returncode

            if ret_code == 0:
                self.after(0, self._on_success)
            elif not self.is_downloading:
                pass
            else:
                full_log = "\n".join(captured_output)
                if cookies_used and any(k in full_log for k in ["DPAPI", "cookie", "Could not copy Chrome cookie"]):
                    self._append_log("⚠️ حدث تعارض في ملف الكوكيز، جارٍ إعادة المحاولة تلقائياً بالتحميل المباشر...")
                    self.use_cookies.set(False)
                    self._run_ytdlp(url)
                    return

                self.after(0, self._on_error, f"كود الخطأ: {ret_code}")

        except Exception as ex:
            self.after(0, self._on_error, str(ex))
        finally:
            self.after(0, self._finish_download_state)

    def _update_progress(self, pct, status_msg):
        self.prog_bar.set(pct)
        self._set_status(status_msg, "#38bdf8")

    def _on_success(self):
        self.prog_bar.set(1.0)
        self._set_status("تم التحميل بنجاح وتم حفظ الملف في مجلد التنزيلات! 🎉", "#4ade80")
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass
        messagebox.showinfo("نجاح التحميل", "تم تحميل ومعالجة الفيديو بنجاح!\nتستطيع فتحه الآن من مجلد التنزيلات.")

    def _on_error(self, err_msg):
        self._set_status(f"خطأ أثناء التحميل: {err_msg}", "#f87171")
        messagebox.showerror("خطأ في التحميل", f"تعذر إكمال التحميل:\n{err_msg}\n\nتأكد من صحة الرابط أو استخدم الكوكيز للمحتوى الخاص.")

    # ---------------------------------------------------------
    # TAB 2 LOGIC: WHATSAPP STATUS SAVER (WINDOWS EXCLUSIVE)
    # ---------------------------------------------------------
    def _scan_wa_items(self):
        if self._wa_scanning:
            return
        self._wa_scanning = True
        self.scan_wa_btn.configure(state="disabled", text="⏳ جاري فحص كاش واتساب...")
        self.wa_status_lbl.configure(
            text="جارٍ فحص ذاكرة وكاش تطبيق واتساب ويندوز ومطابقة الحالات...",
            text_color="#38bdf8"
        )
        self.update_idletasks()

        hours = 0
        if "24 ساعة" in self.wa_time_filter:
            hours = 24
        elif "7 أيام" in self.wa_time_filter:
            hours = 168

        def _worker():
            try:
                items = scan_whatsapp_windows_exclusive(hours_limit=hours, min_size=5000)
                err = None
            except Exception as exc:
                items = []
                err = str(exc)
            self.after(0, self._on_wa_scan_done, items, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_wa_scan_done(self, items, err=None):
        self._wa_scanning = False
        self.scan_wa_btn.configure(state="normal", text="🔄 فحص وتحديث حالات الواتساب")
        if err:
            self.wa_status_lbl.configure(text=f"⚠️ تعذر الفحص: {err}", text_color="#f87171")
            return
        self.wa_items = items
        self._render_wa_cards()

    def _on_wa_scope_changed(self, value):
        self.wa_scope_filter = value
        self._render_wa_cards()

    def _on_wa_filter_changed(self, value):
        self.wa_filter = value
        self._render_wa_cards()

    def _on_wa_time_changed(self, value):
        self.wa_time_filter = value
        self._scan_wa_items()

    def _get_filtered_wa_items(self):
        filtered = []
        only_status = (self.wa_scope_filter == "🟢 الحالات فقط")
        for it in self.wa_items:
            if only_status and not it.get('is_status'):
                continue
            if self.wa_filter == "🎬 الفيديوهات فقط" and it['ext'] not in ['.mp4', '.mov', '.webm']:
                continue
            if self.wa_filter == "🖼️ الصور فقط" and it['ext'] not in ['.jpg', '.png', '.webp']:
                continue
            filtered.append(it)
        return filtered

    def _render_wa_cards(self):
        for widget in self.wa_scroll.winfo_children():
            widget.destroy()

        filtered = self._get_filtered_wa_items()
        st_count = sum(1 for x in self.wa_items if x.get('is_status'))
        v_count = sum(1 for x in filtered if x['ext'] in ['.mp4', '.mov', '.webm'])
        p_count = sum(1 for x in filtered if x['ext'] in ['.jpg', '.png', '.webp'])
        self.wa_status_lbl.configure(
            text=f"✅ حالات واتساب المؤكدة: {st_count} ｜ كل وسائط واتساب: {len(self.wa_items)} ｜ المعروض: {len(filtered)} ({v_count} فيديو، {p_count} صورة)",
            text_color="#4ade80"
        )

        if not filtered:
            if self.wa_scope_filter == "🟢 الحالات فقط" and self.wa_items:
                msg = (
                    "لا توجد حالات واتساب مؤكدة حالياً ضمن هذا الفلتر الزمني.\n"
                    "شاهد الحالات في تطبيق واتساب ويندوز (وانتظر اكتمال تحميل الفيديو) ثم أعد الفحص،\n"
                    "أو بدّل الفلتر بالأعلى إلى '📱 كل وسائط واتساب'."
                )
            else:
                msg = (
                    "لا توجد وسائط معروضة حالياً في كاش تطبيق واتساب ويندوز.\n"
                    "افتح تطبيق واتساب على الكمبيوتر وشاهد الحالات التي تريدها، ثم اضغط 'فحص وتحديث حالات الواتساب'."
                )
            empty_lbl = ctk.CTkLabel(
                self.wa_scroll,
                text=msg,
                font=ctk.CTkFont(size=12),
                text_color="#94a3b8"
            )
            empty_lbl.pack(pady=40)
            self.save_all_wa_btn.configure(state="disabled")
            return

        self.save_all_wa_btn.configure(state="normal")

        max_render = 120
        if len(filtered) > max_render:
            ctk.CTkLabel(
                self.wa_scroll,
                text=f"⚡ يتم عرض أحدث {max_render} عنصر من أصل {len(filtered)} لتسريع الواجهة — زر 'حفظ المعروض' يحفظ جميع العناصر ({len(filtered)}).",
                font=ctk.CTkFont(size=11),
                text_color="#38bdf8"
            ).pack(pady=(4, 6))

        for idx, it in enumerate(filtered[:max_render]):
            is_st = it.get('is_status', False)
            card = ctk.CTkFrame(
                self.wa_scroll,
                corner_radius=10,
                fg_color="#151e32",
                border_width=1,
                border_color="#166534" if is_st else "#1e293b"
            )
            card.pack(fill="x", padx=6, pady=4)

            save_single_btn = ctk.CTkButton(
                card,
                text="💾 حفظ",
                width=65,
                height=34,
                fg_color="#0284c7",
                hover_color="#0369a1",
                font=ctk.CTkFont(weight="bold"),
                command=lambda item=it, i=idx: self._save_single_wa(item, i)
            )
            save_single_btn.pack(side="left", padx=4, pady=8)

            play_btn = ctk.CTkButton(
                card,
                text="▶️ تشغيل / معاينة",
                width=105,
                height=34,
                fg_color="#22c55e",
                hover_color="#16a34a",
                font=ctk.CTkFont(weight="bold"),
                command=lambda item=it, i=idx: self._preview_wa_file(item, i)
            )
            play_btn.pack(side="left", padx=4, pady=8)

            thumb = get_or_create_thumbnail(
                it['path'], it['ext'], size=(64, 48),
                offset=it.get('offset', 0), length=it.get('length')
            )
            if thumb:
                thumb_lbl = ctk.CTkLabel(card, text="", image=thumb)
                thumb_lbl.pack(side="left", padx=8, pady=4)

            dt_str = datetime.datetime.fromtimestamp(it['mtime']).strftime('%Y-%m-%d  %I:%M %p')
            icon = "🎬 فيديو" if it['ext'] in ['.mp4', '.mov', '.webm'] else "🖼️ صورة"
            dims_txt = f"  [{it['dims']}]" if it.get('dims') else ""
            badge = "🟢 حالة" if is_st else "💬 واتساب"
            info_text = f"{badge} ｜ {icon}{dims_txt}  ｜  الحجم: {it['size_mb']:.2f} MB  ｜  {it['rel_time']} ({dt_str})"

            lbl = ctk.CTkLabel(card, text=info_text, font=ctk.CTkFont(size=12, weight="bold"), text_color="#f8fafc")
            lbl.pack(side="right", padx=14, pady=10)

    def _preview_wa_file(self, item, idx):
        ext = item['ext']
        if os.path.exists(item['path']):
            temp_view = os.path.join(THUMB_CACHE_DIR, f"wa_view_{idx}_{int(time.time())}{ext}")
            if copy_wa_item_to_file(item, temp_view):
                os.startfile(temp_view)
            else:
                messagebox.showerror("خطأ", "تعذر فك ملف المعاينة أو قراءة الكاش.")

    def _save_single_wa(self, item, idx):
        os.makedirs(WA_STATUS_DIR, exist_ok=True)
        dt_str = datetime.datetime.fromtimestamp(item['mtime']).strftime('%Y%m%d_%H%M%S')
        prefix = "حالة_واتساب" if item.get('is_status') else "وسائط_واتساب"
        dst_name = f"{prefix}_{dt_str}_{idx}{item['ext']}"
        dst = os.path.join(WA_STATUS_DIR, dst_name)
        try:
            if copy_wa_item_to_file(item, dst):
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_OK)
                except Exception:
                    pass
                messagebox.showinfo("تم الحفظ", f"تم الحفظ بنجاح في مجلد الحالات:\n{dst}")
            else:
                messagebox.showerror("خطأ", "تعذر حفظ الملف من كاش واتساب.")
        except Exception as e:
            messagebox.showerror("خطأ", f"تعذر حفظ الملف: {e}")

    def _save_all_wa(self):
        targets = self._get_filtered_wa_items()
        if not targets:
            return
        os.makedirs(WA_STATUS_DIR, exist_ok=True)
        copied = 0
        for idx, it in enumerate(targets, 1):
            dt_str = datetime.datetime.fromtimestamp(it['mtime']).strftime('%Y%m%d_%H%M%S')
            prefix = "حالة_واتساب" if it.get('is_status') else "وسائط_واتساب"
            dst_name = f"{prefix}_{dt_str}_{idx}{it['ext']}"
            dst = os.path.join(WA_STATUS_DIR, dst_name)
            try:
                if copy_wa_item_to_file(it, dst):
                    copied += 1
            except Exception:
                continue

        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass

        messagebox.showinfo("تم الحفظ بنجاح", f"تم حفظ {copied} عنصر من تطبيق واتساب في مجلد:\n{WA_STATUS_DIR}")
        self._open_wa_dir()

    def _open_wa_dir(self):
        os.makedirs(WA_STATUS_DIR, exist_ok=True)
        os.startfile(WA_STATUS_DIR)

    # ---------------------------------------------------------
    # TAB 3 LOGIC: BROWSER / FACEBOOK MEDIA
    # ---------------------------------------------------------
    def _scan_browser_items(self):
        self.b_status_lbl.configure(text="جارٍ استخراج ميديا المتصفح وفيسبوك...")
        self.update()

        hours = 72
        if "ساعة" in self.browser_time_filter:
            hours = 1
        elif "24 ساعة" in self.browser_time_filter:
            hours = 24

        items = scan_browser_cache(hours_limit=hours, min_size=40000)
        self.browser_items = items
        self._render_browser_cards()

    def _on_b_filter_changed(self, value):
        self.browser_filter = value
        self._render_browser_cards()

    def _on_b_time_changed(self, value):
        self.browser_time_filter = value
        self._scan_browser_items()

    def _render_browser_cards(self):
        for widget in self.b_scroll.winfo_children():
            widget.destroy()

        filtered = []
        for it in self.browser_items:
            if self.browser_filter == "🎬 الفيديوهات فقط" and it['ext'] != '.mp4':
                continue
            if self.browser_filter == "🖼️ الصور فقط" and it['ext'] not in ['.jpg', '.png', '.webp']:
                continue
            filtered.append(it)

        v_count = sum(1 for x in self.browser_items if x['ext'] == '.mp4')
        p_count = sum(1 for x in self.browser_items if x['ext'] in ['.jpg', '.png', '.webp'])
        self.b_status_lbl.configure(
            text=f"✅ إجمالي ميديا المتصفح: {len(self.browser_items)} ({v_count} فيديو، {p_count} صورة) ｜ المعروض: {len(filtered)}",
            text_color="#38bdf8"
        )

        if not filtered:
            empty_lbl = ctk.CTkLabel(
                self.b_scroll,
                text="لا توجد ميديا متصفح مطابقة حالياً.\nتصفح الفيديوهات والستوريات في فيسبوك أو إنستجرام على Chrome، ثم أعد الفحص.",
                font=ctk.CTkFont(size=12),
                text_color="#94a3b8"
            )
            empty_lbl.pack(pady=40)
            self.save_all_b_btn.configure(state="disabled")
            return

        self.save_all_b_btn.configure(state="normal")

        for idx, it in enumerate(filtered[:100]):
            card = ctk.CTkFrame(self.b_scroll, corner_radius=10, fg_color="#151e32", border_width=1, border_color="#1e293b")
            card.pack(fill="x", padx=6, pady=4)

            save_single_btn = ctk.CTkButton(
                card,
                text="💾 حفظ",
                width=65,
                height=32,
                fg_color="#0284c7",
                hover_color="#0369a1",
                font=ctk.CTkFont(weight="bold"),
                command=lambda item=it, i=idx: self._save_single_browser(item, i)
            )
            save_single_btn.pack(side="left", padx=4, pady=8)

            play_btn = ctk.CTkButton(
                card,
                text="▶️ تشغيل / معاينة",
                width=100,
                height=32,
                fg_color="#16a34a",
                hover_color="#15803d",
                font=ctk.CTkFont(weight="bold"),
                command=lambda item=it, i=idx: self._preview_browser_file(item, i)
            )
            play_btn.pack(side="left", padx=4, pady=8)

            thumb = get_or_create_thumbnail(it['path'], it['ext'], size=(60, 48))
            if thumb:
                thumb_lbl = ctk.CTkLabel(card, text="", image=thumb)
                thumb_lbl.pack(side="left", padx=8, pady=4)

            dt_str = datetime.datetime.fromtimestamp(it['mtime']).strftime('%Y-%m-%d  %I:%M %p')
            icon = "🎬 فيديو" if it['ext'] == '.mp4' else "🖼️ صورة"
            info_text = f"{icon}  ｜  الحجم: {it['size_mb']:.2f} MB  ｜  {it['rel_time']}"

            lbl = ctk.CTkLabel(card, text=info_text, font=ctk.CTkFont(size=12), text_color="#f8fafc")
            lbl.pack(side="right", padx=14, pady=10)

    def _preview_browser_file(self, item, idx):
        file_path = item['path']
        ext = item['ext']
        if os.path.exists(file_path):
            temp_view = os.path.join(tempfile.gettempdir(), f"browser_view_{idx}{ext}")
            if copy_file_shared(file_path, temp_view):
                os.startfile(temp_view)

    def _save_single_browser(self, item, idx):
        os.makedirs(BROWSER_MEDIA_DIR, exist_ok=True)
        dt_str = datetime.datetime.fromtimestamp(item['mtime']).strftime('%Y%m%d_%H%M%S')
        dst_name = f"ميديا_فيسبوك_{dt_str}_{idx}{item['ext']}"
        dst = os.path.join(BROWSER_MEDIA_DIR, dst_name)
        try:
            if copy_file_shared(item['path'], dst):
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_OK)
                except Exception:
                    pass
                messagebox.showinfo("تم الحفظ", f"تم حفظ الملف بنجاح في:\n{dst}")
            else:
                messagebox.showerror("خطأ", "تعذر حفظ الملف.")
        except Exception as e:
            messagebox.showerror("خطأ", f"تعذر حفظ الملف: {e}")

    def _save_all_browser(self):
        if not self.browser_items:
            return
        os.makedirs(BROWSER_MEDIA_DIR, exist_ok=True)
        copied = 0
        for idx, it in enumerate(self.browser_items, 1):
            dt_str = datetime.datetime.fromtimestamp(it['mtime']).strftime('%Y%m%d_%H%M%S')
            dst_name = f"ميديا_فيسبوك_{dt_str}_{idx}{it['ext']}"
            dst = os.path.join(BROWSER_MEDIA_DIR, dst_name)
            try:
                if copy_file_shared(it['path'], dst):
                    copied += 1
            except Exception:
                continue

        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass

        messagebox.showinfo("تم الحفظ بنجاح", f"تم حفظ {copied} ملف في مجلد:\n{BROWSER_MEDIA_DIR}")
        self._open_browser_dir()

    def _open_browser_dir(self):
        os.makedirs(BROWSER_MEDIA_DIR, exist_ok=True)
        os.startfile(BROWSER_MEDIA_DIR)

if __name__ == "__main__":
    app = ModernMediaApp()
    app.mainloop()
