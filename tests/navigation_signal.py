"""Check ordering of navigation notices in disposable profiles, without recording destinations."""
import json
import re
import tempfile
from unittest.mock import patch

from . import dispatch, firefox_demo


# Bootstrap the listener on an HTTP page fetched after installation. The
# final click and pushState both cause real navigation events. A preceding
# synthetic event exercises the isTrusted guard.
WARM = dispatch.WARM.replace(b"sessionStorage.click =", b"""
if (!sessionStorage.primed) { sessionStorage.primed = "1"; location.reload(); return; }
if (globalThis.navigation) navigation.dispatchEvent(new Event("navigate"));
sessionStorage.click =""")


def probe(arm, *, legacy=False):
    original = firefox_demo.launch_zip

    def launch(d, extension, env, options, output, *args, **kwargs):
        assert extension.is_relative_to(d)
        js = extension / "background.js"
        script = js.read_text()
        for key, step in [('  leavePage(d.tabId);', 'document'),
                          ('  return dispatch.admit(tab.dispatch, d.requestId, d.url);', 'image')]:
            assert script.count(key) == 1
            script = script.replace(key, '  note("' + step + '");\n' + key)
        statement = 'if (now >= tab.navigatingUntil) tab.navigatingUntil = now + 200;'
        assert script.count(statement) == 1
        js.write_text(script.replace(statement, statement + ' note("notice");') + """
function note(what) {
  console.log("ELAN_NAV_" + what + "_" + Math.round(performance.now()) + "_" + Number(scheduler.documentBusy()));
}
""")
        page = extension / "page.js"
        source = page.read_text()
        if legacy:
            key = "globalThis.navigation?.addEventListener"
            assert source.count(key) == 1
            source = source.replace(key, "undefined?.addEventListener")
        page.write_text('console.log("ELAN_SUPPORT_" + Number(!!globalThis.navigation));\n' + source)
        return original(d, extension, env, options, log, *args, **kwargs)

    with tempfile.TemporaryFile() as log, patch.object(dispatch, "WARM", WARM), \
            patch.object(firefox_demo, "launch_zip", launch):
        row = firefox_demo.sample("dispatch-dynamic-" + arm, secure=True, test_zip=True)
        log.seek(0)
        stdout = log.read().decode("utf-8", "replace")
    assert "ELAN_SUPPORT_" in stdout
    available = "ELAN_SUPPORT_1" in stdout
    events = [(op, int(ms), int(held)) for op, ms, held in re.findall(r"ELAN_NAV_(\w+)_(\d+)_(\d)", stdout)]
    documents = [i for i, (op, _, _) in enumerate(events) if op == "document"]
    notices = [i for i, (op, _, _) in enumerate(events) if op == "notice"]
    images = [i for i, (op, _, _) in enumerate(events) if op == "image"]
    assert len(documents) >= 2 and bool(images) == (arm == "active"), events
    result = dict(arm=arm, supported=available, legacy=legacy, notices=len(notices))
    if arm == "control" or legacy or not available:
        assert not notices, events
    else:
        assert len(notices) == 2 and all(events[i][2] for i in notices), events
        doc = documents[-1]
        assert notices[0] < doc < notices[1] and events[doc][2], events
        result["before_document_callback_ms"] = events[doc][1] - events[notices[0]][1]
        if images:
            first = images[0]
            assert notices[1] < first and events[first][2], events
            result["before_image_callback_ms"] = events[first][1] - events[notices[1]][1]
    if arm == "active":
        assert row["order"]["prioritaires"] and row["order"]["differees"] > 0
    return result


if __name__ == "__main__":
    for arm in ("active", "default", "control"):
        print(json.dumps(probe(arm)), flush=True)
    print(json.dumps(probe("active", legacy=True)))
