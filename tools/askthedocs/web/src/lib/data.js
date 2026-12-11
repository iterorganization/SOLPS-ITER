//  the ONE data-access module of the askthedocs web client.
//
// Every fetch the page makes lives here, and the page imports only
// this module: no address of the service stands anywhere else. The
// client talks to the askthedocs service: GET /search, GET
// /chunk/{id}, GET /corpus, GET /session, GET /status, the reindex
// request and its event stream.
//
// ASKTHEDOCS_API_BASE (build-time, default '' = same origin) relocates
// the service for split deployments; the default keeps the build
// same-origin (the service serves the build).
//
// The display path also repairs PDF-extraction artifacts (collapsed
// dot leaders, joined end-of-line hyphenation) via $lib/excerpt.js.
//
// Each row and each chunk also carries its source LINK
// ($lib/srclink.js: the per-repo GitHub base-URL map, a build-time
// constant).  The link is DATA, exactly like matchedTerms: rows get
// the document-level URL, the pane's chunk adds the Fortran line
// anchor from its own text header.

import { cleanSnippet, joinSoftHyphens, unescapeMarkup } from './excerpt.js';
import { githubShowsRendered, setCorpusPins, sourceUrl } from './srclink.js';

const API_BASE = (import.meta.env.ASKTHEDOCS_API_BASE || '').replace(/\/+$/, '');

// ---------------------------------------------------------------- access
// The service answers every request that carries index content or
// state only when the request proves itself. `askthedocs open` opens
// the page with the ign in the address, the service answers with a
// cookie, and the browser sends that cookie from then on. So a plain
// fetch needs nothing extra. Status 401 means the service refused the
// request: this tab has no valid cookie (a typed address, a bookmark,
// a tab from before a restart). The page then shows its one message
// with the remedy, instead of a search state.

let refusalHandler = null;

/** Tell the data module what the page does when the service refuses a
 *  request. Set once, before the first request. */
export function onRefused(handler) {
	refusalHandler = handler;
}

/** Report a refusal when the response carries one. Returns whether it did. */
function refused(res) {
	if (res.status !== 401) return false;
	refusalHandler?.();
	return true;
}

// The rebuild request needs a second value when it comes from the
// page. The browser sends the session cookie to every port of this
// computer, so another page served there could make it send a
// request to this service. That page cannot read this service's
// answers. The page key travels only in the body of the session
// answer, and comes back here, in a header.
const PAGE_KEY_HEADER = 'X-Askthedocs-Page-Key';

// A stream that cannot connect is retried by the browser every few
// seconds, for as long as the tab stays open. After this many failed
// tries in a row the page stops, so a tab left open does not knock on
// a stopped service forever. Any successful connection resets the
// count.
const STREAM_TRIES = 3;

// ---------------------------------------------------------------- shared

/** Result row shape rendered by +page.svelte:
 *  { chunkId, clusters: string[], excerptHtml, toc?: boolean,
 *    source, section, page, matchedTerms?: [{term, n}], score?: number,
 *    phraseHit?: boolean, sourceUrl?: {url, repo, ref, pinned} }
 *  `toc` badges a contents row.  The last four feed the why-this-result
 *  panel and the source link; a row without them (a chunk opened by its
 *  id) renders without those surfaces.  `ref` is the commit the corpus
 *  scan pinned; `pinned: false` means the manifest had no pin and the
 *  URL rides the default branch. */
// The service marks hits with «…».  Convert the pair to <mark> HTML,
// escaped here first: chunk text is data, never trusted markup.
function markify(snippet) {
	const esc = snippet
		.replaceAll('&', '&amp;')
		.replaceAll('<', '&lt;')
		.replaceAll('>', '&gt;');
	return esc.replaceAll('«', '<mark>').replaceAll('»', '</mark>');
}

// ------------------------------------------------------------------- api

async function apiSearch(query, limit, cluster, signal, typeahead) {
	// `cluster` is URL state — the drill-in filter the
	// chips set and the deep link restores.  URLSearchParams builds
	// and encodes the whole query string in one place. :
	// `typeahead` marks a TYPING state — the server keeps the exact
	// tier in committed order and appends flagged completion hits.
	const params = new URLSearchParams({ q: query, limit });
	if (cluster) params.set('cluster', cluster);
	if (typeahead) params.set('typeahead', '1');
	const res = await fetch(`${API_BASE}/search?${params}`, { signal });
	if (!res.ok) {
		refused(res);
		// .status lets the instant-search controller tell a
		// mid-typing 4xx (FTS5 syntax) from a real failure (5xx/network).
		const err = new Error(`/search answered ${res.status}`);
		err.status = res.status;
		throw err;
	}
	const data = await res.json();
	return {
		total: data.total,
		// the completion tier's size (0 on committed searches) —
		// the count line renders "+ N suggestions" from it
		completionsTotal: data.completions_total ?? 0,
		// + : the zero-hit recovery card — corpus words
		// extending the unfinished last token that CO-OCCUR with the
		// rest of the query, each with its true click-yield count and
		// (of those) the side-by-side count; side-by-side words come
		// first.  When nothing combines, separateTerms carries the
		// (c) escape hatch: typed terms runnable alone.
		didYouMean: data.did_you_mean ?? null,
		completionWords: (data.completions ?? []).map((c) => ({
			word: c.word,
			count: c.count,
			adjacent: c.adjacent ?? 0
		})),
		separateTerms: (data.separate_terms ?? []).map((t) => ({
			term: t.term,
			count: t.count
		})),
		absentLegs: Array.isArray(data.absent_legs) ? data.absent_legs : [],
		// facets surfaced for the chips): the FULL
		// per-cluster breakdown, computed server-side WITHOUT the
		// cluster filter — chips keep every count while one is active
		facets: (data.facets ?? []).map((f) => ({
			cluster: f.cluster,
			count: f.count
		})),
		rows: data.hits.map((h) => {
			// leader dots collapsed + hyphenation joined in
			// the DISPLAY copy; `toc` (leader-dot density on the RAW
			// snippet) badges contents rows in the list — never demotes.
			// rendered-view sources (GitHub renders the
			// type — rst/pdf) unescape markup escapes in the display
			// copy, so an excerpted phrase is Ctrl+F-findable where
			// its link lands; raw-view sources keep every byte.
			const v = cleanSnippet(h.snippet ?? '');
			const display = githubShowsRendered(h.source)
				? unescapeMarkup(v.text)
				: v.text;
			return {
				chunkId: h.chunk_id,
				clusters: h.cluster ? [h.cluster] : [],
				excerptHtml: markify(display),
				toc: v.toc,
				source: h.source,
				section: h.section ?? '',
				page: h.page != null ? `p. ${h.page}` : '',
				matchedTerms: h.matched_terms ?? [],
				score: h.score ?? null,
				// the implicit phrase tier's per-hit marker —
				// true only when the query was plain multi-term AND
				// this chunk carries its tokens as one adjacent
				// phrase (the hits that rank first).  Strict compare:
				// a face without the field reports false, never
				// undefined rendering as truthy
				phraseHit: h.phrase_hit === true,
				// the identity tier's per-hit marker — true
				// exactly when this chunk's citation name IS the
				// query (trimmed, case-insensitive); such hits rank
				// first, above the phrase tier.  Same strict compare
				identity: h.identity === true,
				// completion-tier marker — the row renders dimmed
				// under a labeled divider and never counts as a hit.
				// Strict compare: a face without the field reports
				// false, never undefined-as-truthy
				completion: h.completion === true,
				// rows link at DOCUMENT level — the line
				// range lives in the chunk text the pane fetches
				sourceUrl: sourceUrl(h.source)
			};
		})
	};
}

async function apiGetChunk(chunkId) {
	const res = await fetch(`${API_BASE}/chunk/${encodeURIComponent(chunkId)}`);
	if (res.status === 404) return null;
	refused(res);
	if (!res.ok) throw new Error(`/chunk answered ${res.status}`);
	const c = await res.json();
	// pane text joins end-of-line hyphenation — a
	// mid-word hard break is wrong at any pane width, and reuniting
	// "diver-\ntor" lets the highlight walk agree with the
	// server's matched-term counts.  Dot leaders are NOT collapsed
	// here: the pane is the verification surface, it shows the
	// chunk as the corpus holds it.
	// One exception, for ESCAPES only: the pane text is a
	// Ctrl+F PROBE for where its link lands.  GitHub RENDERS
	// is a Ctrl+F PROBE for where its link lands — GitHub RENDERS
	// rst/pdf sources, so their display text unescapes the markup
	// specials; .tex and code sources show as raw source there and
	// keep every byte (dot leaders still keep — those are content).
	const text = githubShowsRendered(c.source)
		? unescapeMarkup(joinSoftHyphens(c.text))
		: joinSoftHyphens(c.text);
	return {
		chunkId: c.chunk_id,
		source: c.source,
		cluster: c.cluster,
		section: c.section ?? '',
		page: c.page != null ? `p. ${c.page}` : '',
		text,
		// the pane's link is the precision form — the
		// Fortran line anchor rides the chunk's own text header
		sourceUrl: sourceUrl(c.source, text)
	};
}

// ----------------------------------------------------------------- face

/** Ranked search.  Resolves to { total, facets, rows }, the row shape
 * above; `facets` is the per-cluster chip data [{cluster, count}] and
 * stays full while one chip is active.  Throws when the service fails
 * (the page shows the message). `cluster` restricts the query to one
 * cluster. `signal` aborts a superseded request on the wire. */
export async function searchChunks(query, { limit = 10, cluster, signal, typeahead } = {}) {
	return apiSearch(query, limit, cluster, signal, typeahead);
}

/** the landing's corpus provenance: when this store was built and
 * every repository it holds (name, pinned commit, chunk count).  null
 * means "line unavailable", rendered as absence. */
export async function fetchCorpus(signal) {
	const res = await fetch(`${API_BASE}/corpus`, { signal });
	if (!res.ok) {
		refused(res);
		return null;
	}
	const corpus = await res.json();
	setCorpusPins(corpus);
	return corpus;
}

/** the session answer (GET /session): { pageKey } once the service
 *  knows this page by its cookie. The page key is the second value a
 *  rebuild request from the page carries (see startReindex).  null on
 *  any failure. */
export async function fetchSession() {
	const res = await fetch(`${API_BASE}/session`);
	if (!res.ok) {
		refused(res);
		return null;
	}
	const s = await res.json();
	return { pageKey: s.page_key ?? '' };
}

/** the staleness verdicts (GET /status): the per-leg chips the
 *  corpus modal renders beside its rows + the band's summary and
 *  drift evidence, and the chip's own verdict face.  DRIFT answers
 *  as HTTP 409 with the SAME body (the curl --fail gate), so both
 *  200 and 409 are verdicts; 503 is the named ABSENT answer (the
 *  corpus cannot be found — the detail prose names where setup
 *  stood and the way out); anything else is null, the quiet
 *  'freshness unknown' line.  Checked lazily on every page load and
 *  once per 24 h in a living tab, and re-checked on every modal
 *  open: no cached freshness going stale itself. */
export async function fetchVerdicts(signal) {
	const res = await fetch(`${API_BASE}/status`, { signal });
	refused(res);
	if (res.status === 200 || res.status === 409) {
		return { kind: 'verdicts', body: await res.json() };
	}
	if (res.status === 503) {
		let detail = `the staleness service answered ${res.status}`;
		try {
			const body = await res.json();
			if (body && body.detail) detail = body.detail;
		} catch { /* keep the status form */ }
		return { kind: 'absent', detail };
	}
	return null;
}

/** start the reindex job. Returns {ok, job} on the 202
 *  start, {ok: false, refusal} carrying the endpoint's named reason
 *  otherwise (nothing actionable / already running / no store).
 *  *force* starts a rebuild of a CURRENT index too (the fresh-index
 *  force path; the confirmation dialog carries the honesty, the
 *  gate lives in the endpoint).  Never throws — a refusal is data,
 *  rendered as the band's own text.  The 202 body's started_at is
 *  the elapsed clock's anchor — take it from THIS answer, never
 *  from a later observation (the started_at race).  The request
 *  carries the page key in a header: the session cookie alone is not
 *  enough for the one request that changes state (see
 *  PAGE_KEY_HEADER).  Pass the key fetchSession() returned. */
export async function startReindex(force = false, pageKey = '') {
	const q = force ? '?force=true' : '';
	const res = await fetch(`${API_BASE}/reindex${q}`, {
		method: 'POST',
		headers: { [PAGE_KEY_HEADER]: pageKey }
	});
	refused(res);
	if (res.status === 202) return { ok: true, job: await res.json() };
	let refusal = `/reindex answered ${res.status}`;
	try {
		const body = await res.json();
		if (body && body.detail) refusal = body.detail;
	} catch { /* keep the status form */ }
	return { ok: false, refusal };
}

/** the reindex event stream (the push wire, GET /reindex/events,
 *  Server-Sent Events): ONE long-lived connection replaces the 2 s
 *  poll.  The handlers receive PARSED payloads; a malformed frame is
 *  dropped quietly (the stream is a bonus face, never a crash).
 *  - onSnapshot(job): on connect and on every job-slot transition
 *    into running — status 'idle' snapshots are the idle heartbeat
 *    and change nothing (handlers decide what a snapshot means);
 *  - onDelta({length, lines}): the frame's CHANGED display lines
 *    while a job runs (positional: lines[i] = text, then resize to
 *    length) — at most one per second by construction;
 *  - onTerminal(job): the single closing done/failed event with the
 *    summary and (when this connection earned it) the post-job
 *    freshness verdict under .verdict — after it the stream is
 *    CLOSED: close the EventSource in the handler, or the browser's
 *    auto-reconnect will fetch the idempotent terminal replay
 *    forever.
 *  - onGiveUp(): the stream failed STREAM_TRIES times in a row and
 *    was closed, as happens when the service has stopped itself. The
 *    browser would retry forever on its own.
 *  Returns the EventSource, or null where the browser has none. */
export function openReindexEvents({ onSnapshot, onDelta, onTerminal, onGiveUp } = {}) {
	if (typeof EventSource === 'undefined') return null;
	const es = new EventSource(`${API_BASE}/reindex/events`);
	let failures = 0;
	es.onopen = () => {
		failures = 0;
	};
	es.onerror = () => {
		failures += 1;
		if (failures >= STREAM_TRIES) {
			es.close();
			onGiveUp?.();
		}
	};
	for (const [name, fn] of [
		['snapshot', onSnapshot],
		['delta', onDelta],
		['done', onTerminal],
		['failed', onTerminal]
	]) {
		if (!fn) continue;
		es.addEventListener(name, (ev) => {
			try {
				fn(JSON.parse(ev.data));
			} catch { /* a malformed frame is noise, never a crash */ }
		});
	}
	return es;
}

/** One chunk in full: { chunkId, source, cluster, section, page, text }
 *  or null when unknown. */
export async function getChunk(chunkId) {
	return apiGetChunk(chunkId);
}

// the landing specimen: ONE real chunk exhibited in the
// citation pane before any search, so the product's identity (every
// claim carries its citation) is demonstrated, not claimed.
//
// The chunk is the Wiesen et al. 2015 JNM overview's title/abstract —
// the paper that introduced SOLPS-ITER, i.e. the corpus's own origin
// story.  The id is identity-addressed (sha1 of source+page+para —
// stable across rebuilds of the same corpus; a changed corpus 404s,
// loadSpecimen answers null, and the pane falls back to its quiet
// placeholder).  SPECIMEN_TERMS are the exhibit's marked words —
// single FTS5 tokens (hyphens split: 'solps' marks the SOLPS inside
// SOLPS-ITER), driven through the same whole-token walk the live
// pane uses.
//
export const SPECIMEN_CHUNK_ID = '2c0a260adc8de2bd60ce692232260c76d7420dd3';
export const SPECIMEN_TERMS = ['solps', 'eirene'];

/** The landing exhibit, or null (any failure is swallowed: a landing
 *  never renders an error it cannot fix). */
export async function loadSpecimen() {
	try {
		return await apiGetChunk(SPECIMEN_CHUNK_ID);
	} catch {
		return null;
	}
}

// the id-resolution ROW — one chunk opened straight by id
// (pasted into the box, the palette, or a ?chunk= deep link) renders
// in the master column as a result row, the same shape search rows
// take, so the workbench opens around it instead of an empty list
// beside a full pane.  Built HERE (the data boundary): the excerpt is
// escaped from the chunk's own text (the v1 excerpt discipline —
// corpus text is data, never markup).  Deliberately NO matchedTerms
// and NO score: an id resolution has no ranking story, and the
// why-this-result panel simply does not render for it.
export function syntheticRow(chunk) {
	if (!chunk) return null;
	const esc = String(chunk.text ?? '')
		.slice(0, 240)
		.replaceAll('&', '&amp;')
		.replaceAll('<', '&lt;')
		.replaceAll('>', '&gt;');
	return {
		chunkId: chunk.chunkId,
		clusters: chunk.cluster ? [chunk.cluster] : [],
		excerptHtml: esc,
		source: chunk.source,
		section: chunk.section ?? '',
		page: chunk.page ?? ''
	};
}
