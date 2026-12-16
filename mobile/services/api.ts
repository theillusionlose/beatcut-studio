import { useStudioStore } from '@/store/useStudioStore';
import type {
  ConfirmUploadResponse,
  CreateProjectPayload,
  JobCreatedResponse,
  JobStatus,
  Project,
  ProjectSummary,
  RenderEstimate,
  Scene,
  SpeedMode,
  TransitionType,
  UploadUrlResponse,
} from '@/types/api';

function apiUrl(path: string): string {
  const base = useStudioStore.getState().apiBaseUrl;
  return `${base}/api/v1${path}`;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return (await res.json()) as T;
}

export const api = {
  listProjects: () => requestJson<ProjectSummary[]>('/projects'),

  getProject: (projectId: string) => requestJson<Project>(`/projects/${projectId}`),

  createProject: (payload: CreateProjectPayload) =>
    requestJson<Project>('/projects', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getAudioUploadUrl: (projectId: string, filename: string, contentType: string) =>
    requestJson<UploadUrlResponse>(`/projects/${projectId}/audio-upload-url`, {
      method: 'POST',
      body: JSON.stringify({ filename, content_type: contentType }),
    }),

  getReferenceImageUploadUrl: (projectId: string, filename: string, contentType: string) =>
    requestJson<UploadUrlResponse>(`/projects/${projectId}/reference-image-upload-url`, {
      method: 'POST',
      body: JSON.stringify({ filename, content_type: contentType }),
    }),

  triggerAnalyze: (projectId: string, skipDemucs = false) =>
    requestJson<JobCreatedResponse>(`/projects/${projectId}/analyze`, {
      method: 'POST',
      body: JSON.stringify({ skip_demucs: skipDemucs }),
    }),

  generateScript: (projectId: string, provider?: 'gemini' | 'mock') =>
    requestJson<Project>(`/projects/${projectId}/generate-script`, {
      method: 'POST',
      body: JSON.stringify(provider ? { provider } : {}),
    }),

  updateScene: (
    sceneId: string,
    patch: Partial<{
      lip_sync_enabled: boolean;
      speed_mode: SpeedMode;
      video_prompt: string;
      scene_description: string;
      transition_in: TransitionType;
    }>,
  ) =>
    requestJson<Scene>(`/scenes/${sceneId}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  regenerateScenePrompt: (
    sceneId: string,
    lipSyncEnabled: boolean,
    provider?: 'gemini' | 'mock',
  ) =>
    requestJson<Scene>(`/scenes/${sceneId}/regenerate-prompt`, {
      method: 'POST',
      body: JSON.stringify({
        lip_sync_enabled: lipSyncEnabled,
        ...(provider ? { provider } : {}),
      }),
    }),

  getClipUploadUrl: (sceneId: string, filename: string, contentType: string) =>
    requestJson<UploadUrlResponse>(`/scenes/${sceneId}/clip-upload-url`, {
      method: 'POST',
      body: JSON.stringify({ filename, content_type: contentType }),
    }),

  confirmClipUpload: (sceneId: string) =>
    requestJson<ConfirmUploadResponse>(`/scenes/${sceneId}/confirm-upload`, {
      method: 'POST',
    }),

  getRenderEstimate: (projectId: string) =>
    requestJson<RenderEstimate>(`/projects/${projectId}/render-estimate`),

  triggerRender: (projectId: string) =>
    requestJson<JobCreatedResponse>(`/projects/${projectId}/render`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  getJob: (jobId: string) => requestJson<JobStatus>(`/jobs/${jobId}`),
};

/**
 * Upload a local mobile file URI directly to an S3/R2/MinIO presigned PUT URL
 * with live upload progress callback (0..1).
 */
export async function uploadFileToPresignedUrl(
  presignedUrl: string,
  fileUri: string,
  contentType: string,
  onProgress?: (fraction: number) => void,
): Promise<void> {
  const fileResp = await fetch(fileUri);
  const blob = await fileResp.blob();

  await new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', presignedUrl, true);
    xhr.setRequestHeader('Content-Type', contentType);

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.min(1, event.loaded / event.total));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(1);
        resolve();
      } else {
        reject(new Error(`Upload failed with HTTP ${xhr.status}`));
      }
    };

    xhr.onerror = () => reject(new Error('Network error while uploading media.'));
    xhr.send(blob);
  });
}

export function formatSec(sec: number): string {
  const mins = Math.floor(sec / 60);
  const rem = sec - mins * 60;
  return `${mins}:${rem < 10 ? '0' : ''}${rem.toFixed(1)}`;
}
