// Trip History / Live Tracking readable locations (no bench or browser).
// Loads the real helper block of each page into a vm with stubbed frappe/jQuery.
// Run: node tests/test_location_display.cjs
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const PAGES = ['netranext_trip_history', 'netranext_live_tracking'].map((name) =>
	path.join(__dirname, '..', 'netranext_client', 'netranext', 'page', name, `${name}.js`));

function loadPage(file, behaviour) {
	const src = fs.readFileSync(file, 'utf8');
	const start = src.indexOf('// --- Readable locations');
	const end = src.indexOf('function setup_event_handlers');
	assert(start > 0 && end > start, `helper block missing in ${file}`);
	assert(!/nominatim\.openstreetmap\.org/.test(src), 'page must not call the public geocoder from the browser');
	const timers = [];
	const painted = {};
	const calls = [];
	const sandbox = {
		Promise, Date: { now: () => sandbox.__now },
		__now: 1000,
		setTimeout: (fn, ms) => timers.push({ fn, ms }),
		__: (t) => t,
		frappe: {
			utils: { escape_html: (t) => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;') },
			call: (opts) => {
				calls.push([opts.args.latitude, opts.args.longitude]);
				const reply = behaviour.shift();
				if (reply === 'error') return opts.error();
				return opts.callback({ message: reply });
			},
		},
		pageWrapper: {
			find: (sel) => ({ text: (t) => { painted[sel] = t; } }),
		},
	};
	vm.createContext(sandbox);
	vm.runInContext(src.slice(start, end), sandbox);
	return { sandbox, timers, painted, calls };
}

const flush = () => new Promise((r) => setImmediate(r));

(async () => {
	for (const file of PAGES) {
		const label = path.basename(file);

		// 1. Address resolves and is cached: one request, readable text, no coordinates.
		{
			const { sandbox, painted, calls } = loadPage(file, ['Central Mall, SG Highway']);
			const first = sandbox.format_location_display('23.0225, 72.5714');
			assert(/Loading address/.test(first), label + ' loading placeholder');
			await flush();
			assert.strictEqual(painted['[data-addr-key="23.02250,72.57140"]'], 'Central Mall, SG Highway');
			assert.strictEqual(sandbox.format_location_display('23.0225,72.5714'), 'Central Mall, SG Highway');
			assert.strictEqual(calls.length, 1, label + ' cached');
		}

		// 2. Stored address text is shown (escaped), never sent to the geocoder.
		{
			const { sandbox, calls } = loadPage(file, []);
			assert.strictEqual(sandbox.format_location_display('Plot 5 <b>Ring Rd</b>'), 'Plot 5 &lt;b&gt;Ring Rd&lt;/b&gt;');
			assert.strictEqual(calls.length, 0);
		}

		// 3. Missing / placeholder / invalid coordinates -> "Location unavailable", no request.
		{
			const { sandbox, calls } = loadPage(file, []);
			for (const v of ['', null, undefined, 'N/A', 'Unknown location', 'Start point', '0, 0', '95.0, 10.0']) {
				assert.strictEqual(sandbox.format_location_display(v), 'Location unavailable', `${label}: ${v}`);
			}
			assert.strictEqual(calls.length, 0);
		}

		// 4. API failure: shows "Location unavailable" (never coordinates), retries
		//    after a backoff and upgrades the text in place when the provider recovers.
		{
			const { sandbox, timers, painted, calls } = loadPage(file, ['error', null, 'Ring Road, Ahmedabad']);
			sandbox.format_location_display('12.971599, 77.594566');
			await flush();
			const key = '[data-addr-key="12.97160,77.59457"]';
			assert.strictEqual(painted[key], 'Location unavailable');
			assert(!/12\.97/.test(painted[key]));
			assert.strictEqual(timers.length, 1, label + ' retry scheduled');
			timers.shift().fn();
			await flush();
			assert.strictEqual(painted[key], 'Location unavailable'); // missing address data again
			assert.strictEqual(timers.length, 1);
			timers.shift().fn();
			await flush();
			assert.strictEqual(painted[key], 'Ring Road, Ahmedabad');
			assert.strictEqual(calls.length, 3);
			assert.strictEqual(sandbox.format_location_display('12.971599, 77.594566'), 'Ring Road, Ahmedabad');
		}

		// 5. Persistent failure: stops retrying, then retries after the cooldown on a later refresh.
		{
			const { sandbox, timers, painted, calls } = loadPage(file, ['error', 'error', 'error', 'Back Online Rd']);
			sandbox.format_location_display('10.5, 20.5');
			await flush();
			timers.shift().fn(); await flush();
			timers.shift().fn(); await flush();
			assert.strictEqual(timers.length, 0, label + ' gives up after the backoff schedule');
			assert.strictEqual(calls.length, 3);
			// A refresh during the cooldown does not hit the server again.
			assert.strictEqual(
				sandbox.format_location_display('10.5, 20.5'),
				'<span data-addr-key="10.50000,20.50000">Location unavailable</span>');
			assert.strictEqual(calls.length, 3);
			// After the cooldown the next refresh tries again and recovers.
			sandbox.__now += 6 * 60 * 1000;
			sandbox.format_location_display('10.5, 20.5');
			await flush();
			assert.strictEqual(painted['[data-addr-key="10.50000,20.50000"]'], 'Back Online Rd');
		}

		// 6. Concurrent lookups for the same coordinate share one request.
		{
			const { sandbox, calls } = loadPage(file, ['Same Place']);
			sandbox.format_location_display('5.1, 6.1');
			sandbox.format_location_display('5.1, 6.1');
			sandbox.format_location_display('5.100001, 6.100001');
			await flush();
			assert.strictEqual(calls.length, 1);
		}

		console.log(`ok - ${label}`);
	}
})().catch((e) => { console.error(e); process.exit(1); });
