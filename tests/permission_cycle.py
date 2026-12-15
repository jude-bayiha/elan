"""Exercise the actual optional permission checkbox in a disposable Firefox profile."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

from elan_dl import firefox
from . import dispatch
from .firefox_demo import ROOT, launch_zip, png, server_for, tls


def exercise(command, panel, server, journal):
    def expect_box(expected):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            status = command("ExecuteScript", script="""
const box=document.getElementById('order');
return box ? [box.checked,box.disabled,document.getElementById('order-message').hidden,
  document.getElementById('opt-in').checked,document.getElementById('version').textContent] : [];
""", args=[])["value"]
            if status[:4] == [expected, False, True, False]:
                return status[-1]
            time.sleep(.05)
        raise AssertionError(f"Unexpected checkbox state {status}")

    results = []
    for active in (True, False):
        command("Navigate", url=panel)
        version = expect_box(not active)
        element = command("FindElement", using="css selector", value="#order")["value"]
        command("ElementClick", id=next(iter(element.values())))
        expect_box(active)
        # A fresh page verifies state persisted beyond a checked DOM node.
        command("Refresh")
        expect_box(active)
        server.reported.clear()
        server.done.clear()
        server.requests = server.sent = 0
        server.starts.clear()
        server.arm = "active" if active else "default"
        command("Navigate", url=f"https://127.0.0.1:{server.server_port}/warm")
        row = dispatch.verify(server, journal)
        assert bool(row["order"]["differees"]) == active, row
        results.append(dict(case=server.case, grant=active, version=version, deferred=row["order"]["differees"],
                            requests=row["requests"], body_bytes=row["body_bytes"], selected_ms=row["selected_ms"],
                            all_ms=row["all_ms"]))
    assert len({(r["requests"], r["body_bytes"]) for r in results}) == 1
    return results


def cycle(case):
    with tempfile.TemporaryDirectory() as tmp, server_for(f"dispatch-{case}-default") as server:
        d = Path(tmp)
        profile = d / "test"
        profile.mkdir()
        tls(server, d, profile)
        env = {**os.environ, "HOME": tmp, "XDG_CONFIG_HOME": str(d / ".config"),
               "XDG_CACHE_HOME": str(d / ".cache"), "XDG_DATA_HOME": str(d / ".local/share"),
               "XDG_STATE_HOME": str(d / ".local/state")}
        subprocess.run([ROOT / "installer.py"], env=env, stdout=subprocess.DEVNULL, check=True)
        extension = Path(env["XDG_DATA_HOME"]) / firefox.APP_ID / "firefox"
        journal = Path(env["XDG_STATE_HOME"]) / firefox.APP_ID / "navigation.jsonl"
        identifier = str(uuid.uuid4())
        # Only this temporary profile simulates accepting the browser prompt.
        # The extension still has to request permission from a user gesture.
        options = {"browser.shell.checkDefaultBrowser": False, "browser.startup.page": 0,
                   "browser.startup.homepage_override.mstone": "ignore", "browser.aboutwelcome.enabled": False,
                   "extensions.webextensions.uuids": json.dumps({firefox.ADDON_ID: identifier}),
                   "extensions.webextOptionalPermissionPrompts": False,
                   "network.dns.disablePrefetch": True, "network.trr.mode": 5,
                   "network.proxy.type": 1, "network.proxy.http": "127.0.0.1", "network.proxy.http_port": 9,
                   "network.proxy.ssl": "127.0.0.1", "network.proxy.ssl_port": 9,
                   "network.proxy.no_proxies_on": "127.0.0.1"}
        dispatch.configure(server, extension, png, options)
        # Firefox restricts Marionette access to extension pages. Enable it
        # only in the headless test process bound to this empty profile.
        env["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"
        results = []

        def run(command):
            results.extend(exercise(command, f"moz-extension://{identifier}/popup.html", server, journal))

        process = launch_zip(d, extension, env, options, subprocess.DEVNULL, on_ready=run)
        try:
            return results
        finally:
            server.reported.set()
            process.terminate()
            process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stress", action="store_true",
                        help="also grant and revoke on the eight-slot gallery and saturated galleries")
    args = parser.parse_args()
    for case in ("last", "gallery8", *dispatch.HEAVY) if args.stress else ("last",):
        print(json.dumps(cycle(case)), flush=True)


if __name__ == "__main__":
    main()
