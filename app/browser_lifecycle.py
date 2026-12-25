"""串行管理浏览器实例。工作线程不获取生命周期锁，状态读取也无需等待 join。"""
import logging
import queue
import threading

logger = logging.getLogger(__name__)


class BrowserController:
    def __init__(self, factory):
        self._factory = factory
        self._lifecycle = threading.Lock()
        self.worker = None

    @staticmethod
    def phase(worker):
        if not worker or not worker.is_alive():
            return 'closed'
        if worker.stopping.is_set():
            return 'stopping'
        return 'running' if worker.ready.is_set() and not worker.error else 'starting'

    def start(self, headless, timeout, *, restart=False, fresh=False):
        with self._lifecycle:
            worker = self.worker
            phase = self.phase(worker)
            if phase == 'stopping':
                return False, '浏览器仍在关闭，请稍后再试'
            if phase != 'closed' and (restart or worker.headless != headless):
                if not self._stop(worker, 10):
                    return False, '旧浏览器尚未退出，请稍后再试'
                worker = None
            if not worker or phase == 'closed':
                worker = self._factory(headless=headless, fresh=fresh)
                self.worker = worker
                worker.start()

        # 允许启动期间关闭，重复启动同一模式的调用者共同等待就绪。
        if not worker.ready.wait(timeout):
            with self._lifecycle:
                if self.worker is worker and not worker.ready.is_set():
                    worker.request_stop()
            return False, '浏览器启动超时'
        if worker.error:
            return False, worker.error
        if self.phase(worker) != 'running':
            return False, '浏览器已关闭或正在关闭'
        return True, ''

    def send(self, command, timeout):
        with self._lifecycle:
            worker = self.worker
            if self.phase(worker) != 'running':
                return None
            reply = queue.Queue()
            worker.commands.put((command, reply))
        try:
            return reply.get(timeout=timeout)
        except queue.Empty:
            logger.warning('浏览器命令 %s 超时', command)
            return None

    def _stop(self, worker, timeout):
        worker.request_stop()
        worker.join(timeout)
        if worker.is_alive():
            logger.warning('关闭浏览器超时，等待原线程退出')
            return False
        self.worker = None
        return True

    def close(self, timeout, expected=None):
        with self._lifecycle:
            if expected is not None and self.worker is not expected:
                return False
            return self.worker is None or self._stop(self.worker, timeout)
