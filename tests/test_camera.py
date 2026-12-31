from core import camera as camera_module
from core.camera import Camera


class FakeCapture:
    def __init__(self, ok=True):
        self.opened = ok
        self.released = False

    def isOpened(self):
        return self.opened and not self.released

    def set(self, *args):
        return True

    def read(self):
        return True, "frame"

    def release(self):
        self.released = True

    def get(self, prop):
        return 640 if prop == 3 else 480


class FakeCV2:
    CAP_DSHOW = 700
    CAP_PROP_FRAME_WIDTH = 3
    CAP_PROP_FRAME_HEIGHT = 4
    CAP_PROP_FPS = 5

    def __init__(self):
        self.instances = []

    def VideoCapture(self, index, backend=None):
        cap = FakeCapture()
        self.instances.append(cap)
        return cap


def test_camera_start_stop_releases_resource(monkeypatch):
    fake = FakeCV2()
    monkeypatch.setattr(camera_module, "cv2", fake)

    cam = Camera(index=0)
    assert cam.is_running() is False
    assert cam.start() is True
    assert cam.is_running() is True

    ok, frame = cam.read()
    assert ok is True
    assert frame == "frame"

    cam.stop()
    assert cam.is_running() is False
    assert fake.instances[0].released is True


def test_camera_start_failure(monkeypatch):
    class FailCV2(FakeCV2):
        def VideoCapture(self, index, backend=None):
            cap = FakeCapture(ok=False)
            self.instances.append(cap)
            return cap

    fake = FailCV2()
    monkeypatch.setattr(camera_module, "cv2", fake)
    cam = Camera(index=0)
    assert cam.start() is False
    assert cam.is_running() is False
