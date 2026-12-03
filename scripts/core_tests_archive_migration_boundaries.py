from __future__ import annotations

"""Offline regressions for migrated Nimble archives and bounded HLS export.

No live customer, B2O, or DVR requests are issued by this script.
"""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from linkvideo_vpn_helper.services.archive_service import (
    ArchiveCamera, ArchiveDiscovery, ArchiveService, ArchiveSlice,
)
from linkvideo_vpn_helper.services.archive_download_methods import (
    MANUAL_FFMPEG_TEMPLATE, _ffmpeg_transport_args, _hls_clip_offset,
)

camera = ArchiveCamera(
    "304185", "linkvideo_304185", "mtx-archcore03.video.goodline.info",
    "linkvideo_304185", "wmsAuthSign=fake", 7, {},
)
srv = ArchiveService.__new__(ArchiveService)
media_start = datetime(2026, 12, 3, 5, 59, 50, tzinfo=timezone.utc).timestamp()
requested_start = media_start + 10
playlist = (
    "#EXTM3U\n#EXT-X-VERSION:3\n"
    "#EXT-X-PROGRAM-DATE-TIME:2026-12-03T05:59:50Z\n"
    + "".join("#EXTINF:10.0,\npart-%s.ts\n" % i for i in range(8))
    + "#EXT-X-ENDLIST\n"
)
with patch.object(srv, "_http_hls_text", return_value=playlist):
    info, errors = srv._probe_hls_host(
        camera.server, camera, requested_start, requested_start + 60, 2
    )
assert info is not None, errors
assert abs(info["duration"] - 60) < 0.001, info
assert abs(info["media_start"] - media_start) < 0.001, info

discovery = ArchiveDiscovery(
    camera, requested_start, requested_start + 60, [],
    [], [camera.server], [],
    hls_fallback_media_start=info["media_start"],
)
assert abs(_hls_clip_offset(discovery) - 10) < 0.001
for manual in ("", MANUAL_FFMPEG_TEMPLATE):
    cmd = _ffmpeg_transport_args(
        SimpleNamespace(_lv_archive_manual_command=manual),
        "ffmpeg", "https://example.org/playlist.m3u8", Path("test.mp4"),
        clip_offset=_hls_clip_offset(discovery),
        clip_duration=discovery.requested_duration,
    )
    assert cmd[-1] == "test.mp4", cmd
    assert cmd[cmd.index("-t") + 1] == "60.000", cmd
    assert cmd[cmd.index("-ss") + 1] == "10.000", cmd
    assert cmd.index("-ss") > cmd.index("-i"), cmd

class MemorySettings:
    def __init__(self):
        self.items = {}

    def value(self, key, default="", _type=str):
        return self.items.get(key, default)

    def setValue(self, key, val):
        self.items[key] = val

    def remove(self, key):
        self.items.pop(key, None)

srv.settings = MemorySettings()
srv.b2o = SimpleNamespace(
    normalize_vcore_host=lambda host: str(host or "").lower().strip(),
    valid_operator_id=int,
    archive_servers=lambda operator, **kwargs: [],
)
old = "b2o-vcore08.video.goodline.info"
assert srv.set_legacy_host_for_camera(camera.label, old) == old
assert srv.legacy_hosts_for_camera(camera.label) == [old]
assert srv.legacy_hosts_for_camera("linkvideo_999999") == []
assert srv._deep_candidate_hosts(camera.server, 241, camera.label)[0] == old
try:
    srv.set_legacy_host_for_camera(camera.label, "127.0.0.1:8086")
except ValueError:
    pass
else:
    raise AssertionError("Untrusted legacy archive host was accepted")
assert srv.legacy_hosts_for_camera(camera.label) == [old]

calls = []
srv._probe_hls_host = lambda host, *_args: (
    calls.append(("hls", host)) or (None, [])
)
srv._probe_host_fast = lambda host, camera_, start_, end_, source_: (
    calls.append(("timeline", host)) or
    [ArchiveSlice(host, "main", camera_.stream_name, start_, end_, camera_.signature, source_)]
)
results, pending = srv._probe_hosts_daemon(
    [old], camera, requested_start, requested_start + 60,
    socket_timeout=1, max_workers=1, deadline_seconds=2,
    legacy_hosts={old},
)
assert not pending, pending
assert len(results) == 1 and results[0][1] is not None, results
assert results[0][1]["slices"][0].source == "legacy-nimble", results
assert calls == [("timeline", old)], calls

# The previous Nimble stream can have a different name from MediaMTX.
# In that case the canonical camera label is tried first on the old host.
legacy_camera = ArchiveCamera(
    camera.camera_id, camera.label, camera.server, "mtx_new_name",
    camera.signature, 7, {},
)
seen_urls = []
def old_timeline(url, timeout):
    seen_urls.append(url)
    if "/main/linkvideo_304185?" in url:
        return ('{"segments":[{"start":%s,"end":%s}]}' %
                (requested_start, requested_start + 60))
    raise ConnectionError("No timeline")
with patch.object(srv, "_http_text", side_effect=old_timeline):
    slices = ArchiveService._probe_host_fast(
        srv, old, legacy_camera, requested_start, requested_start + 60,
        "legacy-nimble",
    )
assert len(slices) == 1 and slices[0].source == "legacy-nimble", slices
assert any("/main/linkvideo_304185?" in url for url in seen_urls), seen_urls

print("ARCHIVE MIGRATION AND HLS CLIPPING REGRESSIONS OK")
