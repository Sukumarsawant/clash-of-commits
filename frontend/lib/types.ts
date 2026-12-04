export type Pt = { x: number; y: number };

export type AgentEvent = {
  agent: string;
  type: string;
  content: string;
  rejected: boolean;
  round: number;
  tokens: number;
  data?: Record<string, unknown> | null;
  ts: number;
};

export type Defense = { type: string; level: number | null; x: number; y: number; confidence: number };

export type Calibration = {
  image_w: number;
  image_h: number;
  origin_x: number;
  origin_y: number;
  tile_w: number;
  tile_h: number;
};

export type Layout = {
  name: string;
  town_hall: number;
  defenses: Defense[];
  source: string;
  image: string | null;
  calibration: Calibration | null;
};

export type Threat = {
  type: string;
  x: number;
  y: number;
  targets: string;
  range_min: number;
  range_max: number;
  dps: number;
};

export type Analysis = {
  town_hall: number;
  air_share: number;
  counts: Record<string, number>;
  sides: Record<string, { air: number; ground: number }>;
  weakest_side: { air: string; ground: string };
  key_threats: Threat[];
  core: Pt;
  cc: Pt | null;
  cc_central: boolean;
  air_grid: number[][];
  ground_grid: number[][];
  unknown_types: string[];
};

export type SpellDrop = { spell: string; x: number; y: number; t: number; why: string };
export type Phase = { t: number; text: string };

export type Scenario = {
  id: string;
  name: string;
  style: string;
  path: string;
  army: Record<string, number>;
  spells: Record<string, number>;
  heroes: string[];
  siege: string | null;
  housing: number;
  spell_housing: number;
  capacity_troops: number;
  capacity_spells: number;
  entry_side: string;
  entry_point: Pt;
  funnel: Pt[];
  spell_drops: SpellDrop[];
  phases: Phase[];
  availability: number;
  p1: number;
  p2: number;
  p3: number;
  reasons: string[];
  missing: string[];
  warnings: string[];
  notes: string;
};

export type RunResult = {
  run_id: number | null;
  approved: boolean;
  rounds: number;
  briefing: string;
  layout: Layout;
  analysis: Analysis;
  scenarios: Scenario[];
  tokens: number;
  framing?: { ok: boolean; warnings: string[]; zoom_fill: number | null } | null;
};

export type Inputs = { bases: string[]; layouts: string[]; profiles: string[]; armies: string[] };
export type Status = { gemini: boolean; gemini_model: string; coc_api: boolean; paused: boolean; run_token_budget: number };
