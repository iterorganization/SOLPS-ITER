"""Unit tests for the framework-free askthedocs web client modules.

Exercises srclink.js (live /corpus commit wiring and fallbacks),
instant.js (debounce supersede/abort race, exact-tier show-more
pagination alongside completion rows, and absent_legs passthrough),
citeformat.js (switch docs URL following live commits), and key
+page.svelte contracts. Skips cleanly on hosts without Node.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
WEB_SRC = REPO / "web" / "src"
NODE = shutil.which("node")


def _run_node(script: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"node exited {proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    return proc


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_srclink_uses_live_corpus_commits_and_fallback():
    srclink = (WEB_SRC / "lib" / "srclink.js").as_uri()
    citeformat = (WEB_SRC / "lib" / "citeformat.js").as_uri()
    _run_node(f"""
import assert from "node:assert/strict";
import {{
    PINNED_COMMITS,
    setCorpusPins,
    sourceUrl,
    switchDocsUrl,
}} from "{srclink}";
import {{ citationForms }} from "{citeformat}";

const liveB25 = "86a92498f52c11abbf7debfafd795da43bb05d54";
const liveIter = "5db3538cc6465b4f99a49a2f103d30129807851b";

// Before /corpus arrives, defaults use PINNED_COMMITS.
const before = sourceUrl("SOLPS-ITER/modules/B2.5/src/foo.F");
assert.equal(before.ref, PINNED_COMMITS["SOLPS-ITER/modules/B2.5"]);
assert.equal(before.pinned, true);

// After /corpus arrives, sourceUrl, switchDocsUrl, and citationForms follow it.
setCorpusPins({{
    repos: [
        {{ name: "SOLPS-ITER", commit: liveIter, chunks: 100 }},
        {{ name: "SOLPS-ITER/modules/B2.5", commit: liveB25, chunks: 50 }},
        {{ name: "SOLPS-GUI", commit: null, chunks: 10 }},
    ],
}});

const b25 = sourceUrl(
    "SOLPS-ITER/modules/B2.5/src/foo.F",
    "subroutine foo\\nsource: SOLPS-ITER/modules/B2.5/src/foo.F lines 12-34\\n"
);
assert.equal(b25.ref, liveB25);
assert.equal(b25.pinned, true);
assert.match(b25.url, new RegExp(`/blob/${{liveB25}}/src/foo\\.F#L12-L34$`));

const mainDoc = sourceUrl("SOLPS-ITER/doc/manual.pdf");
assert.equal(mainDoc.ref, liveIter);
assert.equal(mainDoc.pinned, true);

// A repo whose /corpus commit is null falls back honestly to default branch.
const gui = sourceUrl("SOLPS-GUI/doc/source/index.rst");
assert.equal(gui.ref, "develop");
assert.equal(gui.pinned, false);

const sw = switchDocsUrl();
assert.equal(sw.ref, liveB25);
const forms = citationForms({{
    chunk: {{ chunkId: "a".repeat(40), source: "b2mn.dat", cluster: "source_switch", section: "b2mndr_eirene" }},
    view: {{ q: "b2mndr_eirene", cluster: "", chunk: "a".repeat(40) }},
    origin: "http://127.0.0.1:18400",
    pathname: "/",
}});
assert.ok(forms.linked.includes(`/blob/${{liveB25}}/src/documentation/b2input.xml`));

// Reset to null restores default pins cleanly.
setCorpusPins(null);
assert.equal(switchDocsUrl().ref, PINNED_COMMITS["SOLPS-ITER/modules/B2.5"]);
""")


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_instant_supersedes_inflight_during_debounce_and_paginates_exact_tier():
    instant = (WEB_SRC / "lib" / "instant.js").as_uri()
    _run_node(f"""
import assert from "node:assert/strict";
import {{ createInstantSearch }} from "{instant}";

// 1. Typing during debounce immediately supersedes and aborts the prior in-flight request.
const seen = [];
let resolveA;
let abortedA = false;
const inst = createInstantSearch({{
    debounceMs: 40,
    limit: 10,
    search: (q, {{ signal }}) => new Promise((res) => {{
        if (q === "alpha") {{
            signal.addEventListener("abort", () => {{ abortedA = true; }});
            resolveA = res;
        }} else {{
            res({{ total: 1, rows: [{{ chunkId: "B1" }}], facets: [], absentLegs: ["SOLPS-GUI"] }});
        }}
    }}),
    onState: (s) => seen.push({{ query: s.query, ids: s.results.map((r) => r.chunkId), absentLegs: s.absentLegs }}),
}});

inst.input("alpha");
inst.submit();
inst.input("beta");
assert.equal(abortedA, true, "typing a new query must abort the previous in-flight request");
resolveA({{ total: 1, rows: [{{ chunkId: "A1" }}], facets: [] }});
await new Promise((r) => setTimeout(r, 10));
assert.equal(seen.some((s) => s.ids.includes("A1")), false, "stale response must not overwrite during debounce");
await new Promise((r) => setTimeout(r, 60));
assert.deepEqual(seen.at(-1).ids, ["B1"]);
assert.deepEqual(seen.at(-1).absentLegs, ["SOLPS-GUI"]);
inst.stop();

// 2. Show-more compares exact-tier rows against total, not exact + completion rows.
const limitsRequested = [];
let latestState = null;
const exact10 = Array.from({{ length: 10 }}, (_, i) => ({{ chunkId: `E${{i}}`, completion: false }}));
const comp6 = Array.from({{ length: 6 }}, (_, i) => ({{ chunkId: `C${{i}}`, completion: true }}));
const exact15 = Array.from({{ length: 15 }}, (_, i) => ({{ chunkId: `E${{i}}`, completion: false }}));

const inst2 = createInstantSearch({{
    debounceMs: 10,
    limit: 10,
    search: (q, {{ limit }}) => {{
        limitsRequested.push(limit);
        const rows = limit >= 15 ? [...exact15, ...comp6] : [...exact10, ...comp6];
        return Promise.resolve({{
            total: 15,
            completionsTotal: 6,
            rows,
            facets: [],
        }});
    }},
    onState: (s) => {{ latestState = s; }},
}});

inst2.input("drift");
await new Promise((r) => setTimeout(r, 30));
assert.equal(latestState.total, 15);
assert.equal(latestState.results.length, 16);
// Even though results.length (16) > total (15), only 10 exact rows are shown,
// so more() must fire with limit = exactShown (10) + batch (10) = 20.
inst2.more();
await new Promise((r) => setTimeout(r, 20));
assert.deepEqual(limitsRequested, [10, 20]);
assert.equal(latestState.results.filter((r) => !r.completion).length, 15);
// Now exactShown == total (15), so a further more() call is a no-op.
inst2.more();
await new Promise((r) => setTimeout(r, 20));
assert.deepEqual(limitsRequested, [10, 20]);
inst2.stop();
""")


def test_page_svelte_contracts():
    src = (WEB_SRC / "routes" / "+page.svelte").read_text(encoding="utf-8")
    # Exact-tier pagination and separate completion-tier numbering
    assert "exactShown < total" in src
    assert "total > exactShown" in src
    assert "suggestion {co} of" in src
    # Stale citation guard before mutating cite.chunk
    assert "cite.chunk = await getChunk" not in src
    assert "if (cite?.chunkId !== chunkId) return;\n\t\t\tcite.chunk = chunk;" in src
    # Plain-HTTP clipboard fallback
    assert "document.execCommand('copy')" in src
    # Backend fields surfaced in UI
    assert "absentLegs.length" in src
    assert "reindexJob.skipped_sources" in src
    assert "reindexJob.update_notice" in src
    assert ".cr-chip.absent" in src
    # Switch docs link uses reactive corpusPins
    assert "switchDocsUrl(corpusPins)" in src
