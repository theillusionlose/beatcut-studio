import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'expo-router';
import { useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { Colors, Radius } from '@/constants/theme';
import { api } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { ProjectStatus, ProjectSummary } from '@/types/api';

const STATUS_LABELS: Record<ProjectStatus, { text: string; color: string; bg: string }> = {
  draft: { text: 'დრაფტი', color: Colors.textMuted, bg: Colors.surfaceElevated },
  analyzing: { text: 'ანალიზი...', color: Colors.warning, bg: Colors.warningSoft },
  script_ready: { text: 'სცენარი მზადაა', color: Colors.primary, bg: Colors.primarySoft },
  rendering: { text: 'რენდერი...', color: Colors.warning, bg: Colors.warningSoft },
  completed: { text: 'დასრულებულია', color: Colors.accent, bg: Colors.accentSoft },
  failed: { text: 'შეცდომა', color: Colors.danger, bg: Colors.dangerSoft },
};

export default function ProjectsListScreen() {
  const router = useRouter();
  const apiBaseUrl = useStudioStore((s) => s.apiBaseUrl);
  const setApiBaseUrl = useStudioStore((s) => s.setApiBaseUrl);

  const [showServerConfig, setShowServerConfig] = useState(false);
  const [urlDraft, setUrlDraft] = useState(apiBaseUrl);

  const {
    data: projects = [],
    isLoading,
    isRefetching,
    error,
    refetch,
  } = useQuery({
    queryKey: ['projects', apiBaseUrl],
    queryFn: api.listProjects,
  });

  const handleSaveServerUrl = () => {
    setApiBaseUrl(urlDraft);
    setShowServerConfig(false);
    setTimeout(() => refetch(), 50);
  };

  const renderItem = ({ item }: { item: ProjectSummary }) => {
    const badge = STATUS_LABELS[item.status] ?? STATUS_LABELS.draft;
    return (
      <Pressable
        style={styles.card}
        onPress={() =>
          router.push({
            pathname: '/project/[id]',
            params: { id: item.id },
          })
        }
      >
        <View style={styles.cardTop}>
          <Text style={styles.cardTitle} numberOfLines={1}>
            {item.title}
          </Text>
          <View style={[styles.badge, { backgroundColor: badge.bg }]}>
            <Text style={[styles.badgeText, { color: badge.color }]}>{badge.text}</Text>
          </View>
        </View>
        <Text style={styles.cardMeta}>
          {item.music_style} • {item.aspect_ratio} • {item.scene_count} სცენა
        </Text>
      </Pressable>
    );
  };

  return (
    <View style={styles.container}>
      {/* Top Hero & Server Toggle */}
      <View style={styles.topBar}>
        <View style={styles.heroTextCol}>
          <Text style={styles.heading}>ჩემი კლიპები</Text>
          <Text style={styles.subtitle}>AI ვიდეო კლიპები ზუსტად მუსიკის რიტმზე</Text>
        </View>
        <Pressable
          style={styles.iconBtn}
          onPress={() => {
            setUrlDraft(apiBaseUrl);
            setShowServerConfig((v) => !v);
          }}
        >
          <Ionicons name="server-outline" size={20} color={Colors.text} />
        </Pressable>
      </View>

      {showServerConfig ? (
        <View style={styles.serverBox}>
          <Text style={styles.serverLabel}>Backend API URL (Android: LAN IP ან 10.0.2.2)</Text>
          <View style={styles.serverRow}>
            <TextInput
              style={styles.serverInput}
              value={urlDraft}
              onChangeText={setUrlDraft}
              autoCapitalize="none"
              autoCorrect={false}
              placeholder="http://10.0.2.2:8000"
              placeholderTextColor={Colors.textSubtle}
            />
            <Pressable style={styles.saveBtn} onPress={handleSaveServerUrl}>
              <Text style={styles.saveBtnText}>შენახვა</Text>
            </Pressable>
          </View>
        </View>
      ) : null}

      {isLoading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={Colors.primary} />
        </View>
      ) : error ? (
        <View style={styles.center}>
          <Ionicons name="cloud-offline-outline" size={42} color={Colors.danger} />
          <Text style={styles.errorTitle}>სერვერთან კავშირი ვერ დამყარდა</Text>
          <Text style={styles.errorSub}>
            {apiBaseUrl} — შეამოწმე FastAPI სერვერი ან შეცვალე მისამართი ზემოთ.
          </Text>
          <Pressable style={styles.retryBtn} onPress={() => refetch()}>
            <Text style={styles.retryText}>ხელახლა ცდა</Text>
          </Pressable>
        </View>
      ) : (
        <FlatList
          data={projects}
          keyExtractor={(item) => item.id}
          renderItem={renderItem}
          contentContainerStyle={styles.listContent}
          refreshControl={
            <RefreshControl
              refreshing={isRefetching}
              onRefresh={() => {
                void refetch();
              }}
              tintColor={Colors.primary}
            />
          }
          ListEmptyComponent={
            <View style={styles.emptyBox}>
              <Ionicons name="musical-notes-outline" size={46} color={Colors.primary} />
              <Text style={styles.emptyTitle}>პროექტები ჯერ არ გაქვს</Text>
              <Text style={styles.emptySub}>
                ატვირთე ტრეკი, მიუთითე ტექსტი და შექმენი ბითზე დასმული მუსიკალური კლიპი.
              </Text>
            </View>
          }
        />
      )}

      <Pressable style={styles.fab} onPress={() => router.push('/create')}>
        <Ionicons name="add" size={22} color={Colors.text} />
        <Text style={styles.fabText}>ახალი კლიპი</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: Colors.bg,
  },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 18,
    paddingTop: 14,
    paddingBottom: 10,
  },
  heroTextCol: {
    flex: 1,
  },
  heading: {
    color: Colors.text,
    fontSize: 24,
    fontWeight: '800',
  },
  subtitle: {
    color: Colors.textMuted,
    fontSize: 13,
    marginTop: 2,
  },
  iconBtn: {
    width: 40,
    height: 40,
    borderRadius: Radius.md,
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  serverBox: {
    marginHorizontal: 18,
    marginBottom: 12,
    padding: 12,
    backgroundColor: Colors.surface,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
    gap: 8,
  },
  serverLabel: {
    color: Colors.textMuted,
    fontSize: 12,
  },
  serverRow: {
    flexDirection: 'row',
    gap: 8,
  },
  serverInput: {
    flex: 1,
    backgroundColor: Colors.bg,
    borderRadius: Radius.sm,
    borderWidth: 1,
    borderColor: Colors.border,
    color: Colors.text,
    paddingHorizontal: 10,
    paddingVertical: 8,
    fontSize: 13,
  },
  saveBtn: {
    backgroundColor: Colors.primary,
    borderRadius: Radius.sm,
    paddingHorizontal: 14,
    justifyContent: 'center',
  },
  saveBtnText: {
    color: Colors.text,
    fontWeight: '700',
    fontSize: 13,
  },
  listContent: {
    paddingHorizontal: 18,
    paddingTop: 8,
    paddingBottom: 100,
  },
  card: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.lg,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 16,
    marginBottom: 12,
    gap: 8,
  },
  cardTop: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  cardTitle: {
    color: Colors.text,
    fontSize: 16,
    fontWeight: '700',
    flex: 1,
  },
  badge: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: Radius.full,
  },
  badgeText: {
    fontSize: 11,
    fontWeight: '700',
  },
  cardMeta: {
    color: Colors.textMuted,
    fontSize: 13,
  },
  center: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 28,
    gap: 10,
  },
  errorTitle: {
    color: Colors.text,
    fontSize: 16,
    fontWeight: '700',
  },
  errorSub: {
    color: Colors.textMuted,
    fontSize: 13,
    textAlign: 'center',
  },
  retryBtn: {
    marginTop: 6,
    backgroundColor: Colors.surfaceElevated,
    paddingHorizontal: 18,
    paddingVertical: 10,
    borderRadius: Radius.md,
  },
  retryText: {
    color: Colors.text,
    fontWeight: '600',
  },
  emptyBox: {
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 64,
    paddingHorizontal: 24,
    gap: 10,
  },
  emptyTitle: {
    color: Colors.text,
    fontSize: 17,
    fontWeight: '700',
  },
  emptySub: {
    color: Colors.textMuted,
    fontSize: 13,
    textAlign: 'center',
    lineHeight: 20,
  },
  fab: {
    position: 'absolute',
    right: 18,
    left: 18,
    bottom: 24,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.primary,
    paddingVertical: 15,
    borderRadius: Radius.lg,
    elevation: 6,
  },
  fabText: {
    color: Colors.text,
    fontSize: 16,
    fontWeight: '800',
  },
});
