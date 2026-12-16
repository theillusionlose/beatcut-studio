import { Ionicons } from '@expo/vector-icons';
import * as Clipboard from 'expo-clipboard';
import * as ImagePicker from 'expo-image-picker';
import { useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Pressable,
  StyleSheet,
  Switch,
  Text,
  View,
} from 'react-native';

import { Colors, Radius } from '@/constants/theme';
import { formatSec } from '@/services/api';
import type { Scene, SpeedMode } from '@/types/api';

interface SceneCardProps {
  scene: Scene;
  uploadProgress?: number;
  busy?: boolean;
  onToggleLipSync: (scene: Scene, nextValue: boolean) => void;
  onChangeSpeedMode: (scene: Scene, mode: SpeedMode) => void;
  onUploadClip: (scene: Scene, fileUri: string, filename: string, mimeType: string) => void;
}

const SPEED_OPTIONS: Array<{ value: SpeedMode; label: string }> = [
  { value: 'auto_fit', label: 'Auto Beat-Fit' },
  { value: 'speed_ramp', label: 'Speed Ramp' },
  { value: 'trim_only', label: 'Trim Only' },
];

const STATUS_META: Record<
  Scene['status'],
  { label: string; color: string; bg: string }
> = {
  empty: { label: 'კლიპი არ არის', color: Colors.textMuted, bg: Colors.surfaceElevated },
  uploaded: { label: 'ატვირთულია', color: Colors.accent, bg: Colors.accentSoft },
  lipsyncing: { label: 'ლიფსინგი...', color: Colors.warning, bg: Colors.warningSoft },
  ready: { label: 'მზადაა', color: Colors.accent, bg: Colors.accentSoft },
  error: { label: 'შეცდომა', color: Colors.danger, bg: Colors.dangerSoft },
};

export function SceneCard({
  scene,
  uploadProgress,
  busy = false,
  onToggleLipSync,
  onChangeSpeedMode,
  onUploadClip,
}: SceneCardProps) {
  const [copied, setCopied] = useState(false);
  const statusInfo = STATUS_META[scene.status] ?? STATUS_META.empty;

  const handleCopyPrompt = async () => {
    await Clipboard.setStringAsync(scene.video_prompt);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handlePickVideo = async () => {
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permission.granted) {
      Alert.alert('ნებართვა საჭიროა', 'ვიდეოს ასარჩევად ჩართე გალერეის წვდომა.');
      return;
    }

    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['videos'],
      allowsEditing: false,
      quality: 1,
    });
    if (result.canceled || !result.assets?.[0]) {
      return;
    }

    const asset = result.assets[0];
    const filename = asset.fileName || `scene_${scene.index}.mp4`;
    const mimeType = asset.mimeType || 'video/mp4';
    onUploadClip(scene, asset.uri, filename, mimeType);
  };

  const isUploading = typeof uploadProgress === 'number';

  return (
    <View style={styles.card}>
      {/* Header Row */}
      <View style={styles.headerRow}>
        <View style={styles.titleRow}>
          <View style={styles.indexBadge}>
            <Text style={styles.indexText}>#{scene.index + 1}</Text>
          </View>
          <View>
            <Text style={styles.timeText}>
              {formatSec(scene.start_sec)} – {formatSec(scene.end_sec)}
            </Text>
            <Text style={styles.durationSub}>
              სამიზნე: {scene.target_duration_sec.toFixed(2)}წმ
              {scene.raw_clip_duration_sec
                ? ` • ატვირთული: ${scene.raw_clip_duration_sec.toFixed(2)}წმ`
                : ''}
            </Text>
          </View>
        </View>

        <View style={[styles.statusBadge, { backgroundColor: statusInfo.bg }]}>
          <Text style={[styles.statusText, { color: statusInfo.color }]}>
            {statusInfo.label}
          </Text>
        </View>
      </View>

      {/* Lyrics & Description */}
      {scene.lyrics_segment ? (
        <View style={styles.lyricsBox}>
          <Ionicons name="musical-notes" size={14} color={Colors.primary} />
          <Text style={styles.lyricsText}>{scene.lyrics_segment}</Text>
        </View>
      ) : null}

      <Text style={styles.descriptionText}>{scene.scene_description}</Text>

      {/* Prompt Box + 1-click Copy */}
      <View style={styles.promptBox}>
        <View style={styles.promptHeader}>
          <Text style={styles.promptLabel}>ვიდეო პრომპტი</Text>
          <Pressable style={styles.copyBtn} onPress={handleCopyPrompt}>
            <Ionicons
              name={copied ? 'checkmark-circle' : 'copy-outline'}
              size={15}
              color={copied ? Colors.accent : Colors.text}
            />
            <Text style={[styles.copyBtnText, copied && { color: Colors.accent }]}>
              {copied ? 'დაკოპირდა' : 'კოპირება'}
            </Text>
          </Pressable>
        </View>
        <Text style={styles.promptText}>{scene.video_prompt}</Text>
      </View>

      {/* Lip-Sync ON/OFF Toggle */}
      <View style={styles.toggleRow}>
        <View style={styles.toggleTextCol}>
          <Text style={styles.toggleTitle}>ლიფსინგი (Lip-Sync)</Text>
          <Text style={styles.toggleSub}>
            {scene.lip_sync_enabled
              ? 'ჩართულია — დამუშავდება ვოკალის სტემით'
              : 'გამორთულია — იდეალურია ნიღბიანი/B-roll კადრებისთვის'}
          </Text>
        </View>
        <Switch
          value={scene.lip_sync_enabled}
          disabled={busy}
          onValueChange={(val) => onToggleLipSync(scene, val)}
          trackColor={{ false: Colors.border, true: Colors.primary }}
          thumbColor={Colors.text}
        />
      </View>

      {/* Speed Mode Pills */}
      <View style={styles.speedSection}>
        <Text style={styles.sectionLabel}>სიჩქარის რეჟიმი</Text>
        <View style={styles.speedRow}>
          {SPEED_OPTIONS.map((opt) => {
            const active = scene.speed_mode === opt.value;
            const disabled = busy || (scene.lip_sync_enabled && opt.value === 'speed_ramp');
            return (
              <Pressable
                key={opt.value}
                disabled={disabled}
                onPress={() => onChangeSpeedMode(scene, opt.value)}
                style={[
                  styles.speedPill,
                  active && styles.speedPillActive,
                  disabled && styles.speedPillDisabled,
                ]}
              >
                <Text
                  style={[
                    styles.speedPillText,
                    active && styles.speedPillTextActive,
                  ]}
                >
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </View>

      {/* Upload Clip Action + Progress */}
      <View style={styles.uploadRow}>
        <Pressable
          style={[styles.uploadBtn, isUploading && styles.uploadBtnBusy]}
          disabled={isUploading || busy}
          onPress={handlePickVideo}
        >
          {isUploading ? (
            <ActivityIndicator size="small" color={Colors.text} />
          ) : (
            <Ionicons
              name={scene.raw_clip_url ? 'refresh' : 'cloud-upload-outline'}
              size={18}
              color={Colors.text}
            />
          )}
          <Text style={styles.uploadBtnText}>
            {isUploading
              ? `იტვირთება ${Math.round(uploadProgress * 100)}%`
              : scene.raw_clip_url
                ? 'კლიპის შეცვლა'
                : 'ვიდეოს ატვირთვა'}
          </Text>
        </Pressable>
      </View>

      {isUploading ? (
        <View style={styles.progressTrack}>
          <View
            style={[
              styles.progressFill,
              { width: `${Math.round(uploadProgress * 100)}%` },
            ]}
          />
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.lg,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 16,
    marginBottom: 14,
    gap: 12,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  indexBadge: {
    backgroundColor: Colors.primarySoft,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: Radius.sm,
  },
  indexText: {
    color: Colors.primary,
    fontWeight: '700',
    fontSize: 13,
  },
  timeText: {
    color: Colors.text,
    fontWeight: '700',
    fontSize: 15,
  },
  durationSub: {
    color: Colors.textMuted,
    fontSize: 12,
    marginTop: 2,
  },
  statusBadge: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: Radius.full,
  },
  statusText: {
    fontSize: 12,
    fontWeight: '600',
  },
  lyricsBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: Colors.primarySoft,
    padding: 10,
    borderRadius: Radius.sm,
  },
  lyricsText: {
    color: Colors.text,
    fontSize: 13,
    flex: 1,
  },
  descriptionText: {
    color: Colors.textMuted,
    fontSize: 13,
    lineHeight: 19,
  },
  promptBox: {
    backgroundColor: Colors.bg,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 12,
    gap: 8,
  },
  promptHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  promptLabel: {
    color: Colors.textSubtle,
    fontSize: 11,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  copyBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: Colors.surfaceElevated,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: Radius.sm,
  },
  copyBtnText: {
    color: Colors.text,
    fontSize: 12,
    fontWeight: '600',
  },
  promptText: {
    color: Colors.text,
    fontSize: 13,
    lineHeight: 19,
  },
  toggleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: Colors.surfaceElevated,
    padding: 12,
    borderRadius: Radius.md,
    gap: 10,
  },
  toggleTextCol: {
    flex: 1,
  },
  toggleTitle: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '600',
  },
  toggleSub: {
    color: Colors.textMuted,
    fontSize: 12,
    marginTop: 2,
  },
  speedSection: {
    gap: 6,
  },
  sectionLabel: {
    color: Colors.textMuted,
    fontSize: 12,
    fontWeight: '600',
  },
  speedRow: {
    flexDirection: 'row',
    gap: 8,
  },
  speedPill: {
    flex: 1,
    paddingVertical: 8,
    borderRadius: Radius.sm,
    borderWidth: 1,
    borderColor: Colors.border,
    backgroundColor: Colors.bg,
    alignItems: 'center',
  },
  speedPillActive: {
    borderColor: Colors.primary,
    backgroundColor: Colors.primarySoft,
  },
  speedPillDisabled: {
    opacity: 0.35,
  },
  speedPillText: {
    color: Colors.textMuted,
    fontSize: 12,
    fontWeight: '600',
  },
  speedPillTextActive: {
    color: Colors.text,
  },
  uploadRow: {
    flexDirection: 'row',
  },
  uploadBtn: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.primary,
    paddingVertical: 12,
    borderRadius: Radius.md,
  },
  uploadBtnBusy: {
    opacity: 0.75,
  },
  uploadBtnText: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '700',
  },
  progressTrack: {
    height: 6,
    backgroundColor: Colors.border,
    borderRadius: Radius.full,
    overflow: 'hidden',
  },
  progressFill: {
    height: '100%',
    backgroundColor: Colors.accent,
  },
});
