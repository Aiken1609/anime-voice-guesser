"""Duration of an uploaded MP4 or WebM, read from the container (no ffmpeg).

Covers what contributors actually send: MP4 from editors / ffmpeg (duration in
`mvhd`), fragmented MP4 from browser recorders (summed from the fragments),
and WebM with or without a Duration in its header (browser recorders leave it
out; then the last block's timestamp is used). None when it can't be read.
"""
import struct

# ---------------------------------------------------------------- MP4


def _boxes(data, start, end):
    """(type, payload start, box end) of the boxes between start and end."""
    pos = start
    while pos + 8 <= end:
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        head = 8
        if size == 1:
            if pos + 16 > end:
                return
            size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
            head = 16
        elif size == 0:
            size = end - pos
        if size < head or pos + size > end:
            return
        yield kind, pos + head, pos + size
        pos += size


def _full_box(data, at, wide_fields):
    """Version, then `wide_fields` numbers (64-bit when version 1)."""
    version = data[at]
    fmt = ">" + ("Q" if version == 1 else "I") * wide_fields
    size = struct.calcsize(fmt)
    return version, struct.unpack(fmt, data[at + 4:at + 4 + size]), at + 4 + size


def _mvhd(data, at):
    version = data[at]
    if version == 1:   # creation, modification (64), timescale (32), duration (64)
        timescale, duration = struct.unpack(">IQ", data[at + 20:at + 32])
    else:
        timescale, duration = struct.unpack(">II", data[at + 12:at + 20])
    return timescale, duration


def _track_timescales(data, moov_start, moov_end):
    """track id -> media timescale (from tkhd + mdhd)."""
    out = {}
    for kind, s, e in _boxes(data, moov_start, moov_end):
        if kind != b"trak":
            continue
        track_id = timescale = None
        for k, s2, e2 in _boxes(data, s, e):
            if k == b"tkhd":
                track_id = struct.unpack(">I", data[s2 + (20 if data[s2] == 1 else 12):][:4])[0]
            elif k == b"mdia":
                for k3, s3, _e3 in _boxes(data, s2, e2):
                    if k3 == b"mdhd":
                        timescale = struct.unpack(">I", data[s3 + (20 if data[s3] == 1 else 12):][:4])[0]
        if track_id and timescale:
            out[track_id] = timescale
    return out


def _fragments_end(data, timescales, defaults):
    """Seconds up to the end of the last fragment of any track."""
    best = 0.0
    for kind, s, e in _boxes(data, 0, len(data)):
        if kind != b"moof":
            continue
        for k, s2, e2 in _boxes(data, s, e):
            if k != b"traf":
                continue
            track_id, default_duration, base, total = None, 0, None, 0
            for k3, s3, _e3 in _boxes(data, s2, e2):
                if k3 == b"tfhd":
                    flags = int.from_bytes(data[s3 + 1:s3 + 4], "big")
                    track_id = struct.unpack(">I", data[s3 + 4:s3 + 8])[0]
                    pos = s3 + 8 + (8 if flags & 0x1 else 0) + (4 if flags & 0x2 else 0)
                    default_duration = defaults.get(track_id, 0)
                    if flags & 0x8:
                        default_duration = struct.unpack(">I", data[pos:pos + 4])[0]
                elif k3 == b"tfdt":
                    base = _full_box(data, s3, 1)[1][0]
                elif k3 == b"trun":
                    flags = int.from_bytes(data[s3 + 1:s3 + 4], "big")
                    count = struct.unpack(">I", data[s3 + 4:s3 + 8])[0]
                    pos = s3 + 8 + (4 if flags & 0x1 else 0) + (4 if flags & 0x4 else 0)
                    per_sample = 4 * sum(bool(flags & f) for f in (0x100, 0x200, 0x400, 0x800))
                    if flags & 0x100:
                        for i in range(count):
                            total += struct.unpack(">I", data[pos + i * per_sample:pos + i * per_sample + 4])[0]
                    else:
                        total += count * default_duration
            scale = timescales.get(track_id)
            if scale and base is not None:
                best = max(best, (base + total) / scale)
    return best


def _mp4_seconds(data):
    moov = next(((s, e) for k, s, e in _boxes(data, 0, len(data)) if k == b"moov"), None)
    if not moov:
        return None
    timescale = duration = None
    fragment_duration = None
    defaults = {}
    for kind, s, e in _boxes(data, *moov):
        if kind == b"mvhd":
            timescale, duration = _mvhd(data, s)
        elif kind == b"mvex":
            for k, s2, _e2 in _boxes(data, s, e):
                if k == b"mehd":
                    fragment_duration = _full_box(data, s2, 1)[1][0]
                elif k == b"trex":   # track id, sample description, default duration
                    track_id, _desc, default_duration = struct.unpack(">III", data[s2 + 4:s2 + 16])
                    defaults[track_id] = default_duration
    if timescale and duration and duration != 0xFFFFFFFF and duration != 0xFFFFFFFFFFFFFFFF:
        return duration / timescale
    if timescale and fragment_duration:
        return fragment_duration / timescale
    seconds = _fragments_end(data, _track_timescales(data, *moov), defaults)
    return seconds or None


# ---------------------------------------------------------------- WebM (EBML)

SEGMENT, CLUSTER, INFO, BLOCK_GROUP = 0x18538067, 0x1F43B675, 0x1549A966, 0xA0
TIMECODE_SCALE, DURATION, CLUSTER_TIMECODE = 0x2AD7B1, 0x4489, 0xE7
SIMPLE_BLOCK, BLOCK = 0xA3, 0xA1
CONTAINERS = {SEGMENT, CLUSTER, INFO, BLOCK_GROUP}   # read inside, sizes may be unknown


def _vint(data, pos, keep_marker):
    """(value, length, unknown size?) of an EBML variable-length number."""
    first = data[pos]
    length = next((i + 1 for i in range(8) if first & (0x80 >> i)), None)
    if not length or pos + length > len(data):
        raise ValueError("bad vint")
    raw = int.from_bytes(data[pos:pos + length], "big")
    value = raw if keep_marker else raw & ((1 << (7 * length)) - 1)
    unknown = not keep_marker and value == (1 << (7 * length)) - 1
    return value, length, unknown


def _webm_seconds(data):
    scale, duration, cluster, last = 1_000_000, None, 0, None
    pos = 0
    try:
        while pos < len(data):
            element, id_len, _ = _vint(data, pos, keep_marker=True)
            size, size_len, unknown = _vint(data, pos + id_len, keep_marker=False)
            body = pos + id_len + size_len
            if element in CONTAINERS:
                pos = body           # step inside (works with unknown sizes)
                continue
            if unknown or body + size > len(data):
                break                # cut off: use what was read so far
            if element == TIMECODE_SCALE:
                scale = int.from_bytes(data[body:body + size], "big") or scale
            elif element == DURATION and size in (4, 8):
                duration = struct.unpack(">f" if size == 4 else ">d", data[body:body + size])[0]
            elif element == CLUSTER_TIMECODE:
                cluster = int.from_bytes(data[body:body + size], "big")
            elif element in (SIMPLE_BLOCK, BLOCK) and size >= 4:
                _track, track_len, _ = _vint(data, body, keep_marker=False)
                offset = struct.unpack(">h", data[body + track_len:body + track_len + 2])[0]
                last = max(last or 0, cluster + offset)
            pos = body + size
    except (ValueError, IndexError, struct.error):
        pass
    ticks = max(t for t in (duration, last) if t is not None) if (duration or last is not None) else None
    return ticks * scale / 1e9 if ticks is not None else None


def video_seconds(ext, data):
    """Duration in seconds of an MP4 / WebM file, or None when unreadable."""
    try:
        return _mp4_seconds(data) if ext == ".mp4" else _webm_seconds(data)
    except (ValueError, IndexError, struct.error):
        return None
