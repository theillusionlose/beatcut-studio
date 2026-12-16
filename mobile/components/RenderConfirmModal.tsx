import { Ionicons } from '@expo/vector-icons';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';

import { Colors, Radius } from '@/constants/theme';
import type { RenderEstimate } from '@/types/api';

interface RenderConfirmModalProps {
  visible: boolean;
  estimate: RenderEstimate | null;
  submitting?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function RenderConfirmModal({
  visible,
  estimate,
  submitting = false,
  onCancel,
  onConfirm,
}: RenderConfirmModalProps) {
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onCancel}>
      <View style={styles.backdrop}>
        <View style={styles.sheet}>
          <View style={styles.header}>
            <Ionicons name="film-outline" size={22} color={Colors.primary} />
            <Text style={styles.title}>რენდერის შეჯამება</Text>
          </View>

          {estimate ? (
            <View style={styles.rows}>
              <Row label="სულ სცენა" value={String(estimate.total_scenes)} />
              <Row
                label="ლიფსინგი ჩართულია"
                value={`${estimate.lipsync_enabled_scenes} სცენაზე`}
              />
              <Row
                label="ქეშიდან (0 ხარჯი)"
                value={`${estimate.lipsync_cached_scenes} სცენა`}
                highlight
              />
              <Row
                label="ახალი ლიფსინგი"
                value={`${estimate.lipsync_to_process} სცენა`}
              />
              <Row
                label="სავარაუდო დრო"
                value={`~${Math.max(1, Math.ceil(estimate.estimated_seconds / 60))} წთ (${estimate.estimated_seconds}წმ)`}
              />
              <Row
                label="სავარაუდო ხარჯი"
                value={`$${estimate.estimated_cost_usd.toFixed(2)} (${estimate.provider_name})`}
                highlight
              />
            </View>
          ) : (
            <Text style={styles.loadingText}>ითვლება შეფასება...</Text>
          )}

          <View style={styles.actions}>
            <Pressable style={styles.cancelBtn} onPress={onCancel} disabled={submitting}>
              <Text style={styles.cancelText}>გაუქმება</Text>
            </Pressable>
            <Pressable
              style={[styles.confirmBtn, (!estimate || submitting) && styles.disabled]}
              onPress={onConfirm}
              disabled={!estimate || submitting}
            >
              <Text style={styles.confirmText}>
                {submitting ? 'იწყება...' : 'რენდერის დაწყება'}
              </Text>
            </Pressable>
          </View>
        </View>
      </View>
    </Modal>
  );
}

function Row({
  label,
  value,
  highlight = false,
}: {
  label: string;
  value: string;
  highlight?: boolean;
}) {
  return (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={[styles.rowValue, highlight && { color: Colors.accent }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.72)',
    justifyContent: 'center',
    padding: 20,
  },
  sheet: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.lg,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 20,
    gap: 16,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  title: {
    color: Colors.text,
    fontSize: 18,
    fontWeight: '700',
  },
  rows: {
    gap: 10,
    backgroundColor: Colors.bg,
    borderRadius: Radius.md,
    padding: 14,
  },
  row: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  rowLabel: {
    color: Colors.textMuted,
    fontSize: 13,
  },
  rowValue: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '700',
  },
  loadingText: {
    color: Colors.textMuted,
    textAlign: 'center',
    paddingVertical: 16,
  },
  actions: {
    flexDirection: 'row',
    gap: 10,
  },
  cancelBtn: {
    flex: 1,
    paddingVertical: 12,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
    alignItems: 'center',
  },
  cancelText: {
    color: Colors.textMuted,
    fontWeight: '600',
  },
  confirmBtn: {
    flex: 1.4,
    paddingVertical: 12,
    borderRadius: Radius.md,
    backgroundColor: Colors.primary,
    alignItems: 'center',
  },
  confirmText: {
    color: Colors.text,
    fontWeight: '700',
  },
  disabled: {
    opacity: 0.5,
  },
});
