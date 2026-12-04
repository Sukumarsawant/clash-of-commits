import type { ClashAssetKind } from '../data/clashAssets';

export type HudSection = 'overview' | 'strategy';
export type ScanState = 'idle' | 'analyzing' | 'ready';

export type EntityCategory = 'town_hall' | 'defense' | 'resource' | 'cc' | 'trap_zone';
export type PriorityLevel = 'high' | 'medium' | 'low';

export interface DetectedBuilding {
  id: string;
  label: string;
  category: EntityCategory;
  x_pct: number;
  y_pct: number;
  priority: PriorityLevel;
  note: string;
}

export interface TargetPriority {
  id: string;
  order: number;
  title: string;
  x_pct: number;
  y_pct: number;
  threat: PriorityLevel;
  deployment: string;
  reason: string;
}

export interface AttackStep {
  id: string;
  phase: string;
  instruction: string;
  timing: string;
  kind?: ClashAssetKind;
  unit?: string;
  count?: number;
}

export interface TimerItem {
  id: string;
  name: string;
  detail: string;
  remaining: string;
  active: boolean;
}

export interface ArmyUnit {
  name: string;
  count: string;
  role: 'tank' | 'funnel' | 'core' | 'spell' | 'hero' | 'siege';
}

export interface UnitBadge {
  name: string;
  count: string;
  kind: ClashAssetKind;
  level?: number;
  imageUrl?: string;
}

export interface StarChances {
  oneStar: number;
  twoStar: number;
  threeStar: number;
}

export interface TacticalScenario {
  id: string;
  label: string;
  gameStatus: 'War Scout' | 'Multiplayer Raid' | 'Home Village';
  playerTag?: string;
  entrySide?: string;
  townHallEstimate: number;
  thConfidence: string;
  baseArchetype: string;
  recommendedStrategy: string;
  winEstimate: string;
  starChances: StarChances;
  summary: string;
  resources: {
    gold: string;
    elixir: string;
    darkElixir: string;
    managementTip: string;
  };
  clanWar: {
    status: string;
    matchup: string;
    ccStatus: string;
    timeLeft: string;
  };
  timers: {
    buildersBusy: string;
    labTimer: string;
    items: TimerItem[];
  };
  availableTroops: string[];
  armyComposition: ArmyUnit[];
  recommendedUnits: {
    troops: UnitBadge[];
    spells: UnitBadge[];
    heroes: UnitBadge[];
    siege: UnitBadge[];
  };
  deploymentNotes: string[];
  detectedBuildings: DetectedBuilding[];
  targetPriorities: TargetPriority[];
  attackSteps: AttackStep[];
}
