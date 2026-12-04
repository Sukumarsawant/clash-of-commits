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

export interface TacticalScenario {
  id: string;
  label: string;
  gameStatus: 'War Scout' | 'Multiplayer Raid' | 'Home Village';
  townHallEstimate: number;
  thConfidence: string;
  baseArchetype: string;
  recommendedStrategy: string;
  winEstimate: string;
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
  deploymentNotes: string[];
  detectedBuildings: DetectedBuilding[];
  targetPriorities: TargetPriority[];
  attackSteps: AttackStep[];
}
