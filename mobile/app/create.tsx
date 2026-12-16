import { Ionicons } from '@expo/vector-icons';
import { useQueryClient } from '@tanstack/react-query';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { useRouter } from 'expo-router';
import { type ComponentRef, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Image,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';

import { Colors, Radius } from '@/constants/theme';
import { api, uploadFileToPresignedUrl } from '@/services/api';
import type { AspectRatio } from '@/types/api';

const STYLE_PRESETS = [
  'Dark Synthwave',
  'Georgian Trap',
  'Cinematic Rock',
  'Cyberpunk Phonk',
  'Dreamy Lo-Fi',
];

interface PickedFile {
  uri: string;
  name: string;
  mimeType: string;
}

export default function CreateProjectScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const scrollRef = useRef<ComponentRef<typeof ScrollView>>(null);

  const [title, setTitle] = useState('');
  const [musicStyle, setMusicStyle] = useState('Dark Synthwave');
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('9:16');
  const [lyricsRaw, setLyricsRaw] = useState('');
  const [charDescription, setCharDescription] = useState(
    'enigmatic urban vocalist in dark tailored streetwear',
  );
  const [visualStyle, setVisualStyle] = useState(
    'anamorphic 35mm night cinematography, neon rain reflections',
  );
  const [hasMask, setHasMask] = useState(true);
  const [maskDescription, setMaskDescription] = useState('chrome cyberpunk mask');
  const [useReferenceImages, setUseReferenceImages] = useState(false);
  const [referenceImages, setReferenceImages] = useState<PickedFile[]>([]);
  const [audioFile, setAudioFile] = useState<PickedFile | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [stageLabel, setStageLabel] = useState('');
  const [uploadPct, setUploadPct] = useState(0);

  const scrollInputIntoView = (yOffset: number) => {
    setTimeout(() => {
      scrollRef.current?.scrollTo({ y: Math.max(0, yOffset), animated: true });
    }, 180);
  };

  const handlePickAudio = async () => {
    const result = await DocumentPicker.getDocumentAsync({
      type: ['audio/*'],
      copyToCacheDirectory: true,
    });
    if (result.canceled || !result.assets?.[0]) {
      return;
    }
    const asset = result.assets[0];
    setAudioFile({
      uri: asset.uri,
      name: asset.name || 'track.mp3',
      mimeType: asset.mimeType || 'audio/mpeg',
    });
    if (!title.trim()) {
      setTitle(asset.name.replace(/\.[^/.]+$/, ''));
    }
  };

  const handlePickReferenceImages = async () => {
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permission.granted) {
      Alert.alert('ნებართვა საჭიროა', 'სურათების ასარჩევად ჩართე გალერეის წვდომა.');
      return;
    }

    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'],
      allowsMultipleSelection: true,
      selectionLimit: 5,
      quality: 0.9,
    });
    if (result.canceled || !result.assets?.length) {
      return;
    }

    const picked: PickedFile[] = result.assets.map((asset, idx) => ({
      uri: asset.uri,
      name: asset.fileName || `character_ref_${idx + 1}.jpg`,
      mimeType: asset.mimeType || 'image/jpeg',
    }));

    setReferenceImages((prev) => {
      const merged = [...prev, ...picked];
      return merged.slice(0, 5);
    });
  };

  const handleRemoveReferenceImage = (uri: string) => {
    setReferenceImages((prev) => prev.filter((item) => item.uri !== uri));
  };

  const handleSubmit = async () => {
    if (!title.trim()) {
      Alert.alert('სათაური საჭიროა', 'შეიყვანე პროექტის სახელი.');
      return;
    }
    if (!audioFile) {
      Alert.alert('აუდიო საჭიროა', 'აირჩიე MP3, WAV ან M4A ტრეკი.');
      return;
    }
    if (useReferenceImages && referenceImages.length === 0) {
      Alert.alert(
        'რეფერენს სურათი არჩეული არ არის',
        'ატვირთე პერსონაჟის მინიმუმ 1 სურათი ან გამორთე „რეფერენს სურათების“ ჩამრთველი.',
      );
      return;
    }

    setSubmitting(true);
    try {
      setStageLabel('პროექტის შექმნა...');
      const project = await api.createProject({
        title: title.trim(),
        music_style: musicStyle.trim() || 'Cinematic',
        aspect_ratio: aspectRatio,
        target_clip_duration: 8.0,
        lyrics_raw: lyricsRaw,
        character_bible: {
          description: charDescription.trim() || 'expressive music artist',
          has_mask: hasMask,
          mask_description: hasMask ? maskDescription.trim() || 'performance mask' : null,
          visual_style: visualStyle.trim() || 'cinematic 35mm film',
          use_reference_images: useReferenceImages,
          reference_image_count: useReferenceImages ? referenceImages.length : 0,
        },
      });

      setStageLabel('აუდიოს ატვირთვა...');
      const { upload_url } = await api.getAudioUploadUrl(
        project.id,
        audioFile.name,
        audioFile.mimeType,
      );
      await uploadFileToPresignedUrl(
        upload_url,
        audioFile.uri,
        audioFile.mimeType,
        (fraction) => setUploadPct(Math.round(fraction * 100)),
      );

      if (useReferenceImages && referenceImages.length > 0) {
        setUploadPct(0);
        for (let i = 0; i < referenceImages.length; i += 1) {
          const img = referenceImages[i];
          setStageLabel(`რეფერენს სურათის ატვირთვა (${i + 1}/${referenceImages.length})...`);
          const { upload_url: refUrl } = await api.getReferenceImageUploadUrl(
            project.id,
            img.name,
            img.mimeType,
          );
          await uploadFileToPresignedUrl(refUrl, img.uri, img.mimeType);
        }
      }

      setStageLabel('აუდიოს ანალიზი (ბითები და ლირიკა)...');
      const { job_id } = await api.triggerAnalyze(project.id, true);

      for (let attempt = 0; attempt < 90; attempt += 1) {
        const job = await api.getJob(job_id);
        setStageLabel(`${job.current_step} (${job.progress}%)`);
        if (job.status === 'completed') {
          break;
        }
        if (job.status === 'failed') {
          throw new Error(job.error || 'Audio analysis failed');
        }
        await new Promise((r) => setTimeout(r, 1200));
      }

      setStageLabel('AI სცენარის გენერაცია (~8წმ სცენები)...');
      await api.generateScript(project.id);

      await queryClient.invalidateQueries({ queryKey: ['projects'] });
      router.replace({
        pathname: '/project/[id]',
        params: { id: project.id },
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'უცნობი შეცდომა';
      Alert.alert('ვერ შეიქმნა', message);
    } finally {
      setSubmitting(false);
      setStageLabel('');
      setUploadPct(0);
    }
  };

  return (
    <KeyboardAvoidingView
      style={styles.flex}
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      keyboardVerticalOffset={Platform.OS === 'ios' ? 96 : 84}
    >
      <ScrollView
        ref={scrollRef}
        style={styles.container}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
      >
        {/* Audio Picker */}
        <Text style={styles.label}>1. სიმღერის აუდიო (MP3 / WAV / M4A)</Text>
        <Pressable style={styles.pickerBox} onPress={handlePickAudio} disabled={submitting}>
          <Ionicons
            name={audioFile ? 'musical-note' : 'cloud-upload-outline'}
            size={24}
            color={audioFile ? Colors.accent : Colors.primary}
          />
          <View style={styles.pickerTextCol}>
            <Text style={styles.pickerTitle} numberOfLines={1}>
              {audioFile ? audioFile.name : 'აირჩიე აუდიო ფაილი'}
            </Text>
            <Text style={styles.pickerSub}>
              {audioFile ? 'შესაცვლელად დააჭირე ხელახლა' : 'მაქს. 10 წუთი • პირდაპირი ატვირთვა'}
            </Text>
          </View>
        </Pressable>

        {/* Title */}
        <Text style={styles.label}>2. პროექტის სახელი</Text>
        <TextInput
          style={styles.input}
          value={title}
          onChangeText={setTitle}
          onFocus={() => scrollInputIntoView(90)}
          placeholder="მაგ: Midnight Chrome"
          placeholderTextColor={Colors.textSubtle}
        />

        {/* Aspect Ratio */}
        <Text style={styles.label}>3. ფორმატი (Aspect Ratio)</Text>
        <View style={styles.row}>
          {(['9:16', '16:9'] as AspectRatio[]).map((ratio) => {
            const active = aspectRatio === ratio;
            return (
              <Pressable
                key={ratio}
                style={[styles.ratioCard, active && styles.ratioCardActive]}
                onPress={() => setAspectRatio(ratio)}
              >
                <Ionicons
                  name={ratio === '9:16' ? 'phone-portrait-outline' : 'tv-outline'}
                  size={20}
                  color={active ? Colors.text : Colors.textMuted}
                />
                <Text style={[styles.ratioTitle, active && { color: Colors.text }]}>{ratio}</Text>
                <Text style={styles.ratioSub}>
                  {ratio === '9:16' ? 'Reels / TikTok / Shorts' : 'YouTube / Widescreen'}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {/* Music Style */}
        <Text style={styles.label}>4. მუსიკის ჟანრი / სტილი</Text>
        <View style={styles.chipsRow}>
          {STYLE_PRESETS.map((preset) => {
            const active = musicStyle === preset;
            return (
              <Pressable
                key={preset}
                style={[styles.chip, active && styles.chipActive]}
                onPress={() => setMusicStyle(preset)}
              >
                <Text style={[styles.chipText, active && { color: Colors.text }]}>{preset}</Text>
              </Pressable>
            );
          })}
        </View>
        <TextInput
          style={styles.input}
          value={musicStyle}
          onChangeText={setMusicStyle}
          onFocus={() => scrollInputIntoView(340)}
          placeholder="ან ჩაწერე საკუთარი ჟანრი..."
          placeholderTextColor={Colors.textSubtle}
        />

        {/* Character Reference Images Toggle & Picker */}
        <Text style={styles.label}>5. პერსონაჟის რეფერენს სურათები</Text>
        <View style={styles.switchCard}>
          <View style={styles.switchCol}>
            <Text style={styles.switchTitle}>რეფერენს სურათების ატვირთვა</Text>
            <Text style={styles.switchSub}>
              ჩართე, თუ ამ სურათებს ვიდეო გენერატორსაც აუტვირთავ — პრომპტები Reference-to-Video-ზე მოირგება
            </Text>
          </View>
          <Switch
            value={useReferenceImages}
            onValueChange={setUseReferenceImages}
            trackColor={{ false: Colors.border, true: Colors.primary }}
            thumbColor={Colors.text}
          />
        </View>

        {useReferenceImages ? (
          <View style={styles.refContainer}>
            <Pressable
              style={styles.refPickerBtn}
              onPress={handlePickReferenceImages}
              disabled={submitting}
            >
              <Ionicons name="images-outline" size={20} color={Colors.primary} />
              <Text style={styles.refPickerText}>
                {referenceImages.length > 0
                  ? `სურათების დამატება (${referenceImages.length}/5)`
                  : 'აირჩიე პერსონაჟის სურათები გალერეიდან (მაქს. 5)'}
              </Text>
            </Pressable>

            {referenceImages.length > 0 ? (
              <ScrollView
                horizontal
                showsHorizontalScrollIndicator={false}
                contentContainerStyle={styles.thumbRow}
              >
                {referenceImages.map((img) => (
                  <View key={img.uri} style={styles.thumbWrap}>
                    <Image source={{ uri: img.uri }} style={styles.thumbImg} />
                    <Pressable
                      style={styles.thumbRemove}
                      onPress={() => handleRemoveReferenceImage(img.uri)}
                    >
                      <Ionicons name="close" size={14} color={Colors.text} />
                    </Pressable>
                  </View>
                ))}
              </ScrollView>
            ) : null}
          </View>
        ) : null}

        {/* Character & Mask Settings */}
        <Text style={styles.label}>6. პერსონაჟი და ნიღაბი (Character Bible)</Text>
        <View style={styles.switchCard}>
          <View style={styles.switchCol}>
            <Text style={styles.switchTitle}>პერსონაჟს უკეთია ნიღაბი</Text>
            <Text style={styles.switchSub}>
              ავტომატურად თიშავს ლიფსინგს და პრომპტში წერს ბუნებრივ რიტმულ მოძრაობას
            </Text>
          </View>
          <Switch
            value={hasMask}
            onValueChange={setHasMask}
            trackColor={{ false: Colors.border, true: Colors.primary }}
            thumbColor={Colors.text}
          />
        </View>

        {hasMask ? (
          <TextInput
            style={styles.input}
            value={maskDescription}
            onChangeText={setMaskDescription}
            onFocus={() => scrollInputIntoView(600)}
            placeholder="ნიღბის აღწერა (მაგ: chrome cyberpunk mask)"
            placeholderTextColor={Colors.textSubtle}
          />
        ) : null}

        <TextInput
          style={styles.input}
          value={charDescription}
          onChangeText={setCharDescription}
          onFocus={() => scrollInputIntoView(660)}
          placeholder="პერსონაჟის აღწერა და ჩაცმულობა"
          placeholderTextColor={Colors.textSubtle}
        />

        <TextInput
          style={styles.input}
          value={visualStyle}
          onChangeText={setVisualStyle}
          onFocus={() => scrollInputIntoView(720)}
          placeholder="ვიზუალური სტილი (მაგ: anamorphic 35mm night cinematography)"
          placeholderTextColor={Colors.textSubtle}
        />

        {/* Lyrics */}
        <Text style={styles.label}>7. სიმღერის ტექსტი (Lyrics)</Text>
        <TextInput
          style={[styles.input, styles.multiline]}
          value={lyricsRaw}
          onChangeText={setLyricsRaw}
          onFocus={() => scrollInputIntoView(840)}
          multiline
          numberOfLines={6}
          textAlignVertical="top"
          placeholder={'[Verse 1]\nჩასვი სიმღერის ტექსტი სტროფებით...'}
          placeholderTextColor={Colors.textSubtle}
        />

        {/* Submit */}
        <Pressable
          style={[styles.submitBtn, submitting && styles.submitDisabled]}
          onPress={handleSubmit}
          disabled={submitting}
        >
          {submitting ? (
            <View style={styles.submittingRow}>
              <ActivityIndicator size="small" color={Colors.text} />
              <Text style={styles.submitText}>
                {stageLabel}
                {uploadPct > 0 && uploadPct < 100 ? ` ${uploadPct}%` : ''}
              </Text>
            </View>
          ) : (
            <Text style={styles.submitText}>ანალიზი და სცენარის შექმნა</Text>
          )}
        </Pressable>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
    backgroundColor: Colors.bg,
  },
  container: {
    flex: 1,
    backgroundColor: Colors.bg,
  },
  content: {
    padding: 18,
    paddingBottom: 140,
    gap: 10,
  },
  label: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '700',
    marginTop: 8,
  },
  pickerBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: Colors.surface,
    borderRadius: Radius.lg,
    borderWidth: 1,
    borderColor: Colors.border,
    borderStyle: 'dashed',
    padding: 16,
  },
  pickerTextCol: {
    flex: 1,
  },
  pickerTitle: {
    color: Colors.text,
    fontSize: 15,
    fontWeight: '700',
  },
  pickerSub: {
    color: Colors.textMuted,
    fontSize: 12,
    marginTop: 2,
  },
  input: {
    backgroundColor: Colors.surface,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
    color: Colors.text,
    paddingHorizontal: 14,
    paddingVertical: 12,
    fontSize: 14,
  },
  multiline: {
    minHeight: 120,
  },
  row: {
    flexDirection: 'row',
    gap: 10,
  },
  ratioCard: {
    flex: 1,
    backgroundColor: Colors.surface,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 14,
    alignItems: 'center',
    gap: 4,
  },
  ratioCardActive: {
    borderColor: Colors.primary,
    backgroundColor: Colors.primarySoft,
  },
  ratioTitle: {
    color: Colors.textMuted,
    fontSize: 16,
    fontWeight: '800',
  },
  ratioSub: {
    color: Colors.textMuted,
    fontSize: 11,
  },
  chipsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  chip: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: Radius.full,
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.border,
  },
  chipActive: {
    borderColor: Colors.primary,
    backgroundColor: Colors.primarySoft,
  },
  chipText: {
    color: Colors.textMuted,
    fontSize: 12,
    fontWeight: '600',
  },
  switchCard: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: Colors.surface,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 14,
    gap: 10,
  },
  switchCol: {
    flex: 1,
  },
  switchTitle: {
    color: Colors.text,
    fontSize: 14,
    fontWeight: '700',
  },
  switchSub: {
    color: Colors.textMuted,
    fontSize: 12,
    marginTop: 2,
  },
  refContainer: {
    gap: 10,
  },
  refPickerBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.surface,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.primary,
    borderStyle: 'dashed',
    paddingVertical: 13,
    paddingHorizontal: 14,
  },
  refPickerText: {
    color: Colors.text,
    fontSize: 13,
    fontWeight: '600',
  },
  thumbRow: {
    gap: 10,
    paddingVertical: 4,
  },
  thumbWrap: {
    position: 'relative',
  },
  thumbImg: {
    width: 76,
    height: 76,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.border,
  },
  thumbRemove: {
    position: 'absolute',
    top: -6,
    right: -6,
    width: 22,
    height: 22,
    borderRadius: Radius.full,
    backgroundColor: Colors.danger,
    alignItems: 'center',
    justifyContent: 'center',
  },
  submitBtn: {
    marginTop: 14,
    backgroundColor: Colors.primary,
    paddingVertical: 16,
    borderRadius: Radius.lg,
    alignItems: 'center',
  },
  submitDisabled: {
    opacity: 0.75,
  },
  submittingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  submitText: {
    color: Colors.text,
    fontSize: 15,
    fontWeight: '800',
  },
});
