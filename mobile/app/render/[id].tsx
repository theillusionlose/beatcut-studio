import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { File, Paths } from 'expo-file-system';
import * as MediaLibrary from 'expo-media-library';
import * as Sharing from 'expo-sharing';
import { useLocalSearchParams } from 'expo-router';
import { useVideoPlayer, VideoView } from 'expo-video';
import { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { Colors, Radius } from '@/constants/theme';
import { api } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export default function RenderExportScreen() {
  const { id, jobId: paramJobId } = useLocalSearchParams<{ id: string; jobId?: string }>();
  const storedJobId = useStudioStore((s) => (id ? s.activeJobByProject[id] : undefined));
  const activeJobId = paramJobId || storedJobId;
  const queryClient = useQueryClient();

  const [exporting, setExporting] = useState<'save' | 'share' | null>(null);

  const { data: job } = useQuery({
    queryKey: ['job', activeJobId],
    queryFn: () => api.getJob(activeJobId!),
    enabled: Boolean(activeJobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'completed' || status === 'failed' ? false : 1500;
    },
  });

  const { data: project, refetch: refetchProject } = useQuery({
    queryKey: ['project', id],
    queryFn: () => api.getProject(id),
    enabled: Boolean(id),
  });

  useEffect(() => {
    if (job?.status === 'completed') {
      refetchProject();
      queryClient.invalidateQueries({ queryKey: ['projects'] });
    }
  }, [job?.status, queryClient, refetchProject]);

  const finalVideoUrl = project?.final_video_url ?? null;

  const player = useVideoPlayer(finalVideoUrl, (p) => {
    p.loop = true;
  });

  const downloadFinalMp4 = async (url: string): Promise<string> => {
    const target = new File(Paths.cache, `beatcut_${id}_${Date.now()}.mp4`);
    const downloaded = await File.downloadFileAsync(url, target);
    return downloaded.uri;
  };

  const handleSaveToGallery = async () => {
    if (!finalVideoUrl) return;
    setExporting('save');
    try {
      const perm = await MediaLibrary.requestPermissionsAsync();
      if (!perm.granted) {
        Alert.alert('ნებართვა საჭიროა', 'გალერეაში შესანახად მიეცი მედიის ნებართვა.');
        return;
      }
      const localUri = await downloadFinalMp4(finalVideoUrl);
      await MediaLibrary.saveToLibraryAsync(localUri);
      Alert.alert('შენახულია!', 'მუსიკალური კლიპი შენახულია ტელეფონის გალერეაში.');
    } catch (err) {
      Alert.alert('შეცდომა', err instanceof Error ? err.message : 'ვერ შეინახა');
    } finally {
      setExporting(null);
    }
  };

  const handleShare = async () => {
    if (!finalVideoUrl) return;
    setExporting('share');
    try {
      const available = await Sharing.isAvailableAsync();
      if (!available) {
        Alert.alert('გაზიარება მიუწვდომელია', 'ამ მოწყობილობაზე Sharing არ არის მხარდაჭერილი.');
        return;
      }
      const localUri = await downloadFinalMp4(finalVideoUrl);
      await Sharing.shareAsync(localUri, {
        mimeType: 'video/mp4',
        dialogTitle: 'კლიპის გაზიარება',
      });
    } catch (err) {
      Alert.alert('შეცდომა', err instanceof Error ? err.message : 'ვერ გაზიარდა');
    } finally {
      setExporting(null);
    }
  };

  const isRendering = job && (job.status === 'queued' || job.status === 'running');
  const progress = job?.progress ?? (finalVideoUrl ? 100 : 0);

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      {/* Live Progress Card */}
      <View style={styles.progressCard}>
        <View style={styles.progressHeader}>
          <Text style={styles.progressTitle}>
            {job?.status === 'failed'
              ? 'რენდერი შეწყდა'
              : isRendering
                ? 'მიმდინარეობს რენდერი...'
                : 'მზადაა!'}
          </Text>
          <Text style={styles.progressPct}>{progress}%</Text>
        </View>

        <View style={styles.track}>
          <View
            style={[
              styles.fill,
              {
                width: `${progress}%`,
                backgroundColor: job?.status === 'failed' ? Colors.danger : Colors.accent,
              },
            ]}
          />
        </View>

        <Text style={styles.stepText}>
          {job?.error || job?.current_step || (finalVideoUrl ? 'კლიპი წარმატებით დარენდერდა' : 'იტვირთება სტატუსი...')}
        </Text>
      </View>

      {/* Built-in Expo Video Player */}
      {finalVideoUrl ? (
        <View style={styles.playerCard}>
          <VideoView
            style={[
              styles.video,
              project?.aspect_ratio === '9:16' ? styles.videoVertical : styles.videoHorizontal,
            ]}
            player={player}
            nativeControls
            contentFit="contain"
          />

          <View style={styles.actionsRow}>
            <Pressable
              style={[styles.primaryBtn, exporting !== null && styles.disabled]}
              onPress={handleSaveToGallery}
              disabled={exporting !== null}
            >
              {exporting === 'save' ? (
                <ActivityIndicator size="small" color={Colors.text} />
              ) : (
                <Ionicons name="download-outline" size={18} color={Colors.text} />
              )}
              <Text style={styles.primaryBtnText}>გალერეაში შენახვა</Text>
            </Pressable>

            <Pressable
              style={[styles.secondaryBtn, exporting !== null && styles.disabled]}
              onPress={handleShare}
              disabled={exporting !== null}
            >
              {exporting === 'share' ? (
                <ActivityIndicator size="small" color={Colors.text} />
              ) : (
                <Ionicons name="share-social-outline" size={18} color={Colors.text} />
              )}
              <Text style={styles.secondaryBtnText}>გაზიარება</Text>
            </Pressable>
          </View>
        </View>
      ) : (
        <View style={styles.waitingBox}>
          <ActivityIndicator size="large" color={Colors.primary} />
          <Text style={styles.waitingText}>
            სერვერი აწყობს კლიპს ბითზე — გვერდი ავტომატურად განახლდება.
          </Text>
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: Colors.bg,
  },
  content: {
    padding: 18,
    gap: 16,
    paddingBottom: 48,
  },
  progressCard: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.lg,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 16,
    gap: 10,
  },
  progressHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  progressTitle: {
    color: Colors.text,
    fontSize: 16,
    fontWeight: '800',
  },
  progressPct: {
    color: Colors.accent,
    fontSize: 16,
    fontWeight: '800',
  },
  track: {
    height: 8,
    backgroundColor: Colors.border,
    borderRadius: Radius.full,
    overflow: 'hidden',
  },
  fill: {
    height: '100%',
    borderRadius: Radius.full,
  },
  stepText: {
    color: Colors.textMuted,
    fontSize: 13,
  },
  playerCard: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.lg,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 14,
    gap: 14,
  },
  video: {
    width: '100%',
    borderRadius: Radius.md,
    backgroundColor: '#000',
  },
  videoHorizontal: {
    aspectRatio: 16 / 9,
  },
  videoVertical: {
    aspectRatio: 9 / 16,
    maxHeight: 500,
  },
  actionsRow: {
    flexDirection: 'row',
    gap: 10,
  },
  primaryBtn: {
    flex: 1.3,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.primary,
    paddingVertical: 14,
    borderRadius: Radius.md,
  },
  primaryBtnText: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '800',
  },
  secondaryBtn: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.surfaceElevated,
    borderWidth: 1,
    borderColor: Colors.border,
    paddingVertical: 14,
    borderRadius: Radius.md,
  },
  secondaryBtnText: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '700',
  },
  disabled: {
    opacity: 0.6,
  },
  waitingBox: {
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 64,
    gap: 14,
  },
  waitingText: {
    color: Colors.textMuted,
    fontSize: 13,
    textAlign: 'center',
    maxWidth: 280,
    lineHeight: 20,
  },
});
