# Contributing to Élan

## Keep each commit independently testable

Start a short-lived branch from `main`. Use a concise English subject that names the component and the effect, such as `fix(firefox): skip range requests for revalidated images`.

Each micro-commit should be understandable, testable and reversible on its own. Keep a fix and its regression test together. Separate renames, behavior changes and independent experiments. A one-line commit is fine if it solves a complete problem. Combine commits if the first leaves the project broken until the next one.

## Verify your changes

From the project root, with Python 3.10 or later and Requests installed, run

```bash
python3 -m unittest discover -v
git diff --check
git diff --cached --check
```

Install GJS for policy and scheduling tests. The window test requires GTK, libadwaita, PyGObject and a graphical session. Check why any tests were skipped.

For Firefox changes, reproduce the affected case and at least one fallback. The [benchmark guide](docs/benchmarks.md) covers prerequisites and disposable profiles. For the HTTP engine, run `python3 -m tests.demo` and `python3 -m tests.debit` locally. The `--internet` option and standalone `test_segments.py` use internet data.

## Propose a performance change

Describe your hypothesis, scenario, versions and network conditions. Alternate active and control runs. Distinguish cold and warm caches. Report timings, sample sizes, wasted bytes, fallbacks and decoding failures. Include regressions.

For [original request scheduling](docs/benchmarks.md#priority-before-sending), compare Firefox without the extension as well. Keep total body bytes, link rate, connection limits and request counts fixed across arms. Separate first paint, visible image completion, application readiness and full load. Include pages where Firefox already requests the visible content first.

## Protect browsing data

Use test pages and aggregate measurements. Never attach profiles, history, raw logs, cookies or private links. Keep sensitive session details out of public issues.
