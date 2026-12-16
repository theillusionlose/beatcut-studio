import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { RenderConfirmModal } from '@/components/RenderConfirmModal';
import { SceneCard } from '@/components/SceneCard';
import { Colors, Radius } from '@/constants/theme';
import { api, uploadFileToPresignedUrl } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { RenderEstimate, Scene, SpeedMode } from '@/types/api';

export default function ProjectStudioScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();

  const uploadProgressByScene = useStudioStore((s) => s.uploadProgressByScene);
  const setSceneUploadProgress = useStudioStore((s) => s.setSceneUploadProgress);
  const setActiveJob = useStudioStore((s) => s.setActiveJob);

  const [busySceneId, setBusySceneId] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [estimate, setEstimate] = useState<RenderEstimate | null>(null);
  const [startingRender, setStartingRender] = useState(false);

  const {
    data: project,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: ['project', id],
    queryFn: () => api.getProject(id),
    enabled: Boolean(id),
  });

  const handleToggleLipSync = async (scene: Scene, nextValue: boolean) => {
    setBusySceneId(scene.id);
    try {
      await api.updateScene(scene.id, { lip_sync_enabled: nextValue });
      await queryClient.invalidateQueries({ queryKey: ['project', id] });

      Alert.alert(
        'პრომპტის განახლება',
        nextValue
          ? 'ლიფსინგი ჩაირთო. გინდა ამ სცენის ვიდეო პრომპტი ავტომატურად განახლდეს close-up კადრისთვის?'
          : 'ლიფსინგი გამოირთო. გინდა პრომპტი განახლდეს ნიღბიანი/რიტმული მოძრაობისთვის?',
        [
          { text: 'არა', style: 'cancel' },
          {
            text: 'განახლება',
            onPress: async () => {
              setBusySceneId(scene.id);
              try {
                await api.regenerateScenePrompt(scene.id, nextValue);
                await queryClient.invalidateQueries({ queryKey: ['project', id] });
              } catch (err) {
                Alert.alert('შეცდომა', err instanceof Error ? err.message : 'ვერ განახლდა');
              } finally {
                setBusySceneId(null);
              }
            },
          },
        ],
      );
    } catch (err) {
      Alert.alert('შეცდომა', err instanceof Error ? err.message : 'ვერ შეიცვალა');
    } finally {
      setBusySceneId(null);
    }
  };

  const handleChangeSpeedMode = async (scene: Scene, mode: SpeedMode) => {
    setBusySceneId(scene.id);
    try {
      await api.updateScene(scene.id, { speed_mode: mode });
      await queryClient.invalidateQueries({ queryKey: ['project', id] });
    } catch (err) {
      Alert.alert('შეცდომა', err instanceof Error ? err.message : 'რეჟიმი ვერ შეიცვალა');
    } finally {
      setBusySceneId(null);
    }
  };

  const handleUploadClip = async (
    scene: Scene,
    fileUri: string,
    filename: string,
    mimeType: string,
  ) => {
    setSceneUploadProgress(scene.id, 0.02);
    try {
      const { upload_url } = await api.getClipUploadUrl(scene.id, filename, mimeType);
      await uploadFileToPresignedUrl(upload_url, fileUri, mimeType, (frac) =>
        setSceneUploadProgress(scene.id, frac),
      );
      await api.confirmClipUpload(scene.id);
      await queryClient.invalidateQueries({ queryKey: ['project', id] });
    } catch (err) {
      Alert.alert('ატვირთვის შეცდომა', err instanceof Error ? err.message : 'კლიპი ვერ აიტვირთა');
    } finally {
      setSceneUploadProgress(scene.id, null);
    }
  };

  const handleOpenRenderModal = async () => {
    if (!project) return;
    setConfirmOpen(true);
    setEstimate(null);
    try {
      const est = await api.getRenderEstimate(project.id);
      setEstimate(est);
    } catch (err) {
      setConfirmOpen(false);
      Alert.alert('შეცდომა', err instanceof Error ? err.message : 'შეფასება ვერ ჩაიტვირთა');
    }
  };

  const handleConfirmRender = async () => {
    if (!project) return;
    setStartingRender(true);
    try {
      const { job_id } = await api.triggerRender(project.id);
      setActiveJob(project.id, job_id);
      setConfirmOpen(false);
      router.push({
        pathname: '/render/[id]',
        params: { id: project.id, jobId: job_id },
      });
    } catch (err) {
      Alert.alert('რენდერის შეცდომა', err instanceof Error ? err.message : 'ვერ დაიწყო');
    } finally {
      setStartingRender(false);
    }
  };

  if (isLoading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator size="large" color={Colors.primary} />
      </View>
    );
  }

  if (error || !project) {
    return (
      <View style={styles.center}>
        <Text style={styles.errorText}>პროექტი ვერ ჩაიტვირთა</Text>
        <Pressable style={styles.retryBtn} onPress={() => refetch()}>
          <Text style={styles.retryText}>ხელახლა ცდა</Text>
        </Pressable>
      </View>
    );
  }

  const uploadedCount = project.scenes.filter((s) => Boolean(s.raw_clip_url)).length;
  const lipsyncCount = project.scenes.filter((s) => s.lip_sync_enabled).length;
  const allUploaded = project.scenes.length > 0 && uploadedCount === project.scenes.length;

  return (
    <View style={styles.container}>
      {/* Summary Header */}
      <View style={styles.summaryBar}>
        <View style={styles.summaryCol}>
          <Text style={styles.projectTitle} numberOfLines={1}>
            {project.title}
          </Text>
          <Text style={styles.projectMeta}>
            {project.audio_analysis ? `${Math.round(project.audio_analysis.bpm)} BPM • ` : ''}
            {uploadedCount}/{project.scenes.length} კლიპი • ლიფსინგი: {lipsyncCount}
          </Text>
        </View>
        {project.final_video_url ? (
          <Pressable
            style={styles.watchBtn}
            onPress={() =>
              router.push({ pathname: '/render/[id]', params: { id: project.id } })
            }
          >
            <Ionicons name="play" size={14} color={Colors.bg} />
            <Text style={styles.watchBtnText}>ვიდეო</Text>
          </Pressable>
        ) : null}
      </View>

      <FlatList
        data={project.scenes}
        keyExtractor={(s) => s.id}
        contentContainerStyle={styles.listContent}
        renderItem={({ item }) => (
          <SceneCard
            scene={item}
            uploadProgress={uploadProgressByScene[item.id]}
            busy={busySceneId === item.id}
            onToggleLipSync={handleToggleLipSync}
            onChangeSpeedMode={handleChangeSpeedMode}
            onUploadClip={handleUploadClip}
          />
        )}
      />

      {/* Sticky Bottom Render Button */}
      <View style={styles.footer}>
        <Pressable
          style={[styles.renderBtn, !allUploaded && styles.renderBtnDisabled]}
          disabled={!allUploaded}
          onPress={handleOpenRenderModal}
        >
          <Ionicons name="sparkles" size={18} color={Colors.text} />
          <Text style={styles.renderBtnText}>
            {allUploaded
              ? 'ბითზე აწყობა და რენდერი'
              : `ატვირთე ყველა კლიპი (${uploadedCount}/${project.scenes.length})`}
          </Text>
        </Pressable>
      </View>

      <RenderConfirmModal
        visible={confirmOpen}
        estimate={estimate}
        submitting={startingRender}
        onCancel={() => setConfirmOpen(false)}
        onConfirm={handleConfirmRender}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: Colors.bg,
  },
  center: {
    flex: 1,
    backgroundColor: Colors.bg,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 12,
  },
  errorText: {
    color: Colors.danger,
    fontSize: 15,
    fontWeight: '600',
  },
  retryBtn: {
    backgroundColor: Colors.surfaceElevated,
    paddingHorizontal: 18,
    paddingVertical: 10,
    borderRadius: Radius.md,
  },
  retryText: {
    color: Colors.text,
    fontWeight: '600',
  },
  summaryBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: Colors.surface,
    borderBottomWidth: 1,
    borderColor: Colors.border,
    gap: 10,
  },
  summaryCol: {
    flex: 1,
  },
  projectTitle: {
    color: Colors.text,
    fontSize: 17,
    fontWeight: '800',
  },
  projectMeta: {
    color: Colors.textMuted,
    fontSize: 12,
    marginTop: 2,
  },
  watchBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: Colors.accent,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: Radius.full,
  },
  watchBtnText: {
    color: Colors.bg,
    fontSize: 12,
    fontWeight: '800',
  },
  listContent: {
    padding: 16,
    paddingBottom: 100,
  },
  footer: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    padding: 16,
    backgroundColor: Colors.bg,
    borderTopWidth: 1,
    borderColor: Colors.border,
  },
  renderBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.primary,
    paddingVertical: 15,
    borderRadius: Radius.lg,
  },
  renderBtnDisabled: {
    backgroundColor: Colors.surfaceElevated,
    opacity: 0.7,
  },
  renderBtnText: {
    color: Colors.text,
    fontSize: 15,
    fontWeight: '800',
  },
});
