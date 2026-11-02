/** Anonymized RUM demo personas — fictional codenames only (no customer/company names). */
export type RumDemoPersona =
	| 'vega'
	| 'orion'
	| 'nova'
	| 'atlas'
	| 'lyra'
	| 'cipher'
	| 'pulse'
	| 'guest';

export type RumDemoIdentity = {
	persona: RumDemoPersona;
	userId: string;
	userName: string;
	userEmail: string;
	stack: 'US2' | 'EU1' | null;
	/** Harness weight — higher values produce more sessions/tokens for high-spender widgets. */
	trafficWeight: number;
};

export const RUM_DEMO_IDENTITIES: Record<RumDemoPersona, RumDemoIdentity> = {
	vega: {
		persona: 'vega',
		userId: 'demo-vega-k7',
		userName: 'Vega',
		userEmail: 'demo+vega@observability-demo.local',
		stack: 'US2',
		trafficWeight: 4
	},
	orion: {
		persona: 'orion',
		userId: 'demo-orion-m3',
		userName: 'Orion',
		userEmail: 'demo+orion@observability-demo.local',
		stack: 'EU1',
		trafficWeight: 4
	},
	nova: {
		persona: 'nova',
		userId: 'demo-nova-p2',
		userName: 'Nova',
		userEmail: 'demo+nova@observability-demo.local',
		stack: 'US2',
		trafficWeight: 3
	},
	atlas: {
		persona: 'atlas',
		userId: 'demo-atlas-r9',
		userName: 'Atlas',
		userEmail: 'demo+atlas@observability-demo.local',
		stack: 'US2',
		trafficWeight: 3
	},
	lyra: {
		persona: 'lyra',
		userId: 'demo-lyra-s4',
		userName: 'Lyra',
		userEmail: 'demo+lyra@observability-demo.local',
		stack: 'EU1',
		trafficWeight: 2
	},
	cipher: {
		persona: 'cipher',
		userId: 'demo-cipher-t1',
		userName: 'Cipher',
		userEmail: 'demo+cipher@observability-demo.local',
		stack: 'EU1',
		trafficWeight: 2
	},
	pulse: {
		persona: 'pulse',
		userId: 'demo-pulse-w8',
		userName: 'Pulse',
		userEmail: 'demo+pulse@observability-demo.local',
		stack: 'US2',
		trafficWeight: 1
	},
	guest: {
		persona: 'guest',
		userId: 'demo-guest-n7',
		userName: 'Guest',
		userEmail: 'demo+guest@observability-demo.local',
		stack: null,
		trafficWeight: 1
	}
};

/** Stable pool for harness rotation (keep in sync with tests/rum-user-context.mjs). */
export const RUM_DEMO_USER_POOL: RumDemoIdentity[] = Object.values(RUM_DEMO_IDENTITIES);

/** Map deployment hints to a persona without exposing customer names. */
export function resolveRumDemoPersona(hints: {
	persona?: string;
	team?: string;
	stack?: string;
}): RumDemoPersona {
	const persona = hints.persona?.trim().toLowerCase();
	if (persona && persona in RUM_DEMO_IDENTITIES) {
		return persona as RumDemoPersona;
	}
	const team = hints.team?.trim().toLowerCase();
	if (team === 'team-a' || team === 'vega' || team === 'a') return 'vega';
	if (team === 'team-b' || team === 'orion' || team === 'b') return 'orion';
	const stack = hints.stack?.trim().toUpperCase();
	if (stack === 'EU1') return 'orion';
	if (stack === 'US2') return 'vega';
	return 'guest';
}

export function rumIdentityForPersona(persona: RumDemoPersona): RumDemoIdentity {
	return RUM_DEMO_IDENTITIES[persona];
}

/** Weighted pick for synthetic traffic (higher weight → more high-spender dashboard signal). */
export function pickWeightedDemoUser(seed = ''): RumDemoIdentity {
	const pool = RUM_DEMO_USER_POOL;
	let total = 0;
	for (const user of pool) total += user.trafficWeight;
	let roll = hashSeed(seed) % total;
	for (const user of pool) {
		roll -= user.trafficWeight;
		if (roll < 0) return user;
	}
	return pool[pool.length - 1];
}

function hashSeed(seed: string): number {
	let h = 2166136261;
	for (let i = 0; i < seed.length; i++) {
		h ^= seed.charCodeAt(i);
		h = Math.imul(h, 16777619);
	}
	return Math.abs(h);
}
