"""Keep one newest webcam frame while the UI is busy processing."""
import threading
import time
from urllib.request import ProxyHandler, build_opener

import cv2
import numpy as np


class MjpegDevice:
    """Read the latest complete JPEG from a DroidCam HTTP video stream."""

    def __init__(self, url):
        self.stream = build_opener(ProxyHandler({})).open(url, timeout=.6)
        if not self.stream.headers.get('Content-Type', '').lower().startswith('multipart/x-mixed-replace'):
            self.stream.close()
            raise OSError('视频入口没有返回 MJPEG 画面。')
        self.buffer = bytearray()

    def read(self):
        while not self.stream.closed:
            data = self.stream.read1(16384)
            if not data:
                break
            self.buffer.extend(data)
            jpeg = None
            while (start := self.buffer.find(b'\xff\xd8')) >= 0:
                end = self.buffer.find(b'\xff\xd9', start + 2)
                if end < 0:
                    break
                jpeg = self.buffer[start:end + 2]
                del self.buffer[:end + 2]
            if len(self.buffer) > 4 * 1024 * 1024:
                raise OSError('MJPEG 视频数据无法解码。')
            if jpeg:
                frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                if frame is not None:
                    return True, frame
        return False, None

    def release(self):
        self.stream.close()


class LatestCamera:
    def __init__(self, index, *, mjpeg_url=None):
        if mjpeg_url is None:
            self._device = cv2.VideoCapture(index)
            self._device.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        else:
            self._device = MjpegDevice(mjpeg_url)
        self._condition = threading.Condition()
        self._closed = threading.Event()
        self._sequence = self._consumed = 0
        self._latest = (False, None)
        self._error = None
        self._stamp = self.captured_at = time.monotonic()
        self._worker = threading.Thread(target=self._capture, daemon=True)
        self._worker.start()

    def _capture(self):
        try:
            while not self._closed.is_set():
                started = time.monotonic()
                result = self._device.read()
                with self._condition:
                    self._latest = result
                    self._stamp = started
                    self._sequence += 1
                    self._condition.notify_all()
                if not result[0]:
                    self._closed.wait(.02)
        except Exception as error:
            with self._condition:
                self._error = error
                self._sequence += 1
                self._condition.notify_all()
        finally:
            self._device.release()

    def read(self):
        with self._condition:
            self._condition.wait_for(lambda: self._closed.is_set() or
                self._sequence != self._consumed, timeout=.2)
            if self._closed.is_set():
                return False, None
            if self._error is not None:
                raise OSError('摄像头读取失败：'+str(self._error)) from self._error
            if self._sequence == self._consumed:
                return False, None
            self._consumed = self._sequence
            self.captured_at = self._stamp
            if time.monotonic()-self.captured_at > .2:
                return False, None
            return self._latest

    def release(self):
        self._closed.set()
        with self._condition:
            self._condition.notify_all()
        # A blocked driver read must not hang the UI or race a native release.
        self._worker.join(timeout=.5)
