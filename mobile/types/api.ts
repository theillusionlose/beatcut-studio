export type AspectRatio = '16:9' | '9:16';
export type SpeedMode = 'auto_fit' | 'speed_ramp' | 'trim_only';
export type TransitionType = 'cut' | 'flash' | 'crossfade';
export type SceneStatus = 'empty' | 'uploaded' | 'lipsyncing' | 'ready' | 'error';
export type ProjectStatus =
  | 'draft'
  | 'analyzing'
  | 'script_ready'
  | 'rendering'
  | 'completed'
  | 'failed';

export interface CharacterBible {
  description: string;
  has_mask: boolean;
  mask_description?: string | null;
  visual_style: string;
  use_reference_images?: boolean;
  reference_image_count?: number;
}

export interface AlignedLyricLine {
  text: string;
  start_sec: number;
  end_sec: number;
}

export interface SceneWindow {
  index: number;
  start_sec: number;
  end_sec: number;
  target_duration_sec: number;
  lyrics_segment: string;
}

export interface AudioAnalysis {
  duration_sec: number;
  bpm: number;
  beat_timestamps: number[];
  downbeat_timestamps: number[];
  energy_peaks: number[];
  aligned_lyrics: AlignedLyricLine[];
  vocals_path?: string | null;
  scene_windows: SceneWindow[];
}

export interface Scene {
  id: string;
  project_id: string;
  index: number;
  start_sec: number;
  end_sec: number;
  target_duration_sec: number;
  lyrics_segment: string;
  scene_description: string;
  video_prompt: string;
  lip_sync_enabled: boolean;
  speed_mode: SpeedMode;
  transition_in: TransitionType;
  raw_clip_url?: string | null;
  raw_clip_duration_sec?: number | null;
  lipsynced_clip_url?: string | null;
  lipsync_cache_hash?: string | null;
  status: SceneStatus;
}

export interface ProjectSummary {
  id: string;
  title: string;
  music_style: string;
  aspect_ratio: AspectRatio;
  target_clip_duration: number;
  status: ProjectStatus;
  scene_count: number;
  created_at: string;
}

export interface Project {
  id: string;
  title: string;
  music_style: string;
  aspect_ratio: AspectRatio;
  target_clip_duration: number;
  lyrics_raw: string;
  character_bible: CharacterBible;
  reference_image_urls?: string[];
  audio_url?: string | null;
  vocals_url?: string | null;
  status: ProjectStatus;
  audio_analysis?: AudioAnalysis | null;
  final_video_url?: string | null;
  created_at: string;
  scenes: Scene[];
}

export interface CreateProjectPayload {
  title: string;
  music_style: string;
  aspect_ratio: AspectRatio;
  target_clip_duration: number;
  lyrics_raw: string;
  character_bible: CharacterBible;
}

export interface UploadUrlResponse {
  upload_url: string;
  object_key: string;
  expires_in: number;
}

export interface JobCreatedResponse {
  job_id: string;
  status: string;
}

export interface JobStatus {
  id: string;
  project_id: string;
  job_type: 'analyze' | 'render' | string;
  status: 'queued' | 'running' | 'completed' | 'failed';
  progress: number;
  current_step: string;
  error?: string | null;
  result?: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface RenderEstimate {
  total_scenes: number;
  lipsync_enabled_scenes: number;
  lipsync_cached_scenes: number;
  lipsync_to_process: number;
  provider_name: string;
  estimated_cost_usd: number;
  estimated_seconds: number;
}

export interface VideoProbeInfo {
  duration_sec: number;
  width: number;
  height: number;
  fps: number;
  has_audio: boolean;
}

export interface ConfirmUploadResponse {
  scene: Scene;
  probe: VideoProbeInfo;
}
