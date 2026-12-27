"""The service worker the server sends (frontend/sw.js), run under node with stand-ins for the
browser: it installs, and a page the server refuses or fails to give comes from its cache."""

import json
import shutil
import subprocess

import pytest

from broombuster.api import web

_SCRIPT = r"""
const on = {}, stored = {}, old = 'old release, immutable';
const response = (status, body) => ({ status, body, clone() { return this; },
  headers: { get: () => body === old ? 'public, immutable' : null } });
globalThis.self = { addEventListener: (name, f) => { on[name] = f; }, skipWaiting() {} };
globalThis.location = { origin: 'https://site' };
const reuse = process.argv[1];  // one versioned file the last release has already
const cache = { put: async (url, r) => { stored[url] = r; },
  add: async url => { stored[url] = response(200, 'new ' + url); } };
globalThis.caches = { open: async () => cache,
  match: async r => stored[r.url ? new URL(r.url).pathname : r]
    || (r === reuse ? response(200, old) : undefined) };
new Function(require('fs').readFileSync(0, 'utf8'))();
(async () => {
  let done;
  on.install({ waitUntil: p => { done = p; } });
  await done;
  const out = { stored: Object.keys(stored), reused: stored[reuse].body, pages: {} };
  for (const status of [200, 404, 429, 503]) {
    globalThis.fetch = async () => response(status, 'network');
    const request = { url: 'https://site/', mode: 'navigate', method: 'GET' };
    on.fetch({ request, respondWith: p => { done = p; } });
    out.pages[status] = (await done).body;
  }
  console.log(JSON.stringify(out));
  process.exit(0);
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_it_installs_and_answers_for_a_server_that_refuses():
    js = web._sw_js().decode()
    versioned = web._asset_url("styles.css")
    run = subprocess.run(
        ["node", "-e", _SCRIPT, versioned], input=js, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert {"/", "/manifest.json", versioned} <= set(out["stored"])
    assert out["reused"] == "old release, immutable"  # copied, not downloaded again
    assert out["pages"] == {"200": "network", "404": "network", "429": "new /", "503": "new /"}
