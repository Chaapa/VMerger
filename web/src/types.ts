export type Project = {
  id: string;
  cover_id?: string | null;
  camera_id?: string | null;
  video_count?: number;
  footage_us?: number;
  export_us?: number;
  last_job_status?: string;
  title: string;
  brief: string;
  created_at: string;
};
export type Clip = {
  asset_id: string;
  start: number;
  end: number;
  effect: "none" | "fade" | "warm" | "monochrome" | "night";
  focus?: "natural" | "dialogue" | "scenery" | "recording" | "music";
  chapter?: string;
  dip?: boolean;
  continuous?: boolean;
  card?: string;
  role?: "teaser" | "place" | "return" | "chapter" | "ending" | "";
  speech_warning?: boolean;
  edit?: "match" | "contrast" | "detail" | "hold" | "";
  pause_score?: boolean;
  cutaways?: {
    start: number;
    offset: number;
    seconds: number;
    asset_id?: string;
    memory?: boolean;
    bridge?: "J" | "L" | "";
  }[];
  cue?: number | null;
  music_start?: number;
};
export type Montage = {
  style:
    | "friends"
    | "highlights"
    | "cinematic"
    | "vlog"
    | "party"
    | "memories"
    | "extended";
  target_seconds: number;
  tracks: string[] | null;
  music_style?: string | null;
  model?: "2b" | "4b" | "8b" | null;
  full_review?: boolean;
  story_mode?: "classic" | "linear" | "story";
  title_style?: "atlas" | "quiet" | "off";
  cut_style?: "off" | "auto" | "pulse" | "observe" | "playful";
  use_collection?: boolean;
  outtakes?: boolean;
  review?: boolean;
  reuse_analysis?: boolean;
  mastered?: boolean;
  clean_voice?: boolean;
  stabilize?: boolean;
  full_hd: boolean;
  phone_copy: boolean;
  credits: string;
};
export type Plan = {
  script?: {
    heading: string;
    purpose: string;
    mood: string;
    cast: number;
    teaser: boolean;
  }[];
  title: string;
  summary: string;
  clips: Clip[];
  music_asset_id: string | null;
  music_gain: number;
  montage?: Montage | null;
};
export type Asset = {
  storage_object_id: string;
  metadata: {
    has_audio: boolean;
    license_confirmed: boolean;
    public_credit?: string;
  };
  id: string;
  original_name: string;
  kind: string;
  duration_us: number;
  status: string;
};
export type SavedSong = { name: string; sha256: string; credit: string };
export type MusicShelf = {
  librarySize?: number;
  genres?: string[];
  visualAI?: boolean;
  songs: SavedSong[];
  importSongs: () => Promise<string[]>;
};
export type Story = {
  id: string;
  title: string;
  description: string;
  current_version_id: string | null;
  status: string;
};
export type Version = {
  id: string;
  story_id: string;
  revision: number;
  source_message_id: string;
  change_summary: string;
  plan: Plan;
  constraints: { source?: string; protect_seconds?: number };
};
type ReviewPoint = { at: number; kind: string };
export type Render = {
  purpose: "export" | "preview";
  profile: {
    height: number;
    fps: number;
    review?: {
      frames: number;
      warnings: ReviewPoint[];
      repairs: ReviewPoint[];
      check: ReviewPoint[];
      listen?: number[];
    };
  };
  id: string;
  version_id: string;
  story_id: string;
  storage_object_id: string;
  status: string;
  duration_us: number;
};
export type Message = {
  id: string;
  context_version_id?: string | null;
  payload?: { montage?: Montage; asset_ids?: string[]; on_device?: boolean };
  story_id: string | null;
  role: string;
  request_id: string | null;
  text: string;
};
export type Job = {
  id: string;
  kind: string;
  status: string;
  progress: number;
  checkpoint: { stage?: string };
  input: {
    message_id?: string;
    version_id?: string;
    local_montage?: boolean;
    on_device?: boolean;
  };
  attempt: number;
  error: { type: string; message: string } | null;
};
export type Observation = {
  id: string;
  metric: string;
  role: string;
  source: string;
  value: number;
  numerator: number | null;
  denominator: number | null;
  created_at: string;
};
export type Call = {
  purpose: string;
  model: string;
  status: string;
  input_tokens: number | null;
  output_tokens: number | null;
  duration_ms: number | null;
  estimated_cost_microusd: number | null;
  created_at: string;
};
export type Snapshot = Project & {
  settings: { sample?: string[] };
  assets: Asset[];
  stories: Story[];
  edit_versions: Version[];
  renders: Render[];
  messages: Message[];
  jobs: Job[];
  eval_results: Observation[];
  ai_calls: Call[];
};
