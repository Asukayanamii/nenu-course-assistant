import threading
import unittest
from unittest.mock import Mock, patch

from app import browser_session as browser


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()

        def launch(worker, playwright):
            self.entered.set()
            self.release.wait(3)

        for mock in (patch('playwright.sync_api.sync_playwright'),
                     patch.object(browser, 'unavailable_reason', return_value=''),
                     patch.object(browser._BrowserWorker, '_launch', launch),
                     patch.object(browser, '_harvest', return_value=[])):
            mock.start()
            self.addCleanup(mock.stop)
        self.addCleanup(browser.close)
        self.addCleanup(self.release.set)

    def test_switch_waits_for_exit_without_holding_state_lock(self):
        self.assertTrue(browser.start()[0])
        first = browser._controller.worker
        acquired = threading.Event()

        def close_context():
            with browser._lock:
                acquired.set()

        with patch.object(first, '_close', close_context):
            self.assertTrue(browser.start(headless=False)[0])
        self.assertTrue(acquired.is_set())
        self.assertFalse(first.is_alive())
        self.assertIsNot(first.commands, browser._controller.worker.commands)
        self.assertEqual(browser.harvest(timeout=1), [])

    def test_timeout_keeps_ownership_until_exit(self):
        self.release.clear()
        self.assertFalse(browser.start(timeout=0.01)[0])
        worker = browser._controller.worker
        self.assertTrue(self.entered.wait(1))
        self.assertEqual(browser.status()['phase'], 'stopping')
        self.assertFalse(browser.close(timeout=0.01))
        self.assertFalse(browser.start(headless=False)[0])
        self.assertIs(worker, browser._controller.worker)
        self.assertIsNone(browser.harvest(timeout=0.01))
        self.release.set()
        self.assertTrue(browser.close())
        self.assertEqual(browser.status()['phase'], 'closed')

    def test_close_during_start(self):
        self.release.clear()
        results = []
        thread = threading.Thread(target=lambda: results.append(browser.start(timeout=2)))
        thread.start()
        self.assertTrue(self.entered.wait(1))
        self.assertEqual(browser.status()['phase'], 'starting')
        self.assertFalse(browser.close(timeout=0.01))
        self.release.set()
        thread.join(2)
        self.assertFalse(results[0][0])
        self.assertTrue(browser.close())

    def test_refresh_reports_boolean_and_does_not_return_failed_cookies(self):
        worker = browser._BrowserWorker()
        worker._ctx = Mock(pages=[Mock()])
        jar = [dict(name='test', value='private', domain='local')]
        with patch.object(browser, '_harvest', return_value=jar), patch.object(
            browser, '_probe', side_effect=[([], '未登录'), (jar, '')]
        ), patch.object(browser, '_adopt', return_value=True) as adopt, patch.dict(browser._state):
            ok, reason = worker._refresh()
            self.assertIs(ok, False)
            self.assertNotIn('private', reason)
            adopt.assert_not_called()
            self.assertIs(worker._refresh()[0], True)
            adopt.assert_called_once_with(jar)
            worker._ctx.pages[0].goto.side_effect = RuntimeError('offline')
            self.assertIs(worker._refresh()[0], False)

    def test_explicit_login_replaces_visible_window(self):
        self.assertTrue(browser.open_login()[0])
        old = browser._controller.worker
        self.assertTrue(browser.open_login(fresh=True)[0])
        self.assertFalse(old.is_alive())
        self.assertTrue(browser._controller.worker.fresh)
        self.assertFalse(browser.close(expected=old))
        self.assertTrue(browser.status()['running'])

    def test_failed_handoff_retried_for_unchanged_browser_data(self):
        worker = browser._BrowserWorker()
        jar = [dict(name='session', value='old', domain='local')]
        verified = [dict(jar[0], value='new')]
        with patch.object(browser, '_probe', return_value=(verified, '')), patch.object(
            browser, '_adopt', side_effect=[False, True]
        ) as adopt, patch.dict(browser._state):
            self.assertFalse(worker._verify(jar, force=False)[0])
            self.assertFalse(browser.status()['logged_in'])
            self.assertTrue(worker._verify(jar, force=False)[0])
            adopt.assert_called_with(verified)
            self.assertTrue(browser.status()['logged_in'])
