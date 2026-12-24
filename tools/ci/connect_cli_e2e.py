#!/usr/bin/env python3
"""Real CLI/TUI connection wizards, synthetic keys and local HTTP fixtures only.

Run: python3 tools/ci/connect_cli_e2e.py build/typ0
Add --oauth for a binary compiled with TYP0_AUTH_TEST_ISSUER.
"""
import fcntl
import json
import os
import pty
import re
import select
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BINARY = os.path.abspath('build/typ0')
OAUTH = False


class LoginTerminal:
    def __init__(self, args, home, *, env=None, tui=False, binary=None):
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 36, 140, 0, 0))
        self.original_termios = termios.tcgetattr(slave)
        self.env = os.environ.copy()
        for name in list(self.env):
            if name.startswith('TYP0_') or name.endswith('_API_KEY') or name == 'VERCEL_OIDC_TOKEN':
                del self.env[name]
        self.env.update(HOME=home, TERM='xterm-256color', LANG='C.UTF-8')
        self.env.update(env or {})
        self.proc = subprocess.Popen(
            [binary or BINARY, *([] if tui else ['login']), *args], stdin=slave,
            stdout=slave, stderr=slave, env=self.env, close_fds=True,
        )
        os.close(slave)
        self.output = bytearray()
        self.cursor = 0

    def until(self, needle, timeout=10):
        deadline = time.monotonic() + timeout
        while True:
            clean = re.sub(rb'\x1b\[[0-?]*[ -/]*[@-~]', b'', self.output[self.cursor:])
            if needle.lower() in clean.lower():
                self.cursor = len(self.output)
                return clean
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if select.select([self.master], [], [], remaining)[0]:
                try:
                    data = os.read(self.master, 65536)
                except OSError:
                    break
                if not data:
                    break
                self.output.extend(data)
        raise AssertionError(f'did not see {needle!r}: {bytes(self.output[-4000:])!r}')

    def send(self, text):
        os.write(self.master, text)

    def finish(self):
        deadline = time.monotonic() + 10
        while self.proc.poll() is None and time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.1)[0]:
                try:
                    data = os.read(self.master, 65536)
                    self.output.extend(data)
                except OSError:
                    break
        code = self.proc.wait(timeout=3)
        self.restored_termios = termios.tcgetattr(self.master)
        return code

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        if self.master is not None:
            os.close(self.master)
            self.master = None


class KeyFixture:
    def __enter__(self):
        outer = self
        self.inventory = ["fixture-model"]
        self.catalog_mode = "normal"
        self.requests = []
        self.posts = []
        self.started = threading.Event()
        self.release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                key = self.headers.get('Authorization', '').removeprefix('Bearer ')
                if key == 'custom-secret' and self.headers.get('Accept') != 'application/json':
                    self.send_error(406)
                    return
                outer.requests.append((self.path, key))
                if key in ('slow-key', 'timeout-key'):
                    outer.started.set()
                    outer.release.wait(20 if key == 'timeout-key' else 5)
                status = 401 if key == 'invalid-key' else 404 if key == 'unsupported-key' else 200
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                entries = outer.inventory
                more = False
                if outer.catalog_mode == 'pages':
                    entries = ['fresh-model-page-2'] if 'after=' in self.path else ['fresh-model-page-1']
                    more = 'after=' not in self.path
                body = json.dumps({'data': [{'id': id} for id in entries],
                                   'has_more': more, 'last_id': entries[-1] if entries else ''}).encode()
                if outer.catalog_mode == 'malformed':
                    body = b'not-json'
                self.send_header('Content-Length', str(len(body) + (100 if key == 'truncated-key' else 0)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                if key == 'truncated-key':
                    self.close_connection = True

            def do_POST(self):
                from provider_e2e import openai_text_sse
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.posts.append((self.headers.get('Authorization'), body))
                data = openai_text_sse('WIZARD_NEXT_REQUEST_OK').encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_port}/v1'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class ConnectCliTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        directory = os.path.join(self.home.name, '.typ0')
        os.makedirs(os.path.join(directory, 'providers'))
        self.config_path = os.path.join(directory, 'config.json')
        self.key_path = os.path.join(directory, 'providers', 'openai.json')
        self.original = {'provider': 'openai', 'model': 'old-model',
                         'base_url': 'https://api.openai.com/v1', 'custom': {'keep': True}}
        self.write(self.config_path, self.original)
        self.write(self.key_path, {'api_key': 'old-working-key'})

    def write(self, path, value):
        with open(path, 'w') as f:
            json.dump(value, f)
        os.chmod(path, 0o600)

    def read(self, path):
        with open(path) as f:
            return json.load(f)

    def terminal(self, *args, **kwargs):
        term = LoginTerminal(args, self.home.name, **kwargs)
        self.addCleanup(term.close)
        return term

    def assert_unchanged(self):
        self.assertEqual(self.read(self.config_path), self.original)
        self.assertEqual(self.read(self.key_path)['api_key'], 'old-working-key')

    def quit_tui(self, term):
        term.send(b'/quit\r')
        self.assertEqual(term.finish(), 0)

    def test_login_without_terminal_fails_promptly(self):
        proc = subprocess.run([BINARY, 'login'], input=b'', capture_output=True,
                              env=dict(os.environ, HOME=self.home.name), timeout=5)
        self.assertEqual(proc.returncode, 2)
        self.assertIn(b'terminal', (proc.stdout + proc.stderr).lower())

    def test_control_c_cancels_provider_picker_and_restores_terminal(self):
        term = self.terminal()
        term.until(b'choose a provider')
        term.send(b'\x03')
        self.assertEqual(term.finish(), 130)
        self.assertEqual(term.original_termios, term.restored_termios)
        self.assert_unchanged()

    def test_key_input_is_not_echoed_or_saved_on_cancel(self):
        term = self.terminal('openai', '--method', 'key')
        term.until(b'input hidden')
        secret = b'synthetic-secret-never-echo-02468'
        term.send(secret + b'\x03')
        self.assertEqual(term.finish(), 130)
        self.assertNotIn(secret, term.output)
        self.assert_unchanged()

    def test_cli_picker_back_key_verification_model_and_next_request(self):
        with KeyFixture() as fixture:
            term = self.terminal(env={'TYP0_BASE_URL': fixture.base, 'OPENAI_API_KEY': 'ambient-key'})
            term.until(b'choose a provider')
            term.send(b'openai\r')
            term.until(b'authentication method')
            term.send(b'key\r')
            term.until(b'input hidden')
            term.send(b'\x1b')
            term.until(b'authentication method')
            term.send(b'key\r')
            term.until(b'input hidden')
            term.send(b'new-working-key\r')
            term.until(b'Choose model')
            term.send(b'fixture-model\r')
            self.assertEqual(term.finish(), 0)
            self.assertNotIn(b'new-working-key', term.output)
            self.assertEqual(self.read(self.key_path)['api_key'], 'new-working-key')
            self.assertEqual(stat.S_IMODE(os.stat(self.key_path).st_mode), 0o600)
            saved = self.read(self.config_path)
            self.assertEqual(saved['model'], 'fixture-model')
            self.assertEqual(saved['custom'], {'keep': True})
            self.assertEqual(saved['base_url'], self.original['base_url'])
            result = subprocess.run([BINARY, 'ask', '--json', 'hello'], env=term.env,
                                    capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b'WIZARD_NEXT_REQUEST_OK', result.stdout)
            self.assertEqual(fixture.posts[0][0], 'Bearer new-working-key')
            self.assertEqual(fixture.posts[0][1]['model'], 'fixture-model')

    def test_models_command_uses_paginated_endpoint_inventory(self):
        with KeyFixture() as fixture:
            fixture.catalog_mode = 'pages'
            env = dict(os.environ, HOME=self.home.name, TYP0_BASE_URL=fixture.base)
            result = subprocess.run([BINARY, 'models'], env=env, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [b'fresh-model-page-1', b'fresh-model-page-2'])
            self.assertEqual(len(fixture.requests), 2)
            self.assertIn('after=fresh-model-page-1', fixture.requests[1][0])

    def test_tui_model_refresh_is_explicit_and_uses_new_server_inventory(self):
        with KeyFixture() as fixture:
            fixture.inventory = ['first-server-model']
            term = self.terminal(tui=True, env={'TYP0_BASE_URL': fixture.base})
            term.until(b'/help')
            term.send(b'/login openai\r')
            term.until(b'authentication method')
            term.send(b'API key\r')
            term.until(b'input hidden')
            term.send(b'new-working-key\r')
            frame = term.until(b'Choose model')
            self.assertNotIn(b'old-model', frame)
            self.assertIn(b'first-server-model', frame)
            count = len(fixture.requests)
            fixture.inventory = ['brand-new-server-model']
            term.send(b'first-server')
            # Filtering is local; force a navigation event before refreshing.
            term.send(b'\x1b[B')
            term.send(b'\x7f' * len('first-server') + b'Refresh models\r')
            term.until(b'brand-new-server-model')
            self.assertEqual(len(fixture.requests), count + 1)
            term.send(b'brand-new\r')
            term.until(b'Model: brand-new-server-model')
            self.quit_tui(term)

    def test_models_command_rejects_header_injection_before_network(self):
        with KeyFixture() as fixture:
            env = dict(os.environ, HOME=self.home.name, TYP0_BASE_URL=fixture.base,
                       TYP0_API_KEY='bad\nInjected: header')
            result = subprocess.run([BINARY, 'models'], env=env, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'control characters', result.stderr)
            self.assertEqual(fixture.requests, [])

    def test_catalog_failure_does_not_present_default_as_available(self):
        with KeyFixture() as fixture:
            fixture.catalog_mode = 'malformed'
            env = dict(os.environ, HOME=self.home.name, TYP0_BASE_URL=fixture.base)
            result = subprocess.run([BINARY, 'models'], env=env, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b'')
            self.assertIn(b'Invalid model catalog', result.stderr)

    def test_failed_refresh_labels_previous_session_catalog_as_cached(self):
        with KeyFixture() as fixture:
            term = self.terminal(tui=True, env={'TYP0_BASE_URL': fixture.base})
            term.until(b'/help')
            term.send(b'/login openai\r')
            term.until(b'authentication method')
            term.send(b'API key\r')
            term.until(b'input hidden')
            term.send(b'new-working-key\r')
            term.until(b'Choose model')
            fixture.catalog_mode = 'malformed'
            term.send(b'Refresh models\r')
            frame = term.until(b'cached')
            self.assertIn(b'fixture-model', frame)
            self.assertIn(b'Invalid model catalog', frame)
            term.send(b'fixture-model\r')
            term.until(b'Model: fixture-model')
            self.quit_tui(term)

    def start_custom(self, term, fixture, tui):
        if tui:
            term.until(b'/help')
            term.send(b'/login custom\r')
        term.until(b'API endpoint')
        term.send(fixture.base.encode() + b'\r')
        frame = term.until(b'input hidden')
        self.assertNotIn(b'Model ID', frame)
        self.assertIn(b'Enter for no key', frame)

    def test_custom_endpoint_discovers_before_model_selection_and_infers(self):
        for tui in (False, True):
            for key in (b'', b'custom-secret'):
                with self.subTest(tui=tui, key=bool(key)), KeyFixture() as fixture:
                    term = self.terminal(*([] if tui else ['custom']), tui=tui)
                    self.start_custom(term, fixture, tui)
                    term.send(key + b'\r')
                    frame = term.until(b'Choose model')
                    self.assertIn(b'fixture-model', frame)
                    term.send(b'fixture-model\r')
                    if tui:
                        term.until(b'Model: fixture-model')
                        term.send(b'hello\r')
                        term.until(b'WIZARD_NEXT_REQUEST_OK')
                        self.quit_tui(term)
                    else:
                        self.assertEqual(term.finish(), 0)
                        result = subprocess.run([BINARY, 'ask', '--json', 'hello'], env=term.env,
                                                capture_output=True, timeout=15)
                        self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(fixture.posts[0][1]['model'], 'fixture-model')
                    self.assertEqual(fixture.posts[0][0], 'Bearer custom-secret' if key else None)
                    self.assertTrue(all(path == '/v1/models' and credential == key.decode()
                                        for path, credential in fixture.requests))
                    self.assertEqual(self.read(self.config_path)['provider'], 'custom')

    def test_custom_endpoint_rejection_and_cancel_keep_previous_connection(self):
        for key in (b'invalid-key', b'slow-key'):
            with self.subTest(key=key), KeyFixture() as fixture:
                term = self.terminal('custom')
                self.start_custom(term, fixture, False)
                term.send(key + b'\r')
                if key == b'invalid-key':
                    term.until(b'provider rejected')
                    term.send(b'cancel\r')
                else:
                    self.assertTrue(fixture.started.wait(5))
                    term.send(b'\x1b')
                self.assertEqual(term.finish(), 130)
                self.assert_unchanged()
                self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.key_path), 'custom.json')))

    def test_custom_endpoint_manual_model_is_only_a_discovery_fallback(self):
        for unsupported in (False, True):
            with self.subTest(unsupported=unsupported), KeyFixture() as fixture:
                fixture.inventory = []
                term = self.terminal('custom')
                self.start_custom(term, fixture, False)
                term.send(b'unsupported-key\r' if unsupported else b'\r')
                if unsupported:
                    term.until(b'Save without verification')
                    term.send(b'save-unverified\r')
                term.until(b'Choose model')
                term.send(b'manual-server-model\r')
                self.assertEqual(term.finish(), 0)
                self.assertEqual(self.read(self.config_path)['model'], 'manual-server-model')

    def test_rejected_key_preserves_connection_and_retry_works(self):
        with KeyFixture() as fixture:
            term = self.terminal('openai', '--method', 'key', env={'TYP0_BASE_URL': fixture.base})
            term.until(b'input hidden')
            term.send(b'invalid-key\r')
            term.until(b'provider rejected')
            self.assert_unchanged()
            self.assertNotIn(b'Save without verification', term.output)
            term.send(b'retry\r')
            term.until(b'input hidden')
            term.send(b'new-working-key\r')
            term.until(b'Choose model')
            term.send(b'\r')
            self.assertEqual(term.finish(), 0)
            self.assertEqual(self.read(self.key_path)['api_key'], 'new-working-key')

    def test_failed_key_save_restores_settings_and_keeps_old_credential(self):
        if os.geteuid() == 0:
            self.skipTest('requires file permission enforcement for a non-root user')
        directory = os.path.dirname(self.key_path)
        os.chmod(directory, 0o500)
        self.addCleanup(os.chmod, directory, 0o700)
        with KeyFixture() as fixture:
            term = self.terminal('anthropic', '--method', 'key', env={'TYP0_BASE_URL': fixture.base})
            term.until(b'input hidden')
            term.send(b'new-working-key\r')
            term.until(b'Could not save the connection')
            self.assert_unchanged()
            self.assertFalse(os.path.exists(os.path.join(directory, 'anthropic.json')))
            term.send(b'cancel\r')
            self.assertEqual(term.finish(), 130)

    def test_unavailable_check_requires_explicit_unverified_save(self):
        for key in (b'unsupported-key', b'truncated-key'):
            with self.subTest(key=key), KeyFixture() as fixture:
                term = self.terminal('openai', '--method', 'key', env={'TYP0_BASE_URL': fixture.base})
                term.until(b'input hidden')
                term.send(key + b'\r')
                term.until(b'Save without verification')
                self.assert_unchanged()
                term.send(b'save-unverified\r')
                term.until(b'Choose model')
                term.send(b'manual-fallback\r')
                self.assertEqual(term.finish(), 0)
                self.assertIn(b'not yet verified', term.output)
                self.assertEqual(self.read(self.key_path)['api_key'], key.decode())
                self.write(self.config_path, self.original)
                self.write(self.key_path, {'api_key': 'old-working-key'})

    def test_cancelling_inflight_check_never_saves_late_result(self):
        with KeyFixture() as fixture:
            term = self.terminal('openai', '--method', 'key', env={'TYP0_BASE_URL': fixture.base})
            term.until(b'input hidden')
            term.send(b'slow-key\r')
            self.assertTrue(fixture.started.wait(5))
            term.send(b'\x1b')
            self.assertEqual(term.finish(), 130)
            fixture.release.set()
            self.assert_unchanged()

    def test_credential_check_times_out_without_replacing_connection(self):
        with KeyFixture() as fixture:
            term = self.terminal('openai', '--method', 'key', env={'TYP0_BASE_URL': fixture.base})
            term.until(b'input hidden')
            term.send(b'timeout-key\r')
            term.until(b'timed out', timeout=18)
            self.assert_unchanged()
            term.send(b'cancel\r')
            self.assertEqual(term.finish(), 130)

    def test_unsupported_oauth_method_does_not_start_key_auth_for_wrong_provider(self):
        term = self.terminal('anthropic', '--method', 'oauth')
        term.until(b'API-key authentication only')
        term.send(b'retry\r')
        term.until(b'input hidden')
        term.send(b'\x03')
        self.assertEqual(term.finish(), 130)
        self.assert_unchanged()

    def test_tui_connect_picker_masks_key_activates_and_chats(self):
        with KeyFixture() as fixture:
            term = self.terminal(tui=True, env={'TYP0_BASE_URL': fixture.base})
            term.until(b'/help')
            term.send(b'/connect\r')
            term.until(b'Choose a provider')
            term.send(b'OpenAI\r')
            term.until(b'Choose an authentication method')
            term.send(b'API key\r')
            term.until(b'input hidden')
            term.send(b'new-working-key\r')
            term.until(b'Choose model')
            term.send(b'fixture-model\r')
            term.until(b'credential check passed')
            term.send(b'hello\r')
            term.until(b'WIZARD_NEXT_REQUEST_OK')
            self.assertNotIn(b'new-working-key', term.output)
            self.assertEqual(fixture.posts[0][0], 'Bearer new-working-key')
            self.assertEqual(fixture.posts[0][1]['model'], 'fixture-model')
            self.quit_tui(term)

    def test_tui_cancel_returns_to_chat_with_previous_connection(self):
        with KeyFixture() as fixture:
            term = self.terminal(tui=True, env={'TYP0_BASE_URL': fixture.base})
            term.until(b'/help')
            term.send(b'/login openai\r')
            term.until(b'Choose an authentication method')
            term.send(b'API key\r')
            term.until(b'input hidden')
            term.send(b'never-save-me\x03')
            term.until(b'Login cancelled')
            self.assert_unchanged()
            term.send(b'hello\r')
            term.until(b'WIZARD_NEXT_REQUEST_OK')
            self.assertEqual(fixture.posts[0][0], 'Bearer old-working-key')
            self.assertNotIn(b'never-save-me', term.output)
            self.quit_tui(term)

    def oauth_terminal(self, fixture, *, tui):
        return self.terminal(*([] if tui else ['openai', '--method', 'oauth']),
                             tui=tui, env={'TYP0_TEST_AUTH_ISSUER': fixture.base,
                                          'TYP0_BASE_URL': fixture.base + '/v1'})

    def start_oauth(self, term, *, tui):
        if tui:
            term.until(b'/help')
            term.send(b'/login\r')
            term.until(b'Choose a provider')
            term.send(b'OpenAI\r')
            term.until(b'Choose an authentication method')
            term.send(b'ChatGPT\r')
        frame = term.until(b'FIXTURE-1234')
        if tui:
            self.assertEqual(frame.count(b'Waiting for browser approval.'), 1,
                             'OAuth waiting instructions must appear once in the TUI frame')

    def test_oauth_cli_and_tui_approval_persistence_and_next_request(self):
        if not OAUTH:
            self.skipTest('requires fixture-only OAuth binary')
        from oauth_e2e import Fixture, ANSWER
        os.chmod(os.path.dirname(self.config_path), 0o775)
        for tui in (False, True):
            with self.subTest(tui=tui), Fixture() as fixture:
                term = self.oauth_terminal(fixture, tui=tui)
                self.start_oauth(term, tui=tui)
                fixture.approved = True
                term.until(b'Choose model')
                term.send(b'\r')
                if tui:
                    term.until(b'Connected to OpenAI with ChatGPT')
                    term.send(b'hello\r')
                    term.until(ANSWER.encode())
                    term.send(b'/logout\r')
                    term.until(b'Saved credential removed')
                    self.assertFalse(os.path.exists(os.path.join(self.home.name, '.typ0', 'codex-auth.json')))
                    self.quit_tui(term)
                else:
                    self.assertEqual(term.finish(), 0)
                    cache = os.path.join(self.home.name, '.typ0', 'codex-auth.json')
                    self.assertEqual(stat.S_IMODE(os.stat(cache).st_mode), 0o600)
                    self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(cache)).st_mode), 0o700)
                    result = subprocess.run([BINARY, 'ask', '--json', 'hello'], env=term.env,
                                            capture_output=True, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(ANSWER.encode(), result.stdout)
                self.assertGreaterEqual(fixture.model_lists, 1)
                self.assertNotIn(b'hidden-model', term.output)
                self.assertEqual(fixture.exchanges, 1)
                self.assertEqual(fixture.inferences, 1)
                self.assertFalse(fixture.errors)
                self.assertNotIn(fixture.access.encode(), term.output)

    def test_tui_cancel_during_oauth_exchange_does_not_replace_tokens(self):
        if not OAUTH:
            self.skipTest('requires fixture-only OAuth binary')
        from oauth_e2e import Fixture
        with Fixture('slow-exchange') as fixture:
            cache = os.path.join(self.home.name, '.typ0', 'codex-auth.json')
            old_tokens = {'old': 'do-not-replace'}
            self.write(cache, old_tokens)
            term = self.oauth_terminal(fixture, tui=True)
            self.start_oauth(term, tui=True)
            fixture.approved = True
            self.assertTrue(fixture.exchange_started.wait(5))
            term.send(b'\x1b')
            term.until(b'Login cancelled', timeout=2)
            self.assert_unchanged()
            fixture.release_exchange.set()
            # A second wizard must remain usable while cancelled HTTP work drains.
            # The native auth selftest also waits for worker completion before
            # checking that a cancelled result cannot be committed.
            term.send(b'/login anthropic\r')
            term.until(b'input hidden')
            term.send(b'\x03')
            term.until(b'Login cancelled')
            self.assertEqual(self.read(cache), old_tokens)
            self.quit_tui(term)
            self.assertEqual(self.read(cache), old_tokens)

    def test_oauth_denial_and_expiry_preserve_previous_connection(self):
        if not OAUTH:
            self.skipTest('requires fixture-only OAuth binary')
        from oauth_e2e import Fixture
        for mode in ('denied', 'expired'):
            with self.subTest(mode=mode), Fixture(mode) as fixture:
                term = self.oauth_terminal(fixture, tui=False)
                self.start_oauth(term, tui=False)
                term.until(b'Retry')
                self.assert_unchanged()
                self.assertNotIn(b'Save without verification', term.output)
                term.send(b'cancel\r')
                self.assertEqual(term.finish(), 130)
                self.assertEqual(fixture.exchanges, 0)



if __name__ == '__main__':
    if len(sys.argv) > 1:
        BINARY = os.path.abspath(sys.argv.pop(1))
    if '--oauth' in sys.argv:
        sys.argv.remove('--oauth')
        OAUTH = True
    unittest.main()
