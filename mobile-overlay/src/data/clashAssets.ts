export type ClashAssetKind = 'troop' | 'spell' | 'hero' | 'siege';

const SPELL_ALIASES: Record<string, string> = {
  rage: 'rage_spell',
  heal: 'healing_spell',
  healing: 'healing_spell',
  freeze: 'freeze_spell',
  poison: 'poison_spell',
  lightning: 'lightning_spell',
  zap: 'lightning_spell',
  earthquake: 'earthquake_spell',
  quake: 'earthquake_spell',
  jump: 'jump_spell',
  invisibility: 'invisibility_spell',
  invis: 'invisibility_spell',
  haste: 'haste_spell',
  clone: 'clone_spell',
  recall: 'recall_spell',
  skeleton: 'skeleton_spell',
  bat: 'bat_spell',
  overgrowth: 'overgrowth_spell',
};

const TROOP_ALIASES: Record<string, string> = {
  hog: 'hog_rider',
  hogs: 'hog_rider',
  hog_riders: 'hog_rider',
  healers: 'healer',
  miners: 'miner',
  wizards: 'wizard',
  wall_breakers: 'wall_breaker',
  wb: 'wall_breaker',
  super_wb: 'super_wall_breaker',
  swb: 'super_wall_breaker',
  baby_drag: 'baby_dragon',
  bdrag: 'baby_dragon',
  edrag: 'electro_dragon',
  coco_loon: 'balloon',
  loon: 'balloon',
  balloons: 'balloon',
  sneaky_gob: 'sneaky_goblin',
  sgob: 'sneaky_goblin',
  golems: 'golem',
  witches: 'witch',
  valkyries: 'valkyrie',
  dragons: 'dragon',
  electro_dragons: 'electro_dragon',
  yetis: 'yeti',
  bowlers: 'bowler',
  minions: 'minion',
  giants: 'giant',
  archers: 'archer',
  barbarians: 'barbarian',
  goblins: 'goblin',
  lava_hounds: 'lava_hound',
  root_riders: 'root_rider',
};

const HERO_ALIASES: Record<string, string> = {
  queen: 'archer_queen',
  aq: 'archer_queen',
  king: 'barbarian_king',
  bk: 'barbarian_king',
  warden: 'grand_warden',
  gw: 'grand_warden',
  rc: 'royal_champion',
  champ: 'royal_champion',
  mp: 'minion_prince',
};

const SIEGE_ALIASES: Record<string, string> = {
  sb: 'siege_barracks',
  ll: 'log_launcher',
  log: 'log_launcher',
};

export function stripUnitNoise(raw: string): string {
  return raw
    .replace(/\((?:lvl|level|lv)\s*\d+\)/gi, '')
    .replace(/\b(?:lvl|level|lv)\.?\s*\d+\b/gi, '')
    .replace(/^[x×]?\s*\d+\s*[x×*]?\s+/i, '')
    .replace(/\s+[x×*]\d+$/i, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/**
 * Standard ClashKing asset name cleanup rule + noise stripping:
 * lower-case, spaces/hyphens -> underscores, strip dots, question marks, \q, and apostrophes.
 */
export function cleanClashName(name: string): string {
  return stripUnitNoise(name)
    .toLowerCase()
    .replace(/-/g, '_')
    .replace(/ /g, '_')
    .replace(/\./g, '')
    .replace(/\?/g, '')
    .replace(/\\q/g, '')
    .replace(/’/g, '')
    .replace(/'/g, '')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '');
}

export function inferUnitKind(name: string, fallback: ClashAssetKind = 'troop'): ClashAssetKind {
  const slug = cleanClashName(name);
  if (
    slug in HERO_ALIASES ||
    Object.values(HERO_ALIASES).includes(slug) ||
    slug.includes('queen') ||
    slug.includes('king') ||
    slug.includes('warden') ||
    slug.includes('champion')
  ) {
    return 'hero';
  }
  if (
    slug in SIEGE_ALIASES ||
    Object.values(SIEGE_ALIASES).includes(slug) ||
    slug.includes('barracks') ||
    slug.includes('launcher') ||
    slug.includes('wrecker') ||
    slug.includes('blimp') ||
    slug.includes('slammer') ||
    slug.includes('flinger') ||
    slug.includes('drill')
  ) {
    return 'siege';
  }
  if (slug in SPELL_ALIASES || slug.endsWith('_spell')) {
    return 'spell';
  }
  return fallback;
}

export function getClashAssetUrl(name: string, kind?: ClashAssetKind): string {
  const cleaned = cleanClashName(name);
  const resolvedKind = kind ?? inferUnitKind(name);
  if (resolvedKind === 'spell') {
    const spellSlug =
      SPELL_ALIASES[cleaned] ??
      (cleaned.endsWith('_spell') ? cleaned : `${cleaned}_spell`);
    return `https://assets.clashk.ing/spells/${spellSlug}.webp`;
  }
  if (resolvedKind === 'hero') {
    const heroSlug = HERO_ALIASES[cleaned] ?? cleaned;
    return `https://assets.clashk.ing/heroes/${heroSlug}/icon.webp`;
  }
  if (resolvedKind === 'siege') {
    const siegeSlug = SIEGE_ALIASES[cleaned] ?? cleaned;
    return `https://assets.clashk.ing/troops/${siegeSlug}/icon.webp`;
  }
  let troopSlug = TROOP_ALIASES[cleaned] ?? cleaned;
  if (!(cleaned in TROOP_ALIASES) && troopSlug.endsWith('s') && !troopSlug.endsWith('ss')) {
    const singular = troopSlug.slice(0, -1);
    if (Object.values(TROOP_ALIASES).includes(singular)) troopSlug = singular;
  }
  return `https://assets.clashk.ing/troops/${troopSlug}/icon.webp`;
}

export interface ParsedUnitEntry {
  name: string;
  count: string;
  kind: ClashAssetKind;
  imageUrl: string;
}

/**
 * Split noisy backend unit text such as "38x Hog Rider, 9x Wizard" or "Rage / Heal"
 * into clean individual unit items with ClashKing asset URLs.
 */
export function splitNoisyUnits(
  raw: string,
  fallbackKind: ClashAssetKind = 'troop',
  defaultCount = 'x1',
): ParsedUnitEntry[] {
  if (!raw || !raw.trim()) return [];
  const parts = raw
    .split(/[,+/;|\n]+/)
    .map((p) => p.trim())
    .filter(Boolean);

  return parts
    .map((part) => {
      let count = defaultCount;
      let text = part;
      const lead = part.match(/^(\d+)\s*[x×*]?\s+(.+)$/i);
      const leadX = part.match(/^[x×]\s*(\d+)\s+(.+)$/i);
      if (lead) {
        count = `x${lead[1]}`;
        text = lead[2].trim();
      } else if (leadX) {
        count = `x${leadX[1]}`;
        text = leadX[2].trim();
      }
      const name = stripUnitNoise(text);
      if (!name) return null;
      const kind = inferUnitKind(name, fallbackKind);
      return {
        name,
        count,
        kind,
        imageUrl: getClashAssetUrl(name, kind),
      };
    })
    .filter((item): item is ParsedUnitEntry => item !== null);
}
