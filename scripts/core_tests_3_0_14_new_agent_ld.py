from __future__ import annotations

"""Offline camera agent contract and themed UI smoke tests."""

import json
import os
import socket
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QComboBox
from linkvideo_vpn_helper.services.agent_service import AgentCamera, AgentService
from linkvideo_vpn_helper.services.vpn_service import SessionCredentials
from linkvideo_vpn_helper.ui.pages.new_agent_page import NewAgentPage
from linkvideo_vpn_helper.ui.main_window import MainWindow
from linkvideo_vpn_helper.ui.nav_icons import navigation_icon

creds = SessionCredentials(username="fictional-operator", password="not-real")
RESOLVED_HOSTS = {
    f"agent-vcore{index:02d}.video.goodline.info" for index in range(1, 11)
} | {
    "agent-vcoreA.video.goodline.info",
    "rb-agent-vcore01.video.goodline.info",
}

def fake_resolver(host, port, *, type):
    assert port == AgentService.PORT and type == socket.SOCK_STREAM
    if host in RESOLVED_HOSTS:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    raise socket.gaierror(socket.EAI_NONAME, "fictional NXDOMAIN")

service = AgentService(None, creds, resolver=fake_resolver)
assert service.PORT == 19999
servers = service.servers()
assert len(servers) == 12
assert "agent-vcore08.video.goodline.info" in servers
assert "agent-vcore10.video.goodline.info" in servers
assert "agent-vcore11.video.goodline.info" not in servers
assert "agent-vcoreA.video.goodline.info" in servers
assert "rb-agent-vcore01.video.goodline.info" in servers
assert "rb-agent-test-vcore01.video.goodline.info" not in servers
assert "b2o-vcore-agent-test.video.goodline.info" not in servers

# Future numbered, rb-prefixed and letter-suffixed reserves need no code edit.
FUTURE_HOSTS = {
    "agent-vcore11.video.goodline.info",
    "agent-vcoreB.video.goodline.info",
    "rb-agent-vcore02.video.goodline.info",
    "rb-agent-vcoreA.video.goodline.info",
}
def future_resolver(host, port, *, type):
    if host in FUTURE_HOSTS:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    return fake_resolver(host, port, type=type)

future_servers = AgentService(None, creds, resolver=future_resolver).servers()
assert len(future_servers) == 16
assert FUTURE_HOSTS <= set(future_servers)
assert all("test" not in host for host in AgentService._server_candidates())

def temporary_dns_failure(host, port, *, type):
    raise socket.gaierror(socket.EAI_AGAIN, "fictional temporary DNS failure")

fallback = AgentService(None, creds, resolver=temporary_dns_failure)
assert fallback.servers() == AgentService.SERVERS
assert MainWindow.NAV_ITEMS.index(next(x for x in MainWindow.NAV_ITEMS if x[0] == "new_agent")) == (
    MainWindow.NAV_ITEMS.index(next(x for x in MainWindow.NAV_ITEMS if x[0] == "tariffs")) + 1
)

class FakeResponse:
    status_code = 200
    def __init__(self, payload):
        self.content = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    def raise_for_status(self):
        pass
    def json(self):
        return json.loads(self.content)

calls = []
image_settings = {"ImageRotation": 0, "Brightness": 50}
video_settings = {
    "VideoStreamInfos": [
        {"ID": 0, "VideoEncodeInfo": {"BitRate": "1024", "Width": 1920}},
        {"ID": 1, "VideoEncodeInfo": {"BitRate": "256"}},
    ]
}
serial = "210235UFHK3251001212"
host = "agent-vcore01.video.goodline.info"

def fake_get(url, **kwargs):
    calls.append(("GET", url, kwargs))
    assert kwargs["auth"] == ("fictional-operator", "not-real")
    assert kwargs["allow_redirects"] is False
    if url.endswith("/camera/list"):
        if url.startswith(f"http://{host}:19999/"):
            return FakeResponse([{
                "serial_number": serial, "agent_version": [1, 2, 3],
                "vendor": "LD", "model": "demo", "connect_time": "today",
            }])
        return FakeResponse([])
    raise AssertionError(url)

def fake_put(url, **kwargs):
    calls.append(("PUT", url, kwargs))
    assert kwargs["allow_redirects"] is False
    assert kwargs["auth"] == ("fictional-operator", "not-real")
    raw = kwargs["data"]
    if raw.startswith(b"GET "):
        path = raw.split(b" ", 2)[1].decode()
        if path == service.IMAGE_ENHANCE_PATH:
            return FakeResponse({"Response": {"ResponseCode": 0, "Data": dict(image_settings)}})
        if path == service.VIDEO_STREAMS_PATH:
            return FakeResponse({"Response": {"ResponseCode": 0, "Data": video_settings}})
        raise AssertionError(path)
    if raw.startswith(b"PUT "):
        path = raw.split(b" ", 2)[1].decode()
        body = json.loads(raw.split(b"\r\n\r\n", 1)[1])
        assert f"Content-Length: {len(raw.split(b'\r\n\r\n', 1)[1])}".encode() in raw
        if path == service.IMAGE_ENHANCE_PATH:
            image_settings.update(body)
        elif path == service.VIDEO_STREAMS_PATH:
            video_settings.update(body)
        elif path.startswith("/LAPI/V1.0/System/Time"):
            pass
        else:
            raise AssertionError(path)
        return FakeResponse({"Response": {"ResponseCode": 0}})
    raise AssertionError(raw[:20])

with patch("linkvideo_vpn_helper.services.agent_service.requests.get", side_effect=fake_get), \
     patch("linkvideo_vpn_helper.services.agent_service.requests.put", side_effect=fake_put):
    camera = service.find_camera(serial)
    assert isinstance(camera, AgentCamera)
    assert camera.server == host
    assert camera.version_text == "1.2.3"
    assert service.find_camera(serial) == camera
    before, after = service.set_image_rotation(camera, service.get_image_enhance(camera), 3)
    assert (before, after) == (0, 3)
    before, after = service.set_bitrate(camera, service.get_video_streams(camera), 2048)
    assert (before, after) == ("1024", "2048")
    assert video_settings["VideoStreamInfos"][1]["VideoEncodeInfo"]["BitRate"] == "256"
    assert len(service.configure_time(camera, 7)) == 3
    for bad in ("", "../password", "bad/slash", "a" * 150):
        try:
            service.find_camera(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("Unsafe serial accepted")
    try:
        service.proxy_pipe(AgentCamera(serial, "evil.example"), b"GET /")
    except ValueError:
        pass
    else:
        raise AssertionError("External host accepted")


# A camera beyond the first (truncated) inventory page must still be found.
late_serial = "210235UFHK3251005463"
paging_calls = []
def paginated_get(url, **kwargs):
    paging_calls.append((url, kwargs.get("params")))
    if not url.startswith(f"http://{host}:19999/"):
        return FakeResponse([])
    params = kwargs.get("params")
    if params is None:
        return FakeResponse({"items": [{"serial_number": serial}], "total": 2})
    assert params == {"offset": 1, "limit": 1}
    return FakeResponse({"items": [{"serial_number": late_serial, "vendor": "LD"}], "total": 2})

with patch("linkvideo_vpn_helper.services.agent_service.requests.get", side_effect=paginated_get):
    paged = AgentService(None, creds, resolver=fake_resolver)
    found_late = paged.find_camera(late_serial)
    assert found_late.serial_number == late_serial and found_late.server == host
    assert any(params == {"offset": 1, "limit": 1} for _, params in paging_calls)

# Progress mirrors the main multi-server search and includes discovered 08.
progress_calls = []
with patch("linkvideo_vpn_helper.services.agent_service.requests.get", side_effect=fake_get):
    try:
        AgentService(None, creds, resolver=fake_resolver).find_camera(
            "210235UFHK3251004040",
            progress=lambda checked, total, server: progress_calls.append(
                (checked, total, server)
            ),
        )
    except LookupError:
        pass
    else:
        raise AssertionError("Missing camera unexpectedly found")
assert progress_calls[0] == (0, 12, "")
assert progress_calls[-1][0:2] == (12, 12)
assert any(server == "agent-vcore08.video.goodline.info" for _, _, server in progress_calls)

# Parsing a nested camera list and a noncanonical serial key is supported.
assert AgentService._camera_rows({"data": {"cameras": [{"serialNumber": late_serial}]}}) == [
    {"serialNumber": late_serial}
]

# Unrecognized responses on any server are not falsely shown as "not found".
def incomplete_get(url, **kwargs):
    if url.startswith(f"http://{host}:19999/"):
        return FakeResponse({"unexpected": {"error": "inventory not provided"}})
    return FakeResponse([])

with patch("linkvideo_vpn_helper.services.agent_service.requests.get", side_effect=incomplete_get):
    try:
        AgentService(None, creds, resolver=fake_resolver).find_camera("210235UFHK3251009999")
    except ConnectionError as exc:
        assert "Поиск не завершён" in str(exc)
        assert host in str(exc)
    else:
        raise AssertionError("Partial inventory incorrectly counted as not found")

app = QApplication.instance() or QApplication([])
assert not navigation_icon("new_agent").isNull()

page = NewAgentPage(None, creds, service=service)
assert page.findChild(QPushButton, "NewAgentFind") is not None
assert page.findChild(QComboBox, "NewAgentAction") is not None
assert len(page.action_buttons) == 3
assert page.action_combo.isHidden()
assert page.camera is None and page.actions_card.isHidden()
page._busy = True
page._on_progress(8, 12, "agent-vcore08.video.goodline.info")
assert "8 из 12" in page.status.detail.text()
assert "agent-vcore08" in page.status.detail.text()
page._busy = False
page._on_ready(page._generation, "found", camera)
assert page.camera is camera
assert page.camera_card.isHidden() is False
assert page.result_summary.isHidden() is False
assert page.copy_btn.isEnabled()
assert serial in page.info.text()
next(tile for code, tile in page.action_buttons if code == "time").click()
assert page.action_combo.currentData() == "time"
assert next(tile for code, tile in page.action_buttons if code == "time").isChecked()
assert page.timezone.currentData() == 7
assert page.timezone.count() == 27
assert page.ok_btn.isEnabled()
# Denied confirmation never sends a settings write.
with patch("linkvideo_vpn_helper.ui.pages.new_agent_page.ConfirmDialog.exec",
           return_value=QDialog.DialogCode.Rejected):
    page._execute_selected()
assert not page._busy
# Suppress the asynchronous real API read in UI smoke tests.
with patch.object(page, "_load_setting") as load:
    page.action_combo.setCurrentIndex(page.action_combo.findData("rotation"))
    load.assert_called_once_with("rotation")
    page._on_ready(page._generation, "rotation_loaded", {"ImageRotation": 3})
    assert len(page.rotation_buttons) == 4
    assert page.rotation_buttons[3].isChecked()
    page.rotation_buttons[2].click()
    assert page.rotation_combo.currentData() == 2
    assert page.ok_btn.isEnabled()
    page.action_combo.setCurrentIndex(page.action_combo.findData("bitrate"))
    page._on_ready(page._generation, "bitrate_loaded", video_settings)
assert page.bitrate.value() == 2048
assert page.bitrate.isHidden()
assert page.bitrate_input.text() == "2048"
assert page.bitrate_input.width() <= 150
assert any(rate == 2048 and tile.isChecked() for rate, tile in page.bitrate_presets)
next(tile for rate, tile in page.bitrate_presets if rate == 4096).click()
assert page.bitrate.value() == 4096
assert page.bitrate_input.text() == "4096"
page.bitrate_input.setText("3072")
page.bitrate_input.textEdited.emit("3072")
assert page.bitrate.value() == 3072
assert page.ok_btn.isEnabled()
page.bitrate_input.setText("")
page.bitrate_input.textEdited.emit("")
assert not page.ok_btn.isEnabled()
page.bitrate_input.setText("1024")
page.bitrate_input.textEdited.emit("1024")
assert page.ok_btn.isEnabled()
assert page.bitrate.buttonSymbols() == page.bitrate.ButtonSymbols.NoButtons
page.close()
app.processEvents()

print("CORE TESTS NEW AGENT LD SETTINGS & UI OK")
