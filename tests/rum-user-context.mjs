/** Anonymized RUM demo personas for harness (mirrors src/lib/rum-identities.ts). */
const RUM_PERSONAS = {
	vega: { userId: 'demo-vega-k7', userName: 'Vega', stack: 'US2', trafficWeight: 4 },
	orion: { userId: 'demo-orion-m3', userName: 'Orion', stack: 'EU1', trafficWeight: 4 },
	nova: { userId: 'demo-nova-p2', userName: 'Nova', stack: 'US2', trafficWeight: 3 },
	atlas: { userId: 'demo-atlas-r9', userName: 'Atlas', stack: 'US2', trafficWeight: 3 },
	lyra: { userId: 'demo-lyra-s4', userName: 'Lyra', stack: 'EU1', trafficWeight: 2 },
	cipher: { userId: 'demo-cipher-t1', userName: 'Cipher', stack: 'EU1', trafficWeight: 2 },
	pulse: { userId: 'demo-pulse-w8', userName: 'Pulse', stack: 'US2', trafficWeight: 1 },
	guest: { userId: 'demo-guest-n7', userName: 'Guest', stack: null, trafficWeight: 1 }
};

const RUM_USER_POOL = Object.values(RUM_PERSONAS);

/** @param {string | undefined} personaHint */
function resolveHarnessPersona(personaHint) {
	const hint = (personaHint || '').trim().toLowerCase();
	if (hint in RUM_PERSONAS) return hint;
	const team = (process.env.RUM_HARNESS_TEAM || '').trim().toLowerCase();
	if (team === 'team-a' || team === 'vega' || team === 'a') return 'vega';
	if (team === 'team-b' || team === 'orion' || team === 'b') return 'orion';
	return null;
}

/** @param {string} seed */
function pickWeightedUser(seed) {
	let total = 0;
	for (const user of RUM_USER_POOL) total += user.trafficWeight;
	let roll = hashSeed(seed) % total;
	for (const user of RUM_USER_POOL) {
		roll -= user.trafficWeight;
		if (roll < 0) return user;
	}
	return RUM_USER_POOL[RUM_USER_POOL.length - 1];
}

/** @param {string} seed */
function hashSeed(seed) {
	let h = 2166136261;
	for (let i = 0; i < seed.length; i++) {
		h ^= seed.charCodeAt(i);
		h = Math.imul(h, 16777619);
	}
	return Math.abs(h);
}

/** @param {import('puppeteer').Page} page */
export async function waitForRumInit(page, timeoutMs = 15000) {
	const fromHarness = page
		.evaluate(async (ms) => {
			if (typeof window.__svelteRumHarness?.waitForRumInit === 'function') {
				return window.__svelteRumHarness.waitForRumInit(ms);
			}
			return Boolean(window.CoralogixRum?.isInited);
		}, timeoutMs)
		.catch(() => false);
	const fromSdk = page
		.waitForFunction(() => window.CoralogixRum?.isInited === true, { timeout: timeoutMs })
		.then(() => true)
		.catch(() => false);
	const ok = (await Promise.race([fromHarness, fromSdk])) || false;
	if (!ok) {
		console.warn(`[rum-harness] RUM init not ready after ${timeoutMs}ms`);
	}
	return ok;
}

/** @param {import('puppeteer').Page} page */
export async function applyHarnessRumUserContext(page, { runId, personaHint }) {
	await waitForRumInit(page);
	const personaKey = resolveHarnessPersona(personaHint);
	const persona = personaKey ? RUM_PERSONAS[personaKey] : pickWeightedUser(runId);
	const userId = persona.userId;
	await page
		.evaluate(
			({ userId, runId, personaKey, persona }) => {
				const ctx = {
					user_id: userId,
					user_name: persona.userName,
					user_email: `${userId}@observability-demo.local`,
					user_metadata: {
						source: 'puppeteer',
						platform: 'linux',
						run_id: runId,
						persona: personaKey || userId,
						stack: persona.stack
					}
				};
				if (typeof window.__svelteRumHarness?.setRumUserContext === 'function') {
					window.__svelteRumHarness.setRumUserContext(ctx);
				} else if (typeof window.CoralogixRum?.setUserContext === 'function') {
					window.CoralogixRum.setUserContext(ctx);
				}
			},
			{ userId, runId, personaKey, persona }
		)
		.catch(() => {});
	console.log(
		`[rum-harness] RUM user context user_id=${userId} persona=${personaKey || 'weighted'}`
	);
	return { userId, personaKey: personaKey || userId };
}
