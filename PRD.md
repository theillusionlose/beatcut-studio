# PRD — AI მუსიკალური კლიპების შემქმნელი მობილური აპლიკაცია (BeatCut Studio)

> **დოკუმენტის დანიშნულება:** ეს არის სრული პროდუქტისა და ტექნიკური სპეციფიკაცია (PRD + Phased Implementation Plan), შექმნილი იმისთვის, რომ ნებისმიერმა კოდინგ აგენტმა (**Claude Code**, **Antigravity**, **Claudia** და სხვ.) ნულიდან ბოლომდე, ეტაპობრივად და უშეცდომოდ ააწყოს სრულფასოვანი აპლიკაცია.

---

## 1. პროდუქტის ხედვა და მიზანი

**BeatCut Studio** (სამუშაო სახელი) არის მობილური აპლიკაცია (iOS & Android), რომელიც მუსიკოსებსა და კრეატორებს აძლევს საშუალებას შექმნან პროფესიონალური, რიტმზე ზუსტად დასმული მუსიკალური კლიპები AI ვიდეო გენერატორებში (Veo, Kling, Runway, Sora, Seedance და სხვ.) დაგენერირებული 8-წამიანი კლიპებისგან.

### რა პრობლემას აგვარებს?
დღეს AI ვიდეო გენერატორები ქმნიან 5–8 წამიან ლამაზ კადრებს, მაგრამ სრულფასოვანი მუსიკალური კლიპის აწყობა რთულია: სცენარის დაწერა, სცენების დროის მორგება, კადრების ბითზე დასმა, ვიდეოს სიჩქარის მორგება რიტმზე და ლიფსინგის გაკეთება მხოლოდ საჭირო კადრებზე დიდ ხელით შრომას მოითხოვს.

### მთავარი უნიკალური ფუნქციები
1. **ტრეკისა და ტექსტის ინტელექტუალური ანალიზი:** ბითების (BPM, beat grid, downbeats), ენერგიის პიკების და ლირიკის ზუსტი დროის (word-level timestamps) ავტომატური დადგენა.
2. **AI სცენარისტი 8-წამიან სცენებად:** ტექსტის, მუსიკის სტილისა და პერსონაჟის აღწერის მიხედვით ქმნის სრულ სცენარს, დაყოფილს ~8-წამიან (ბითზე მორგებულ) სცენებად და მზა პრომპტებად ვიდეო გენერატორისთვის.
3. **ლიფსინგის ჩართვა/გამორთვის სისტემა თითოეულ სცენაზე (`lip_sync_enabled`):**
   - **გამორთული (`false`):** იდეალურია ნიღბიანი პერსონაჟებისთვის, B-roll კადრებისთვის და ზოგადი ხედებისთვის. **ორმაგი ეფექტი:** (ა) სცენარისტი პრომპტში ავტომატურად წერს ბუნებრივი სიმღერის სხეულის ენას (თავის რიტმული მოძრაობა, მხრები, მიკროფონთან დგომა, ხელების ჟესტიკულაცია, პირის მოძრაობის გარეშე); (ბ) რენდერისას სცენა ტოვებს ძვირადღირებულ Lip-Sync API-ს და ზოგავს ბიუჯეტსა და დროს.
   - **ჩართული (`true`):** აპლიკაცია აცალკევებს სიმღერის ვოკალს (მუსიკის გარეშე), ჭრის ზუსტად იმ სცენის აუდიო მონაკვეთს და უშვებს Lip-Sync AI-ში.
4. **ბითზე დასმა და დინამიკური აჩქარება-შენელება (Speed Ramping / Time-Stretching):** აპლიკაცია მხოლოდ კი არ ჭრის ვიდეოს, არამედ აჩქარებს ან ანელებს კლიპებს (მაგ. `0.85x – 1.25x` დიაპაზონში და ბითის პიკებზე speed-ramp-ით), რათა ვიდეოს ყველა ნიუანსი და გადასვლა მილიწამის სიზუსტით დაჯდეს მუსიკის რიტმზე.

---

## 2. სისტემური არქიტექტურა

მძიმე AI დამუშავება (ლიფსინგი, ვოკალის გამოცალკევება, აუდიო ანალიზი, სცენარის გენერაცია) ხდება **სერვერზე (Backend)**, ხოლო მობილური აპლიკაცია არის სწრაფი, მოსახერხებელი კლიენტი.

```mermaid
flowchart LR
    Mobile["მობილური აპლიკაცია\n(React Native / Expo)"] -->|REST API + WebSocket| API["Backend API\n(Python FastAPI)"]
    Mobile -->|Presigned URL\nვიდეო/აუდიო ატვირთვა| Storage["Cloud Storage\n(Cloudflare R2 / S3)"]
    API --> DB[("PostgreSQL\nპროექტები & სცენები")]
    API --> Queue["Redis + Celery\nასინქრონული დავალებები"]
    Queue --> AudioW["Audio Worker\nlibrosa + WhisperX + Demucs"]
    Queue --> LLM["LLM Provider\nGemini API (google-genai)"]
    Queue --> LipSync["Lip-Sync Worker\nOpen-Source: MuseTalk / LatentSync\n(GPU / Local — $0 API fee)"]
    Queue --> VideoW["Video Worker\nFFmpeg Speed-Ramp & Beat-Cut"]
    VideoW --> Storage
    Storage -->|მზა MP4 ჩამოტვირთვა| Mobile
```

### რეკომენდებული ტექნოლოგიური სტეკი (Tech Stack)

| ფენა | ტექნოლოგია | რატომ ეს არჩევანი? |
|---|---|---|
| **Mobile App** | React Native (Expo, TypeScript) | ერთი კოდი iOS & Android-ისთვის; საუკეთესო მხარდაჭერა AI კოდინგ აგენტებში |
| **State / Styling** | Zustand + TanStack Query + NativeWind | სუფთა მდგომარეობის მართვა და სწრაფი UI |
| **Backend API** | Python 3.11+ / FastAPI | Python აუცილებელია აუდიო ანალიზისა და AI ბიბლიოთეკებისთვის |
| **Task Queue** | Redis + Celery (ან RQ) | ვიდეოს რენდერი და ლიფსინგი ფონურად, UI-ს გაჭედვის გარეშე |
| **Database** | PostgreSQL + SQLAlchemy + Alembic | სტრუქტურირებული პროექტების, სცენების და ჯობების შენახვა |
| **Media Storage** | Cloudflare R2 (S3-compatible) | ნულოვანი egress ხარჯი ვიდეო ფაილების ჩამოტვირთვაზე |
| **Audio Analysis** | `librosa` + `WhisperX` + `Demucs` | BPM/ბითები, სიტყვების ტაიმსტემპები, ვოკალის გამოცალკევება |
| **Video Engine** | `FFmpeg` (`ffmpeg-python` / subprocess) | აჩქარება-შენელება, ბითზე გაჭრა, კოდეკის ნორმალიზაცია, მუქსინგი |
| **AI Providers** | Gemini API + Open-Source Lip-Sync (`MuseTalk` / `LatentSync`) | სცენარისთვის Gemini (Structured JSON + უფასო/იაფი tier); ლიფსინგისთვის უფასო open-source მოდელი ($0 API ხარჯი) |

---

## 3. ფუნქციონალური მოთხოვნები (Functional Requirements)

### FR-1: პროექტის შექმნა და პარამეტრები
- მომხმარებელი ტვირთავს აუდიო ფაილს (`MP3`, `WAV`, `M4A`, მაქს. 10 წუთი).
- შეჰყავს:
  - სიმღერის ტექსტი (Lyrics) — სასურველია სტროფებით (`[Verse 1]`, `[Chorus]`).
  - მუსიკის სტილი / განწყობა (მაგ: `Dark Synthwave`, `Georgian Trap`, `Cinematic Rock`).
  - პერსონაჟის პროფილი (`CharacterBible`): გარეგნობა, ტანსაცმელი, **ნიღბიანია თუ არა** (`has_mask: boolean`, `mask_description: string`), ვიზუალური სტილი (მაგ: `anamorphic 35mm night cinematography`).
  - სამიზნე კლიპის ხანგრძლივობა (ნაგულისხმევი: `8.0` წამი, დასაშვები დიაპაზონი: `5–10` წამი).
  - ასპექტის თანაფარდობა: `16:9` (YouTube) ან `9:16` (Reels/TikTok/Shorts).

### FR-2: აუდიო ანალიზი („მუსიკოსი“)
- ითვლის ზუსტ **BPM**-ს, **beat_timestamps**-ს (ყოველი ბითი წამებში) და **downbeat_timestamps**-ს (ტაქტის პირველი დარტყმები).
- ითვლის აუდიოს ენერგიის მრუდს (RMS energy curve), რათა გამოიცნოს დროპები (Drops) და კულმინაციები.
- ახდენს ტექსტის სინქრონიზაციას აუდიოსთან (**Forced Alignment** WhisperX-ით), რის შედეგადაც თითოეულ სტრიქონსა და სიტყვას აქვს `start_sec` და `end_sec`.
- აცალკევებს ვოკალს (`vocals.wav`) ინსტრუმენტალისგან **Demucs**-ით (ინახება Storage-ში ლიფსინგისთვის).

### FR-3: AI სცენარისტი და 8-წამიან სცენებად დაყოფა
- აუდიოს ბითების რუკის მიხედვით სიმღერა იყოფა სცენებად ისე, რომ თითოეული სცენა იყოს ~7–8.5 წამი და **იწყებოდეს/მთავრდებოდეს ზუსტად downbeat-ზე (ტაქტის დასაწყისზე)**.
- თითოეულ სცენაზე LLM აგენერირებს სტრუქტურირებულ JSON-ს:
  - სცენის ნომერი, ზუსტი დრო (`start_sec`, `end_sec`, `target_duration_sec`).
  - ამ მონაკვეთის ლირიკა (`lyrics_segment`).
  - სცენის აღწერა ქართულად/ინგლისურად (`scene_description`).
  - `lip_sync_enabled` (ავტომატური რეკომენდაცია: თუ `has_mask == true` ან კადრი B-roll-ია → `false`; თუ ვოკალი ისმის და უნიღბო close-up-ია → `true`).
  - **ვიდეო გენერატორის მზა პრომპტი (`video_prompt`):**
    - თუ `lip_sync_enabled == true`: წერს მკაფიო, წინიდან/ნახევრად-პროფილში განათებულ სახეს, სტაბილურ კამერას, რომ Lip-Sync AI-მ უშეცდომოდ იმუშაოს.
    - თუ `lip_sync_enabled == false` და პერსონაჟს ნიღაბი უკეთია: პრომპტში სავალდებულოდ ჩაიწერება ბუნებრივი სიმღერის ქორეოგრაფია (*"masked vocalist moving head and shoulders naturally to the rhythm, expressive hand gestures, singing posture beneath the mask, cinematic lighting, no mouth visible"*).
- მომხმარებელს შეუძლია ნებისმიერ სცენაზე შეცვალოს `lip_sync_enabled` ჩამრთველი — შეცვლისას სისტემა სთავაზობს ამ კონკრეტული სცენის პრომპტის ავტომატურ რეგენერაციას.

### FR-4: სცენების მართვა და კლიპების ატვირთვა
- მომხმარებელი ხედავს სცენების დანომრილ სიას (Timeline Cards).
- თითოეულ ბარათზე:
  - ღილაკი **„პრომპტის კოპირება“** (Copy Prompt).
  - ჩამრთველი **„ლიფსინგი: ჩართული / გამორთული“**.
  - ღილაკი **„ვიდეოს ატვირთვა“** (მობილურის გალერეიდან).
  - ატვირთული კლიპის მინი-პრევიუ და სტატუსი (`empty`, `uploaded`, `lipsync_processing`, `lipsync_ready`, `error`).
  - სიჩქარის რეჟიმის არჩევანი თითო სცენაზე: `Auto Beat-Fit` (ნაგულისხმევი), `Speed Ramp on Beats`, `Trim Only`.

### FR-5: პირობითი ლიფსინგის კონვეიერი (Conditional Lip-Sync)
- რენდერის დაწყებამდე სისტემა აჩვენებს **ხარჯის შეფასებას**: *„24 სცენიდან ლიფსინგი ჩართულია 7-ზე — სავარაუდო დრო: ~2 წთ“*.
- მხოლოდ იმ სცენებზე, სადაც `lip_sync_enabled == true` (და უკვე არ არის დაქეშილი იგივე ვიდეოსთვის):
  1. `vocals.wav`-იდან იჭრება ზუსტად `[start_sec, end_sec]` მონაკვეთი.
  2. ვიდეო და ვოკალის ნაჭერი იგზავნება `LipSyncProvider`-ში (ნაგულისხმევი უფასო Open-Source მოდელი: **MuseTalk** ან **LatentSync** ლოკალურ/სერვერის GPU-ზე; საჭიროების შემთხვევაში მარტივად ჩასანაცვლებელია სხვა პროვაიდერით).
  3. დაბრუნებული ვიდეო ინახება როგორც `lipsynced_clip_url` და იქეშება (ხელახალი რენდერისას ფული მეორედ არ იხარჯება).
- სცენები, სადაც `lip_sync_enabled == false`, პირდაპირ გადადის FR-6-ზე.

### FR-6: ბითზე დასმა და დინამიკური აჩქარება-შენელება (FFmpeg Engine)
- ყველა კლიპის ნორმალიზაცია ერთიან სტანდარტზე: `1920x1080` (ან `1080x1920`), `30fps` (ან `24fps`), `yuv420p`, `H.264`.
- **სიჩქარის მორგება (Beat-Fit Speed Scaling):**
  - თუ ატვირთული კლიპი არის `8.00s`, ხოლო სცენის ბით-ფანჯარა არის `7.42s`, ძრავა ითვლის კოეფიციენტს `speed = 8.00 / 7.42 = 1.078x` და FFmpeg-ის `setpts` ფილტრით რბილად აჩქარებს კლიპს (უსაფრთხო ლიმიტი: `0.75x – 1.35x`; თუ ლიმიტს სცდება, აკეთებს კომბინაციას: მაქსიმალური რბილი სიჩქარე + ბითზე ზუსტი trim).
  - **შენიშვნა ლიფსინგიან სცენებზე:** იმ სცენებზე, სადაც `lip_sync_enabled == true`, ლიფსინგი კეთდება უკვე საბოლოო `target_duration_sec`-ზე მორგებულ ვიდეოზე, რათა ტუჩების მოძრაობა არ აირეს!
- **დინამიკური Speed-Ramping (ოფციური რეჟიმი ნიღბიან/B-roll კადრებზე):** სცენის შიგნით მყოფ ძლიერ ბითებზე კლიპი წამიერად ჩქარდება (`1.4x`, ~0.25s) და მერე ნელდება (`0.85x`), რაც ქმნის პროფესიონალური მუსიკალური კლიპის პულსაციას, ხოლო ჯამური ხანგრძლივობა მაინც ზუსტად `target_duration_sec`-ს უდრის.
- ყველა სცენის შეერთება ზუსტად ბით-წერტილებზე (სუფთა hard-cut ბითზე ან 0.1s flash/crossfade გადასვლა).
- ორიგინალი მასტერ აუდიოს (`original_audio`) დადება (კლიპების ხმა ითიშება `-an`) და საბოლოო `final_music_video.mp4`-ის ექსპორტი.

---

## 4. მონაცემთა მოდელები (JSON / Database Schemas)

```typescript
interface Project {
  id: string; // UUID
  title: string;
  music_style: string;
  aspect_ratio: "16:9" | "9:16";
  target_clip_duration: number; // default 8.0
  lyrics_raw: string;
  character_bible: {
    description: string;
    has_mask: boolean;
    mask_description?: string;
    visual_style: string;
  };
  audio_url: string;
  vocals_url?: string;
  status: "draft" | "analyzing" | "script_ready" | "rendering" | "completed" | "failed";
  audio_analysis?: AudioAnalysis;
  final_video_url?: string;
  created_at: string;
}

interface AudioAnalysis {
  duration_sec: number;
  bpm: number;
  beat_timestamps: number[];      // [0.45, 0.92, 1.39, ...]
  downbeat_timestamps: number[];  // [0.45, 2.33, 4.21, ...]
  energy_peaks: number[];         // drop / climax timestamps
  aligned_lyrics: Array<{
    text: string;
    start_sec: number;
    end_sec: number;
  }>;
}

interface Scene {
  id: string;
  project_id: string;
  index: number;                  // 0, 1, 2...
  start_sec: number;
  end_sec: number;
  target_duration_sec: number;    // end_sec - start_sec
  lyrics_segment: string;
  scene_description: string;
  video_prompt: string;
  lip_sync_enabled: boolean;      // ON/OFF toggle
  speed_mode: "auto_fit" | "speed_ramp" | "trim_only";
  transition_in: "cut" | "flash" | "crossfade";
  raw_clip_url?: string;
  raw_clip_duration_sec?: number;
  lipsynced_clip_url?: string;
  lipsync_cache_hash?: string;    // prevents paying twice for same clip+audio
  status: "empty" | "uploaded" | "lipsyncing" | "ready" | "error";
}
```

---

## 5. REST API სპეციფიკაცია

| მეთოდი | Endpoint | აღწერა |
|---|---|---|
| `POST` | `/api/v1/projects` | ახალი პროექტის შექმნა (მეტამონაცემები + lyrics + character_bible) |
| `POST` | `/api/v1/projects/{id}/audio-upload-url` | Presigned URL აუდიოს ასატვირთად R2/S3-ში |
| `POST` | `/api/v1/projects/{id}/analyze` | უშვებს აუდიო ანალიზს (BPM, beats, WhisperX, Demucs) — აბრუნებს `job_id` |
| `POST` | `/api/v1/projects/{id}/generate-script` | აგენერირებს სცენარს და 8-წამიან სცენებს LLM-ით |
| `GET` | `/api/v1/projects/{id}` | აბრუნებს პროექტს ყველა სცენით |
| `PATCH` | `/api/v1/scenes/{scene_id}` | ცვლის `lip_sync_enabled`, `speed_mode`, `video_prompt`, `transition_in` |
| `POST` | `/api/v1/scenes/{scene_id}/regenerate-prompt` | აგენერირებს ახალ პრომპტს შეცვლილი `lip_sync_enabled` სტატუსის მიხედვით |
| `POST` | `/api/v1/scenes/{scene_id}/clip-upload-url` | Presigned URL 8-წამიანი კლიპის ასატვირთად |
| `POST` | `/api/v1/scenes/{scene_id}/confirm-upload` | ამოწმებს ატვირთულ კლიპს (`ffprobe`-ით იგებს ხანგრძლივობას და რეზოლუციას) |
| `GET` | `/api/v1/projects/{id}/render-estimate` | ითვლის ლიფსინგის სცენების რაოდენობას და სავარაუდო ხარჯს/დროს |
| `POST` | `/api/v1/projects/{id}/render` | უშვებს სრულ რენდერს (Conditional Lip-Sync + FFmpeg Beat-Sync Assembly) |
| `GET` | `/api/v1/jobs/{job_id}` | აბრუნებს პროგრესს (`0–100%`, `current_step`, `error`) |

---

## 6. რეპოზიტორიის სტრუქტურა (Monorepo)

```text
beatcut-studio/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── models/          # SQLAlchemy + Pydantic schemas
│   │   ├── api/             # FastAPI routers
│   │   ├── services/
│   │   │   ├── audio_analyzer.py    # librosa + WhisperX + Demucs
│   │   │   ├── script_generator.py  # LLM adapter & prompt templates
│   │   │   ├── lipsync_service.py   # SyncLabs / Kling / Mock adapter
│   │   │   ├── video_assembler.py   # FFmpeg beat-fit & speed-ramp engine
│   │   │   └── storage.py           # S3 / R2 presigned URLs
│   │   └── workers/         # Celery async tasks
│   ├── tests/               # Unit + integration tests (with mock AI)
│   ├── cli.py               # CLI tool for testing Phases 1–4 locally
│   ├── Dockerfile
│   └── pyproject.toml
├── mobile/
│   ├── app/                 # Expo Router screens
│   │   ├── index.tsx        # Projects list
│   │   ├── create.tsx       # Upload audio + lyrics + mask settings
│   │   ├── project/[id].tsx # Scene timeline, Lip-Sync toggles, clip uploads
│   │   └── render/[id].tsx  # Progress tracker & final video player
│   ├── components/
│   ├── services/api.ts
│   ├── store/
│   └── package.json
├── docker-compose.yml       # PostgreSQL + Redis + MinIO (local S3)
└── README.md
```

---

## 7. შექმნის სრული გეგმა — მიმოხილვა (8 ეტაპი)

> **მთავარი პრინციპი:** ჯერ ვაწყობთ და ვტესტავთ ბირთვს („სამზარეულოს“) კომპიუტერზე CLI-ით, რეალური აუდიო და ვიდეო ფაილებით, და მხოლოდ მას შემდეგ ვაშენებთ სერვერსა და მობილურ აპლიკაციას.

| ეტაპი | სახელწოდება | მთავარი შედეგი |
|---|---|---|
| **ეტაპი 0** | პროექტის ინიციალიზაცია და ინფრასტრუქტურა | Monorepo, Docker (Postgres + Redis + MinIO), FFmpeg & Python გარემო |
| **ეტაპი 1** | აუდიო ანალიზის ძრავა („მუსიკოსი“) | MP3/WAV → BPM, beat grid, downbeats, aligned lyrics, `vocals.wav` |
| **ეტაპი 2** | AI სცენარისტი და ნიღბიანი/უნიღბო პრომპტები | სიმღერის რუკა → 8-წამიანი სცენების JSON + `lip_sync_enabled` პრომპტები |
| **ეტაპი 3** | FFmpeg ბითზე დასმა და აჩქარება-შენელება | კლიპების საქაღალდე + აუდიო → ბითზე აწყობილი MP4 კლიპი (პირველი MVP!) |
| **ეტაპი 4** | პირობითი ლიფსინგის კონვეიერი (Adapter + Cache) | `lip_sync_enabled=true` სცენების ავტომატური ლიფსინგი ვოკალის სტემით |
| **ეტაპი 5** | Backend API, ბაზა და ასინქრონული რიგი | სრული FastAPI + Celery + PostgreSQL + S3/R2 Presigned Uploads |
| **ეტაპი 6** | მობილური აპლიკაცია (React Native / Expo) | სრული UI: შექმნა, სცენების ბარათები, ლიფსინგის ჩამრთველები, პლეიერი |
| **ეტაპი 7** | ტესტირება, ხარჯის კონტროლი და დეპლოიმენტი | E2E ტესტები, ხარჯის შეფასება, GPU/Cloud დეპლოი, iOS/Android ბილდები |

---

## 8. დეტალური, ნაბიჯ-ნაბიჯ გეგმა კოდინგ აგენტებისთვის

### ეტაპი 0: პროექტის ინიციალიზაცია და ინფრასტრუქტურა
**მიზანი:** სამუშაო გარემოს გამართვა, რომ ყველა შემდგომი ეტაპი სუფთად და განმეორებად გარემოში გაეშვას.
- **ნაბიჯები:**
  1. შექმენი Monorepo სტრუქტურა (`backend/`, `mobile/`, `docker-compose.yml`).
  2. გამართე `docker-compose.yml` სერვისებით: `postgres:16`, `redis:7`, `minio` (ლოკალური S3-ისთვის, რომ დეველოპმენტში ფული არ დაიხარჯოს).
  3. `backend/`-ში შექმენი `pyproject.toml` (`fastapi`, `uvicorn`, `pydantic-settings`, `sqlalchemy`, `celery`, `redis`, `boto3`, `librosa`, `pytest`) და `.env.example` (ყველა API გასაღების პლეისჰოლდერით).
  4. დაამატე `backend/app/config.py` (`pydantic-settings`-ით) და შეამოწმე სისტემაში `ffmpeg` და `ffprobe`-ის ხელმისაწვდომობა.
- **შემოწმების კრიტერიუმი (DoD):**
  - `docker compose up -d` უშეცდომოდ რთავს Postgres, Redis და MinIO-ს.
  - `ffmpeg -version` და `pytest` მუშაობს უშეცდომოდ.

---

### ეტაპი 1: აუდიო ანალიზის ძრავა („მუსიკოსი“)
**მიზანი:** ნებისმიერი აუდიო ფაილიდან ზუსტი ბითების, ტაქტების, ენერგიის პიკების, ტექსტის დროებისა და სუფთა ვოკალის მიღება.
- **ნაბიჯები:**
  1. შექმენი `backend/app/services/audio_analyzer.py`.
  2. `librosa`-თი ამოიღე: `duration_sec`, `bpm`, `beat_timestamps`, `downbeat_timestamps` (ყოველი მე-4 ბითი ან bar-tracking), `energy_peaks`.
  3. დაამატე `extract_vocals(audio_path)` ფუნქცია **Demucs**-ის გამოყენებით (ოფციით `skip_demucs=True` სწრაფი ტესტებისთვის).
  4. დაამატე `align_lyrics(audio_path, lyrics_raw)` ფუნქცია **WhisperX**-ით (ან fallback: პროპორციული გადანაწილება, თუ ტესტის გარემოში GPU არ არის).
  5. შექმენი ბით-სეგმენტატორი `build_scene_windows(downbeats, duration, target_sec=8.0)`: ყოფს ტრეკს ფანჯრებად (`[start_sec, end_sec]`), თითოეული 6.0–9.5 წამი, ზუსტად downbeat-ებზე მიბმული.
  6. დაამატე CLI ბრძანება: `python cli.py analyze track.mp3 --lyrics lyrics.txt --out analysis.json`.
- **შემოწმების კრიტერიუმი (DoD):**
  - CLI ბრძანება რეალურ აუდიოზე აგენერირებს ვალიდურ `analysis.json`-ს.
  - ყველა სცენის ფანჯარა უწყვეტია (`scene[i].end_sec == scene[i+1].start_sec`) და ჯამში უდრის სიმღერის ხანგრძლივობას.
  - Unit ტესტები გადის სინთეტიკურ (120 BPM click-track) აუდიოზე.

---

### ეტაპი 2: AI სცენარისტი და ნიღბიანი/უნიღბო პრომპტები
**მიზანი:** აუდიოს ანალიზის, ტექსტის და პერსონაჟის პროფილის მიხედვით სრული სცენარისა და ვიდეო პრომპტების გენერაცია.
- **ნაბიჯები:**
  1. შექმენი `backend/app/services/script_generator.py` აბსტრაქტული `LLMProvider` ინტერფეისით + იმპლემენტაციები: **`GeminiProvider`** (ნაგულისხმევი — ოფიციალური `google-genai` SDK, `gemini-2.5-flash` Structured Output-ით) და `MockLLMProvider` (ტესტებისთვის).
  2. დაწერე მკაცრი System Prompt Structured JSON Output-ით (Pydantic schema validation):
     - ინარჩუნებს პერსონაჟის ვიზუალურ თანმიმდევრულობას (`character_bible`) ყველა სცენაში.
     - ითვალისწინებს `has_mask` პარამეტრს: თუ `lip_sync_enabled == false` და კადრში ნიღბიანი მომღერალია, პრომპტში სავალდებულოდ ამატებს რიტმულ მოძრაობას, თავის და მხრების დინამიკას და ემოციურ ჟესტიკულაციას.
     - თუ `lip_sync_enabled == true`, პრომპტში აძლევს მკაფიო კომპოზიციას სახეზე (front/three-quarter medium close-up, clear lighting, steady framing).
  3. დაამატე ფუნქცია `regenerate_single_scene_prompt(scene, lip_sync_enabled, character_bible)` — გამოიძახება როცა მომხმარებელი აპში ჩამრთველს გადართავს.
  4. დაამატე CLI ბრძანება: `python cli.py script analysis.json --style "Dark Synthwave" --mask "chrome cyberpunk mask" --out script.json`.
- **შემოწმების კრიტერიუმი (DoD):**
  - `script.json` 100%-ით ემთხვევა Pydantic `Scene` სქემას.
  - ტესტი ადასტურებს, რომ `lip_sync_enabled=false` + `has_mask=true` სცენების პრომპტში არ არის სახის/ტუჩების მოთხოვნა და არის ნიღბიანი პერფორმანსის აღწერა.

---

### ეტაპი 3: FFmpeg ბითზე დასმა და აჩქარება-შენელება (Core MVP!)
**მიზანი:** მომხმარებლის მიერ მიწოდებული 8-წამიანი კლიპების აწყობა ზუსტად ბითზე, სიჩქარის მორგებით (Speed-Fit & Speed-Ramp) და ორიგინალი ტრეკის დადებით.
- **ნაბიჯები:**
  1. შექმენი `backend/app/services/video_assembler.py`.
  2. დაამატე `probe_video(path)` (`ffprobe`-ით ხანგრძლივობა, FPS, რეზოლუცია).
  3. დაამატე `prepare_scene_clip(clip_path, scene, beat_timestamps, aspect_ratio)`:
     - **ნორმალიზაცია:** scale + crop სამიზნე რეზოლუციაზე (`1920x1080` ან `1080x1920`), `30fps`, `yuv420p`.
     - **რეჟიმი `auto_fit`:** ითვლის `factor = target_duration / raw_duration`. თუ `0.75 <= 1/factor <= 1.35`, იყენებს `setpts={factor}*PTS`-ს; თუ მეტია, იყენებს ლიმიტს + ზუსტ `trim=duration={target_duration}`.
     - **რეჟიმი `speed_ramp`:** ჰყოფს კლიპს შიდა ბით-სეგმენტებად, ძლიერ ბითებზე აკეთებს მოკლე აჩქარებას (`1.35x`) და ბითებს შორის ოდნავ შენელებას (`0.9x`), ისე რომ ჯამური ხანგრძლივობა ზუსტად `target_duration`-ს გაუტოლდეს.
     - **რეჟიმი `trim_only`:** სიჩქარეს არ ცვლის, ჭრის ზუსტად `target_duration`-ზე (აუცილებელია თუ კლიპს უკვე აქვს ლიფსინგი).
  4. დაამატე `assemble_music_video(prepared_clips, original_audio_path, transitions, output_path)`:
     - აერთიანებს კლიპებს ზუსტი თანმიმდევრობით (hard cut ან `xfade` 0.1s).
     - ადებს ორიგინალ აუდიოს (`-c:a aac -b:a 320k -shortest`).
  5. დაამატე CLI ბრძანება: `python cli.py assemble script.json --clips ./clips_dir --audio track.mp3 --out final.mp4`.
- **შემოწმების კრიტერიუმი (DoD):**
  - 3–5 სატესტო ვიდეო კლიპზე და 1 აუდიო ტრეკზე CLI აგენერირებს დაკვრად `final.mp4`-ს.
  - `ffprobe`-ით დადასტურებულია, რომ საბოლოო ვიდეოს ხანგრძლივობა ემთხვევა სცენების ჯამურ ხანგრძლივობას (±0.05 წმ ცდომილებით) და აუდიო სტრიმი სინქრონიზებულია.

---

### ეტაპი 4: პირობითი ლიფსინგის კონვეიერი (Conditional Lip-Sync + Caching)
**მიზანი:** მხოლოდ `lip_sync_enabled == true` სცენების ავტომატური ლიფსინგი ვოკალის სტემით, ქეშირებით და ფულის დაზოგვით.
- **ნაბიჯები:**
  1. შექმენი `backend/app/services/lipsync_service.py` ინტერფეისით `LipSyncProvider`:
     - `MockLipSyncProvider` (ტესტებისთვის — უბრალოდ აბრუნებს კლიპს წყლის ნიშნით `[LIPSYNC_MOCK]` 0\$ ხარჯით).
     - **`MuseTalkProvider` / `LatentSyncProvider`** (ნაგულისხმევი უფასო Open-Source მოდელი — ეშვება ლოკალურ NVIDIA GPU-ზე 0\$-ად, ან პროდაქშენში Modal/RunPod Serverless GPU-ზე წამობრივი გადახდით; fallback-ად შესაძლებელია `Wav2LipProvider`).
     - აბსტრაქტული ინტერფეისი ტოვებს საშუალებას, მომავალში სურვილისამებრ ჩაირთოს ფასიანი API-ც (Sync Labs / Kling) კოდის გადაწერის გარეშე.
  2. შექმენი სწორი თანმიმდევრობის კონვეიერი:
     - **მნიშვნელოვანია:** ჯერ კლიპი მორგებულია `target_duration_sec`-ზე (`auto_fit`), შემდეგ `vocals.wav`-იდან იჭრება ზუსტად `[start_sec, end_sec]` მონაკვეთი, შემდეგ ორივე იგზავნება `LipSyncProvider`-ში, და ბოლოს შეერთებისას ეს სცენა გადის `trim_only` რეჟიმით (რომ სიჩქარემ ლიფსინგი არ აურიოს!).
  3. დაამატე `lipsync_cache_hash = sha256(raw_clip_etag + start_sec + end_sec + provider_name)`: თუ ჰეში უკვე არსებობს, API-ს მეორედ არ იძახებს.
- **შემოწმების კრიტერიუმი (DoD):**
  - 4-სცენიან პროექტში (2 `ON`, 2 `OFF`) `MockLipSyncProvider` იძახება ზუსტად 2-ჯერ.
  - მეორე რენდერზე იგივე კლიპებით API გამოძახებების რაოდენობა არის **0** (ქეში მუშაობს).

---

### ეტაპი 5: Backend API, მონაცემთა ბაზა და ასინქრონული რიგი
**მიზანი:** 1–4 ეტაპების ძრავების შეფუთვა სტაბილურ REST API-ში და ფონურ Celery Worker-ებში.
- **ნაბიჯები:**
  1. შექმენი SQLAlchemy მოდელები (`Project`, `Scene`, `Job`) და Alembic მიგრაციები.
  2. შექმენი `storage.py` S3/R2/MinIO Presigned Upload & Download URL-ებისთვის.
  3. ააწყვე სექცია 5-ში აღწერილი ყველა FastAPI endpoint.
  4. გადაიტანე მძიმე ოპერაციები (`analyze_project_task`, `render_project_task`) Celery Worker-ებში პროგრესის განახლებით (`0% → 100%` + `current_step`).
  5. დაამატე `/render-estimate` endpoint, რომელიც აბრუნებს ლიფსინგის სცენების რაოდენობას, ქეშიდან აღებული სცენების რაოდენობას და სავარაუდო ხარჯს.
- **შემოწმების კრიტერიუმი (DoD):**
  - OpenAPI (`/docs`) დოკუმენტაცია მუშაობს.
  - ავტომატური Integration Test (`pytest`) გადის სრულ ციკლს: პროექტის შექმნა → აუდიოს ატვირთვა MinIO-ში → ანალიზი → სცენარი → ლიფსინგის გადართვა → კლიპების ატვირთვა → რენდერი → მზა MP4 ჩამოტვირთვა.

---

### ეტაპი 6: მობილური აპლიკაცია (React Native / Expo)
**მიზანი:** მოსახერხებელი, სწრაფი მობილური ინტერფეისი iOS-ისა და Android-ისთვის.
- **ნაბიჯები:**
  1. ინიციალიზაცია: `npx create-expo-app mobile --template tabs` + TypeScript + NativeWind + Zustand + TanStack Query.
  2. **ეკრანი 1 (`Projects List`):** პროექტების სია სტატუსებით + ღილაკი „ახალი კლიპი“.
  3. **ეკრანი 2 (`Create Project`):** აუდიო ფაილის არჩევა (`expo-document-picker`), ტექსტის ჩასმა, სტილის არჩევა, პერსონაჟის და ნიღბის პარამეტრები (`has_mask` switch + აღწერა), ასპექტის თანაფარდობა (`16:9` / `9:16`).
  4. **ეკრანი 3 (`Scene Studio / Timeline`):**
     - თითოეული 8-წამიანი სცენის ბარათი: დრო (`0:00–0:07.8`), ლირიკა, პრომპტი + **1-click Copy** ღილაკი.
     - **ლიფსინგის ჩამრთველი (ON/OFF)** თითო სცენაზე (გადართვისას სთავაზობს პრომპტის განახლებას).
     - **სიჩქარის რეჟიმი:** `Auto Beat-Fit` / `Speed Ramp` / `Trim Only`.
     - **კლიპის ატვირთვა** გალერეიდან (`expo-image-picker` ვიდეოებისთვის) პირდაპირ Presigned URL-ზე პროგრეს-ბარით + მინი პრევიუ.
  5. **ეკრანი 4 (`Render & Export`):**
     - რენდერის წინ ხარჯისა და სცენების შეჯამების მოდალი (Confirm).
     - ლაივ პროგრეს-ბარი (`ანალიზი → ლიფსინგი (2/5) → ბითზე აწყობა → დასრულდა`).
     - ჩაშენებული ვიდეო პლეიერი (`expo-video`) + ღილაკები: **გალერეაში შენახვა** (`expo-media-library`) და **გაზიარება** (`expo-sharing`).
- **შემოწმების კრიტერიუმი (DoD):**
  - აპლიკაცია ეშვება Expo Go-ში / სიმულატორზე TypeScript ერორების გარეშე.
  - სრული მომხმარებლის გზა (Create → Upload → Toggle Lip-Sync → Render → Play & Save) მუშაობს ბექენდთან ერთად.

---

### ეტაპი 7: ტესტირება, უსაფრთხოება და პროდაქშენ დეპლოიმენტი
**მიზანი:** პროექტის მომზადება რეალური მომხმარებლებისთვის.
- **ნაბიჯები:**
  1. **ავთენტიკაცია და ლიმიტები:** დაამატე მომხმარებლის ავთენტიკაცია (JWT / Supabase Auth / Firebase Auth) და კრედიტების სისტემა ლიფსინგის ხარჯის საკონტროლოდ.
  2. **ფაილების გასუფთავება:** ავტომატური cron job დროებითი ფაილების წასაშლელად (მაგ. 7 დღის შემდეგ).
  3. **დეპლოიმენტი:**
     - API + Postgres + Redis → Railway / Render / Fly.io.
     - GPU Worker (Demucs + WhisperX) → Modal / RunPod Serverless (იხდი მხოლოდ მუშაობის წამებში!).
     - Storage → Cloudflare R2.
     - Mobile Build → Expo EAS Build (TestFlight & Google Play Internal Testing).
- **შემოწმების კრიტერიუმი (DoD):**
  - ყველა API გასაღები მხოლოდ სერვერის გარემოშია (არასდროს მობილურ კოდში).
  - პროდაქშენ გარემოში 1 სრული 3-წუთიანი მუსიკალური კლიპი (შერეული ნიღბიანი და ლიფსინგიანი სცენებით) წარმატებით გენერირდება ტელეფონიდან.

---

## 9. ინსტრუქცია კოდინგ აგენტებისთვის (Agent Operating Rules)

როცა ამ PRD-ს მიაწვდი **Claude Code**-ს, **Antigravity**-ს ან **Claudia**-ს, აგენტმა უნდა დაიცვას შემდეგი წესები:

1. **მკაცრი ეტაპობრივობა:** იმუშავე ერთ ჯერზე მხოლოდ **ერთ ეტაპზე** (დაიწყე ეტაპი 0-დან). არ გადახვიდე შემდეგ ეტაპზე, სანამ მიმდინარე ეტაპის ყველა **DoD (შემოწმების კრიტერიუმი)** არ დადასტურდება ტესტებით.
2. **Mock-First დეველოპმენტი:** ავტომატურ ტესტებში ყოველთვის გამოიყენე `MockLLMProvider` და `MockLipSyncProvider`, რომ ტესტირებისას არ დაიხარჯოს რეალური API კრედიტები.
3. **ლიფსინგის და სიჩქარის ოქროს წესი:** არასოდეს გაუკეთო `setpts` აჩქარება/შენელება უკვე დალიფსინგებულ კლიპს — ყოველთვის ჯერ მოარგე სიჩქარე, მერე გაუშვი ლიფსინგი, და აწყობისას დალიფსინგებული კლიპი გაატარე `trim_only` რეჟიმით.
4. **უსაფრთხოება:** არასოდეს ჩაწერო API გასაღებები კოდში ან `mobile/` ფოლდერში. ყველა ვიდეო/აუდიო ატვირთვა გააკეთე Presigned URL-ით.
5. **სუფთა კონტრაქტები:** ყოველი ახალი API ენდპოინტის ან სქემის ცვლილება სინქრონულად განაახლე `backend` Pydantic მოდელებში და `mobile` TypeScript ტიპებში.
