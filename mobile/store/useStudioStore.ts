import { Platform } from 'react-native';
import { create } from 'zustand';

function defaultApiUrl(): string {
  const envUrl = process.env.EXPO_PUBLIC_API_URL;
  if (envUrl && envUrl.trim().length > 0) {
    return envUrl.replace(/\/+$/, '');
  }
  // Android emulator maps host localhost to 10.0.2.2
  if (Platform.OS === 'android') {
    return 'http://10.0.2.2:8000';
  }
  return 'http://localhost:8000';
}

interface StudioState {
  apiBaseUrl: string;
  activeJobByProject: Record<string, string>;
  uploadProgressByScene: Record<string, number>;
  setApiBaseUrl: (url: string) => void;
  setActiveJob: (projectId: string, jobId: string) => void;
  setSceneUploadProgress: (sceneId: string, progress: number | null) => void;
}

export const useStudioStore = create<StudioState>((set) => ({
  apiBaseUrl: defaultApiUrl(),
  activeJobByProject: {},
  uploadProgressByScene: {},
  setApiBaseUrl: (url) => set({ apiBaseUrl: url.trim().replace(/\/+$/, '') }),
  setActiveJob: (projectId, jobId) =>
    set((state) => ({
      activeJobByProject: { ...state.activeJobByProject, [projectId]: jobId },
    })),
  setSceneUploadProgress: (sceneId, progress) =>
    set((state) => {
      const next = { ...state.uploadProgressByScene };
      if (progress === null) {
        delete next[sceneId];
      } else {
        next[sceneId] = progress;
      }
      return { uploadProgressByScene: next };
    }),
}));
