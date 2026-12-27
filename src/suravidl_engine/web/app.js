const CFG = window.__SURAVIDL__ || {};

// Module state that early code paths read. Declared HERE, before anything can
// run: a `let` further down threw "cannot access before initialization" the
// moment a load-time call touched it (v0.47.17 "the hoist").
let refreshStorageInfo = null;   // filled in by initStorageSection()
const H = () => ({
  "Authorization": "Bearer " + CFG.token,
  "Content-Type": "application/json",
});

let ENGINE_OFFLINE = false;
function setEngineOffline(on, err) {
  const bar = $("offlineBanner");
  ENGINE_OFFLINE = !!on;
  if (!bar) return;
  if (!on) {
    bar.classList.add("hidden");
    delete bar.dataset.sig;
    return;
  }
  const why = (err && err.message) || t("no answer");
  const msg = t("cannot reach the engine ({why}) — retrying…", { why });
  if (bar.dataset.sig !== msg) {
    bar.dataset.sig = msg;
    bar.textContent = msg;
  }
  bar.classList.remove("hidden");
}

async function api(path, opts = {}) {
  // v0.46.8: every API read is live state — a cache serving a stale
  // /follows or /queue would lie to the user (a rig caught the browser
  // handing renderFollows a response older than its own delete)
  let r;
  try {
    r = await fetch(path, { cache: "no-store", ...opts, headers: H() });
  } catch (err) {
    if (!err || err.name !== "AbortError") setEngineOffline(true, err);
    throw err;
  }
  if (ENGINE_OFFLINE) setEngineOffline(false);
  if (!r.ok) {
    let msg = `${r.status}`;
    let detail = null;
    try {
      const body = await r.json();
      detail = body && body.detail != null ? body.detail : body;
      // the engine can answer with a structured error ("unsupported url"
      // carries a hint for the user and a flag for the browser offer), so the
      // whole detail rides along on the Error instead of being flattened
      msg = (typeof detail === "object" && detail !== null)
        ? (detail.message || JSON.stringify(detail))
        : String(detail);
    } catch (_) {
      msg += " " + (await r.text().catch(() => ""));
    }
    const err = new Error(msg);
    err.detail = detail;
    throw err;
  }
  return r.json();
}

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

function mmss(s) {
  const m = Math.floor(s / 60);
  return m + ":" + String(Math.floor(s % 60)).padStart(2, "0");
}

function humanBytes(n) {
  if (n == null) return "?";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i === 0 ? n : n.toFixed(1)) + " " + u[i];
}

/** The last segment of a path, whichever slash the platform uses. A Windows
 *  path has no "/" at all, so the old slash-only split handed the whole path
 *  back — the filed-takes rail printed "C:\Users\Han\Downloads\index.mp4"
 *  on one line, and nothing clipped it: it slid out of the 236px rail, under
 *  the queue card, and bled through the glass into the card's title row
 *  (2026-10-02 report). */
function baseName(p) {
  return String(p ?? "").split(/[\\/]/).pop();
}

/** A URL's readable name: the file stem, else the host. A failed row used to
 *  show the whole URL as its title (v0.47.19). */
function prettySource(url) {
  try {
    const u = new URL(String(url || ""));
    const last = decodeURIComponent((u.pathname.split("/").filter(Boolean).pop()) || "");
    const stem = last.replace(/\.[a-z0-9]{1,5}$/i, "");
    return stem || u.host || String(url || "");
  } catch (_) {
    return String(url || "");
  }
}

/* ---------- i18n: zero-build strings (v0.44.0) -----------------------------
   No bundler, no build step — a plain dictionary and one t(), by house rule.
   The English string IS the key: t("Open folder") looks itself up in the
   chosen language and falls back to the key, so a missing dictionary or a
   missing entry can only ever show English. {name} placeholders inside a
   value are filled from t()'s second argument. `id` carries the
   translations; `en` stays empty on purpose — the keys ARE English. */
/* i18n-dicts:start */
const STRINGS = { en: {}, id: {
  " Bypass “not available in your country” ": " Lewati “tidak tersedia di negaramu” ",
  " Convert subtitles to .srt ": " Konversi subtitle ke .srt ",
  " Embed metadata (title, artist, description) ": " Sematkan metadata (judul, artis, deskripsi) ",
  " Embed thumbnail ": " Sematkan thumbnail ",
  " Enable raw yt-dlp arguments ": " Aktifkan argumen mentah yt-dlp ",
  " Include auto-generated captions ": " Sertakan subtitle otomatis ",
  " Live streams: record from the beginning ": " Siaran langsung: rekam dari awal ",
  " Open the folder when a download finishes ": " Buka folder saat unduhan selesai ",
  " Paste a link above and hit ": " Tempel tautan di atas lalu tekan ",
  " Resume interrupted downloads after a restart ": " Lanjutkan unduhan yang terputus setelah mulai ulang ",
  " Skip TLS certificate checks ": " Lewati pemeriksaan sertifikat TLS ",
  " Skip videos already downloaded before (archive) ": " Lewati video yang sudah pernah diunduh (arsip) ",
  " Verbose log ": " Log verbose ",
  " becomes editable, and every option yt-dlp supports can be browsed there.": " menjadi bisa diedit, dan semua opsi yt-dlp bisa dijelajahi di sana.",
  " keeps things tidy": " membuat semuanya rapi",
  " tab holds the option groups, the ": " memuat kelompok opsi, tab ",
  " tab your defaults and presets. ": " menyimpan bawaan dan presetmu. ",
  " · a relative folder like ": " · folder relatif seperti ",
  " — queue them all?": " — antrekan semuanya?",
  " — the formats, sizes and what each stream contains show up here. The ": " — format, ukuran, dan isi setiap stream muncul di sini. Tab ",
  " — with 1 option set below": " — dengan 1 opsi di bawah",
  " — with preset “{name}”": " — dengan preset “{name}”",
  " — with {n} options set below": " — dengan {n} opsi di bawah",
  " — {label}": " — {label}",
  " — “{name}” skipped: your format pick replaces it": " — “{name}” dilewati: pilihan formatmu menggantikannya",
  "(TVs and most players cannot read the .vtt that YouTube serves)": "(TV dan kebanyakan pemutar tidak bisa membaca .vtt dari YouTube)",
  "(built-in)": "(bawaan)",
  "(bundled)": "(bawaan)",
  "(desktop app)": "(aplikasi desktop)",
  "(downloaded)": "(diunduh)",
  "(for a TLS-inspecting proxy)": "(untuk proxy yang memeriksa TLS)",
  "(frees memory)": "(membebaskan memori)",
  "(keeps the .jpg too)": "(menyimpan .jpg-nya juga)",
  "(power users — off by default)": "(pengguna mahir — bawaan mati)",
  "(when the site still serves it — otherwise from the moment you hit download)": "(saat situsnya masih menyediakannya — kalau tidak, sejak kamu menekan unduh)",
  "(yt-dlp's full log — debugging)": "(log penuh yt-dlp — debugging)",
  "({domains})": "({domains})",
  "+{n} more": "+{n} lagi",
  ", several separated by ": ", beberapa dipisah dengan ",
  "0–30 · per download, on a flaky connection": "0–30 · per unduhan, di koneksi yang tidak stabil",
  "1 day ago": "1 hari lalu",
  "1 file": "1 berkas",
  "1 hour ago": "1 jam lalu",
  "1 job hidden by this filter": "1 unduhan disembunyikan oleh filter ini",
  "1 link": "1 tautan",
  "1 match": "1 cocok",
  "1 minute ago": "1 menit lalu",
  "1 option": "1 opsi",
  "1 option set below": "1 opsi disiapkan di bawah",
  "1 skipped — not a link": "1 dilewati — bukan tautan",
  "1–16 · faster HLS/DASH downloads": "1–16 · unduhan HLS/DASH lebih cepat",
  "1–4 · applied live": "1–4 · langsung diterapkan",
  "<1 min": "<1 menit",
  "? (its size could not be read) This cannot be undone.": "? (ukurannya tidak bisa dibaca) Ini tidak bisa dibatalkan.",
  "? This cannot be undone.": "? Ini tidak bisa dibatalkan.",
  "A download that picks its own preset or quality still wins over this one; it fills in the rest.": "Unduhan yang membawa preset atau kualitas sendiri tetap menang atas ini; preset ini mengisi sisanya.",
  "A link or a direct stream — which one do I paste?": "Tautan atau stream langsung — mana yang kucolok?",
  "A link says 'unsupported URL'. What now?": "Ada tautan bilang 'unsupported URL'. Bagaimana?",
  "A page keeps bouncing me at ads.": "Ada halaman yang terus menghadang dengan iklan.",
  "A site asks me to turn off my ad blocker.": "Ada situs meminta mematikan pemblokir iklan.",
  "A site won't offer 1080p or 4K.": "Ada situs yang tidak menawarkan 1080p atau 4K.",
  "API token": "Token API",
  "Active": "Aktif",
  "Added to downloads": "Masuk ke unduhan",
  "Advanced": "Lanjutan",
  "After a probe this area lists the real formats: take one, or arm a take for the transport below.": "Setelah Cek, area ini menampilkan format aslinya: ambil satu, atau siapkan pilihan untuk bar di bawah.",
  "All": "Semua",
  "All yt-dlp options ": "Semua opsi yt-dlp ",
  "Already downloaded before": "Sudah pernah diunduh",
  "Any site yt-dlp knows, or a direct mp4/m3u8 stream — then press Probe.": "Situs apa pun yang dikenal yt-dlp, atau stream mp4/m3u8 langsung — lalu tekan Cek.",
  "Appearance": "Tampilan",
  "Applied to every download. Flags the engine owns are refused (playlists, cookies, archive, ": "Diterapkan ke setiap unduhan. Flag yang dimiliki engine ditolak (playlist, cookie, arsip, ",
  "Apply": "Terapkan",
  "Arguments": "Argumen",
  "Audio only:": "Audio saja:",
  "Audio track:": "Trek audio:",
  "Authentication": "Autentikasi",
  "Authentication ": "Autentikasi ",
  "Auto — whatever the site serves": "Otomatis — apa pun dari situsnya",
  "Automatic": "Otomatis",
  "Back": "Kembali",
  "Battery settings — allow background downloads": "Setelan baterai — izinkan unduhan latar belakang",
  "Browser cookies: off": "Cookie browser: mati",
  "Browser to impersonate": "Browser yang ditiru",
  "Browser to take cookies from": "Browser sumber cookie",
  "Browse…": "Telusuri…",
  "Cancel": "Batalkan",
  "Cancel download": "Batalkan unduhan",
  "Chapters:": "Bab:",
  "Check now": "Cek sekarang",
  "Checking the queue…": "Memeriksa antrean…",
  "Clear": "Bersihkan",
  "Clear app cache": "Bersihkan cache aplikasi",
  "Clear the app cache{what}? Player data yt-dlp simply fetches again — nothing downloaded is touched.": "Bersihkan cache aplikasi{what}? Data player tinggal diambil ulang yt-dlp — tidak ada unduhan yang tersentuh.",
  "Clip end time": "Waktu akhir klip",
  "Clip — only a section": "Klip — hanya sebagian",
  "Close": "Tutup",
  "Concurrent downloads": "Unduhan bersamaan",
  "Confirm": "Konfirmasi",
  "Container": "Kontainer",
  "Cookies on this device": "Cookie di perangkat ini",
  "Download folder, ffmpeg, Updates, appearance, cookies and network — and the yt-dlp tab lists every option the engine takes.": "Folder unduhan, ffmpeg, Pembaruan, tampilan, cookie, dan jaringan — dan tab yt-dlp mencantumkan semua opsi yang diterima engine.",
  "Copied": "Tersalin",
  "Copy": "Salin",
  "Curated options": "Opsi terkurasi",
  "Dark": "Gelap",
  "Default preset ": "Preset bawaan ",
  "Delete": "Hapus",
  "Delete 1 file ({size})": "Hapus 1 berkas ({size})",
  "Delete app copies — keep Gallery/Music": "Hapus salinan aplikasi — simpan Galeri/Musik",
  "Delete downloaded files": "Hapus berkas unduhan",
  "Delete every downloaded file": "Hapus semua berkas unduhan",
  "Delete stored cookies": "Hapus cookie tersimpan",
  "Delete the copy downloaded from PyPI — suravidl falls back to the yt-dlp bundled with the app": "Hapus salinan dari PyPI — suravidl kembali ke yt-dlp bawaan aplikasi",
  "Delete the preset “{name}”? Downloads already started keep their options.": "Hapus preset “{name}”? Unduhan yang sudah berjalan tetap memakai opsinya.",
  "Delete this download — the file on disk goes with it": "Hapus unduhan ini — berkasnya di disk ikut terhapus",
  "Delete {n} files ({size})": "Hapus {n} berkas ({size})",
  "Delete “{name}”?": "Hapus “{name}”?",
  "Device": "Perangkat",
  "Done": "Selesai",
  "Download": "Unduh",
  "Download archive ": "Arsip unduhan ",
  "Download as files (.vtt)": "Unduh sebagai berkas (.vtt)",
  "Download folder": "Folder unduhan",
  "Download manually": "Unduh manual",
  "Download playlist": "Unduh daftar putar",
  "Download {count} picked": "Unduh {count} terpilih",
  "Downloaded files": "Berkas unduhan",
  "Downloading…": "Mengunduh…",
  "Downloads": "Unduhan",
  "Downloads land in the app's own folder, which a file manager cannot open. \"Delete app copies\" frees that folder and keeps the Gallery/Music copy you can open; \"Delete downloaded files\" removes both. \"Clear app cache\" frees only the player data yt-dlp re-fetches — no download is touched.": "Unduhan mendarat di folder aplikasi sendiri, yang tidak bisa dibuka oleh pengelola berkas. \"Hapus salinan aplikasi\" membebaskan folder itu dan menyimpan salinan Galeri/Musik yang bisa kamu buka; \"Hapus berkas unduhan\" menghapus keduanya. \"Bersihkan cache aplikasi\" hanya membebaskan data pemutar yang diambil ulang yt-dlp — tidak ada unduhan yang tersentuh.",
  "ETA {t}": "sisa {t}",
  "Edit & retry": "Ubah & coba lagi",
  "Embed into the video": "Sematkan ke video",
  "Errors": "Eror",
  "Extractor arguments": "Argumen extractor",
  "FAQ has the common answers; this tour replays from the same row whenever you like.": "FAQ berisi jawaban umum; tur ini bisa diputar ulang dari baris yang sama kapan saja.",
  "Filed": "Selesai",
  "Filed takes": "Unduhan selesai",
  "Filed — {name}": "Tersimpan — {name}",
  "Filename template": "Templat nama berkas",
  "Files ({n})": "Berkas ({n})",
  "Filter the queue": "Filter antrean",
  "Find a video on a page": "Temukan video di halaman",
  "Finished downloads land in this rail — click one to play it.": "Unduhan yang selesai mendarat di rel ini — klik satu untuk memutarnya.",
  "Formats": "Format",
  "Frosted": "Buram",
  "Gallery/Music copies kept": "salinan Gallery/Music dipertahankan",
  "General": "Umum",
  "Get it": "Ambil",
  "Get it once: Chrome from the Chrome Web Store, Firefox from Mozilla Add-ons. Then pair it — the token from Settings → Authentication goes into the extension's Options.": "Pasang sekali: Chrome dari Chrome Web Store, Firefox dari Mozilla Add-ons. Lalu pasangkan — token dari Pengaturan → Autentikasi dimasukkan ke Options ekstensi.",
  "Get {v}": "Ambil {v}",
  "Glass style": "Gaya kaca",
  "Glass: {name}": "Kaca: {name}",
  "Got it": "Mengerti",
  "Hide details": "Sembunyikan detail",
  "Hide files ({n})": "Sembunyikan berkas ({n})",
  "How do I update?": "Bagaimana cara memperbarui?",
  "How it works": "Cara kerjanya",
  "I'll remind you tomorrow": "Aku ingatkan besok",
  "IPv4 only": "Hanya IPv4",
  "IPv4-only fixes downloads that stall or reset on a network with broken IPv6.": "Hanya IPv4 memperbaiki unduhan yang macet atau terputus di jaringan dengan IPv6 bermasalah.",
  "IPv6 only": "Hanya IPv6",
  "Impersonate Chrome — strict bot checks (e.g. Facebook)": "Tiru Chrome — pemeriksaan bot ketat (mis. Facebook)",
  "Impersonate Edge": "Tiru Edge",
  "Impersonate Firefox": "Tiru Firefox",
  "Impersonate Safari": "Tiru Safari",
  "Impersonate: off": "Tiru: mati",
  "Imported cookies are encrypted with a key that only this device holds (Android Keystore). A readable copy exists only while the app is running, and is removed when you quit or delete them.": "Cookie impor dienkripsi dengan kunci yang hanya dipegang perangkat ini (Android Keystore). Salinan yang bisa dibaca hanya ada selama aplikasi berjalan, dan dihapus saat kamu keluar atau menghapusnya.",
  "Import…": "Impor…",
  "Install now": "Pasang sekarang",
  "Install update": "Pasang pembaruan",
  "Installed: ": "Terpasang: ",
  "Its Gallery/Music copy goes too.": "Salinan Gallery/Music-nya ikut terhapus.",
  "Language": "Bahasa",
  "Language: {name}": "Bahasa: {name}",
  "Largest": "Terbesar",
  "Later": "Nanti",
  "Light": "Terang",
  "Links go through the full lookup (playlists, subtitles, chapters and all). A direct mp4/m3u8 address skips the lookup, for anything already playing in front of you.": "Tautan melewati pemeriksaan penuh (daftar putar, subtitle, bab, semuanya). Alamat mp4/m3u8 langsung melewati pemeriksaan, untuk apa pun yang sedang diputar di hadapanmu.",
  "Liquid": "Cair",
  "MKV — plays on media players": "MKV — jalan di pemutar media",
  "MP4 remuxes the streams without re-encoding": "MP4 me-remux stream tanpa enkode ulang",
  "MP4 — plays on everything": "MP4 — jalan di semua perangkat",
  "MP4 — remux, plays everywhere": "MP4 — remux, jalan di mana saja",
  "Mark in": "Tandai awal",
  "Mark out": "Tandai akhir",
  "Mark segments as chapters": "Tandai segmen sebagai bab",
  "Media": "Media",
  "Minimize to tray": "Kecilkan ke tray",
  "More audio presets": "Preset audio lainnya",
  "Most links need none of this — paste and Probe reads them. This is for the pages that hide their player: the companion extension sees what the page really plays and hands it to this room.": "Sebagian besar tautan tidak butuh ini — tempel lalu Probe membacanya. Ini untuk halaman yang menyembunyikan playernya: ekstensi pendamping melihat apa yang benar-benar diputar halaman itu dan menyerahkannya ke ruangan ini.",
  "Named switches for the options that come up most — no syntax to remember. They apply to downloads, and the network ones to probing too, so a restricted video can still be listed.": "Tombol bernama untuk opsi yang paling sering dipakai — tanpa sintaks untuk dihafal. Opsi ini berlaku untuk unduhan, dan yang jaringan juga untuk pengecekan, jadi video terbatas pun tetap bisa didaftar.",
  "Network": "Jaringan",
  "Next": "Lanjut",
  "No presets yet — save one from your settings above, or from the download panel.": "Belum ada preset — simpan satu dari pengaturan di atas, atau dari panel unduhan.",
  "None": "Tidak ada",
  "Nothing filed yet — a finished download lands here.": "Belum ada yang tersimpan — unduhan yang selesai mendarat di sini.",
  "Nothing in the queue. Downloads you start land here — finished ones stay put so you can open, share or delete them.": "Antrean kosong. Unduhan yang kamu mulai mendarat di sini — yang selesai tetap ada supaya bisa dibuka, dibagikan, atau dihapus.",
  "Nothing to save yet — change a download option first (Settings → Media / Network).": "Belum ada yang bisa disimpan — ubah salah satu opsi unduhan dulu (Pengaturan → Media / Jaringan).",
  "Off": "Mati",
  "Off — enable “raw yt-dlp arguments” in Settings → Advanced to edit them.": "Mati — aktifkan “argumen mentah yt-dlp” di Pengaturan → Lanjutan untuk mengeditnya.",
  "Off — everything in one folder": "Mati — semuanya dalam satu folder",
  "On the phone there is no extension — the app's own browser is the catcher: open the page in it, press play, then Scan.": "Di ponsel tidak ada ekstensi — browser bawaan aplikasi yang menangkap: buka halaman di sana, tekan play, lalu Scan.",
  "On this machine alone, in the app's own data folder, readable only by your user account. They never leave your devices.": "Hanya di perangkat ini, di folder data aplikasi, hanya bisa dibaca oleh akun penggunamu. Cookie tidak pernah meninggalkan perangkatmu.",
  "One per playlist or channel": "Satu per daftar putar atau kanal",
  "One per site": "Satu per situs",
  "Open": "Buka",
  "Open folder": "Buka folder",
  "Open in the browser": "Buka di browser",
  "Open the extension and press “Choose quality in suravidl” — the stream lands on this deck, probed. Pick the quality, press START.": "Buka ekstensinya dan tekan “Choose quality in suravidl” — stream-nya mendarat di dek ini, sudah di-probe. Pilih kualitasnya, tekan START.",
  "Open the releases page": "Buka halaman rilis",
  "Parallel fragments": "Fragmen paralel",
  "Paste a video URL — any yt-dlp site, or a direct mp4/m3u8 link": "Tempel URL video — situs apa pun yang dikenal yt-dlp, atau tautan mp4/m3u8 langsung",
  "Paste any video link": "Tempel tautan video apa saja",
  "Path to cookies file": "Path ke berkas cookie",
  "Pause": "Jeda",
  "Pine & cream": "Pinus & krem",
  "Play": "Putar",
  "Play the page for a second in your browser — the extension only sees what the page actually requests.": "Putar halaman itu sebentar di browser — ekstensi hanya melihat apa yang benar-benar diminta halaman.",
  "Playlist added to downloads": "Daftar putar masuk ke unduhan",
  "Playlist items to download": "Item daftar putar untuk diunduh",
  "Playlist items:": "Item daftar putar:",
  "Playlist limit": "Batas daftar putar",
  "Preferred container": "Kontainer pilihan",
  "Presets": "Preset",
  "Presets ": "Preset ",
  "Probe": "Cek",
  "Probe reads the page": "Cek membaca halamannya",
  "Progress, speed and a live receipt for everything you start.": "Progres, kecepatan, dan rincian hidup untuk semua yang kamu mulai.",
  "Quality:": "Kualitas:",
  "Questions live down here": "Pertanyaan ada di bawah sini",
  "Questions, answered": "Pertanyaan, dijawab",
  "Queue": "Antrean",
  "Queue all": "Antrekan semua",
  "Quit": "Keluar",
  "Quit completely ": "Keluar sepenuhnya ",
  "Quit suravidl": "Keluar dari suravidl",
  "Quit suravidl? Active downloads will be interrupted.": "Keluar dari suravidl? Unduhan yang berjalan akan terputus.",
  "Raw yt-dlp arguments": "Argumen mentah yt-dlp",
  "Read from the yt-dlp actually installed, so the list can never go stale. Click an option to add it to the raw arguments above.": "Dibaca dari yt-dlp yang benar-benar terpasang, jadi daftarnya tidak pernah basi. Klik opsi untuk menambahkannya ke argumen mentah di atas.",
  "Remove": "Hapus",
  "Remove downloaded copy": "Hapus salinan terunduh",
  "Remove segments (re-encodes cuts)": "Hapus segmen (memotong ulang adegan)",
  "Remove the downloaded yt-dlp copy? suravidl goes back to the copy bundled with the app (from the next start).": "Hapus salinan yt-dlp yang diunduh? suravidl kembali ke salinan bawaan aplikasi (mulai start berikutnya).",
  "Remove “{name}” from the list?": "Hapus “{name}” dari daftar?",
  "Restart & Install": "Mulai ulang & pasang",
  "Resume": "Lanjutkan",
  "Retries": "Percobaan ulang",
  "Retry without certificate check": "Coba lagi tanpa memeriksa sertifikat",
  "Retry": "Coba lagi",
  "Show queue": "Lihat antrean",
  "Couldn't download \u201c{name}\u201d \u2014 {why}": "Gagal mengunduh \u201c{name}\u201d \u2014 {why}",
  "What travels: the stream you picked, plus the session details for exactly that stream — nothing else. Settings → Authentication shows what is held and clears it on ask.": "Yang ikut terkirim: stream yang kamu pilih, plus detail sesi untuk stream itu saja — tidak yang lain. Pengaturan → Autentikasi menunjukkan apa yang disimpan dan menghapusnya saat diminta.",
  "When a page hides its player": "Saat halaman menyembunyikan playernya",
  "no extractor knows this page — play it in your browser, then hand the stream over with the extension": "tidak ada extractor yang mengenali halaman ini — putar di browser, lalu serahkan stream-nya lewat ekstensi",
  "the engine could not find that address — check the link is spelled whole, then retry":
    "mesin tidak menemukan alamat itu — periksa tautannya sudah lengkap, lalu coba lagi",
  "the engine could not reach that address — check the connection, then retry":
    "mesin tidak bisa mencapai alamat itu — periksa koneksi, lalu coba lagi",
  "START commits a take": "MULAI mengunduh pilihanmu",
  "START · best": "MULAI · terbaik",
  "START · {label}": "MULAI · {label}",
  "Save": "Simpan",
  "Save preset": "Simpan preset",
  "Save the current settings as a preset ": "Simpan setelan saat ini sebagai preset ",
  "Save these options as a preset…": "Simpan opsi ini sebagai preset…",
  "Scheme": "Skema",
  "Scheme: {name}": "Skema: {name}",
  "Select it above": "Pilih teks di atas",
  "Sent from your browser — pick the quality, then take it": "Dikirim dari browsermu — pilih kualitasnya, lalu ambil",
  "Settings": "Pengaturan",
  "Settings holds the rest": "Sisanya ada di Pengaturan",
  "Settings saved": "Pengaturan tersimpan",
  "Settings sections": "Bagian pengaturan",
  "Settings → General checks for a new release and installs it — Check now, then Get it. The check runs a few seconds after every launch; on Linux, it opens the release page instead. The browser extension updates itself through the Chrome Web Store or Mozilla Add-ons once the new version clears review.": "Pengaturan → Umum memeriksa rilis baru dan memasangnya — Cek sekarang, lalu Ambil. Pemeriksaan berjalan beberapa detik setelah setiap aplikasi dibuka; di Linux, tombolnya membuka halaman rilis. Ekstensi browser memperbarui dirinya lewat Chrome Web Store atau Mozilla Add-ons setelah versi baru lolos tinjauan.",
  "Share": "Bagikan",
  "Show": "Tampilkan",
  "Show all": "Tampilkan semua",
  "Show details": "Lihat detail",
  "Show folder": "Tampilkan folder",
  "Sign in to YouTube in your browser and export a cookies.txt, or read the cookies straight from a browser (close it first). On Android, use Import. Instagram sessions expire in hours — re-export when a download asks for a sign-in. Impersonation is for sites that fingerprint the browser; the desktop builds include it.": "Masuk ke YouTube di browser lalu ekspor cookies.txt, atau baca cookie langsung dari browser (tutup dulu browsernya). Di Android, pakai Impor. Sesi Instagram kedaluwarsa dalam hitungan jam — ekspor ulang saat unduhan meminta masuk. Peniruan untuk situs yang mem-fingerprint browser; build desktop menyertakannya.",
  "Signed-in sites — private videos, member areas — only serve files to a signed-in session. The extension passes the session details for exactly the stream you picked, nothing else, and Settings → Authentication shows what is held and clears it on ask.": "Situs yang butuh login — video privat, area anggota — hanya melayani berkas ke sesi yang sudah login. Ekstensi mengirim detail sesi hanya untuk stream yang kamu pilih, tidak yang lain, dan Pengaturan → Autentikasi menunjukkan apa yang disimpan serta menghapusnya saat diminta.",
  "Skip this version": "Lewati versi ini",
  "Some pages cannot hand a plain link over. Play it in your browser for a second: the extension (on desktop) or the browser offer right here catches the stream, and you pick the quality here before anything downloads.": "Sebagian halaman tidak bisa menyerahkan tautan langsungnya. Putar sebentar di browser: ekstensi (di desktop) atau tawaran browser di sini menangkap stream-nya, dan kamu pilih kualitasnya di sini sebelum apa pun diunduh.",
  "Source": "Sumber",
  "Speed limit": "Batas kecepatan",
  "SponsorBlock categories to remove": "Kategori SponsorBlock yang dihapus",
  "Stop and delete": "Hentikan & hapus",
  "Stop skipping": "Jangan lewati lagi",
  "Stop “{name}” and delete the partial file?": "Hentikan “{name}” dan hapus berkas sebagiannya?",
  "Subfolders": "Subfolder",
  "Subtitle languages": "Bahasa subtitle",
  "Subtitles": "Subtitle",
  "Subtitles:": "Subtitle:",
  "Tags": "Tag",
  "Take": "Ambil",
  "Test cookies": "Uji cookie",
  "That is the site, not the app: some pages publish only up to a certain quality, or as separate video and audio streams — suravidl merges separate streams automatically.": "Itu situsnya, bukan aplikasinya: sebagian halaman hanya menyediakan sampai kualitas tertentu, atau video dan audio terpisah — suravidl otomatis menggabungkan stream terpisah.",
  "The armed take rides down here. START begins the download; Studio opens the extra options.": "Pilihan yang aktif ada di sini. MULAI memulai unduhan; Studio membuka opsi tambahan.",
  "The deck fills up here": "Isinya muncul di sini",
  "The extension finds nothing, or says the app isn't running.": "Ekstensi tidak menemukan apa pun, atau bilang aplikasinya tidak berjalan.",
  "The folder shown at the bottom of the screen — press Open folder next to it. To change it, open Settings → General → Download folder, type a path or press Browse… in the desktop app, then Save; new downloads use it while anything already running keeps the folder it started in. On a phone, finished downloads get Open and Share buttons instead; files land in Gallery (video) or Music (audio) under suravidl.": "Folder yang terlihat di bagian bawah layar — tekan Buka folder di sebelahnya. Untuk mengubahnya, buka Pengaturan → Umum → Folder unduhan, ketik path atau tekan Telusuri… di aplikasi desktop, lalu Simpan; unduhan baru memakainya sementara yang sudah berjalan tetap memakai folder awalnya. Di ponsel, unduhan yang selesai punya tombol Buka dan Bagikan; berkasnya masuk ke Gallery (video) atau Music (audio) di dalam suravidl.",
  "The literal “every feature” switch. Once it is on, the arguments field in the ": "Sakelar “semua fitur” yang sesungguhnya. Setelah menyala, kolom argumen di ",
  "The phone app's browser serves a few known ad networks empty, and some pages notice. In its second row there is an 'ads blocked / ads allowed' switch — flip it and reload. The off-site jump and pop-up guard keeps working either way.": "Browser aplikasi ponsel mengosongkan beberapa jaringan iklan yang dikenal, dan sebagian halaman menyadarinya. Di baris keduanya ada sakelar 'ads blocked / ads allowed' — ubah dan muat ulang. Penjaga lompatan situs dan pop-up tetap bekerja.",
  "The phone app's built-in browser refuses off-site jumps and pop-ups while you hunt for a stream — the page, and the find list, stay put. If a refused hop was one you meant, tap the note on screen to follow it anyway.": "Browser bawaan aplikasi ponsel menolak lompatan ke situs lain dan pop-up saat kamu mencari stream — halamannya, dan daftar temuannya, tetap di tempat. Kalau lompatan yang ditolak itu memang kamu maksud, ketuk catatan di layar untuk tetap mengikutinya.",
  "The queue": "Antrean",
  "The real formats, quality, codecs and subtitles — what the site actually offers.": "Format asli, kualitas, codec, dan subtitle — yang benar-benar disediakan situsnya.",
  "Theme: {name}": "Tema: {name}",
  "These apply to the next download only; your saved settings stay as they are. Save what you set here as a preset above, or manage bundles in Settings → Presets.": "Ini hanya berlaku untuk unduhan berikutnya; setelan tersimpanmu tidak berubah. Simpan yang kamu atur di sini sebagai preset di atas, atau kelola bundel di Pengaturan → Preset.",
  "This cannot be undone.": "Ini tidak bisa dibatalkan.",
  "This download only ": "Hanya unduhan ini ",
  "This step needs ffmpeg. Use “keep original” for audio-only, or install ffmpeg.": "Langkah ini membutuhkan ffmpeg. Pilih “pertahankan asli” untuk audio saja, atau pasang ffmpeg.",
  "This window is reporting itself as not visible to the browser engine, which pauses animations — closing and reopening the app usually clears it.": "Jendela ini melaporkan dirinya tidak terlihat oleh mesin browser, sehingga animasi dijeda — menutup dan membuka ulang aplikasi biasanya mengatasinya.",
  "Try again": "Coba lagi",
  "Two routes: sign in to the site in “Find a video on a page” — that session goes with the download — or import a cookies.txt exported from a desktop browser (encrypted on this device). Instagram sessions expire in hours — re-import when a download asks for a sign-in.": "Dua jalan: masuk ke situsnya di “Find a video on a page” — sesi itu ikut ke unduhan — atau impor cookies.txt dari browser desktop (terenkripsi di perangkat ini). Sesi Instagram kedaluwarsa dalam hitungan jam — impor ulang saat unduhan meminta masuk.",
  "Update": "Perbarui",
  "Update both sides first, and pair them once: the token from Settings → Authentication goes into the extension's Options. They find each other along a short row of nearby ports, so a busy port is fine. If the popup was open while the app started, press Check again.": "Perbarui keduanya dulu, dan pasangkan sekali: token dari Pengaturan → Autentikasi dimasukkan ke Options ekstensi. Keduanya saling mencari lewat sederet port terdekat, jadi port yang sedang dipakai tidak masalah. Kalau popup-nya terbuka saat aplikasi mulai, tekan Cek lagi.",
  "A download failed — how do I see why?": "Unduhan gagal — bagaimana cara melihat alasannya?",
  "Turn Verbose log on in the yt-dlp tab, let the job run again, then press View log: the last lines yt-dlp said are there, ready to copy. The log lives in memory only — it dies with the app.": "Nyalakan Verbose log di tab yt-dlp, jalankan lagi unduhannya, lalu tekan Lihat log: baris-baris terakhir dari yt-dlp ada di sana, siap disalin. Log hanya hidup di memori — ikut mati bersama aplikasi.",
  "Update now": "Perbarui sekarang",
  "Update to {v}": "Perbarui ke {v}",
  "Update yt-dlp": "Perbarui yt-dlp",
  "Update yt-dlp? The newest release is fetched and verified — packaged builds apply it on the next start.": "Perbarui yt-dlp? Rilis terbaru diambil dan diverifikasi — versi terpaket menerapkannya saat start berikutnya.",
  "Update “{name}”": "Perbarui “{name}”",
  "Updates": "Pembaruan",
  "Updates the downloader itself: a pip setup upgrades in place, and packaged builds fetch the newest release from PyPI (verified) and apply it on the next start. It is what knows the sites — the engine around it rarely changes. New jobs may wait a moment while it runs.": "Memperbarui pengunduh itu sendiri: pemasangan pip diperbarui di tempat, dan build paket mengambil rilis terbaru dari PyPI (terverifikasi) lalu menerapkannya saat mulai berikutnya. Dialah yang mengenali situs — engine di sekitarnya jarang berubah. Unduhan baru mungkin menunggu sebentar saat ini berjalan.",
  "Use cookies from Brave": "Pakai cookie dari Brave",
  "Use cookies from Chrome": "Pakai cookie dari Chrome",
  "Use cookies from Chromium": "Pakai cookie dari Chromium",
  "Use cookies from Edge": "Pakai cookie dari Edge",
  "Use cookies from Firefox": "Pakai cookie dari Firefox",
  "Browser cookies: auto-detect": "Cookie browser: deteksi otomatis",
  "Support": "Dukungan",
  "Copies versions and the last few failures — no token, no cookies, no links. Paste it into a bug report.":
    "Menyalin versi dan beberapa kegagalan terakhir — tanpa token, tanpa cookie, tanpa tautan. Tempel di laporan bug.",
  "Copy support info": "Salin info dukungan",
  "Support info": "Info dukungan",
  "copy versions and the last failures — no secrets":
    "salin versi dan kegagalan terakhir — tanpa rahasia",
  "support info copied": "info dukungan tersalin",
  "copy failed — select the text below": "gagal menyalin — pilih teks di bawah",
  "File name length": "Panjang nama file",
  "Short — about 60 letters": "Pendek — sekitar 60 huruf",
  "Standard — about 100 letters": "Standar — sekitar 100 huruf",
  "Long — about 180 letters": "Panjang — sekitar 180 huruf",
  "No limit": "Tanpa batas",
  "A title that is only a long token is replaced with the uploader and the date.":
    "Judul yang hanya berupa token panjang diganti dengan nama pengunggah dan tanggal.",
  "Use cookies from Opera": "Pakai cookie dari Opera",
  "Use cookies from Safari": "Pakai cookie dari Safari",
  "Use cookies from Vivaldi": "Pakai cookie dari Vivaldi",
  "Verbosity": "Tingkat log",
  "Verifying…": "Memverifikasi…",
  "Video only — no sound": "Video saja — tanpa suara",
  "What's new": "Yang baru",
  "Where are the cookies kept?": "Cookie-nya disimpan di mana?",
  "Where do my downloads go?": "Ke mana unduhanku pergi?",
  "Why does it use my browser's cookies?": "Kenapa memakai cookie browserku?",
  "Workaround: IP version": "Solusi sementara: versi IP",
  "Workaround: pause between requests": "Solusi sementara: jeda antarpermintaan",
  "Your system asks for reduced motion, and suravidl follows it — turn off “Reduce motion” (macOS: System Settings → Accessibility → Motion) to see animations.": "Sistemmu meminta gerakan dikurangi, dan suravidl mengikutinya — matikan “Reduce motion” (macOS: System Settings → Accessibility → Motion) untuk melihat animasi.",
  "a copy from PyPI is staged — removing cancels it": "salinan dari PyPI sudah disiapkan — menghapus akan membatalkannya",
  "a newer copy from PyPI is staged — removing deletes the downloaded copy and cancels the stage": "salinan baru dari PyPI sudah disiapkan — menghapus akan menghapus salinan unduhan dan membatalkan persiapan",
  "about {size} — the site's advertised sizes, added the way this pick works": "sekitar {size} — ukuran yang dicantumkan situs, dijumlahkan sesuai cara pilihan ini bekerja",
  "active for this download: {keys}": "aktif untuk unduhan ini: {keys}",
  "added {name} — save to keep it": "{name} ditambahkan — simpan untuk menyimpannya",
  "all {total}": "semua {total}",
  "all {total} · first {shown} listed": "semua {total} · {shown} pertama terdaftar",
  "and its Gallery/Music copy": "dan salinan Gallery/Music-nya",
  "and their Gallery/Music copies": "dan salinan Gallery/Music-nya",
  "app cache · empty": "cache aplikasi · kosong",
  "app cache · {size}": "cache aplikasi · {size}",
  "arm the take at best up to {label} ({fmt})": "pilih kualitas terbaik sampai {label} ({fmt})",
  "audio only": "audio saja",
  "audio preset: {name}": "preset audio: {name}",
  "audio track language": "bahasa trek audio",
  "audio {codec}": "audio {codec}",
  "audio · {label}": "audio · {label}",
  "auto": "otomatis",
  "best available": "terbaik yang tersedia",
  "blank = all · e.g. 1-10,15": "kosong = semua · mis. 1-10,15",
  "built-in": "bawaan",
  "cache cleared ({size})": "cache dibersihkan ({size})",
  "cache was already empty": "cache sudah kosong",
  "can't verify server certificates in this build — get the newest suravidl once and checks work from there · {when}": "tidak bisa memverifikasi sertifikat server di versi ini — ambil suravidl terbaru sekali dan pemeriksaan akan berfungsi · {when}",
  "cancel failed: {msg}": "gagal membatalkan: {msg}",
  "cancelled": "dibatalkan",
  "cannot reach the engine ({why}) — retrying every couple of seconds.": "tidak bisa menghubungi engine ({why}) — mencoba lagi tiap beberapa detik.",
  "checked {when}": "diperiksa {when}",
  "checking…": "memeriksa…",
  "clear what is armed for the next download": "hapus yang disiapkan untuk unduhan berikutnya",
  "cleared — using your settings": "dibersihkan — memakai pengaturanmu",
  "click one to clip from here": "klik salah satu untuk memotong dari sini",
  "clip ends at {v}": "klip berakhir di {v}",
  "clip starts at {v}": "klip mulai di {v}",
  "clip {start}": "klip {start}",
  "clip {start} → {end}": "klip {start} → {end}",
  "clip: {name}": "klip: {name}",
  "completed": "selesai",
  "cookies import failed": "impor cookie gagal",
  "cookies imported": "cookie terimpor",
  "copy failed": "gagal menyalin",
  "copy path": "salin path",
  "copy the whole message": "salin seluruh pesan",
  "could not apply: {msg}": "tidak bisa diterapkan: {msg}",
  "could not check": "tidak bisa memeriksa",
  "could not check for updates": "gagal memeriksa pembaruan",
  "could not clear the cache: {msg}": "gagal membersihkan cache: {msg}",
  "could not delete: {msg}": "gagal menghapus: {msg}",
  "could not fetch what's new": "gagal mengambil catatan baru",
  "could not forget: {msg}": "gagal melupakan: {msg}",
  "could not launch the installer: {msg}": "gagal menjalankan pemasang: {msg}",
  "could not load options: {msg}": "gagal memuat opsi: {msg}",
  "could not load presets ({err}) —": "gagal memuat preset ({err}) —",
  "could not load settings: {msg}": "gagal memuat pengaturan: {msg}",
  "could not load the subtitles": "gagal memuat subtitle",
  "could not minimize: {msg}": "gagal mengecilkan: {msg}",
  "could not open browser: {msg}": "gagal membuka browser: {msg}",
  "could not open: {msg}": "gagal membuka: {msg}",
  "could not queue those links: {msg}": "gagal mengantrekan tautan itu: {msg}",
  "could not read the archive: {msg}": "gagal membaca arsip: {msg}",
  "could not read the folder: {msg}": "gagal membaca folder: {msg}",
  "could not remove: {msg}": "gagal menghapus: {msg}",
  "could not save: {msg}": "gagal menyimpan: {msg}",
  "could not share: {msg}": "gagal membagikan: {msg}",
  "could not start download: {msg}": "gagal memulai unduhan: {msg}",
  "could not start the installer": "gagal menjalankan pemasang",
  "could not start the installer: {msg}": "gagal menjalankan pemasang: {msg}",
  "could not start the update: {msg}": "gagal memulai pembaruan: {msg}",
  "could not update: {msg}": "gagal memperbarui: {msg}",
  "country code to check availability from": "kode negara untuk mengecek ketersediaan",
  "country code, e.g. ID (blank = auto)": "kode negara, mis. ID (kosong = otomatis)",
  "default preset cleared — downloads use just your settings": "preset bawaan dihapus — unduhan memakai pengaturanmu saja",
  "default preset: “{name}” rides every new download": "preset bawaan: “{name}” ikut di setiap unduhan baru",
  "deleted 1 file": "1 berkas dihapus",
  "deleted 1 file · freed {free}": "1 berkas dihapus · {free} dibebaskan",
  "deleted {n} files": "{n} berkas dihapus",
  "deleted {n} files · freed {free}": "{n} berkas dihapus · {free} dibebaskan",
  "deleting…": "menghapus…",
  "do not embed metadata": "jangan sematkan metadata",
  "do not embed thumbnail": "jangan sematkan thumbnail",
  "download": "unduhan",
  "download finished — the file is in your downloads": "unduhan selesai — berkasnya ada di unduhanmu",
  "download it again anyway": "tetap unduh lagi",
  "download-archive entry to forget": "entri arsip-unduhan untuk dilupakan",
  "downloaded copy removed — bundled yt-dlp from the next start": "salinan unduhan dihapus — yt-dlp bawaan sejak start berikutnya",
  "downloaded from PyPI — removing falls back to the bundled copy on the next start": "diunduh dari PyPI — menghapus akan kembali ke salinan bawaan saat mulai berikutnya",
  "downloading": "mengunduh",
  "downloading the update in the background — watch Settings → Updates": "mengunduh pembaruan di latar belakang — pantau Pengaturan → Pembaruan",
  "downloading… {detail}": "mengunduh… {detail}",
  "downloads": "unduhan",
  "downloads · 1 file": "unduhan · 1 berkas",
  "downloads · {n} files": "unduhan · {n} berkas",
  "e.g. 2M (blank = unlimited)": "mis. 2M (kosong = tanpa batas)",
  "e.g. subs-en + metadata": "mis. subs-en + metadata",
  "embed in the video": "sematkan ke video",
  "embed metadata": "sematkan metadata",
  "embed metadata for this download": "sematkan metadata untuk unduhan ini",
  "embed thumbnail": "sematkan thumbnail",
  "embed thumbnail for this download": "sematkan thumbnail untuk unduhan ini",
  "engine {engine} · yt-dlp {dlp}": "engine {engine} · yt-dlp {dlp}",
  "error": "gagal",
  "error copied": "pesan galat disalin",
  "extract / convert to M4A (AAC)": "ekstrak / konversi ke M4A (AAC)",
  "extract / convert to MP3 at 192 kbps": "ekstrak / konversi ke MP3 192 kbps",
  "feed the deck a link — the probe fills these": "beri tautan ke dek — Cek yang mengisi ini",
  "file picker unavailable: {msg}": "pemilih berkas tidak tersedia: {msg}",
  "filed takes": "unduhan selesai",
  "fix the range": "perbaiki rentangnya",
  "for playlists, courses and channels": "untuk daftar putar, kursus, dan kanal",
  "forget": "lupakan",
  "forgotten 1 entry": "1 entri dilupakan",
  "forgotten {n} entries": "{n} entri dilupakan",
  "forgotten — that video can be downloaded again": "dilupakan — video itu bisa diunduh lagi",
  "freed {size}": "{size} dibebaskan",
  "from the app's folder? The Gallery/Music copies stay.": "dari folder aplikasi? Salinan Gallery/Music tetap ada.",
  "give it a name first": "beri nama dulu",
  "glossy · heavier blur": "mengkilap · blur lebih berat",
  "include item {n}": "sertakan item {n}",
  "interrupted": "terputus",
  "just now": "baru saja",
  "keep original": "pertahankan asli",
  "keep the original stream — no conversion, no ffmpeg needed": "pertahankan stream asli — tanpa konversi, tanpa ffmpeg",
  "languages, e.g. en, id": "bahasa, mis. en, id",
  "less": "lebih sedikit",
  "let suravidl install updates, then tap Install again": "izinkan suravidl memasang pembaruan, lalu ketuk Pasang lagi",
  "live stream — the download keeps recording until you cancel it": "siaran langsung — unduhan terus merekam sampai kamu membatalkannya",
  "load this job's URL and options into the Download tab": "muat URL dan opsi unduhan ini ke tab Unduh",
  "loaded the failed settings — change what you like, then start it": "pengaturan yang gagal dimuat — ubah sesukamu, lalu mulai",
  "loading…": "memuat…",
  "mark as chapters": "tandai sebagai bab",
  "matte · cheapest": "matte · paling ringan",
  "merging": "menggabungkan",
  "joining video and audio": "menggabungkan video dan audio",
  "repacking the file": "mengemas ulang berkas",
  "embedding subtitles": "menanamkan subtitle",
  "writing the details": "menulis detail",
  "attaching the thumbnail": "memasang thumbnail",
  "tidying the audio": "merapikan audio",
  "filing the result": "menyimpan hasil",
  "finishing the file": "menyelesaikan berkas",
  "mm:ss or hh:mm:ss — for a 30-second highlight out of a 3-hour stream": "mm:ss atau hh:mm:ss — untuk sorotan 30 detik dari stream 3 jam",
  "more audio formats": "format audio lainnya",
  "more formats…": "format lainnya…",
  "must contain %(ext)s · example: ": "harus memuat %(ext)s · contoh: ",
  "next download: {what}": "unduhan berikutnya: {what}",
  "no answer": "tidak ada jawaban",
  "no domains": "tidak ada domain",
  "no downloaded files": "tidak ada berkas unduhan",
  "no extractor knows this page — open it in the browser, press play, then Scan for the stream": "halaman ini tidak dikenali — buka di browser, tekan play, lalu pakai Scan untuk menangkap stream-nya",
  "the extension, step by step": "ekstensinya, langkah demi langkah",
  "the release zip": "zip rilis",
  "Chrome Web Store": "Chrome Web Store",
  "this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; open it in the browser and Scan — the audio may be catchable": "ini postingan foto TikTok — slideshow berisi musik, bukan video, jadi tidak ada yang bisa diunduh; buka di browser lalu pakai Scan — audionya mungkin bisa ditangkap",
  "no formats found": "format tidak ditemukan",
  "no readout — see the message above": "tidak ada hasil — lihat pesan di atas",
  "none picked": "belum ada yang dipilih",
  "none — use my settings": "tidak ada — pakai pengaturanku",
  "not checked yet": "belum diperiksa",
  "not set": "belum diatur",
  "nothing archived yet": "belum ada yang diarsipkan",
  "nothing freed": "tidak ada yang dibebaskan",
  "nothing matches that search": "tidak ada yang cocok dengan pencarian itu",
  "nothing new to show": "tidak ada yang baru",
  "nothing to delete": "tidak ada yang bisa dihapus",
  "nothing to remove": "tidak ada yang perlu dihapus",
  "off": "mati",
  "open folder": "buka folder",
  "open the per-download patch bay": "buka panel opsi per unduhan",
  "opens a browser with a sniffer — press play, then Scan": "membuka browser dengan sniffer — tekan putar, lalu Pindai",
  "packaged build: fetches the newest yt-dlp from PyPI, verified — applies on next start": "versi terpaket: mengambil yt-dlp terbaru dari PyPI, terverifikasi — berlaku saat mulai berikutnya",
  "pair takes with the {lang} audio track": "pasangkan unduhan dengan trek audio {lang}",
  "paste a video link first": "tempel tautan video dulu",
  "paste an archive entry first": "tempel dulu entri arsipnya",
  "paste an entry to forget it": "tempel entri untuk melupakannya",
  "path copied": "path disalin",
  "path to cookies.txt (Netscape format)": "path ke cookies.txt (format Netscape)",
  "pause failed: {msg}": "gagal menjeda: {msg}",
  "paused": "dijeda",
  "Stop & keep": "Berhenti & simpan",
  "recording": "merekam",
  "recorded": "terekam",
  "recorded (stopped)": "terekam (dihentikan)",
  "record from the beginning": "rekam dari awal",
  "this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; play it in your browser — the extension may catch its audio": "ini postingan foto TikTok — slideshow berisi musik, bukan video, jadi tidak ada yang bisa diunduh; putar di browser — ekstensinya mungkin bisa menangkap audionya",
  "this page hides its player from the engine — the companion extension can hand the stream over": "halaman ini menyembunyikan playernya dari mesin — ekstensi pendamping bisa menyerahkan stream-nya",
  "{t} on air": "{t} mengudara",
  "per-site tweaks as ": "penyesuaian per situs sebagai ",
  "pick at least one item first": "pilih minimal satu item dulu",
  "pick items first": "pilih item dulu",
  "pick items on the deck, then START": "pilih item, lalu tekan MULAI",
  "playlist": "daftar putar",
  "preparing the video your browser sent…": "menyiapkan video yang dikirim browsermu…",
  "preset deleted": "preset dihapus",
  "preset name": "nama preset",
  "preset {name}": "preset {name}",
  "preset “{name}”": "preset “{name}”",
  "preset “{name}” applied — {n} option(s) for the next download": "preset “{name}” diterapkan — {n} opsi untuk unduhan berikutnya",
  "presets could not be loaded, so there is nothing to diff against — retry from Settings → Presets.": "preset tidak bisa dimuat, jadi tidak ada pembanding — coba lagi dari Pengaturan → Preset.",
  "probe failed": "gagal memeriksa",
  "probe failed: {msg}": "gagal memeriksa: {msg}",
  "probing…": "memeriksa…",
  "quality": "kualitas",
  "queued": "dalam antrean",
  "reading the source…": "membaca sumber…",
  "removal is set — the bundled copy takes over on the next start": "penghapusan sudah diatur — salinan bawaan menggantikan saat mulai berikutnya",
  "removal is set — the downloaded copy goes at the next start": "penghapusan sudah diatur — salinan unduhan hilang saat start berikutnya",
  "remove the segments": "hapus segmennya",
  "removed from the list": "dihapus dari daftar",
  "restarting to install…": "memulai ulang untuk memasang…",
  "resume failed: {msg}": "gagal melanjutkan: {msg}",
  "retry": "coba lagi",
  "retry failed: {msg}": "gagal mencoba lagi: {msg}",
  "save failed: {msg}": "gagal menyimpan: {msg}",
  "saved": "disimpan",
  "saved in the app's folder — use Open or Share on a finished download": "tersimpan di folder aplikasi — pakai Buka atau Bagikan pada unduhan yang selesai",
  "saved where you can open it — Gallery → suravidl (audio: Music → suravidl)": "tersimpan di tempat yang bisa kamu buka — Gallery → suravidl (audio: Music → suravidl)",
  "saved “{name}” with {n} option(s): {keys}": "“{name}” tersimpan dengan {n} opsi: {keys}",
  "saved “{name}” — {n} option(s)": "“{name}” tersimpan — {n} opsi",
  "saving…": "menyimpan…",
  "search yt-dlp options": "cari opsi yt-dlp",
  "search — proxy, subtitle, sleep": "cari — proxy, subtitle, sleep",
  "seconds (0–30) · gentler on sites that rate-limit": "detik (0–30) · lebih lembut ke situs pembatas",
  "selected — press Save": "terpilih — tekan Simpan",
  "send it as: Authorization: Bearer <token>": "kirim sebagai: Authorization: Bearer <token>",
  "sent from your browser — pick a take": "dikirim dari browser — pilih satu",
  "set an option first — a preset needs at least one": "atur satu opsi dulu — preset butuh minimal satu",
  "sets {sets}": "menyetel {sets}",
  "shared link ready — pick a format": "tautan terkirim siap — pilih formatnya",
  "show entries": "tampilkan entri",
  "show every file this playlist downloaded": "tampilkan semua berkas yang diunduh daftar putar ini",
  "showing the last {shown} of {n}": "menampilkan {shown} terakhir dari {n}",
  "single file": "berkas tunggal",
  "size": "ukuran",
  "size unavailable": "ukuran tidak tersedia",
  "skip": "lewati",
  "skipped": "dilewati",
  "source readout": "bacaan sumber",
  "staged copy removed": "salinan tersiapkan dihapus",
  "status unavailable": "status tidak tersedia",
  "stop after N downloads · 0 = the whole list": "berhenti setelah N unduhan · 0 = seluruh daftar",
  "stopping…": "menghentikan…",
  "stored cookies deleted": "cookie tersimpan dihapus",
  "subtitle languages, comma separated": "bahasa subtitle, dipisah koma",
  "subtitles in {lang} (auto-generated) — click again to unpick": "subtitle {lang} (otomatis) — klik lagi untuk membatalkan",
  "subtitles in {lang} — click again to unpick": "subtitle {lang} — klik lagi untuk membatalkan",
  "subtitles: none picked": "subtitle: belum ada yang dipilih",
  "subtitles: {list}": "subtitle: {list}",
  "subtitles: {list} — not on this video": "subtitle: {list} — tidak ada di video ini",
  "suravidl {v} is available": "suravidl {v} tersedia",
  "suravidl {v} is available — you have {cur}": "suravidl {v} tersedia — kamu punya {cur}",
  "take": "pilihan",
  "take ready — set the deck, press START": "pilihan siap — atur opsi, tekan MULAI",
  "tap to collapse": "ketuk untuk menutup",
  "tap to show the whole message": "ketuk untuk menampilkan seluruh pesan",
  "test failed: {msg}": "pengujian gagal: {msg}",
  "testing…": "menguji…",
  "the app cache is already empty": "cache aplikasi sudah kosong",
  "the app's folder (reachable by file managers on this Android): {path}": "folder aplikasi (bisa dibuka pengelola berkas di Android ini): {path}",
  "the app's own folder (not browsable): {path}": "folder milik aplikasi (tidak bisa dijelajahi): {path}",
  "the brand's voice": "suara brand-nya",
  "the browser sent a video, but reading it failed": "browser mengirim video, tapi gagal membacanya",
  "the download failed": "unduhan gagal",
  "the download failed: {why}": "unduhan gagal: {why}",
  "the engine did not answer": "engine tidak menjawab",
  "the folder is empty": "foldernya kosong",
  "the house lamp": "lampu rumah ini",
  "the last step needs ffmpeg — audio “keep original” avoids the conversion": "langkah terakhir butuh ffmpeg — pilih audio “pertahankan asli” untuk menghindari konversi",
  "the certificate was issued for a different host name — the site's media server is misconfigured": "sertifikatnya diterbitkan untuk nama host lain — server media situs itu salah konfigurasi",
  "the secure connection could not be verified — a TLS-inspecting proxy can cause this": "koneksi aman tidak bisa diverifikasi — proxy yang memeriksa TLS bisa jadi penyebabnya",
  "the site presents a certificate this device does not trust (self-signed) — retry with certificate checks off if you trust it": "situs menyajikan sertifikat yang tidak dipercaya perangkat ini (self-signed) — coba lagi tanpa memeriksa sertifikat kalau kamu memercayainya",
  "the site's certificate has expired — its owner has to renew it; a browser can only open it if your network intercepts the connection": "sertifikat situsnya sudah kedaluwarsa — pemiliknya harus memperbaruinya; browser hanya bisa membukanya kalau jaringamu mencegat koneksinya",
  "the site's media server refuses requests that do not come from its page — open the video in the browser and pick the stream there, or use the extension": "server media situs itu menolak permintaan yang bukan dari halamannya — buka videonya di browser lalu pilih stream di sana, atau pakai ekstensi",
  "Download now": "Unduh sekarang",
  "Cobalt": "Cobalt",
  "Oxide": "Oksida",
  "Silver": "Perak",
  "Wallpaper": "Wallpaper",
  "Material You": "Material You",
  "a grading monitor": "monitor grading",
  "splicing tape": "pita sambung",
  "halide mono": "mono halida",
  "this phone did not return a wallpaper palette": "ponsel ini tidak memberi palet wallpaper",
  "the site did not send the intermediate certificate that proves its chain, so it cannot be verified — retry with certificate checks off if you trust it": "situs tidak mengirim sertifikat perantara yang membuktikan rantainya, jadi tidak bisa diverifikasi — coba lagi tanpa memeriksa sertifikat kalau kamu memercayainya",
  "the site does not advertise a size for this stream — the real size shows once the download starts": "situs tidak mencantumkan ukuran untuk stream ini — ukuran asli muncul saat unduhan dimulai",
  "the site is rate-limiting this address (429) — wait a bit, then try once more": "situs sedang membatasi permintaan dari alamat ini (429) — tunggu sebentar, lalu coba sekali lagi",
  "the site never answered in time — check the connection and retry": "situs tidak menjawab tepat waktu — periksa koneksi lalu coba lagi",
  "the site refused the request (403) — sign-in cookies or the Impersonate setting often fix this": "situs menolak permintaan (403) — cookie login atau pengaturan Impersonate biasanya mengatasi ini",
  "the site says this link does not exist (404) — check it was copied whole": "situs bilang tautan ini tidak ada (404) — pastikan tersalin utuh",
  "the site wants a signed-in session — load cookies in Settings → Authentication": "situsnya butuh sesi login — muat cookie di Pengaturan → Autentikasi",
  "the site's own choice of audio track": "trek audio pilihan situs",
  "the update download failed: {why}": "unduhan pembaruan gagal: {why}",
  "the update is downloaded and verified": "pembaruan sudah diunduh dan diverifikasi",
  "this file": "berkas ini",
  "this page has a player yt-dlp cannot read — press play there, then Scan": "halaman ini punya pemutar yang tidak bisa dibaca yt-dlp — tekan putar di sana, lalu Pindai",
  "Probe first — the app has to read the link before it can download it": "Cek dulu — aplikasi harus membaca tautannya sebelum bisa mengunduh",
  "this link cannot be read here — open it in the browser, press play, then Scan": "tautan ini tidak bisa dibaca di sini — buka di browser, tekan putar, lalu Pindai",
  "this link cannot be read here — open it in the browser, then hand the stream over with the extension": "tautan ini tidak bisa dibaca di sini — buka di browser, lalu serahkan stream-nya lewat ekstensi",
  "type a range like 1-5,8": "ketik rentang seperti 1-5,8",
  "unknown": "tidak diketahui",
  "unknown reason": "alasan tidak diketahui",
  "up to date": "terbaru",
  "update check failed: {msg}": "pemeriksaan pembaruan gagal: {msg}",
  "update failed: {msg}": "pembaruan gagal: {msg}",
  "updating…": "memperbarui…",
  "use my settings": "pakai setelanku",
  "verifying the download…": "memverifikasi unduhan…",
  "video + audio": "video + audio",
  "video only": "video saja",
  "video only — no sound": "video saja — tanpa suara",
  "video only — no sound available": "video saja — audio tidak tersedia",
  "video {codec}": "video {codec}",
  "video {i}/{n}": "video {i}/{n}",
  "what a video-only take pairs when it adds sound": "audio yang dipasangkan saat pilihan video-saja diberi suara",
  "what changed in this version": "apa yang berubah di versi ini",
  "what the browser extension sends": "yang dikirim ekstensi browser",
  "when unticked, a video download gets the site’s audio added automatically": "saat tidak dicentang, unduhan video otomatis ditambahi audio dari situsnya",
  "whole video": "video penuh",
  "with the archive on, a video that was already downloaded is skipped — forget its entry (or turn the archive off) to fetch it again": "saat arsip menyala, video yang sudah pernah diunduh dilewati — lupakan entrinya (atau matikan arsip) untuk mengunduhnya lagi",
  "won't ask about {v} again": "tidak akan menanya soal {v} lagi",
  "write .srt files": "tulis berkas .srt",
  "write the fields above into this preset": "tulis isian di atas ke preset ini",
  "write the player's clock into the clip end": "tulis jam pemutar ke akhir klip",
  "write the player's clock into the clip start": "tulis jam pemutar ke awal klip",
  "you have {v} · {when}": "kamu punya {v} · {when}",
  "you're on the latest version ({v})": "kamu di versi terbaru ({v})",
  "your pick for this site last time — click to arm it as the take": "pilihanmu untuk situs ini terakhir kali — klik untuk memilihnya",
  "your saved presets are not gone, they just could not be read": "preset tersimpanmu tidak hilang, hanya tidak bisa dibaca",
  "yt-dlp already latest ({v})": "yt-dlp sudah terbaru ({v})",
  "yt-dlp args: {args}": "argumen yt-dlp: {args}",
  "yt-dlp arguments for this download ": "Argumen yt-dlp untuk unduhan ini ",
  "yt-dlp itself": "yt-dlp itu sendiri",
  "yt-dlp tab →": "tab yt-dlp →",
  "yt-dlp updated → {v}": "yt-dlp diperbarui → {v}",
  "yt-dlp {v} is staged — restart to use it": "yt-dlp {v} sudah disiapkan — mulai ulang untuk memakainya",
  "{base} · downloaded and verified": "{base} · terunduh dan terverifikasi",
  "{count} picked": "{count} dipilih",
  "{count} picked of {total}": "{count} dipilih dari {total}",
  "{d} days ago": "{d} hari lalu",
  "{h} hours ago": "{h} jam lalu",
  "{i} of {n}": "{i} dari {n}",
  "{keys} — this download only": "{keys} — hanya unduhan ini",
  "{k} options set below": "{k} opsi disiapkan di bawah",
  "{label} · last used": "{label} · terakhir dipakai",
  "{lang} (auto)": "{lang} (otomatis)",
  "{links} pasted{skipped} — only 20 fit in one batch": "{links} ditempel{skipped} — hanya 20 muat dalam satu batch",
  "{m} minutes ago": "{m} menit lalu",
  "{name} preset": "preset {name}",
  "{n} files": "{n} berkas",
  "{n} items": "{n} item",
  "{n} jobs hidden by this filter": "{n} unduhan disembunyikan oleh filter ini",
  "{n} links": "{n} tautan",
  "{n} links queued": "{n} tautan masuk antrean",
  "{n} matches": "{n} cocok",
  "{n} min": "{n} menit",
  "{n} options": "{n} opsi",
  "{n} queued · {k} skipped: {err}": "{n} masuk antrean · {k} dilewati: {err}",
  "{n} skipped — not links": "{n} dilewati — bukan tautan",
  "{n} videos": "{n} video",
  "{pct}% of {size}": "{pct}% dari {size}",
  "· 1 entry": "· 1 entri",
  "· empty": "· kosong",
  "· {n} entries": "· {n} entri",
  "— age-restricted / private videos": "— video dengan batas usia / privat",
  "— apply a preset —": "— pakai preset —",
  "— fills these fields from a saved bundle": "— mengisi kolom ini dari bundel tersimpan",
  "— keeps the download options that differ from the defaults (subtitles, SponsorBlock, embeds, template, network…)": "— menyimpan opsi unduhan yang berbeda dari bawaan (subtitle, SponsorBlock, sematan, templat, jaringan…)",
  "— pick one on the Download tab → “This download only”": "— pilih satu di tab Unduh → “Hanya unduhan ini”",
  "— raw args are on in Settings → Advanced": "— argumen mentah menyala di Pengaturan → Lanjutan",
  "— rides every new download": "— ikut di setiap unduhan baru",
  "“{name}” (no longer exists)": "“{name}” (sudah tidak ada)",
  "“{name}” updated — {n} option(s)": "“{name}” diperbarui — {n} opsi",
  "… {n} more — tick the listed ones, or type a range like 501-600": "… {n} lagi — centang yang terdaftar, atau ketik rentang seperti 501-600",
  "…). Click an option below to add it.": "…). Klik opsi di bawah untuk menambahkannya.",
  "Concurrent downloads: {n}": "Unduhan bersamaan: {n}",
  "a preset needs a name": "preset perlu nama",
  "Delete the stored cookies from this device?": "Hapus cookie tersimpan dari perangkat ini?",
  "Forget archive entry {entry}": "Lupakan entri arsip {entry}",
  "Delete preset “{name}”": "Hapus preset “{name}”",
  "socks5://127.0.0.1:1080 (blank = direct)": "socks5://127.0.0.1:1080 (kosong = langsung)",
  "probe ready — the formats are below": "cek selesai — formatnya di bawah",
  "Clip start time": "Waktu mulai klip",
  "start 1:30": "mulai 1:30",
  "end 2:45": "akhir 2:45",
  "Retry failed ({n})": "Coba ulang yang gagal ({n})",
  "Delete filed files ({n})": "Hapus berkas selesai ({n})",
  "deletes the filed files from your downloads folder":
    "menghapus berkas selesai dari folder unduhan Anda",
  "Delete the {n} filed files?": "Hapus {n} berkas selesai?",
  "They leave your downloads folder.": "Berkas-berkas itu keluar dari folder unduhan Anda.",
  "Clear history ({n})": "Bersihkan riwayat ({n})",
  "clear the history — the files stay in your downloads folder":
    "bersihkan riwayat — berkasnya tetap di folder unduhan Anda",
  "Clear the history of {n} filed downloads?": "Bersihkan riwayat {n} unduhan selesai?",
  "The files stay in your downloads folder.": "Berkasnya tetap di folder unduhan Anda.",
  "history cleared": "riwayat dibersihkan",
  "Rename": "Ganti nama",
  "New name": "Nama baru",
  "rename the file and its subtitles together":
    "ganti nama berkas beserta subtitle-nya sekaligus",
  "renamed to {name}": "diganti nama menjadi {name}",
  "could not rename: {msg}": "gagal mengganti nama: {msg}",
  "The file on disk goes too.": "Berkas di disk ikut terhapus.",
  "installed": "terpasang",
  "not installed": "belum terpasang",
  "downloading… {pct}%": "mengunduh… {pct}%",
  "unpacking…": "membuka paket…",
  "download failed: {msg}": "unduhan gagal: {msg}",
  "Download ({size})": "Unduh ({size})",
  "the best quality needs it to join video and audio":
    "kualitas terbaik membutuhkannya untuk menggabungkan video dan audio",
  "a static build from ffmpeg-static, pinned by checksum":
    "build statis dari ffmpeg-static, dipatok dengan checksum",
  "no build for this platform ({p})": "tidak ada build untuk platform ini ({p})",
  "{n} running": "{n} berjalan",
  "nothing running": "tidak ada yang berjalan",
  "{n} filed": "{n} selesai",
  "{n} failed": "{n} gagal",
  "{n} downloads running": "{n} unduhan berjalan",
  "{n} downloads failed": "{n} unduhan gagal",
  "Paste a playlist or channel link": "Tempel tautan daftar putar atau kanal",
  "Nothing followed yet — how it works:": "Belum ada yang diikuti — cara kerjanya:",
  "Probe a playlist or channel link — the star appears on the result.":
    "Probe tautan daftar putar atau kanal — bintangnya muncul di hasilnya.",
  "Tap Follow — everything already in it is marked seen, so nothing old gets grabbed.":
    "Ketuk Ikuti — semua yang sudah ada ditandai terlihat, jadi yang lama tidak ikut terunduh.",
  "New videos arrive on their own — checks run while the app does.":
    "Video baru datang sendiri — pemeriksaan berjalan selama aplikasi hidup.",
  "audio": "audio",
  "Cut this take": "Potong take ini",
  "trim the file you are watching — no download":
    "potong berkas yang sedang Anda tonton — tanpa unduhan",
  "mark both ends first — in and out": "tandai kedua ujungnya dulu — awal dan akhir",
  "cut filed — {name}": "potongan tersimpan — {name}",
  "the cut failed: {msg}": "potongan gagal: {msg}",
  "clip {a}–{b}": "klip {a}–{b}",
  "in {a} — mark the out": "awal {a} — tandai akhirnya",
  "out {b} — mark the in": "akhir {b} — tandai awalnya",
  "following “{name}” — new videos will arrive on their own":
    "mengikuti “{name}” — video baru akan datang sendiri",
  "Delete the {n} filed downloads?": "Hapus {n} unduhan yang selesai?",
  "Their Gallery/Music copies go too.": "Salinan Gallery/Music-nya ikut terhapus.",
  "retrying {n}": "mencoba ulang {n}",
  "View log": "Lihat log",
  "Check first": "Periksa dulu",
  "Queue {n} checked": "Antre {n} terpilih",
  "checked and refused — tick it anyway if you know better":
    "dicek dan ditolak — centang saja kalau kamu tahu lebih baik",
  "include this link": "sertakan tautan ini",
  "queued for a check…": "menunggu pemeriksaan…",
  "Copy diagnostics": "Salin diagnostik",
  "Follow": "Ikuti",
  "Following": "Mengikuti",
  "Link": "Tautan",
  "Batch": "Batch",
  "Open Batch": "Buka Batch",
  "{n} links — better in Batch": "{n} tautan — lebih baik di Batch",
  "one per line — up to 20 per batch; Check first looks before anything queues":
    "satu per baris — maksimal 20 per batch; Periksa dulu sebelum ada yang masuk antrean",
  "Download modes": "Mode unduhan",
  "Paste up to 20 links, one per line": "Tempel maksimal 20 tautan, satu per baris",
  "Watch list": "Daftar pantau",
  "Follow a playlist or channel and its new videos arrive on their own — following starts from now, checks run while the app does.":
    "Ikuti daftar putar atau kanal dan video barunya datang sendiri — mengikuti dimulai dari sekarang, pemeriksaan berjalan selama aplikasi hidup.",
  "following “{name}” — new videos will arrive on their own":
    "mengikuti “{name}” — video baru akan datang sendiri",
  "could not follow: {msg}": "tidak bisa mengikuti: {msg}",
  "every {n}h": "tiap {n} jam",
  "never checked": "belum pernah diperiksa",
  "checked {when}": "diperiksa {when}",
  "{n} new": "{n} baru",
  "watch list: {n} new, {q} queued": "daftar pantau: {n} baru, {q} diantre",
  "watch list": "daftar pantau",
  "stop following “{name}”?": "berhenti mengikuti “{name}”?",
  "Diagnostics": "Diagnostik",
  "versions, the ffmpeg probe, settings (secrets redacted by the engine), the log tail — paste the whole block into a bug report":
    "versi, probe ffmpeg, pengaturan (rahasia disunting oleh mesin), ekor log — tempel seluruh blok ke laporan bug",
  "support info copied — paste it into the report":
    "info dukungan tersalin — tempel ke laporan",
  "could not copy — select the text and copy it by hand":
    "tidak bisa menyalin — pilih teksnya lalu salin manual",
  "could not build support info: {msg}": "tidak bisa membuat info dukungan: {msg}",
  "yt-dlp log": "log yt-dlp",
  "Refresh": "Muat ulang",
  "nothing logged yet — turn on Verbose log for the deep one": "belum ada catatan — nyalakan Verbose log untuk versi detailnya",
  "could not read the log: {msg}": "tidak bisa membaca log: {msg}",
  "what can go in the template": "apa saja yang bisa ditulis di templat",
  "The name is built from what the site says about the video. These are the fields worth knowing.":
    "Nama file disusun dari info yang diberikan situs tentang videonya. Ini kolom yang perlu diketahui.",
  "the video's title": "judul video",
  "who posted it": "siapa yang mengunggahnya",
  "the channel, when the site names one": "kanal, kalau situs menyebutkannya",
  "the site's own id (or a short hash for direct links) — what keeps two videos with the same title apart":
    "id dari situs (atau hash pendek untuk tautan langsung) — inilah yang membedakan dua video berjudul sama",
  "Preview:": "Pratinjau:",
  "If two videos share this name, the id is added before the extension.":
    "Jika dua video memakai nama yang sama, id akan disisipkan sebelum ekstensi.",
  "Not in the sample: {fields} — filled only when the site provides it.":
    "Tidak ada di contoh: {fields} — hanya terisi jika situs menyediakannya.",
  "Cannot be empty — Save will reject a blank template.":
    "Tidak boleh kosong — Simpan akan menolak templat kosong.",
  "Must contain %(ext)s for the file extension.":
    "Harus menyertakan %(ext)s untuk ekstensi file.",
  "Template is too long (max 200 characters).":
    "Templat terlalu panjang (maks 200 karakter).",
  "Use '/' for folders, not '\\'.":
    "Gunakan '/' untuk folder, bukan '\\'.",
  "Must be a relative path — remove the leading '/'.":
    "Harus berupa jalur relatif — hapus '/' di awal.",
  "Folder segments cannot be empty, '..', or a drive letter.":
    "Bagian folder tidak boleh kosong, '..', atau huruf drive.",
  "the file extension (required)": "ekstensi file (wajib)",
  "the date it was posted, as YYYYMMDD": "tanggal unggah, format YYYYMMDD",
  "the picture size, like 1920x1080": "ukuran gambar, misalnya 1920x1080",
  "the length in seconds": "durasi dalam detik",
  "its place in a playlist": "posisinya di dalam playlist",
  "the playlist it came from": "nama playlist asalnya",
  "Shaping a field": "Membentuk kolom",
  "cut the title to 100 bytes": "potong judul jadi 100 byte",
  "cut it to 40 characters": "potong jadi 40 karakter",
  "a folder inside the download folder, created if missing":
    "folder di dalam folder unduhan, dibuat kalau belum ada",
  "Without %(id)s, a collision with a different video gets the id slipped in before the extension, so nothing is overwritten.":
    "Tanpa %(id)s, benturan nama dengan video lain akan disisipi id sebelum ekstensi, jadi tidak ada yang tertimpa.",
  "waiting for space": "menunggu ruang kosong",
  "The disk is full — {free} free in {dir}, {needed} needed. Downloads continue by themselves once space is free.":
    "Disk penuh — tersisa {free} di {dir}, butuh {needed}. Unduhan akan lanjut otomatis setelah ada ruang kosong.",
  "Search queue…": "Cari antrean…",
  "Search queue": "Cari antrean",
  "Sort queue": "Urutkan antrean",
  "Newest first": "Terbaru dulu",
  "Oldest first": "Terlama dulu",
  "Largest first": "Terbesar dulu",
  "Name A–Z": "Nama A–Z",
  "No downloads match \"{q}\".": "Tidak ada unduhan yang cocok dengan \"{q}\".",
  "Don't download a video you already have": "Jangan unduh video yang sudah kamu punya",
  "matched by the site's own id — the earlier file must still be on disk":
    "dicocokkan lewat id situs — file sebelumnya harus masih ada di disk",
  "What these do": "Apa fungsi ini",
  "what the network controls do": "apa fungsi kontrol jaringan",
  "The four dials behind how downloads use the network.":
    "Empat pengatur cara unduhan memakai jaringan.",
  "Splits one video into pieces and fetches several at once. Faster on large HLS/DASH streams; on a slow or strict site, 1 is safest.":
    "Memecah satu video menjadi beberapa bagian dan mengunduhnya sekaligus. Lebih cepat untuk stream HLS/DASH besar; di situs yang lambat atau ketat, 1 paling aman.",
  "How many times a failed request is tried again before the download gives up. Helps on a flaky connection; an expired link still needs a fresh page.":
    "Berapa kali permintaan yang gagal dicoba lagi sebelum unduhan menyerah. Berguna di koneksi tidak stabil; tautan yang kedaluwarsa tetap perlu halaman baru.",
  "A ceiling in bytes per second — 500K or 2M — so downloads leave room for browsing and calls. Blank means no limit.":
    "Batas dalam byte per detik — 500K atau 2M — supaya unduhan menyisakan ruang untuk browsing dan panggilan. Kosong berarti tanpa batas.",
  "Routes downloads through an HTTP or SOCKS5 proxy, written like socks5://127.0.0.1:1080. Blank connects directly.":
    "Melewatkan unduhan lewat proxy HTTP atau SOCKS5, ditulis seperti socks5://127.0.0.1:1080. Kosong berarti koneksi langsung.",
  "Saved changes apply to downloads that start after you press Save.":
    "Perubahan yang disimpan berlaku untuk unduhan yang mulai setelah kamu menekan Simpan.",
  "Proxy": "Proksi",
  "update available: {version}": "pembaruan tersedia: {version}",
  "Update ({size})": "Perbarui ({size})",
  "newer build available: {version} — it comes with a suravidl update":
    "build lebih baru tersedia: {version} — hadir lewat pembaruan suravidl",
  "How do I install or update ffmpeg?":
    "Bagaimana cara memasang atau memperbarui ffmpeg?",
  "ffmpeg joins separate picture and sound into one file (and handles audio conversions). The phone app already ships it; on desktop, Settings → General → ffmpeg shows Download (~25 MB) when it is missing. Once installed, Check now asks whether a newer build is out, Update installs a newer build this app can verify, and Remove deletes only the app's own copy (a system ffmpeg is left untouched). Only builds verified against their fingerprint are installed.":
    "ffmpeg menggabungkan gambar dan suara yang terpisah menjadi satu berkas (dan menangani konversi audio). Aplikasi ponsel sudah menyertakannya; di desktop, Pengaturan → Umum → ffmpeg menampilkan Unduh (~25 MB) saat belum terpasang. Setelah terpasang, Cek sekarang menanyakan apakah ada build lebih baru, Perbarui memasang build lebih baru yang bisa diverifikasi aplikasi ini, dan Hapus hanya menghapus salinan milik aplikasi (ffmpeg sistem tidak disentuh). Hanya build yang lolos pemeriksaan sidik jarinya yang dipasang.",
  "What do the Network settings do?":
    "Apa fungsi pengaturan Jaringan?",
  "Settings → Network holds Parallel fragments (pieces fetched at once for HLS/DASH streams; 1 is safest), Retries (tries again on a flaky connection), Speed limit (e.g. 500K or 2M; blank = unlimited) and Proxy (http:// or socks5://; blank = direct). The ? beside “What these do” opens the full manual; saved changes apply to downloads that start afterwards.":
    "Pengaturan → Jaringan berisi Fragmen paralel (bagian yang diambil sekaligus untuk stream HLS/DASH; 1 paling aman), Percobaan ulang (mencoba lagi di koneksi tidak stabil), Batas kecepatan (mis. 500K atau 2M; kosong = tanpa batas), dan Proksi (http:// atau socks5://; kosong = langsung). Tanda ? di samping “Apa fungsi ini” membuka panduan lengkapnya; perubahan yang disimpan berlaku untuk unduhan yang mulai sesudahnya.",
  "The window appears before the app is ready — is that normal?":
    "Jendela muncul sebelum aplikasi siap — apakah itu normal?",
  "Yes: the window opens straight away while the engine starts behind it, so a second of the app's name on your theme background is expected (on a Mac, the app also no longer unpacks itself on every launch). If the engine ever fails to start, the window shows the reason instead of sitting blank.":
    "Ya: jendela langsung terbuka sementara engine menyala di belakangnya, jadi tampilan singkat nama aplikasi di atas latar temamu itu wajar (di Mac, aplikasi juga tidak lagi membongkar dirinya setiap kali dibuka). Jika engine gagal menyala, jendela akan menampilkan alasannya alih-alih diam kosong.",
  "Choose your download folder": "Pilih folder unduhanmu",
  "Type a path or press Browse… in the desktop app, then Save. New downloads use it right away; anything already running finishes where it started.":
    "Ketik path atau tekan Telusuri… di aplikasi desktop, lalu Simpan. Unduhan baru langsung memakainya; yang sudah berjalan selesai di folder awalnya.",
  "ffmpeg joins picture and sound": "ffmpeg menggabungkan gambar dan suara",
  "On desktop, Download fetches a verified build (~25 MB) when missing; Check now, Update and Remove manage the app's own copy without touching a system ffmpeg.":
    "Di desktop, Unduh mengambil build terverifikasi (~25 MB) saat belum ada; Cek sekarang, Perbarui, dan Hapus mengelola salinan aplikasi tanpa menyentuh ffmpeg sistem.",
  "Network controls, explained": "Penjelasan kontrol jaringan",
  "Parallel fragments, Retries, Speed limit and Proxy live here — press ? for the full manual on what each dial changes.":
    "Fragmen paralel, Percobaan ulang, Batas kecepatan, dan Proksi ada di sini — tekan ? untuk panduan lengkap fungsi masing-masing.",
  "suravidl": "suravidl",
  "yt-dlp": "yt-dlp",
  "M4A": "M4A",
  "MP3": "MP3",
  "MP3 320k": "MP3 320k",
  "MP3 128k": "MP3 128k",
  "FLAC lossless": "FLAC lossless",
  "Opus (native)": "Opus (asli)",
  "LIVE": "LIVE",
  "live stream — it records until you stop it": "siaran langsung — direkam sampai kamu menghentikannya",
  " record from the beginning ": " rekam dari awal ",
  "format": "format",
  "Studio": "Studio",
  "Preset ": "Preset ",
  "SponsorBlock": "SponsorBlock",
  "Title and artist — this download only": "Judul dan artis — hanya unduhan ini",
  "renames the file and writes the tags — leave blank to keep what the site says": "mengubah nama berkas dan menulis tag — kosongkan untuk mengikuti info situs",
  " Split into one file per chapter ": " Pisah jadi satu berkas per bab ",
  "MKV — remux": "MKV — remux",
  "Retry failed": "Coba ulang yang gagal",
  "Delete filed files": "Hapus berkas selesai",
  "Clear history": "Bersihkan riwayat",
  "AMOLED": "AMOLED",
  "Amber": "Amber",
  "English": "English",
  "Indonesia": "Indonesia",
  " A link shared to the app downloads at once (Android) ": " Tautan yang dibagikan ke aplikasi langsung diunduh (Android) ",
  "ffmpeg": "ffmpeg",
  "%(uploader)s - %(title)s.%(ext)s": "%(uploader)s - %(title)s.%(ext)s",
  "channel/%(title).100B [%(id)s].%(ext)s": "channel/%(title).100B [%(id)s].%(ext)s",
  "Android": "Android",
  "Geo": "Geo",
  "extractor:key=value": "extractor:key=value",
  "--exec": "--exec",
  "All yt-dlp options": "Semua opsi yt-dlp",
  "FAQ": "FAQ",
  "tutorial": "tutorial",
  "title": "judul",
  "artist": "artis",
  "Title": "Judul",
  "Artist": "Artis",
  "Reddit share links (“/s/” shortcuts) only open in a browser — open it once, copy the full address (it becomes /r/…/comments/…), and paste that":
    "Tautan bagikan Reddit (pintasan “/s/”) hanya terbuka di browser — buka sekali, salin alamat lengkapnya (menjadi /r/…/comments/…), lalu tempel itu",
  "the phone's ffmpeg can't convert subtitles for this container — set Subtitles to “Download as files (.vtt)” in Settings or use the MKV container, then retry":
    "ffmpeg di ponsel tidak bisa mengonversi subtitle untuk wadah ini — atur Subtitle ke “Unduh sebagai berkas (.vtt)” di Pengaturan atau gunakan wadah MKV, lalu coba lagi",
  "your device is out of storage — free some space (Settings → Device shows what is using it), then retry":
    "penyimpanan perangkatmu penuh — kosongkan sebagian ruang (Pengaturan → Perangkat menampilkan pemakaiannya), lalu coba lagi",
  "the download drive is out of space — free some space on the download drive, then retry":
    "ruang drive unduhan penuh — kosongkan sebagian ruang di drive unduhan, lalu coba lagi",
  "the thumbnail could not be embedded — this phone's ffmpeg cannot read its image format; the video itself is fine":
    "thumbnail tidak bisa disematkan — ffmpeg di ponsel ini tidak bisa membaca format gambarnya; videonya sendiri aman",
  "{n} stopped": "{n} berhenti",
  "could not clear: {msg}": "tidak bisa membersihkan: {msg}",
  "this job only — the setting stays as it is": "hanya tugas ini — pengaturan tetap seperti semula",
  "Check the link and queue best quality right away": "Periksa tautan lalu langsung antre kualitas terbaik",
  "Checking link…": "Memeriksa tautan…",
  "Release notes are in English": "Catatan rilis dalam bahasa Inggris",
  "Metadata: use my settings": "Metadata: ikuti pengaturan",
  "Thumbnail: use my settings": "Thumbnail: ikuti pengaturan",
  "cannot reach the engine ({why}) — retrying…": "tidak bisa menghubungi engine ({why}) — mencoba lagi…",
  "you have v{v} · offline": "versi kamu v{v} · luring",
  "you have v{v}": "versi kamu v{v}",
  "Open Settings → Advanced →": "Buka Pengaturan → Lanjutan →",
  "Stopped": "Berhenti",
  "Look & language · applies immediately": "Tampilan & bahasa · langsung berlaku",
  "Discard": "Batalkan",
  "Unsaved changes · applies to new downloads": "Perubahan belum disimpan · berlaku untuk unduhan baru",
  "changes discarded": "perubahan dibatalkan",
  "Duplicate handling": "Penanganan duplikat",
  "Skip if the file is still in my folder": "Lewati jika berkas masih ada di folder",
  "Always skip previously downloaded (archive)": "Selalu lewati yang pernah diunduh (arsip)",
  "Off — always download again": "Mati — selalu unduh ulang",
  "remembered even if you move or delete the file": "tetap diingat meski berkas dipindah atau dihapus",
  "downloads the video again even if it already exists": "mengunduh ulang video meski berkas sudah ada",
  "Open Authentication →": "Buka Autentikasi →",
  "Open in browser": "Buka di browser",
  "{bytes} saved": "{bytes} tersimpan",
  "Pause all": "Jeda semua",
  "Pause all ({n})": "Jeda semua ({n})",
  "Resume all": "Lanjutkan semua",
  "Resume all ({n})": "Lanjutkan semua ({n})",
  "paused {n}": "{n} dijeda",
  "resumed {n}": "{n} dilanjutkan",
  "Preset for this batch": "Preset untuk batch ini",
  "Use my settings": "Ikuti pengaturan",
  "Default preset: {name}": "Preset bawaan: {name}",
  "Duration": "Durasi",
  "1 item": "1 item",
  "1 selected": "1 dipilih",
  "{n} selected": "{n} dipilih",
  "START · {n} items": "MULAI · {n} item",
  "START · {n} selected": "MULAI · {n} dipilih",
  "START · playlist": "MULAI · daftar putar",
  "{pick} · {sel}": "{pick} · {sel}",
  "Paste": "Tempel",
  "Paste link from clipboard": "Tempel tautan dari papan klip",
  "Clear link": "Hapus tautan",
  "clipboard unavailable — press Ctrl/Cmd+V in the box": "papan klip tidak tersedia — tekan Ctrl/Cmd+V di kotak",
  "Drop link to probe — or multiple links for Batch": "Jatuhkan tautan untuk diperiksa — atau beberapa tautan untuk Batch",
  "clip cleared": "klip dihapus",
  "Keyboard shortcuts": "Pintasan keyboard",
  "Enter probes the link; Ctrl/Cmd+Enter checks and downloads best quality right away; / focuses the link or search box; Alt+1–4 switches tabs; Ctrl/Cmd+S saves Settings; ? opens shortcuts help; Esc closes any dialog.": "Enter memeriksa tautan; Ctrl/Cmd+Enter langsung memeriksa dan mengunduh kualitas terbaik; / memfokuskan kotak tautan atau pencarian; Alt+1–4 berpindah tab; Ctrl/Cmd+S menyimpan Pengaturan; ? membuka bantuan pintasan; Esc menutup dialog.",
  "Find a setting": "Cari pengaturan",
  "Find a setting… (e.g. proxy, subtitles, cookies)": "Cari pengaturan… (mis. proxy, takarir, cookie)",
  "No matching settings": "Tidak ada pengaturan yang cocok",
  "{n} running · {speed}": "{n} berjalan · {speed}",
  "Defaults": "Bawaan",
  "Reset to defaults": "Kembalikan ke bawaan",
  "Resets download, media, network and yt-dlp options to defaults. Your folder, theme, language and cookies stay as they are.": "Mengembalikan opsi unduhan, media, jaringan, dan yt-dlp ke bawaan. Folder, tema, bahasa, dan cookie tetap disimpan.",
  "Reset download and yt-dlp settings to defaults? Your folder, theme, and cookies stay as they are.": "Kembalikan pengaturan unduhan dan yt-dlp ke bawaan? Folder, tema, dan cookie tetap disimpan.",
  "Settings reset to defaults": "Pengaturan dikembalikan ke bawaan",
  "Already saved": "Sudah tersimpan",
  "Recent links": "Tautan terbaru",
  "Clear recent": "Hapus riwayat",
  "recent links cleared": "riwayat tautan dihapus",
  "Probe (Enter)": "Cek (Enter)",
  "Download now (Ctrl+Enter)": "Unduh sekarang (Ctrl+Enter)",
  "Save (Ctrl+S)": "Simpan (Ctrl+S)",
  "Mark trim start": "Tandai awal potongan",
  "Mark trim end": "Tandai akhir potongan",
  "More options": "Opsi lainnya",
  "Less options": "Sembunyikan opsi"
} };
/* i18n-dicts:end */
let LANG = CFG.language === "id" ? "id" : "en";

function t(s, vars) {
  const dict = STRINGS[LANG] || null;
  let out = (dict && dict[s] != null) ? dict[s] : s;
  if (vars) {
    for (const k in vars) out = out.split("{" + k + "}").join(String(vars[k]));
  }
  return out;
}

/** Everything static in the page: text (data-i18n), titles, aria-labels and
 *  placeholders. One pass over what the markup declares, run at boot and on
 *  every language switch. */
function applyStaticI18n(root) {
  const scope = root || document;
  scope.querySelectorAll("[data-i18n]").forEach((n) => {
    n.textContent = t(n.dataset.i18n);
  });
  scope.querySelectorAll("[data-i18n-title]").forEach((n) => {
    n.title = t(n.dataset.i18nTitle);
  });
  scope.querySelectorAll("[data-i18n-aria]").forEach((n) => {
    n.setAttribute("aria-label", t(n.dataset.i18nAria));
  });
  scope.querySelectorAll("[data-i18n-ph]").forEach((n) => {
    n.placeholder = t(n.dataset.i18nPh);
  });
}

/** The document-level facts a language switch moves: the lang attribute
 *  (screen readers, hyphenation) and the window title. */
function applyLanguageChrome() {
  document.documentElement.lang = LANG;
  document.title = t("suravidl");
  if (typeof updateDocumentTitle === "function" && LAST_JOBS && LAST_JOBS.length) {
    updateDocumentTitle(LAST_JOBS);
  }
}

const ACTIVE = new Set(["queued", "downloading", "merging"]);
// v0.40.2 "the sieve": the queue's view filter. Filed and failed are exact
// sets; ANY other state counts as active — a state the sieve has not met
// yet must never vanish silently from the view that promises "in play".
const QUEUE_BUCKETS = {
  filed: ["completed"],
  error: ["error", "interrupted"],
  // stopped, not running: a cancelled or paused row used to fall through to
  // "active" and claim the amber running lamp (v0.47.31 audit)
  stopped: ["cancelled", "paused"],
};
let QFILTER = "all";   // session-only: a filter that survives a reload is a trap
let QSEARCH = "";      // session-only: search words over LAST_JOBS
let QSORT = "new";     // session-only: new | old | big | name
let DESKTOP = false;
let APP_INFO = null;   // /app/info payload (desktop capabilities)

/* ---------- drawn icons (the sprite lives in index.html) ---------- */
const _ICO_TPL = new Map();

/** `ico("play")` → a span the CSS sizes; one stroke system, no emoji. */
function ico(name) {
  // v0.46.10 audit B/F8: every call site passes a literal today, but a
  // helper that concatenates a name into innerHTML is a sink waiting for
  // one dynamic call — only sprite ids ever reach the string.
  const id = /^[a-z0-9-]{1,24}$/.test(name) ? name : "info";
  let tpl = _ICO_TPL.get(id);
  if (!tpl) {
    tpl = document.createElement("span");
    tpl.className = "ico";
    tpl.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-' +
      id + '"/></svg>';
    _ICO_TPL.set(id, tpl);
  }
  return tpl.cloneNode(true);
}

/* ---------- the human voice of an engine error ---------- */
/** yt-dlp explains failures in its own dialect ("ERROR: unable to download
 *  video data: HTTP Error 403: Forbidden"). The first line a person reads
 *  says what it MEANS; the raw text stays one tap away (v0.37.0).
 *
 *  The engine leads when it has a structured verdict: detail.unsupported
 *  means "this site needs the sniffer" and must never be re-guessed into
 *  some other story. (v0.38.6: a bare `age` alternative matched "page",
 *  so every unsupported-URL line read as a sign-in wall — the summary and
 *  the details disagreed, and the summary was wrong.) */
function humanErr(s, detail, url) {
  s = String(s == null ? "" : s);
  // one need, two truths (v0.46.16): the phone carries its own browser
  // and Scan; the desktop's catcher is the companion extension.
  const phone = !!(typeof window !== "undefined" && window.AndroidHost);
  if (detail && detail.unsupported) {
    // a TikTok photo post is not a video at all — say that, not "no
    // extractor" (owner report, 2026-10-10)
    if (/photo post|tiktok[^\s"']*\/photo\//i.test(s + " " + String((detail && detail.hint) || "")))
      return phone
        ? t("this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; open it in the browser and Scan — the audio may be catchable")
        : t("this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; play it in your browser — the extension may catch its audio");
    return phone
      ? t("no extractor knows this page — open it in the browser, press play, then Scan for the stream")
      : t("no extractor knows this page — play it in your browser, then hand the stream over with the extension");
  }
  if (/HTTP Error 404|not found|does not exist/i.test(s)) {
    // Reddit's /s/ "share" links resolve only inside a browser (a session
    // flow a downloader never gets); fetching one returns the 404 that
    // this arm used to misread as "you copied it wrong" (2026-10-10).
    if (/reddit\.com\/[^\s"']*\/s\//i.test(String(url || "") + " " + s))
      return t("Reddit share links (“/s/” shortcuts) only open in a browser — open it once, copy the full address (it becomes /r/…/comments/…), and paste that");
    return t("the site says this link does not exist (404) — check it was copied whole");
  }
  if (/HTTP Error 403|forbidden/i.test(s))
    return t("the site refused the request (403) — sign-in cookies or the Impersonate setting often fix this");
  if (/HTTP Error 429|too many requests/i.test(s))
    return t("the site is rate-limiting this address (429) — wait a bit, then try once more");
  if (/\/404\.html|hotlink|referer|referrer/i.test(s)) {
    // the CDN answers a bare request with a redirect to its 404 page: the
    // stream only exists for requests that come from the page (v0.47.19)
    return t("the site's media server refuses requests that do not come from its page — open the video in the browser and pick the stream there, or use the extension");
  }
  if (/unsupported url|no (suitable )?extractor/i.test(s)) {
    if (/photo post|tiktok[^\s"']*\/photo\//i.test(s))
      return phone
        ? t("this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; open it in the browser and Scan — the audio may be catchable")
        : t("this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; play it in your browser — the extension may catch its audio");
    return phone
      ? t("no extractor knows this page — open it in the browser, press play, then Scan for the stream")
      : t("no extractor knows this page — play it in your browser, then hand the stream over with the extension");
  }
  if (/\bsign[ -]?in\b|\blog[ -]?in\b|login required|private video|\bage\b/i.test(s))
    return t("the site wants a signed-in session — load cookies in Settings → Authentication");
  if (/encoder not found/i.test(s))
    return t("the phone's ffmpeg can't convert subtitles for this container — set Subtitles to \u201cDownload as files (.vtt)\u201d in Settings or use the MKV container, then retry");
  if (/no space left|errno 28|disk (is )?full|not enough (free )?space/i.test(s))
    return phone
      ? t("your device is out of storage — free some space (Settings → Device shows what is using it), then retry")
      : t("the download drive is out of space — free some space on the download drive, then retry");
  if (/timed? ?out|timeout/i.test(s))
    return t("the site never answered in time — check the connection and retry");
  // local/network failures had no arm, so the fallback echoed the raw line
  // into the "human" slot — the queue showed the same red sentence twice
  // (queue critique, 2026-10-11)
  if (/failed to resolve|name or service not known|nodename nor servname/i.test(s))
    return t("the engine could not find that address — check the link is spelled whole, then retry");
  if (/connection refused|errno 111|network is unreachable|errno 101|no route to host|connection reset|errno 104/i.test(s))
    return t("the engine could not reach that address — check the connection, then retry");
  if (/certificate|SSL/i.test(s)) {
    // v0.47.19 "the witness": the old arm guessed "TLS-inspecting proxy" for
    // every certificate failure. Expired, self-signed and mismatched
    // certificates are the site's own doing — say which one it is.
    if (/has expired|expired certificate|certificate expired/i.test(s))
      return t("the site's certificate has expired — its owner has to renew it; a browser can only open it if your network intercepts the connection");
    if (/self-signed/i.test(s))
      return t("the site presents a certificate this device does not trust (self-signed) — retry with certificate checks off if you trust it");
    if (/local issuer|unknown ca|unable to (get|verify)/i.test(s))
      return t("the site did not send the intermediate certificate that proves its chain, so it cannot be verified — retry with certificate checks off if you trust it");
    if (/hostname|subject name|doesn't match|no alternative certificate/i.test(s))
      return t("the certificate was issued for a different host name — the site's media server is misconfigured");
    return t("the secure connection could not be verified — a TLS-inspecting proxy can cause this");
  }
  if (/unable to embed using|embed thumbnail/i.test(s))
    return t("the thumbnail could not be embedded — this phone's ffmpeg cannot read its image format; the video itself is fine");
  if (/ffmpeg/i.test(s))
    return t("the last step needs ffmpeg — audio “keep original” avoids the conversion");
  const line = s.split("\n")[0];
  return line.length > 140 ? line.slice(0, 140) + "…" : (line || "the download failed");
}

/* ---------- the scope strip: instruments that read the source ---------- */
/** data-state drives the lamps and the reading colours (style.css). */
let SCOPE_LAST = null;   // the last call, replayable for a language switch
function setScopes(state, read) {
  const strip = $("scopeStrip");
  if (!strip) return;
  SCOPE_LAST = { state: state, read: read };
  strip.dataset.state = state;
  if (read) {
    if (read.src != null) $("scopeSrc").textContent = read.src;
    if (read.fmt != null) $("scopeFmt").textContent = read.fmt;
    if (read.size != null) $("scopeSize").textContent = read.size;
    // the say line is our own words (the rest is site data) — translated at
    // the one place it is painted, so a stored call re-translates on replay
    if (read.say != null) $("scopeSay").textContent = t(read.say);
  }
}

/** Per-site livery: the probe card takes a tint from the source (v0.37.0). */
function liveryOf(extractor) {
  const e = String(extractor || "").toLowerCase();
  for (const key of ["youtube", "twitter", "vimeo", "instagram", "tiktok"]) {
    if (e.indexOf(key) !== -1) return key;
  }
  return "";
}

/** Human-readable extractor label for chips and scopes (e.g. youtube:tab → YouTube). */
function displayExtractor(extractor) {
  const raw = String(extractor || "").trim();
  if (!raw) return "";
  const base = raw.replace(/:(?:tab|playlist)$/i, "");
  const NAMES = {
    youtube: "YouTube",
    twitter: "X / Twitter",
    tiktok: "TikTok",
    instagram: "Instagram",
    vimeo: "Vimeo",
    facebook: "Facebook",
    reddit: "Reddit",
    twitch: "Twitch",
    soundcloud: "SoundCloud",
    bandcamp: "Bandcamp",
    dailymotion: "Dailymotion",
    bilibili: "Bilibili",
  };
  return NAMES[base.toLowerCase()] || base;
}

/* ---------- the transport: arm a take, then commit it (v0.37.0) ---------- */
/** Choosing and downloading used to be the same click on eleven controls.
 *  The deck now works like a room: picks ARM a take (one at a time — the
 *  newest arm replaces the old), the START lamp commits it, and a commit
 *  spends the take (one-shot, like the patch bay below). */
let TAKE = { fmt: null, preset: null, label: "" };
// v0.40.1 — the audio dial: "" = the site's own pick, else a language code
let AUDIO_LANG = "";
// v0.40.4 — the marks: the media element the player modal holds, if any
let PLAY_NODE = null;
let PLAY_JOB = null;         // v0.46.9: the take the player is showing
let PLAY_MARK = { in: "", out: "" };   // player-local marks (never touch #ovClip*)
let QUALITY_EST = {};   // v0.40.5: per-probe sizes, keyed by quality chip
let LAST_PROBE = null;  // {url, info} — the on-deck readout, for relabelling
let LAST_FAIL = null;   // {msg, detail} — the last probe failure, same reason
let LAST_JOBS = [];     // the last queue snapshot (the bins rail replays it)
let LAST_DISK = null;     // the last /health disk reading, for relabelling

function armTake(pick, label, btn) {
  if (!pick) return;
  if (TAKE.fmt === pick || TAKE.preset === pick) {
    // tapping the armed pick again disarms it
    TAKE.fmt = null;
    TAKE.preset = null;
    TAKE.label = "";
  } else if (pick.indexOf("audio-") === 0) {
    TAKE.fmt = null;
    TAKE.preset = pick;
    TAKE.label = label || pick.replace(/^audio-/, "");
  } else {
    TAKE.preset = null;
    TAKE.fmt = pick;
    TAKE.label = label || pick;
  }
  renderTake();
}

function renderTake() {
  const say = $("takeSay");
  const lamp = $("bestBtn");
  if (!say || !lamp) return;
  const armed = TAKE.fmt || TAKE.preset;
  const pl = typeof playlistMode === "function" && playlistMode();
  if (pl) {
    const total = (PLAYLIST && PLAYLIST.count) || (typeof pickedBoxes === "function" ? pickedBoxes().length : 0);
    const text = typeof playlistFieldText === "function" ? playlistFieldText() : "";
    const want = text && typeof parseItemRange === "function" ? parseItemRange(text) : null;
    const junk = !!(text && want === null);
    const none = !!(PLAYLIST_NONE && !text);
    const count = want ? want.size : 0;
    const url = ($("url") && $("url").value.trim()) || "";
    const canStart = !!(url && PROBE_OK_URL === url && !junk && !none);
    if (junk) {
      say.textContent = t("fix the range");
      say.classList.remove("set");
      lamp.textContent = t("fix the range");
      lamp.disabled = true;
    } else if (none) {
      say.textContent = t("pick items first");
      say.classList.remove("set");
      lamp.textContent = t("pick items first");
      lamp.disabled = true;
    } else if (text) {
      const sel = count === 1 ? t("1 selected") : t("{n} selected", { n: count });
      say.textContent = TAKE.preset
        ? t("{pick} · {sel}", { pick: t(TAKE.label || "audio"), sel })
        : sel;
      say.classList.toggle("set", true);
      lamp.textContent = t("START · {n} selected", { n: count });
      lamp.disabled = !canStart;
    } else {
      const all = total === 1 ? t("1 item") : t("{n} items", { n: total });
      say.textContent = TAKE.preset
        ? t("{pick} · {sel}", { pick: t(TAKE.label || "audio"), sel: all })
        : all;
      say.classList.toggle("set", !!TAKE.preset);
      lamp.textContent = total
        ? t("START · {n} items", { n: total })
        : t("START · playlist");
      lamp.disabled = !canStart;
    }
  } else {
    // v0.46.8: the transport take is a glance, not a sentence — "audio ·
    // keep original" truncated to "audio · k…" on a phone; the START button
    // already spells the full take, so the reading just says "audio"
    say.textContent = armed
      ? (TAKE.preset
          ? (TAKE.label === "keep original" ? t("audio")
             : t("audio · {label}", { label: t(TAKE.label) }))
          : t(TAKE.label))
      : t("best available");
    say.classList.toggle("set", !!armed);
    lamp.textContent = armed
      ? t("START · {label}", { label: t(TAKE.label || "take") })
      : t("START · best");
  }
  // the armed pick stays lit wherever it lives (chips, format rows, audio) —
  // and ONLY the armed one: a commit spends the take and every light goes out
  document.querySelectorAll("[data-pick]").forEach((b) => {
    const on = b.dataset.pick === armed;
    b.classList.toggle("picked", on);
    // v0.46.8: the light gets a voice too (the chips' own pattern)
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

async function commitTake(btn) {
  btn = btn || $("bestBtn");
  const url = $("url").value.trim();
  if (PROBE_OK_URL !== url) {
    toast(t("Probe first — the app has to read the link before it can download it"), "bad");
    $("probeBtn").focus();
    return;
  }
  const ok = playlistMode()
    ? await startJob(url, null, TAKE.preset, true, btn)
    : await startJob(url, TAKE.fmt, TAKE.preset, false, btn);
  if (ok) {
    TAKE.fmt = null;
    TAKE.preset = null;
    TAKE.label = "";
    renderTake();
  }
}

/* ---------- toasts ---------- */
/** Keep the toast lane clear of the functional strips that are ACTUALLY
 *  docked at the bottom right now — the transport once it pins (it is
 *  sticky, so at the top of a page it is not down there), the settings
 *  Save strip once it docks. Nothing docked: the lane falls back — just
 *  above the tab bar on a phone, the corner on desktop. Measured at every
 *  width (v0.39.13: the desktop's fixed lifts — 86px, 150px on Settings —
 *  left the lane hovering "like it's floating"). */
function syncToastLane() {
  const host = $("toasts");
  if (!host) return;
  const vh = window.innerHeight;
  let top = Infinity;
  for (const el of document.querySelectorAll(".transport, #panel-settings .modal-foot, #panel-ytdlp .foot-row")) {
    const r = el.getBoundingClientRect();
    if (r.height < 8 || r.top > vh || r.bottom < 0) continue;   // hidden or gone
    if (r.bottom < vh - 140) continue;                          // in the flow, not docked
    top = Math.min(top, r.top);
  }
  if (top === Infinity) host.style.removeProperty("--toast-lift");
  else host.style.setProperty("--toast-lift", Math.round(vh - (top - 8)) + "px");
}
window.addEventListener("resize", syncToastLane, { passive: true });
// capture: the phone panels can be their own scroll containers
// the audit: measuring the docked furniture on every scroll tick forces
// synchronous layout per frame — the lane wakes at most once per frame
let toastLaneRaf = 0;
window.addEventListener("scroll", () => {
  if (toastLaneRaf || !$("toasts").children.length) return;
  toastLaneRaf = requestAnimationFrame(() => {
    toastLaneRaf = 0;
    syncToastLane();
  });
}, { passive: true, capture: true });

/** msg, kind ("ok" | "bad" | "info"), and optionally:
 *  - sticky:  do not time out; it stays until dismissed (an update notice)
 *  - actions: [{label, prime, onClick}] — real choices on the toast itself.
 *  The buttons stop the click from bubbling, so tapping one runs it and
 *  dismisses the toast, while a plain toast still dismisses on any tap. */
function toast(msg, kind = "ok", opts) {
  const key = opts && opts.key ? String(opts.key) : "";
  const lane = $("toasts");
  if (key && lane && lane.querySelectorAll) {
    const existing = [...lane.querySelectorAll(".toast")]
      .find((n) => n.dataset && n.dataset.toastKey === key && !n.classList.contains("leaving"));
    if (existing) {
      existing.className = "toast " + kind;
      if (existing.dataset) existing.dataset.sticky = (opts && opts.sticky) ? "1" : "";
      const msgEl = existing.querySelector(".tmsg");
      if (msgEl) msgEl.textContent = msg;
      clearTimeout(existing._dismissTimer);
      if (!(opts && opts.sticky)) {
        existing._dismissTimer = setTimeout(() => dismiss(existing), 4200);
      }
      syncToastLane();
      return existing;
    }
  }
  // Cap active non-sticky toasts at 3 (oldest info toast dropped first; sticky preserved)
  if (!(opts && opts.sticky) && lane && lane.querySelectorAll) {
    const activeNonSticky = [...lane.querySelectorAll(".toast")]
      .filter((n) => !(n.classList && n.classList.contains("leaving")) && (!n.dataset || n.dataset.sticky !== "1"));
    while (activeNonSticky.length >= 3) {
      const infoIdx = activeNonSticky.findIndex((n) => n.classList && n.classList.contains("info"));
      const victimIdx = infoIdx >= 0 ? infoIdx : 0;
      const [victim] = activeNonSticky.splice(victimIdx, 1);
      if (victim) dismiss(victim);
    }
  }
  const box = el("div", "toast " + kind);
  if (key && box.dataset) box.dataset.toastKey = key;
  if (opts && opts.sticky && box.dataset) box.dataset.sticky = "1";
  box.append(el("span", "dot"));
  box.append(el("span", "tmsg", msg));
  const actions = opts && opts.actions;
  if (actions && actions.length) {
    const row = el("div", "toactions");
    for (const a of actions) {
      const b = el("button", "ghost-sm" + (a.prime ? " prime" : ""), a.label);
      b.onclick = (ev) => {
        ev.stopPropagation();
        dismiss(box);
        try { if (a.onClick) a.onClick(); } catch (_) { /* a choice must not throw */ }
      };
      row.append(b);
    }
    box.append(row);
  } else {
    box.onclick = () => dismiss(box);
  }
  syncToastLane();
  $("toasts").append(box);
  if (!(opts && opts.sticky)) {
    box._dismissTimer = setTimeout(() => dismiss(box), 4200);
  }
  return box;
}
/** The motion clock. Under prefers-reduced-motion the CSS snaps in 1ms, so
 *  a timer that exists only to cover a transition must not outlive it (the
 *  audit: invisible overlays kept intercepting pointer events after a
 *  "reduced" close). */
function motionMs(ms) {
  try {
    return window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : ms;
  } catch (e) { return ms; }
}
function dismiss(t) {
  if (!t.parentNode || t.classList.contains("leaving")) return;
  if (motionMs(1) === 0) {
    t.remove();
    return;
  }
  t.classList.add("leaving");
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    t.removeEventListener("animationend", onEnd);
    t.remove();
  };
  const onEnd = (e) => { if (e.target === t) finish(); };
  t.addEventListener("animationend", onEnd);
  const timer = setTimeout(finish, motionMs(260));
}

/* ---------- modal transitions ---------- */
/** Everything inside `m` that can hold focus, visible ones only. */
function modalFocusables(m) {
  return [...m.querySelectorAll(
    'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')]
    .filter((el) => !el.disabled && el.offsetParent !== null);
}
function clearModalMotion(m) {
  const card = m.querySelector(".modal");
  if (card) {
    card.style.opacity = "";
    card.style.transform = "";
    card.style.animation = "";
  }
}
function topOverlay(list) {
  const open = list || [...document.querySelectorAll(".overlay:not(.hidden)")];
  if (!open.length) return null;
  const cm = $("confirmModal");
  if (cm && open.includes(cm)) return cm;
  return open[open.length - 1];
}
function isTopModal(m) {
  return topOverlay() === m;
}
function openModal(m) {
  if (!m) return;
  const wasClosed = m.classList.contains("hidden") || m.classList.contains("closing");
  clearTimeout(m._closeTimer);
  m._closeTimer = 0;
  if (m._closeEnd) {
    m.removeEventListener("transitionend", m._closeEnd);
    m._closeEnd = null;
  }
  clearModalMotion(m);
  // a dialog is a room: focus moves in, Tab stays in, focus comes home when
  // it closes (v0.40.10 audit — aria-modal promised this and the code let
  // Tab wander into the page behind the overlay)
  if (wasClosed) {
    const active = document.activeElement;
    // when handing off directly from a closing modal (FAQ → ext guide),
    // return focus to what opened the first modal rather than a dying button
    const closingHost = active && active.closest && active.closest(".overlay.closing");
    m._returnFocus = (closingHost && closingHost._returnFocus) || active;
  }
  m.classList.remove("hidden", "closing");
  if (wasClosed) {
    const first = modalFocusables(m)[0];
    if (first) {
      try { first.focus({ preventScroll: true }); }
      catch (_) { first.focus(); }
    }
  }
  if (!m._trap) {
    m._trap = (e) => {
      if (e.key !== "Tab") return;
      const open = [...document.querySelectorAll(".overlay:not(.hidden)")];
      if (topOverlay(open) !== m) return;   // only the top card traps
      const f = modalFocusables(m);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      } else if (!m.contains(document.activeElement)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", m._trap);
  }
}
function closeModal(m) {
  if (!m || m.classList.contains("hidden") || m.classList.contains("closing")) return;
  clearTimeout(m._closeTimer);
  m._closeTimer = 0;
  if (m._closeEnd) {
    m.removeEventListener("transitionend", m._closeEnd);
    m._closeEnd = null;
  }
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    clearTimeout(m._closeTimer);
    m._closeTimer = 0;
    if (m._closeEnd) {
      m.removeEventListener("transitionend", m._closeEnd);
      m._closeEnd = null;
    }
    clearModalMotion(m);
    m.classList.remove("closing");
    m.classList.add("hidden");
    if (m._trap) {
      document.removeEventListener("keydown", m._trap);
      m._trap = null;
    }
    const back = m._returnFocus;
    m._returnFocus = null;
    if (back && document.contains(back)) {
      const live = [...document.querySelectorAll(".overlay:not(.hidden):not(.closing)")];
      const top = topOverlay(live);
      // do not steal focus from a newer dialog that opened during close
      if (!top || top.contains(back)) {
        try { back.focus({ preventScroll: true }); }
        catch (_) { back.focus(); }
      }
    }
  };
  if (motionMs(1) === 0) {
    finish();
    return;
  }
  // Freeze the live animated opacity/transform before cancelling the open
  // keyframe so CSS Transitions always has a real before-change state
  // (closing mid-open snapped straight to 0 in Chromium and risks snapping on
  // WebKit even after settle).
  const card = m.querySelector(".modal");
  const startCardOp = card ? getComputedStyle(card).opacity : "";
  const startCardTf = card ? getComputedStyle(card).transform : "";
  if (card) {
    card.style.animation = "none";
    card.style.opacity = startCardOp;
    card.style.transform = startCardTf === "none" ? "translateY(0px)" : startCardTf;
  }
  void m.offsetWidth;
  m.classList.add("closing");
  if (card) {
    card.style.opacity = "";
    card.style.transform = "";
  }
  const endTarget = card || m;
  m._closeEnd = (e) => {
    if (e.target === endTarget && e.propertyName === "opacity") finish();
  };
  m.addEventListener("transitionend", m._closeEnd);
  m._closeTimer = setTimeout(finish, motionMs(170));
}

/* ---------- clipboard ---------- */
/** Copy to the clipboard wherever the page runs.
 *
 *  navigator.clipboard wants a secure origin and a live user gesture, and
 *  some WebViews refuse it outright; a throwaway textarea + execCommand
 *  still works there. One helper, so every copy in the page behaves alike
 *  (the copy-path button and the Copy button on a failed row). */
async function copyText(t) {
  t = String(t == null ? "" : t);
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(t);
      return true;
    }
  } catch (_) { /* blocked: try the old way */ }
  try {
    const ta = document.createElement("textarea");
    ta.value = t;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.pointerEvents = "none";
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch (_) {
    return false;
  }
}

/* ---------- the watch list (v0.46.2 "the follower") ---------- */
let FOLLOWS = [];

function followRow(f) {
  const row = el("div", "follows-row");
  const info = el("div", "fmain");
  info.append(el("div", "fname", f.label || f.url));
  const bits = [t("every {n}h", { n: f.cadence_hours || 6 })];
  let when = "";
  if (f.last_checked) {
    const ts = Date.parse(f.last_checked);
    if (!isNaN(ts)) when = humanSince(ts);
  }
  bits.push(when ? t("checked {when}", { when: when }) : t("never checked"));
  if (f.last_new > 0) bits.push(t("{n} new", { n: f.last_new }));
  info.append(el("div", "fmeta small", bits.join(" \u00b7 ")));
  if (f.last_error) info.append(el("div", "ferr small", f.last_error));
  const acts = el("div", "facts");
  const check = el("button", "ghost-sm", t("Check now"));
  check.onclick = async () => {
    check.classList.add("busy");
    try {
      const r = await api(`/follows/${f.id}/check`, { method: "POST" });
      if (r && r.error) toast(t("could not follow: {msg}", { msg: r.error }), "bad");
      else toast(t("watch list: {n} new, {q} queued", { n: r.new, q: r.queued }), "info");
      await renderFollows();
    } catch (e) {
      toast(t("could not follow: {msg}", { msg: e.message }), "bad");
    } finally {
      check.classList.remove("busy");
    }
  };
  const rem = el("button", "ghost-sm", t("Remove"));
  rem.onclick = async () => {
    if (!(await askConfirm(t("stop following \u201c{name}\u201d?",
                              { name: f.label || f.url }),
                           { okText: t("Remove"), danger: true }))) return;
    await api(`/follows/${f.id}/delete`, { method: "POST" }).catch(() => {});
    await renderFollows();
  };
  acts.append(check, rem);
  row.append(info, acts);
  return row;
}

async function renderFollows() {
  const box = $("followsList");
  if (!box) return;
  try {
    const r = await api("/follows");
    FOLLOWS = (r && r.follows) || [];
  } catch (_) {
    FOLLOWS = [];
  }
  box.textContent = "";
  for (const f of FOLLOWS) box.append(followRow(f));
  if ($("followsNote")) $("followsNote").classList.toggle("hidden", FOLLOWS.length > 0);
  if ($("followsHow")) $("followsHow").classList.toggle("hidden", FOLLOWS.length > 0);
  const badge = $("subFollowCount");
  if (badge) {
    badge.textContent = FOLLOWS.length ? String(FOLLOWS.length) : "";
    badge.classList.toggle("hidden", !FOLLOWS.length);
  }
}

function initFollows() {
  // v0.46.8 "the guide": the watch list adds from zero — paste a link,
  // press Follow, no probe needed first (the star path stays for decks)
  if ($("followAddBtn")) {
    const addFollow = async () => {
      const url = $("followUrl").value.trim();
      if (!url) return;
      $("followAddBtn").classList.add("busy");
      try {
        const f = await api("/follows", { method: "POST",
                                          body: JSON.stringify({ url: url }) });
        toast(t("following “{name}” — new videos will arrive on their own",
                { name: (f && f.label) || url }), "ok");
        $("followUrl").value = "";
        await renderFollows();
      } catch (e) {
        toast(t("could not follow: {msg}", { msg: e.message }), "bad");
      } finally {
        $("followAddBtn").classList.remove("busy");
      }
    };
    $("followAddBtn").onclick = addFollow;
    $("followUrl").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); addFollow(); }
    });
  }
  if ($("followBtn")) {
    $("followBtn").onclick = async () => {
      const url = PROBE_URL || $("url").value.trim();
      if (!url) return;
      $("followBtn").classList.add("busy");
      try {
        const f = await api("/follows", {
          method: "POST", body: JSON.stringify({ url: url }),
        });
        toast(t("following \u201c{name}\u201d \u2014 new videos will arrive on their own",
                { name: f.label || url }), "ok");
        if ($("followSay")) $("followSay").textContent = t("Following");
        await renderFollows();
      } catch (e) {
        toast(t("could not follow: {msg}", { msg: e.message }), "bad");
      } finally {
        $("followBtn").classList.remove("busy");
      }
    };
  }
  setTimeout(() => renderFollows(), 1500);
}

/* ---------- diagnostics (v0.46.0) ---------- */
/** One paste instead of five screenshots: versions, the ffmpeg probe,
 *  redacted settings, the log tail. The engine redacts before the UI
 *  ever sees it — nothing here holds a secret to leak. */
function initDiagnostics() {
  const open = $("diagOpen");
  if (!open) return;
  open.onclick = async () => {
    open.classList.add("busy");
    try {
      const d = await api("/diagnostics");
      $("diagBox").value = JSON.stringify(d, null, 2);
      openModal($("diagModal"));
      $("diagCopy").onclick = async () => {
        const ok = await copyText($("diagBox").value);
        toast(ok ? t("support info copied \u2014 paste it into the report")
                 : t("could not copy \u2014 select the text and copy it by hand"),
              ok ? "ok" : "bad");
      };
    } catch (e) {
      toast(t("could not build support info: {msg}", { msg: e.message }), "bad");
    } finally {
      open.classList.remove("busy");
    }
  };
  if ($("diagClose")) $("diagClose").onclick = () => closeModal($("diagModal"));
  const diagModal = $("diagModal");
  if (diagModal) diagModal.onclick = (e) => { if (e.target === diagModal) closeModal(diagModal); };
}

/* ---------- confirm modal ---------- */
function askConfirm(message, { okText = "Confirm", danger = true } = {}) {
  return new Promise((resolve) => {
    const modal = $("confirmModal");
    $("confirmMsg").textContent = message;
    const yes = $("confirmYes"), no = $("confirmNo");
    yes.textContent = okText;
    yes.className = "btn " + (danger ? "danger" : "prime");
    const done = (val) => {
      closeModal(modal);
      yes.onclick = no.onclick = modal.onclick = null;
      document.removeEventListener("keydown", onKey);
      resolve(val);
    };
    const onKey = (e) => {
      if (e.key === "Escape" && isTopModal(modal) && !modal.classList.contains("closing")) {
        done(false);
      }
    };
    yes.onclick = () => done(true);
    no.onclick = () => done(false);
    modal.onclick = (e) => {
      if (e.target === modal && !modal.classList.contains("closing")) done(false);
    };
    document.addEventListener("keydown", onKey);
    openModal(modal);
  });
}

/* ---------- theme / glass ---------- */
/* ---------- Material You (v0.48.0) -------------------------------------
   The phone's wallpaper palette, read through the Android bridge. The bridge
   returns tonal steps for the light and dark palettes; everything below maps
   them onto the --dyn-* tokens the CSS blocks read. Desktop has no bridge and
   Android below 12 returns "" — the swatch simply never appears there. */
let DYN = null;
function readDynamicPalette() {
  try {
    const host = window.AndroidHost;
    if (!host || typeof host.dynamicPalette !== "function") return null;
    const raw = host.dynamicPalette();
    if (!raw) return null;
    const p = JSON.parse(raw);
    return p && p.light && p.dark ? p : null;
  } catch (e) {
    return null;
  }
}
function paintDynamicPalette(p) {
  const r = document.documentElement.style;
  const put = (name, v) => { if (v) r.setProperty(name, v); };
  for (const [k, v] of Object.entries(p.light || {})) put("--dyn-" + k, v);
  for (const [k, v] of Object.entries(p.dark || {})) put("--dyn-" + k + "-dark", v);
}
function applyDynamicPalette(refresh) {
  const sw = $("swDynamic");
  // v0.48.2: the palette read at boot is CACHED. Re-reading it on every
  // selection meant a single failed bridge call could null it out and make
  // "Wallpaper" do nothing at all — exactly the report. Refresh only on resume.
  if (refresh || !DYN) DYN = readDynamicPalette() || DYN;
  if (sw) sw.classList.toggle("hidden", !DYN);
  if (DYN) paintDynamicPalette(DYN);
  const note = $("dynNote");
  if (note) {
    const on = document.documentElement.dataset.accent === "dynamic";
    note.classList.toggle("hidden", !(on && !DYN));
    if (on && !DYN) note.textContent = t("this phone did not return a wallpaper palette");
  }
  return DYN;
}
// the wallpaper changed while the app was open (the host calls this on resume)
window.onDynamicPaletteChanged = () => {
  const before = JSON.stringify(DYN);
  applyDynamicPalette(true);
  if (JSON.stringify(DYN) !== before && CURRENT.accent === "dynamic") {
    applyTheme(null, null, "dynamic");
  }
};

function applyTheme(theme, glass, accent) {
  const r = document.documentElement;
  const changed = (theme && r.dataset.theme !== theme)
    || (glass && r.dataset.glass !== glass)
    || (accent && r.dataset.accent !== accent);
  if (theme) r.dataset.theme = theme;
  if (glass) r.dataset.glass = glass;
  if (accent) {
    if (accent === "dynamic") applyDynamicPalette();
    r.dataset.accent = accent;
  }
  // A theme switch repaints every surface. Without this the big cards eased
  // their colours over 350ms while every button, pill and input inside them
  // snapped instantly — the UI looked torn for a third of a second (motion
  // review). Scoped to a class that lives only for the switch, so hover
  // feedback keeps its own much faster timing the rest of the time.
  if (changed && motionMs(1) > 0) {
    clearTimeout(applyTheme._t);
    r.classList.add("theming");
    applyTheme._t = setTimeout(() => r.classList.remove("theming"),
                               motionMs(460));
  }
}
function markSwatches(values) {
  // the visual .on and the announced pressed state move together (v0.44.x
  // audit: screen readers heard three identical buttons, no selection)
  document.querySelectorAll("#themeSwatches .swatch").forEach((b) => {
    const on = b.dataset.theme === values.theme;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
  document.querySelectorAll("#glassSwatches .swatch").forEach((b) => {
    const on = b.dataset.glass === values.glass;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
  document.querySelectorAll("#schemeSwatches .swatch").forEach((b) => {
    const on = b.dataset.accent === values.accent;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

/* ---------- the motion note (v0.38.7) ----------
   Two system-level switches can hold every animation still in this page:
   the system asking for reduced motion (we follow it — that is the point),
   or WebKit pausing transitions because the page reports itself hidden.
   Name whichever one is in force right here, where appearance is chosen,
   instead of leaving a still app unexplained. */
function paintMotionNote() {
  const note = $("motionNote");
  if (!note) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  if (reduce.matches) {
    note.textContent = t("Your system asks for reduced motion, and suravidl follows it — turn off “Reduce motion” (macOS: System Settings → Accessibility → Motion) to see animations.");
    note.hidden = false;
  } else if (document.visibilityState === "hidden") {
    note.textContent = t("This window is reporting itself as not visible to the browser engine, which pauses animations — closing and reopening the app usually clears it.");
    note.hidden = false;
  } else {
    note.hidden = true;
  }
}
function wireMotionNote() {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  if (reduce.addEventListener) reduce.addEventListener("change", paintMotionNote);
  document.addEventListener("visibilitychange", paintMotionNote);
  paintMotionNote();
}

let CURRENT = { theme: CFG.theme || "dark", glass: CFG.glass || "frosted",
                accent: CFG.accent || "amber" };
let SETTINGS_SNAPSHOT = null;   // last /settings payload (used by the preset diff)
let wnVersion = null;   // the version the open what's-new card belongs to

async function setAppearance(patch, label) {
  try {
    const s = await api("/settings", { method: "POST", body: JSON.stringify(patch) });
    CURRENT = { theme: s.theme, glass: s.glass, accent: s.accent };
    applyTheme(s.theme, s.glass, s.accent);
    markSwatches(CURRENT);
    toast(label, "info", { key: "appearance" });
  } catch (e) {
    toast(t("could not apply: {msg}", { msg: e.message }), "bad");
  }
}

/* ---------- language (v0.44.0) ----------
   The switch rides the appearance controls: it saves through /settings (so
   it persists exactly like theme/glass/accent), and it lands everywhere at
   once — static text through applyStaticI18n, every dynamic surface by
   re-reading its own state. */
async function setLanguage(lang) {
  try {
    const s = await api("/settings", { method: "POST",
                                       body: JSON.stringify({ language: lang }) });
    LANG = s.language === "id" ? "id" : "en";
    applyLanguageChrome();
    relabelUI();
    // the manuals are built on open, so drop them and let them rebuild in
    // the new language; any that is on screen rebuilds now rather than blanks
    for (const [boxId, fill] of [["tplHelpBox", fillTemplateHelp],
                                 ["netHelpBox", fillNetworkHelp]]) {
      const hp = $(boxId);
      if (hp) {
        hp.replaceChildren();
        if (!hp.classList.contains("hidden")) fill();
      }
    }
    toast(t("Language: {name}",
            { name: s.language === "id" ? "Indonesia" : "English" }), "info",
          { key: "appearance" });
  } catch (e) {
    toast(t("could not apply: {msg}", { msg: e.message }), "bad");
    const sel = $("setLang");
    if (sel) sel.value = LANG;
  }
}

/** Re-render every surface that carries state on screen. Zero-build i18n has
 *  no reactive layer; this is the honest equivalent — each surface re-reads
 *  its own state (stored at render time) and paints anew. */
function relabelUI() {
  applyStaticI18n();
  applyLanguageChrome();
  renderWhere(CFG.downloadDir);
  renderTake();
  renderBatchRow();
  renderBatchPresets();
  renderPlaylistState();
  renderOvCount();
  renderOvPresetInfo();
  renderOvPresetActions();
  renderOvPresets();
  renderPresetList();
  renderUpdateRow();
  if (FF_STATE) renderFfmpeg(FF_STATE);
  else refreshFfmpeg();
  loadVersions();
  if (OPTIONS) renderOptions($("optionsSearch").value);
  if (LAST_PROBE) renderProbe(LAST_PROBE.url, LAST_PROBE.info);
  else if (LAST_FAIL) showProbeFailure(LAST_FAIL.msg, LAST_FAIL.detail,
                                       $("url").value.trim());
  else if (SCOPE_LAST) setScopes(SCOPE_LAST.state, SCOPE_LAST.read);
  renderBins(LAST_JOBS);
  renderDiskBanner(LAST_DISK, LAST_JOBS);
  forceQueueRepaint();
  const pd = $("probeDetails");
  if (pd && !pd.classList.contains("hidden")) {
    pd.textContent = $("probeMsg").classList.contains("hidden")
      ? t("Show details") : t("Hide details");
  }
  if (refreshStorageInfo) refreshStorageInfo();
  if (typeof renderTemplatePreview === "function") renderTemplatePreview();
  const fm = $("folderModal");
  if (fm && !fm.classList.contains("hidden")) openFolderSheet();
  if (TOUR_ON) tourShow();
  const fb = $("faqList");
  if (fb && fb.childElementCount) buildFaqList();
  paintMotionNote();
  wireToken();   // the token chip and its title ride the language too (audit)
  if ($("archiveCount") && $("archiveCount").textContent.trim()) loadArchive();
  if ($("logModal") && !$("logModal").classList.contains("hidden")) loadLog();
  if (typeof syncMediaDeps === "function") syncMediaDeps();
  if (ENGINE_OFFLINE) {
    const bar = $("offlineBanner");
    if (bar) delete bar.dataset.sig;
    setEngineOffline(true, null);
  }
  if (SETTINGS_DIRTY) {
    const dmsg = t("Unsaved changes · applies to new downloads");
    if ($("setMsg")) $("setMsg").textContent = dmsg;
    if ($("ytdlpMsg")) $("ytdlpMsg").textContent = dmsg;
  }
  if ($("settingsSearch") && $("settingsSearch").value.trim() && typeof filterSettings === "function") {
    filterSettings();
  }
  if (typeof syncProbeMore === "function") syncProbeMore();
  if (typeof renderRecentLinks === "function") renderRecentLinks();
}

/** A rebuilt row is a repainted row: stamping every live row stale makes the
 *  next poll rebuild each one through jobRow() — the one place a row's text
 *  is decided (v0.40.2's sig compare is the trigger, no new mechanism). */
function forceQueueRepaint() {
  document.querySelectorAll("#jobs .job").forEach((row) => { row.dataset.sig = ""; });
  refreshJobs();
}



/* ---------- probe ---------- */
let PROBE_SEQ = 0;
let PROBE_LIVE = false;          // the current probe is a live stream (v0.46.1)
let PROBE_URL = "";              // the URL the last good probe read
/* v0.49.6: the URL a probe REFUSED. Until the box changes or a probe succeeds,
   the start controls stay dead for exactly that link — the app already knows
   it cannot read it, so offering "Download now" is a button that lies. */
let PROBE_FAILED_URL = "";
/* v0.49.9 "the formality": the URL a probe READ successfully. A link the app
   has not read is not a link it may take — the owner hit exactly this: a
   plausible .mp4 link, a live "Download now", and a job that could only fail. */
let PROBE_OK_URL = "";
let LIVE_START_DEFAULT = false;  // the setting decides the box's default

async function doProbe() {
  const url = $("url").value.trim();
  if (!url) return;
  const seq = ++PROBE_SEQ;      // two probes in flight: the newest one wins
  // a previous failure's red clears before this probe starts speaking
  $("probeMsg").className = "msg muted";
  $("probeMsg").textContent = t("probing…");
  $("probeMsg").classList.remove("hidden");
  $("probeSay").classList.add("hidden");
  $("probeSay").textContent = "";
  if ($("probeLive")) $("probeLive").textContent = "";
  $("probeDetails").classList.add("hidden");
  if ($("browserOffer")) $("browserOffer").classList.add("hidden");
  if ($("extOffer")) $("extOffer").classList.add("hidden");
  setScopes("scan", { say: "reading the source…" });
  $("probeBtn").classList.add("busy");
  try {
    const info = await api("/probe", {
      method: "POST", body: JSON.stringify({ url }),
    });
    if (seq !== PROBE_SEQ) return;
    renderProbe(url, info);
    $("probeMsg").textContent = "";
    if ($("probeLive")) {
      // sighted users see the table; this is the audible half (v0.44.x audit)
      $("probeLive").textContent = t("probe ready — the formats are below");
    }
    if ($("browserOffer")) $("browserOffer").classList.add("hidden");   // it probed fine: no browser needed
    if ($("extOffer")) $("extOffer").classList.add("hidden");
  } catch (e) {
    if (seq !== PROBE_SEQ) return;
    showProbeFailure(e.message, e.detail, url);
  } finally {
    if (seq === PROBE_SEQ) $("probeBtn").classList.remove("busy");
  }
}

/* v0.49.8 "the dead end": one rule, not a guess at the raw text. If the
   sentence the card shows sends the reader to the browser, this link cannot be
   downloaded here and "Download now" must not pretend otherwise. Comparing the
   RENDERED sentence (through t(), so the rule holds in every language) also
   covers the paths the raw engine line cannot: a browser handoff whose error
   was already humanised, a player the engine could not read, a media server
   that wants the page it came from. */
const BROWSER_ONLY = [
  "no extractor knows this page — open it in the browser, press play, then Scan for the stream",
  "no extractor knows this page — play it in your browser, then hand the stream over with the extension",
  "this page has a player yt-dlp cannot read — press play there, then Scan",
  "this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; open it in the browser and Scan — the audio may be catchable",
  "this is a TikTok photo post — a slideshow with music, not a video, so there is nothing to download; play it in your browser — the extension may catch its audio",
  "the site's media server refuses requests that do not come from its page — open the video in the browser and pick the stream there, or use the extension",
  "Reddit share links (“/s/” shortcuts) only open in a browser — open it once, copy the full address (it becomes /r/…/comments/…), and paste that",
];
function browserOnlySay(said) {
  return BROWSER_ONLY.some((k) => said === t(k));
}

/** A failed probe, said the one way — extracted so a language switch can say
 *  it again in the new language (raw text and human line both). */
function showProbeFailure(msg, detail, url) {
  LAST_FAIL = { msg: msg, detail: detail };
  LAST_PROBE = null;
  PROBE_LIVE = false;
  // the engine explains a failure (it owns the "sign-in wall" judgement and
  // says so in its own words) — the UI does not second-guess it
  $("probeMsg").textContent = t("probe failed: {msg}", { msg: msg });
  // an error is tally rose and machine text is mono; this line was the
  // one failure in the app that used to whisper in grey
  $("probeMsg").className = "msg bad mono";
  // the human line leads; the raw engine text sits behind "Show details"
  // (v0.37.0: yt-dlp's dialect was the FIRST thing a newcomer had to read)
  $("probeMsg").classList.add("hidden");
  $("probeSay").textContent = t(humanErr(msg, detail, url));
  $("probeSay").className = "msg bad";
  $("probeSay").classList.remove("hidden");
  // the gate reads the same sentence the user is reading (v0.49.8). A 403 or a
  // TLS failure is "could not read it now" — a retry with cookies or another
  // network is legitimate, so those keep the buttons live.
  {
    const d = (detail && typeof detail === "object") ? detail : {};
    const unsupported = d.unsupported === true
      || /unsupported url|no (suitable )?extractor/i.test(msg || "")
      || browserOnlySay($("probeSay").textContent.trim());
    PROBE_FAILED_URL = unsupported ? url : "";
    PROBE_OK_URL = "";
    syncStartState();
  }
  $("probeDetails").textContent = t("Show details");
  $("probeDetails").classList.remove("hidden");
  setScopes("bad", { say: "no readout — see the message above" });
  offerBrowser({ message: msg, detail: detail }, url);
  $("probeCard").classList.add("hidden");
  // the onboarding line is for an EMPTY deck; reviving it under a failure
  // made the page argue with itself (v0.40.10 audit)
  $("dlEmpty").classList.add("hidden");
  // chips from the *previous* probe still carry its URL: leaving them armed
  // downloads a link the user has already replaced (v0.21.1 audit)
  $("qualityRow").classList.add("hidden");
  $("qualityBtns").replaceChildren();
  $("playlistRow").classList.add("hidden");
  if ($("probeThumb")) { $("probeThumb").removeAttribute("src"); $("probeThumb").classList.add("hidden"); }
  if ($("probeUploader")) { $("probeUploader").textContent = ""; $("probeUploader").classList.add("hidden"); }
  setFormatsHead(false);
  PLAYLIST = null;
  PLAYLIST_NONE = false;
  renderTake();
}

/* "No extractor for this page" is not a dead end on a host that has the in-app
   browser: the engine's structured answer carries `unsupported`, and that
   browser is exactly what it was built for (v0.24.2, M3). The offer is hidden
   again on the next probe — never left pointing at a URL the user replaced. */
function offerBrowser(err, url) {
  const row = $("browserOffer");
  const ext = $("extOffer");
  if (!row) return;
  const detail = (err && err.detail) || {};
  const asked = detail.unsupported === true ||
    /unsupported url/i.test((err && err.message) || "");
  const phone = !!(window.AndroidHost && window.AndroidHost.openBrowser);
  if (!asked) {
    row.classList.add("hidden");
    if (ext) ext.classList.add("hidden");
    return;
  }
  // one need, two truths (v0.46.16): the phone carries its own browser and
  // Scan; the desktop's catcher is the companion extension — offering the
  // phone's route on a desktop was offering a button that is not there.
  row.classList.toggle("hidden", !phone);
  if (ext) ext.classList.toggle("hidden", phone);
  if (!phone) return;
  $("browserOfferBtn").onclick = () => {
    try { window.AndroidHost.openBrowser(url); } catch (_) { }
  };
}

function fmtQuality(f) {
  if (f.height) return f.height + "p" + (f.fps && f.fps > 30 ? f.fps : "");
  if (f.abr) return f.abr + " kbps";
  return f.format_note || f.resolution || "";
}

/* ---------- format rows: read the codec soup, and never hand out silence --- */
const CODEC_NAMES = {
  avc1: "H.264", avc3: "H.264", hev1: "HEVC", hvc1: "HEVC", vp09: "VP9",
  vp9: "VP9", vp8: "VP8", av01: "AV1", mp4a: "AAC", opus: "Opus",
  vorbis: "Vorbis", ac3: "AC-3", ec3: "E-AC-3", flac: "FLAC",
};

const codecName = (c) => {
  if (!c || c === "none") return null;
  const base = String(c).split(".")[0].toLowerCase();
  return CODEC_NAMES[base] || c;
};

const hasVideo = (f) => !!f.vcodec && f.vcodec !== "none";
const hasAudio = (f) => !!f.acodec && f.acodec !== "none";

function fmtCodecs(f) {
  const parts = [f.ext];
  const v = codecName(f.vcodec), a = codecName(f.acodec);
  if (v) parts.push(t("video {codec}", { codec: v }));
  if (a) parts.push(t("audio {codec}", { codec: a }));
  return parts.join(" · ");
}

/** What the stream contains — the thing the old table made you guess.
 *
 *  A video-only row says what the download will DO with it: by default the
 *  app pairs the site's separate audio back in, or leaves the video silent
 *  when the "no sound" choice is ticked — and a site with no separate audio
 *  is said out loud instead of promising a sound track that does not exist.
 *  (2026-09-27 report: "'video only - sound added latter' is ambiguous for
 *  inexperienced user".) */
function fmtKind(f, hasSeparateAudio) {
  const v = hasVideo(f), a = hasAudio(f);
  if (v && a) return { label: t("video + audio"), cls: "k-both" };
  if (v) {
    if (!hasSeparateAudio) {
      return { label: t("video only — no sound available"), cls: "k-video" };
    }
    return { label: soundChoiceLabel(), cls: "k-video", sound: true };
  }
  if (a) return { label: t("audio only"), cls: "k-audio" };
  // a plain file (direct link): the site told us nothing about its tracks
  return { label: t("single file"), cls: "k-audio" };
}

/** The two states of a video-only row's label, read live from the checkbox
 *  so ticking it re-labels the whole table (refreshSoundLabels). The
 *  unticked state IS the default and stays unannotated: "video only — sound
 *  included" on every row read as noise (2026-09-27: "only show 'video
 *  only — no sound' if the checklist is checked"). */
function soundChoiceLabel() {
  const off = $("noSound") && $("noSound").checked;
  return off ? t("video only — no sound") : t("video only");
}

/** The "no sound" tick re-labels the rows it applies to, in place. Which
 *  rows those are is baked in at render time ([data-sound]): a row that
 *  never had separate audio says so and must not be re-labelled. */
function refreshSoundLabels() {
  for (const cell of document.querySelectorAll("#formats .fmt-kind[data-sound]")) {
    cell.textContent = soundChoiceLabel();
  }
}

/** v0.40.1 "the dial": multi-language sites publish one audio format per
 *  language (dubs). Collect the languages the probe actually found. */
function audioLangs(info) {
  const seen = new Map();
  for (const f of (info.formats || [])) {
    if (!f.format_id || hasVideo(f) || !hasAudio(f) || !f.language) continue;
    seen.set(String(f.language), true);
  }
  return [...seen.keys()].sort();
}

/** The chooser offers only real languages — "auto" (the site's own pick)
 *  first — and hides itself when there is nothing to choose. A pick the new
 *  video does not carry is dropped back to auto. */
function renderAudioLangRow(info) {
  const row = $("audioLangRow");
  const box = $("audioLangChips");
  if (!row || !box) return;
  const langs = audioLangs(info);
  if (langs.length < 2) {
    row.classList.add("hidden");
    box.innerHTML = "";
    AUDIO_LANG = "";
    return;
  }
  if (AUDIO_LANG && !langs.includes(AUDIO_LANG)) {
    AUDIO_LANG = "";             // gone from this video — back to auto
  }
  row.classList.remove("hidden");
  box.innerHTML = "";
  for (const val of ["", ...langs]) {
    const on = AUDIO_LANG === val;
    const btn = el("button", "btn sm" + (on ? " pick" : ""),
                   val === "" ? t("auto") : val);
    btn.type = "button";
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.title = val === ""
      ? t("the site's own choice of audio track")
      : t("pair takes with the {lang} audio track", { lang: val });
    btn.onclick = () => {
      AUDIO_LANG = val;
      renderAudioLangRow(info);
      if (typeof syncProbeMore === "function") syncProbeMore();
    };
    box.append(btn);
  }
}

/** Picking a video-only stream must not produce a silent file: pair it with
 *  the site's separate audio track when one exists (yt-dlp merges both with
 *  ffmpeg) — unless the user ticked "no sound", which is exactly the
 *  instruction not to (2026-09-27). Direct-link files have no separate
 *  audio, so they stay as-is. v0.40.1: with the audio dial set, the pair
 *  asks for that language first and keeps the plain pair as the second
 *  alternative, so a video whose dub list changed under us still lands. */
function fmtSpec(f, hasSeparateAudio) {
  if (!(hasSeparateAudio && hasVideo(f) && !hasAudio(f)
        && !$("noSound").checked)) {
    return f.format_id;
  }
  const lang = String(AUDIO_LANG || "").replace(/[^A-Za-z0-9-]/g, "");
  if (!lang) return `${f.format_id}+bestaudio/best`;
  return `${f.format_id}+bestaudio[language=${lang}]/${f.format_id}+bestaudio/best`;
}

function sizeCell(f) {
  const td = el("td", "fmt-s");
  const b = f.filesize || f.filesize_approx;
  if (b) {
    td.textContent = humanBytes(b);
  } else {
    td.textContent = t("unknown");
    td.classList.add("muted");
    const why = t("the site does not advertise a size for this stream — the real size shows once the download starts");
    td.title = why;                    // desktops hover
    td.onclick = () => toast(why);     // phones tap
  }
  return td;
}

/** Sites announce the same stream twice (DASH + HLS, one without a size).
 *  Keep one row per real choice, preferring the copy that knows its size.
 *  v0.40.1: a dub is a real choice — the language is part of the identity,
 *  or two languages would collapse into one row. */
function dedupeFormats(list) {
  const best = new Map();
  for (const f of list) {
    const key = [f.height || f.abr || 0, f.ext, f.vcodec, f.acodec,
                 f.fps || 0, f.format_note || "", f.language || ""].join("|");
    const prev = best.get(key);
    if (!prev) { best.set(key, f); continue; }
    const size = (x) => x.filesize || x.filesize_approx || 0;
    if (size(f) > 0 && size(prev) === 0) best.set(key, f);
  }
  return [...best.values()];
}

/** h:mm:ss (or m:ss) — the format the clip fields and yt-dlp both take. */
function clock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  const mm = String(m).padStart(2, "0"), ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${m}:${ss}`;
}

/** Subtitle chips: the languages THIS site offers for THIS video — click to
 *  toggle one in or out of the wish list, and every picked one stays lit
 *  (2026-09-27: "use highlights for the chosen language; I can't unclick the
 *  one I accidentally click"). The list opens with the languages a person is
 *  actually after — the device's own, then English — and the rest is one tap
 *  away; fourteen chips used to be a wall with Abkhazian at the front. */
let SUBS_EXPANDED = false;

/** The languages picked so far, in the override field's own spelling. */
function pickedSubs() {
  const field = $("ovSubLangs");
  return field
    ? field.value.split(",").map((s) => s.trim()).filter(Boolean)
    : [];
}

function renderSubsChips(info) {
  const box = $("subsChips");
  if (!box) return;
  box.replaceChildren();
  const manual = Object.keys(info.subtitles || {});
  const auto = Object.keys(info.automatic_captions || {});
  const all = [...new Set([...manual, ...auto])];
  const device = String(navigator.language || "").split("-")[0].toLowerCase();
  const rank = (l) => {
    const k = String(l).toLowerCase();
    return k === device ? 0 : (k === "en" || k.startsWith("en-")) ? 1 : 2;
  };
  all.sort((a, b) => rank(a) - rank(b));   // stable: the site's order survives
  $("subsRow").classList.toggle("hidden", !all.length);
  if (!all.length) return;
  const CAP = 14;

  const sync = () => {
    const picked = pickedSubs();
    for (const chip of box.querySelectorAll("button.chip[data-lang]")) {
      const on = picked.includes(chip.dataset.lang);
      chip.classList.toggle("on", on);
      chip.setAttribute("aria-pressed", on);
    }
  };
  const toggle = (lang) => {
    const have = pickedSubs();
    const next = have.includes(lang)
      ? have.filter((x) => x !== lang)
      : [...have, lang];
    $("ovSubLangs").value = next.join(", ");
    if (next.length && !$("ovSubs").value) $("ovSubs").value = "sidecar";
    if (typeof renderOvCount === "function") renderOvCount();
    sync();
    toast(next.length ? t("subtitles: {list}", { list: next.join(", ") })
                       : t("subtitles: none picked"));
  };

  for (const lang of (SUBS_EXPANDED ? all : all.slice(0, CAP))) {
    const isAuto = !manual.includes(lang);
    const chip = el("button", "chip",
                    isAuto ? t("{lang} (auto)", { lang: lang }) : lang);
    chip.type = "button";
    chip.dataset.lang = lang;
    chip.title = isAuto
      ? t("subtitles in {lang} (auto-generated) — click again to unpick", { lang: lang })
      : t("subtitles in {lang} — click again to unpick", { lang: lang });
    chip.onclick = () => toggle(lang);
    box.append(chip);
  }
  if (all.length > CAP) {
    const more = el("button", "chip more",
      SUBS_EXPANDED ? t("less") : t("+{n} more", { n: all.length - CAP }));
    more.type = "button";
    more.onclick = () => { SUBS_EXPANDED = !SUBS_EXPANDED; renderSubsChips(info); };
    box.append(more);
  }
  sync();
}

/** The wish list is per-download and the site is per-video: a language picked
 *  on the last video must not ride into one that does not offer it — the
 *  leftover pick is how "the engine refuses when the language isn't
 *  available" happened (2026-09-27). Prune against THIS probe, and say what
 *  went. A site that reports no subtitles at all is not ours to clear. */
function syncSubLangsWithProbe(info) {
  const field = $("ovSubLangs");
  if (!field || !field.value.trim()) return;
  const available = [...Object.keys(info.subtitles || {}),
                     ...Object.keys(info.automatic_captions || {})];
  if (!available.length) return;
  const gone = pickedSubs().filter((l) => !available.includes(l));
  if (!gone.length) return;
  field.value = pickedSubs().filter((l) => available.includes(l)).join(", ");
  if (typeof renderOvCount === "function") renderOvCount();
  toast(t("subtitles: {list} — not on this video", { list: gone.join(", ") }));
}

/** Chapters: one click fills the clip start (and end) so a long video can be
 *  clipped at a chapter boundary instead of typing times from memory. */
let CHAPTERS = [];   // the probe's chapters, for "split into one file each"

function syncChapterChipState() {
  const box = $("chapterChips");
  if (!box) return;
  const curStart = ($("ovClipStart") && $("ovClipStart").value.trim()) || "";
  const curEnd = ($("ovClipEnd") && $("ovClipEnd").value.trim()) || "";
  for (const chip of box.querySelectorAll("button.chip")) {
    const on = !!(curStart && chip.dataset.start === curStart && chip.dataset.end === curEnd);
    chip.setAttribute("aria-pressed", on ? "true" : "false");
    chip.classList.toggle("picked", on);
  }
}

function setFormatsHead(isPlaylist) {
  const table = $("formats");
  const ths = table ? table.querySelectorAll("thead th") : [];
  if (!ths || ths.length < 3) return;
  if (isPlaylist) {
    ths[0].textContent = "#";
    ths[1].textContent = t("Title");
    ths[2].textContent = t("Duration");
  } else {
    ths[0].textContent = t("quality");
    ths[1].textContent = t("format");
    ths[2].textContent = t("size");
  }
  if (ths[3]) ths[3].textContent = "";
}

function renderChapterChips(info) {
  const box = $("chapterChips");
  box.replaceChildren();
  const chapters = (info.chapters || []).slice(0, 20);
  $("chapterRow").classList.toggle("hidden", !chapters.length);
  // every chapter the probe returned, not just the twenty drawn as chips:
  // splitting the whole file must not stop at chapter 20 (v0.47.29 audit)
  CHAPTERS = (info.chapters || [])
    .filter((c) => c.start_time != null && c.end_time != null)
    .map((c) => [Number(c.start_time), Number(c.end_time), c.title || ""]);
  const splitField = $("ovSplitField");
  if (splitField) {
    splitField.hidden = !CHAPTERS.length;
    if (!CHAPTERS.length && $("ovSplit")) $("ovSplit").checked = false;
  }
  for (const ch of chapters) {
    if (ch.start_time == null) continue;
    const start = clock(ch.start_time);
    const end = ch.end_time != null ? clock(ch.end_time) : "";
    const chip = el("button", "chip", ch.title || start);
    chip.type = "button";
    chip.dataset.start = start;
    chip.dataset.end = end;
    chip.setAttribute("aria-pressed", "false");
    chip.title = end
      ? t("clip {start} → {end}", { start: start, end: end })
      : t("clip {start}", { start: start });
    chip.onclick = () => {
      const lit = chip.getAttribute("aria-pressed") === "true";
      if (lit) {
        $("ovClipStart").value = "";
        $("ovClipEnd").value = "";
        toast(t("clip cleared"), "ok", { key: "clip" });
      } else {
        $("ovClipStart").value = start;
        $("ovClipEnd").value = end;
        toast(t("clip: {name}", { name: ch.title || start }), "ok", { key: "clip" });
      }
      syncChapterChipState();
      if (typeof renderOvCount === "function") renderOvCount();
      if (typeof syncProbeMore === "function") syncProbeMore();
    };
    box.append(chip);
  }
  syncChapterChipState();
}

function renderProbe(url, info) {
  if ($("browserOffer")) $("browserOffer").classList.add("hidden");
  if ($("extOffer")) $("extOffer").classList.add("hidden");
  LAST_PROBE = { url: url, info: info };
  PROBE_FAILED_URL = "";      // this link was read: no refusal stands
  PROBE_OK_URL = url;
  if (typeof recordRecentLink === "function") {
    recordRecentLink(url, info.title || url);
  }
  syncStartState();           // the start controls come alive with the readout
  LAST_FAIL = null;
  $("probeCard").classList.remove("hidden");
  $("dlEmpty").classList.add("hidden");
  $("probeTitle").textContent = info.title || url;
  const thumb = $("probeThumb");
  if (thumb) {
    const rawThumb = String(info.thumbnail || "").trim();
    const safeThumb = /^https?:\/\//i.test(rawThumb) ? rawThumb : "";
    thumb.onerror = () => { thumb.classList.add("hidden"); thumb.removeAttribute("src"); };
    if (safeThumb) {
      thumb.src = safeThumb;
      thumb.classList.remove("hidden");
    } else {
      thumb.removeAttribute("src");
      thumb.classList.add("hidden");
    }
  }
  const extLabel = displayExtractor(info.extractor || "");
  // "0 min" is not a duration: round() alone said a 40-second clip was zero
  // minutes long (polish pass)
  const dur = info.duration
    ? " · " + (info.duration < 60
               ? t("<1 min")
               : t("{n} min", { n: Math.round(info.duration / 60) })) : "";
  $("probeMeta").textContent = extLabel + dur;
  const upl = $("probeUploader");
  if (upl) {
    const who = String(info.uploader || info.channel || "").trim();
    upl.textContent = who;
    upl.classList.toggle("hidden", !who);
  }
  // the probe lands on the scope strip — source, formats, largest (v0.37.0)
  $("probeCard").dataset.livery = liveryOf(info.extractor || "");
  const scopeFmts = (info.formats || []).filter((f) => f.ext && f.format_id);
  const biggest = Math.max(0, ...scopeFmts.map(
    (f) => f.filesize || f.filesize_approx || 0));
  setScopes("live", {
    src: String(extLabel || (info.playlist ? "playlist" : "direct")).slice(0, 22),
    fmt: info.playlist ? t("{n} items", { n: info.count || 0 })
                       : String(scopeFmts.length),
    size: biggest ? humanBytes(biggest) : "—",
    say: "take ready — set the deck, press START",
  });

  // the probe has always carried these three; the UI now shows them
  const live = info.is_live === true || info.live_status === "is_live";
  PROBE_LIVE = live;
  PROBE_URL = url;
  $("liveRow").classList.toggle("hidden", !live);
  if (live && $("liveStartBox")) {
    // the setting decides the default; ticking it here is a one-download
    // override that rides the job (v0.46.1 "the recorder")
    $("liveStartBox").checked = !!LIVE_START_DEFAULT;
  }
  SUBS_EXPANDED = false;              // every probe starts folded
  renderSubsChips(info);
  syncSubLangsWithProbe(info);        // a pick this video lacks goes now
  renderChapterChips(info);
  setFormatsHead(!!info.playlist);

  const tb = $("formats").querySelector("tbody");
  tb.innerHTML = "";

  if (info.playlist) {
    $("playlistRow").classList.remove("hidden");
    if ($("followSay")) $("followSay").textContent = t("Follow");
    $("qualityRow").classList.add("hidden");
    $("soundRow").classList.add("hidden");
    $("probeMeta").textContent =
      (info.count ? t("{n} videos", { n: info.count }) : t("playlist")) +
      (extLabel ? " · " + extLabel : "");
    const entries = info.entries || [];
    PLAYLIST = { count: info.count || entries.length, shown: entries.length };
    PLAYLIST_NONE = false;
    setScopes("live", {
      fmt: t("{n} items", { n: info.count || entries.length }),
      say: "pick items on the deck, then START",
    });
    for (const [i, e] of entries.entries()) {
      const tr = el("tr", "enter");
      // capped lower than a full stagger: a table that takes a quarter second
      // to finish arriving reads as slow
      if (motionMs(150) > 0) tr.style.animationDelay = Math.min(i * 30, 150) + "ms";
      const n = e.index || i + 1;
      const pick = el("td", "fmt-q");
      const box = el("input", "plpick");
      box.type = "checkbox";
      box.dataset.index = String(n);
      box.title = t("include item {n}", { n: n });
      box.onchange = () => syncPlaylistPicks();
      // the number half of the cell picks too: a phone should not have to
      // hit a 14px box (v0.40.10 audit)
      pick.onclick = (e) => {
        if (e.target === box) return;
        box.checked = !box.checked;
        box.onchange();
      };
      pick.append(el("span", "plnum", String(n)), box);
      tr.append(
        pick,
        el("td", "fmt-c", e.title || e.url || "—"),
        el("td", "fmt-s",
           e.duration ? t("{n} min", { n: Math.round(e.duration / 60) }) : "—"),
      );
      tb.append(tr);
    }
    if (info.count && entries.length < info.count) {
      const tr = el("tr");
      tr.append(el("td", "", ""),
                el("td", "muted",
                   t("… {n} more — tick the listed ones, or type a range like 501-600",
                     { n: info.count - entries.length })),
                el("td"));
      tb.append(tr);
    }
    renderAudioLangRow({});
    syncPlaylistPicks(false);
    if (typeof syncProbeMore === "function") syncProbeMore();
    syncToastLane();
    return;
  }

  $("playlistRow").classList.add("hidden");
  PLAYLIST = null;
  PLAYLIST_NONE = false;
  QUALITY_EST = info.quality_estimates || {};
  const usable = (info.formats || []).filter((f) => f.ext && f.format_id);
  renderQualityRow(url, info.site_quality, usable);
  renderAudioLangRow(info);
  renderTake();
  // a video-only pick only makes sense to pair with audio when the site
  // actually publishes a separate audio stream (YouTube does, a plain .mp4 doesn't)
  const separateAudio = usable.some((f) => !hasVideo(f) && hasAudio(f));
  const fmts = dedupeFormats(usable)
    .sort((a, b) => (b.height || b.abr || 0) - (a.height || a.abr || 0));

  for (const [i, f] of fmts.entries()) {
    const tr = el("tr", "enter");
    // capped lower than a full stagger: a table that takes a quarter second
    // to finish arriving reads as slow
    if (motionMs(150) > 0) tr.style.animationDelay = Math.min(i * 30, 150) + "ms";
    const kind = fmtKind(f, separateAudio);
    const cell = el("td", "fmt-c");
    cell.append(el("div", "", fmtCodecs(f) || "—"));
    const kindEl = el("div", "fmt-kind " + kind.cls, kind.label);
    // the rows the "no sound" tick re-labels carry a mark; a row that never
    // had separate audio says so and must not be re-labelled
    if (kind.sound) kindEl.dataset.sound = "1";
    cell.append(kindEl);
    if (f.language) {
      // v0.40.1: with dubs listed separately, a row must say which one it is
      const langEl = el("div", "fmt-lang muted small", String(f.language));
      langEl.title = t("audio track language");
      cell.append(langEl);
    }
    tr.append(
      el("td", "fmt-q", fmtQuality(f) || "—"),
      cell,
      sizeCell(f),
    );
    const td = el("td");
    const btn = el("button", "get", t("Take"));
    btn.dataset.pick = fmtSpec(f, separateAudio);
    // v0.40.1: read the dial when the Take is clicked, not when the table
    // was drawn — a pick frozen at render time ignores a later language
    btn.onclick = () => armTake(fmtSpec(f, separateAudio),
                                fmtQuality(f) || "this file", btn);
    td.append(btn);
    tr.append(td);
    tb.append(tr);
  }
  // the "no sound" choice shows whenever there is a video row to explain
  // (the playlist branch above hid it again)
  const anyVideo = fmts.some(hasVideo);
  $("soundRow").classList.toggle("hidden", !anyVideo);
  if (!fmts.length) {
    const tr = el("tr");
    tr.append(el("td", "muted", t("no formats found")));
    tb.append(tr);
  }
  if (typeof syncProbeMore === "function") syncProbeMore();
  syncToastLane();
}

/* ---------- jobs ---------- */
/** One-click quality picks for the probed video: the engine owns the format
 *  expressions (see QUALITY_PRESETS) so every shell offers the same list. */
function renderQualityRow(url, remembered, formats) {
  const row = $("qualityRow");
  const box = $("qualityBtns");
  if (!row || !box) return;
  box.innerHTML = "";
  const rawList = OV.qualities || [];
  const srcFmts = Array.isArray(formats)
    ? formats
    : (LAST_PROBE && LAST_PROBE.info ? (LAST_PROBE.info.formats || []) : []);
  const usableFmts = srcFmts.filter((f) => f && f.ext && f.format_id);
  const heights = usableFmts
    .filter(hasVideo)
    .map((f) => Number(f.height) || 0)
    .filter((h) => h > 0);
  if (!rawList.length || usableFmts.length <= 1 || !heights.length) {
    row.classList.add("hidden");
    return;
  }
  const maxH = Math.max(...heights);
  const list = rawList.filter((q) => {
    const cap = parseInt(q.key, 10);
    return Number.isNaN(cap) || cap <= maxH;
  });
  if (!list.length) {
    row.classList.add("hidden");
    return;
  }
  for (const q of list) {
    // what you picked for this site last time is marked, not applied: the
    // click is still yours (M20). No chip glows like the lamp before it is
    // armed — "best" included (v0.38.3 audit #4: an unclicked chip read as
    // a second START button).
    const last = remembered && q.key === remembered;
    const btn = el("button", "btn sm" + (last ? " pick" : ""),
      last ? t("{label} · last used", { label: q.label }) : q.label);
    const est = QUALITY_EST[q.key];
    if (est) {
      // v0.40.5: what this pick will weigh — the site's own advertised
      // sizes, added the way the pick works (engine-side, per probe)
      const size = el("span", "qsize", " ~" + humanBytes(est));
      size.title = t("about {size} — the site's advertised sizes, added the way this pick works",
                     { size: humanBytes(est) });
      btn.append(size);
    }
    btn.dataset.pick = q.fmt;
    btn.title = last
      ? t("your pick for this site last time — click to arm it as the take")
      : t("arm the take at best up to {label} ({fmt})",
          { label: q.label, fmt: q.fmt });
    btn.onclick = () => armTake(q.fmt, q.label, btn);
    box.append(btn);
  }
  row.classList.remove("hidden");
}

/** How many jobs are in flight — shown on the Queue tab. */
function renderQueueBadge(jobs) {
  const badge = $("queueCount");
  if (!badge) return;
  const list = jobs || [];
  let active = 0, failedRaw = 0;
  for (const j of list) {
    if (ACTIVE.has(j.status)) active += 1;
    else if (j.status === "error" || j.status === "interrupted") failedRaw += 1;
  }
  // v0.46.6: when nothing is in flight but failures exist, the badge
  // carries the failure count in rose — a dead download must never hide
  // behind a clean tab (queue critique, 2026-10-11)
  const failed = active ? 0 : failedRaw;
  const sig = active + "|" + failed + "|" + LANG;
  if (badge.dataset.sig === sig) return;
  badge.dataset.sig = sig;
  const n = active || failed;
  const was = !badge.classList.contains("hidden");
  badge.textContent = n > 9 ? "9+" : String(n);
  badge.classList.toggle("hidden", !n);
  badge.classList.toggle("bad", !active && !!failed);
  // v0.46.7: the badge says what it counts (it baked silently into the
  // tab's accessible name before — critique round 2)
  const why = active
    ? t("{n} downloads running", { n: active })
    : t("{n} downloads failed", { n: failed });
  badge.title = n ? why : "";
  if (n) badge.setAttribute("aria-label", why);
  else badge.removeAttribute("aria-label");
  if (n && !was) {
    // it appears: a quick scale-in, so a started download never just pops a
    // number into the corner (v0.42.1)
    badge.classList.remove("badge-in");
    void badge.offsetWidth;
    badge.classList.add("badge-in");
  }
}

function playlistMode() {
  return !$("playlistRow").classList.contains("hidden");
}

/* --- picking playlist items -------------------------------------------------
   The range field is what the engine is sent (blank = every item). The pick
   list edits the part of the playlist it shows; the field keeps anything the
   list cannot represent, so a typed range is never silently narrowed
   (v0.21.1 audit: "1-600" on a 500-entry probe became "1-500"). */

// what the playlist on screen really holds, and whether "None" was pressed
// (blank means *everything* to the engine, so "none" needs its own state)
let PLAYLIST = null;
let PLAYLIST_NONE = false;

/** "1-5,8" → {1,2,3,4,5,8}; null when it is not a range at all (blank = all). */
function parseItemRange(text) {
  const out = new Set();
  if (!text) return null;
  for (const part of text.split(",")) {
    const s = part.trim();
    if (!s) continue;
    const m = s.match(/^(\d+)\s*-\s*(\d+)$/);
    if (m) {
      const a = Number(m[1]);
      const b = Number(m[2]);
      if (a < 1 || b < a || b - a > 5000) return null;
      for (let i = a; i <= b; i++) out.add(i);
    } else if (/^\d+$/.test(s)) {
      if (Number(s) < 1) return null;
      out.add(Number(s));
    } else {
      return null;
    }
  }
  return out;
}

function pickedBoxes() {
  return Array.from(document.querySelectorAll("#formats .plpick"));
}

/** The picked items, in the syntax the field and the engine speak. */
function selectedPlaylistItems() {
  return pickedBoxes()
    .filter((b) => b.checked)
    .map((b) => Number(b.dataset.index))
    .sort((a, b) => a - b)
    .join(",");
}

function playlistFieldText() {
  return (($("playlistItems") || {}).value || "").trim();
}

/** One place decides what the pick label and the button say. */
function renderPlaylistState() {
  const label = $("plCount");
  const btn = $("playlistBtn");
  const boxes = pickedBoxes();
  const shown = boxes.length;
  const total = (PLAYLIST && PLAYLIST.count) || shown;
  const text = playlistFieldText();
  const want = text ? parseItemRange(text) : null;
  const junk = text && want === null;
  const none = PLAYLIST_NONE && !text;
  const count = want ? want.size : 0;
  if (boxes.some((b) => b.checked)) PLAYLIST_NONE = false;
  if (label) {
    label.textContent = junk ? t("type a range like 1-5,8")
      : none ? t("none picked")
      : text ? (count <= total
                ? t("{count} picked of {total}", { count: count, total: total })
                : t("{count} picked", { count: count }))
      : (shown < total
         ? t("all {total} · first {shown} listed", { total: total, shown: shown })
         : t("all {total}", { total: total }));
  }
  if (btn) {
    btn.disabled = Boolean(junk || none);
    btn.textContent = junk ? t("fix the range")
      : none ? t("pick items first")
      : text ? t("Download {count} picked", { count: count }) : t("Download playlist");
  }
  renderTake();
}

function syncPlaylistPicks(fromUser = true) {
  // A fresh probe lands here too — and "nothing ticked yet" is not the same
  // as "the user un-ticked everything": the first wants the whole playlist
  // (blank field, "Download playlist"), the second wants the refusal. Only a
  // human call may arm the trap (2026-10-02 report: fresh probes said
  // "none picked" with a dead start button).
  const boxes = pickedBoxes();
  const shown = new Set(boxes.map((b) => Number(b.dataset.index)));
  const text = playlistFieldText();
  const want = text ? parseItemRange(text) : null;
  // boxes -> field, but only for indices the list can show: a range reaching
  // past the listed entries stays exactly as typed
  const representable = text ? (want !== null &&
    [...want].every((i) => shown.has(i))) : true;
  if (representable) {
    const value = selectedPlaylistItems();
    if ($("playlistItems").value !== value) $("playlistItems").value = value;
    // unchecking the last box has to mean NOTHING, never "all": an empty
    // field is the engine's word for the whole playlist, so arm the same
    // refusal the None button uses (UI review — this was the trap v0.21.2
    // closed for None, still open on the manual path)
    if (fromUser && boxes.length > 0 && !boxes.some((b) => b.checked)) PLAYLIST_NONE = true;
  }
  renderPlaylistState();
}

/** A typed range ticks the matching boxes back; junk is shown, not hidden. */
function checkboxFromRange() {
  const text = playlistFieldText();
  const want = text ? parseItemRange(text) : null;
  if (text && want === null) { renderPlaylistState(); return; }
  PLAYLIST_NONE = false;
  for (const b of pickedBoxes()) {
    b.checked = want === null ? false : want.has(Number(b.dataset.index));
  }
  syncPlaylistPicks();
}

function pickAll(checked) {
  const boxes = pickedBoxes();
  for (const b of boxes) b.checked = checked;
  // "All" means the listed items; "None" means nothing at all — it must never
  // fall back to the blank field, which the engine reads as the whole playlist
  $("playlistItems").value = checked ? selectedPlaylistItems() : "";
  PLAYLIST_NONE = !checked && boxes.length > 0;
  renderPlaylistState();
}

let _SUPPRESS_QUEUE_TOAST = false;

async function startJob(url, fmt, preset, playlist, triggerBtn) {
  if (playlist && PLAYLIST_NONE && !playlistFieldText()) {
    toast(t("pick at least one item first"), "bad");
    return false;
  }
  if (!url) {
    toast(t("paste a video link first"), "bad");
    return false;
  }
  if (url === PROBE_FAILED_URL) {
    // belt and braces behind the disabled controls: no path may queue a link
    // the probe just refused (v0.49.6)
    toast(window.AndroidHost
      ? t("this link cannot be read here — open it in the browser, press play, then Scan")
      : t("this link cannot be read here — open it in the browser, then hand the stream over with the extension"), "bad");
    return false;
  }
  // A start can take most of a second (SQLite lock, a busy worker), and a
  // button that does not move invites a second and third tap — which queued
  // the same video twice (motion review). Disable it for the round-trip.
  if (triggerBtn) {
    triggerBtn.disabled = true;
    triggerBtn.classList.add("busy");
  }
  try {
    const body = { url };
    // a job off a browser handoff reuses the page's captured headers — they
    // live in the engine, keyed by the handoff, and never pass through here
    if (HANDOFF && url === HANDOFF.url) body.handoff_id = HANDOFF.id;
    if (fmt) body.fmt = fmt;
    // the audio intent only applies when no explicit format was picked
    // (yt-dlp refuses fmt + preset together)
    const audio = fmt ? null : (preset || OV.preset);
    if (audio) body.preset = audio;
    if (playlist) body.playlist_items = playlistFieldText();
    let ov = readOv();
    // the "no sound" tick rides every start from this card — a format chip,
    // "best quality", or the whole playlist: no_audio is the engine's key
    // for "do not pair this video with the site's audio" (2026-09-27)
    if ($("noSound").checked) ov = { ...(ov || {}), no_audio: true };
    if (PROBE_LIVE) {
      // a live recording: the flag the card and the watchdog ride on, and
      // the one-off "from the beginning" pick, explicit both ways
      body.live = true;
      ov = { ...(ov || {}),
             live_from_start: !!($("liveStartBox") && $("liveStartBox").checked) };
    }
    if (ov) body.overrides = ov;
    // say what rode — and what a format pick silently replaced: jobs used to
    // report a bare "Added to downloads" either way (v0.35.0)
    const ovK = ov ? Object.keys(ov).length : 0;
    const note = (fmt && OV.preset)
      ? t(" — “{name}” skipped: your format pick replaces it",
          { name: OV.name || OV.preset })
      : (OV.name && (body.preset === OV.preset || ovK)
        ? t(" — with preset “{name}”", { name: OV.name })
        : (ovK ? (ovK === 1 ? t(" — with 1 option set below")
                            : t(" — with {n} options set below", { n: ovK }))
          : (TAKE.label ? t(" — {label}", { label: t(TAKE.label) }) : "")));
    await api("/jobs", { method: "POST", body: JSON.stringify(body) });
    // the block says "this download only" — so it is spent on this download
    // (v0.21.1 audit: it used to stick to every job for the rest of the session)
    clearOv();
    PLAYLIST_NONE = false;
    const toastOpts = _SUPPRESS_QUEUE_TOAST ? undefined
      : { actions: [{ label: t("Show queue"), onClick: () => showTab("queue") }] };
    toast((playlist ? t("Playlist added to downloads")
                    : t("Added to downloads")) + note, "info", toastOpts);
    pollNow();
    return true;
  } catch (e) {
    toast(t("could not start download: {msg}", { msg: e.message }), "bad");
    return false;
  } finally {
    if (triggerBtn) {
      triggerBtn.disabled = false;
      triggerBtn.classList.remove("busy");
    }
  }
}

/**
 * One tap: queue the pasted link with the settings' own quality and go to the
 * queue. Probe exists so a link can be inspected; this exists for the times
 * the answer is already known (v0.47.28, the YTDLnis/cobalt shape).
 */
async function quickStart() {
  const url = $("url").value.trim();
  if (!url) {
    toast(t("paste a video link first"), "bad");
    $("url").focus();
    return false;
  }
  if (url === PROBE_FAILED_URL) {
    toast(window.AndroidHost
      ? t("this link cannot be read here — open it in the browser, press play, then Scan")
      : t("this link cannot be read here — open it in the browser, then hand the stream over with the extension"), "bad");
    return false;
  }
  const btn = $("quickBtn");
  if (PROBE_OK_URL !== url) {
    if (btn) {
      btn.disabled = true;
      btn.classList.add("busy");
      btn.textContent = t("Checking link…");
    }
    try {
      await doProbe();
    } finally {
      if (btn) {
        btn.classList.remove("busy");
        btn.textContent = t("Download now");
      }
      syncStartState();
    }
    if (PROBE_OK_URL !== url) return false;
  }
  _SUPPRESS_QUEUE_TOAST = true;
  let ok = false;
  try {
    ok = await startJob(url, null, null, null, btn);
  } finally {
    _SUPPRESS_QUEUE_TOAST = false;
  }
  if (ok) showTab("queue");
  return ok;
}

/* --- "This download only": a patch over the saved settings ---------------- */

// the audio intent of an applied preset (fmt and preset are exclusive in yt-dlp)
// plus its full patch: the block only shows a few of the options a preset may
// carry, so the rest must ride along instead of being lost on apply
// OV.name remembers WHICH preset is applied, so the block can show what it
// carries and offer to update it (v0.34.0)
const OV = { preset: null, name: null, patch: {}, defaults: null, perJobKeys: null };

/** The block's values as a patch — only what the user actually set.
 *  A field the user emptied or unticked *removes* the preset's value too:
 *  otherwise the form says "use my settings" while the download does not
 *  (v0.21.1 audit). */
function readOv() {
  const patch = { ...(OV.patch || {}) };
  const subs = $("ovSubs").value;
  if (subs) {
    patch.subtitles_mode = subs;
    const langs = $("ovSubLangs").value.trim();
    delete patch.subtitles_langs;          // no field, no claim
    if (langs) patch.subtitles_langs = langs;
  } else {
    delete patch.subtitles_mode;
    delete patch.subtitles_langs;
  }
  // this download's own title/artist, and chapter splitting
  const ttl = ($("ovTitle") && $("ovTitle").value.trim()) || "";
  const art = ($("ovArtist") && $("ovArtist").value.trim()) || "";
  if (ttl) patch.meta_title = ttl; else delete patch.meta_title;
  if (art) patch.meta_artist = art; else delete patch.meta_artist;
  if ($("ovSplit") && $("ovSplit").checked && CHAPTERS.length) {
    patch.split_chapters = true;
    patch.chapters = CHAPTERS;
  } else {
    delete patch.split_chapters;
    delete patch.chapters;
  }
  const sb = $("ovSb").value;
  if (sb) patch.sponsorblock_mode = sb; else delete patch.sponsorblock_mode;
  // three-state: "" = use my settings, "on"/"off" = a claim about this job.
  // A checkbox could only express "on", so switching a global embed off for
  // one download was impossible (v0.21.2 audit).
  const meta = $("ovMeta").value;
  if (meta === "on") patch.embed_metadata = true;
  else if (meta === "off") patch.embed_metadata = false;
  else delete patch.embed_metadata;
  const thumb = $("ovThumb").value;
  if (thumb === "on") patch.embed_thumbnail = true;
  else if (thumb === "off") patch.embed_thumbnail = false;
  else delete patch.embed_thumbnail;
  const raw = $("ovRaw").value.trim();
  if (raw) patch.raw_args = raw; else delete patch.raw_args;
  // clip: both times or none — half a range is not a range
  const clipStart = $("ovClipStart").value.trim();
  const clipEnd = $("ovClipEnd").value.trim();
  if (clipStart && clipEnd) patch.download_sections = `${clipStart}-${clipEnd}`;
  else delete patch.download_sections;
  const container = $("ovContainer").value;
  if (container) patch.video_container = container;
  else delete patch.video_container;
  if ($("ovArchive").value === "ignore") patch.archive_ignore = true;
  else delete patch.archive_ignore;
  return Object.keys(patch).length ? patch : null;
}

function clearOv() {
  OV.preset = null;
  OV.name = null;
  OV.patch = {};
  $("ovSubs").value = "";
  $("ovSubLangs").value = "";
  $("ovSb").value = "";
  $("ovMeta").value = "";
  $("ovThumb").value = "";
  $("ovRaw").value = "";
  $("ovClipStart").value = "";
  $("ovClipEnd").value = "";
  if ($("ovTitle")) $("ovTitle").value = "";
  if ($("ovArtist")) $("ovArtist").value = "";
  if ($("ovSplit")) $("ovSplit").checked = false;
  // the chapters belong to a link, not to the session: a cleared form must
  // not hand the next link the previous video's cut points (v0.47.29 audit)
  CHAPTERS = [];
  if ($("ovSplitField")) $("ovSplitField").hidden = true;
  $("ovContainer").value = "";
  $("ovArchive").value = "";
  $("ovPreset").value = "";
  $("ovSaveRow").classList.add("hidden");
  $("ovSaveMsg").classList.add("hidden");
  $("ovSaveName").value = "";
  syncChapterChipState();
  renderOvCount();
  renderOvPresetInfo();
  renderOvPresetActions();
}

/** 300+ rows must not become 300 tab stops: the catalogue owns ONE, and the
 *  arrow keys move inside it (the standard roving-tabindex pattern). Enter or
 *  Space picks, exactly as a click does. Without this the whole yt-dlp option
 *  browser was mouse-only (motion review). */
function makeOptionRowReachable(row, activate) {
  row.tabIndex = -1;
  row.setAttribute("role", "button");
  row.addEventListener("focus", () => {
    const list = row.closest(".optlist");
    if (!list) return;
    list.querySelectorAll('.optrow[tabindex="0"]')
      .forEach((r) => { r.tabIndex = -1; });
    row.tabIndex = 0;
  });
  row.addEventListener("keydown", (e) => {
    const list = row.closest(".optlist");
    if (!list) return;
    const rows = [...list.querySelectorAll(".optrow")];
    const i = rows.indexOf(row);
    if (e.key === "ArrowDown" && i >= 0 && i < rows.length - 1) {
      e.preventDefault();
      rows[i + 1].focus();
    } else if (e.key === "ArrowUp" && i > 0) {
      e.preventDefault();
      rows[i - 1].focus();
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const target = e.key === "Home" ? rows[0] : rows[rows.length - 1];
      if (target) target.focus();
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      activate();
    }
  });
}

/** The single tab stop for the option list: focusing it lands on the first
 *  row, so Tab from the search box can reach the catalogue at all. */
function initOptionListKeyboard() {
  const list = $("optionsList");
  if (!list || list.tabIndex >= 0) return;
  list.tabIndex = 0;
  list.addEventListener("focus", () => {
    if (document.activeElement === list) {
      const first = list.querySelector(".optrow");
      if (first) first.focus();
    }
  });
}

/** The little "N options" chip on the collapsed summary. */
function renderOvCount() {
  const patch = readOv();
  const n = (patch ? Object.keys(patch).length : 0) + (OV.preset ? 1 : 0);
  // the same count, echoed on the card where the downloads actually start:
  // an armed preset used to be visible only in the collapsed block below the
  // formats table — nowhere near "Download best quality" (v0.35.0)
  const bar = $("armedBar");
  const txt = $("armedText");
  if (!n) {
    // input + change fire back-to-back on a select/checkbox, and the second
    // event used to wipe the label at 0 ms while the first fold was running
    if (bar._clearT && !bar.classList.contains("armed-open")) {
      const c = $("ovCount");
      if (c) { c.classList.add("hidden"); c.textContent = ""; c.removeAttribute("title"); }
      return;
    }
    clearTimeout(bar._clearT);
    bar._clearT = 0;
    if (bar._clearEnd) {
      bar.removeEventListener("transitionend", bar._clearEnd);
      bar._clearEnd = null;
    }
    const wasOpen = bar.classList.contains("armed-open");
    bar.classList.remove("armed-open");
    const clearTxt = () => {
      clearTimeout(bar._clearT);
      bar._clearT = 0;
      if (bar._clearEnd) {
        bar.removeEventListener("transitionend", bar._clearEnd);
        bar._clearEnd = null;
      }
      if (!bar.classList.contains("armed-open")) txt.textContent = "";
    };
    if (!wasOpen || motionMs(1) === 0) {
      clearTxt();
    } else {
      bar._clearEnd = (e) => {
        if (e.target === bar && e.propertyName === "grid-template-rows") clearTxt();
      };
      bar.addEventListener("transitionend", bar._clearEnd);
      bar._clearT = setTimeout(clearTxt, motionMs(260));
    }
  } else {
    clearTimeout(bar._clearT);
    bar._clearT = 0;
    if (bar._clearEnd) {
      bar.removeEventListener("transitionend", bar._clearEnd);
      bar._clearEnd = null;
    }
    const entry = OV.name
      ? (PRESETS || []).find((p) => p.name === OV.name) : null;
    const k = patch ? Object.keys(patch).length : 0;
    const what = entry
      ? "“" + entry.name + "”" + (entry.description ? " — " + entry.description : "")
      : OV.name ? "“" + OV.name + "”"
        : (k === 1 ? t("1 option set below")
                   : t("{k} options set below", { k: k }));
    txt.textContent = t("next download: {what}", { what: what });
    bar.classList.add("armed-open");
  }
  const chip = $("ovCount");
  if (!n) {
    chip.classList.add("hidden");
    chip.textContent = "";
    chip.removeAttribute("title");
    return;
  }
  const parts = [];
  if (OV.preset) parts.push(OV.preset.replace(/^(audio|video)-/, ""));
  if (patch) parts.push(Object.keys(patch).length === 1
    ? t("1 option") : t("{n} options", { n: Object.keys(patch).length }));
  chip.textContent = parts.join(" · ");
  // name them on hover/for screen readers: the chip says how many, but the
  // question people actually have is WHICH — a leftover clip or subtitle
  // filter from a preset used to be invisible until the download was wrong
  // (motion review)
  const keys = patch ? Object.keys(patch) : [];
  chip.title = [OV.preset ? t("preset {name}", { name: OV.preset }) : "", ...keys]
    .filter(Boolean).join(", ");
  chip.setAttribute("aria-label", chip.title
    ? t("active for this download: {keys}", { keys: chip.title }) : "");
  chip.classList.remove("hidden");
}

/** Apply a preset's patch to the block (and remember its audio intent). */
function applyOvPreset() {
  const name = $("ovPreset").value;
  if (!name) return;
  const entry = (PRESETS || []).find((p) => p.name === name);
  if (!entry) return;
  clearOv();
  const patch = entry.patch || {};
  OV.preset = patch.preset || null;
  OV.name = name;
  // keep every option the preset carries, even the ones the block cannot show
  OV.patch = { ...patch };
  delete OV.patch.preset;
  if (patch.subtitles_mode) $("ovSubs").value = patch.subtitles_mode;
  if (patch.subtitles_langs) $("ovSubLangs").value = patch.subtitles_langs;
  if (patch.sponsorblock_mode) $("ovSb").value = patch.sponsorblock_mode;
  // a preset that says "off" must show as off: with a checkbox it looked
  // untouched, and the next read re-sent the preset without the claim
  $("ovMeta").value =
    patch.embed_metadata === true ? "on"
      : patch.embed_metadata === false ? "off" : "";
  $("ovThumb").value =
    patch.embed_thumbnail === true ? "on"
      : patch.embed_thumbnail === false ? "off" : "";
  if (patch.raw_args) $("ovRaw").value = patch.raw_args;
  if (patch.download_sections) {
    // the preset stores one string; the block shows two fields
    const [start, end] = String(patch.download_sections)
      .replace(/^\*/, "").split("-");
    $("ovClipStart").value = (start || "").trim();
    $("ovClipEnd").value = (end || "").trim();
  }
  if (patch.video_container) $("ovContainer").value = patch.video_container;
  if (patch.archive_ignore) $("ovArchive").value = "ignore";
  $("ovPreset").value = name;
  syncChapterChipState();
  renderOvCount();
  renderOvPresetInfo();
  renderOvPresetActions();
  const n = Object.keys(readOv() || {}).length + (OV.preset ? 1 : 0);
  toast(t("preset “{name}” applied — {n} option(s) for the next download",
           { name: name, n: n }));
}

/** What the applied preset carries, spelled out — the block shows a few of
 *  these fields, but a preset may set options it has no field for, and those
 *  used to ride invisibly (v0.34.0). */
function renderOvPresetInfo() {
  const box = $("ovPresetInfo");
  const entry = OV.name
    ? (PRESETS || []).find((p) => p.name === OV.name) : null;
  if (!entry) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  const patch = entry.patch || {};
  const sets = Object.keys(patch).map((k) => k + "=" + patch[k]).join(" · ");
  box.textContent = t("preset “{name}”", { name: entry.name })
    + (entry.builtin ? " " + t("(built-in)") : "")
    + (entry.description ? " — " + entry.description : "")
    + (sets ? " · " + t("sets {sets}", { sets: sets }) : "");
  box.classList.remove("hidden");
}

/** "Update “name”" exists only for the user's own presets: a built-in is
 *  code, and overwriting it is not a thing — save a copy instead. */
function renderOvPresetActions() {
  const upd = $("ovUpdate");
  const entry = OV.name
    ? (PRESETS || []).find((p) => p.name === OV.name) : null;
  if (entry && !entry.builtin) {
    upd.textContent = t("Update “{name}”", { name: entry.name });
    upd.title = t("write the fields above into this preset");
    upd.classList.remove("hidden");
  } else {
    upd.classList.add("hidden");
  }
}

/** The block's fields as a patch — exactly what a download would carry. */
function presetFromPanel() {
  const patch = { ...(readOv() || {}) };
  if (OV.preset) patch.preset = OV.preset;
  return patch;
}

function showOvSaveMsg(text, cls) {
  const msg = $("ovSaveMsg");
  msg.textContent = text;
  msg.className = "msg " + cls;
}

async function savePanelPreset() {
  const name = $("ovSaveName").value.trim();
  const patch = presetFromPanel();
  if (!Object.keys(patch).length) {
    showOvSaveMsg(t("set an option first — a preset needs at least one"), "warn");
    return;
  }
  if (!name) {
    showOvSaveMsg(t("give it a name first"), "warn");
    return;
  }
  try {
    await api("/presets", { method: "POST", body: JSON.stringify({ name, patch }) });
    $("ovSaveMsg").classList.add("hidden");
    $("ovSaveRow").classList.add("hidden");
    $("ovSaveName").value = "";
    OV.name = name;               // it is what the block now carries
    await loadPresets();          // dropdown (selects it), info line, Settings
    toast(t("saved “{name}” — {n} option(s)",
            { name: name, n: Object.keys(patch).length }));
  } catch (e) {
    showOvSaveMsg(t("could not save: {msg}", { msg: e.message }), "bad");
  }
}

async function updatePanelPreset() {
  const entry = OV.name
    ? (PRESETS || []).find((p) => p.name === OV.name) : null;
  if (!entry || entry.builtin) return;
  const patch = presetFromPanel();
  if (!Object.keys(patch).length) {
    toast(t("set an option first — a preset needs at least one"), "bad");
    return;
  }
  try {
    await api("/presets", { method: "POST",
                            body: JSON.stringify({ name: entry.name, patch }) });
    await loadPresets();
    toast(t("“{name}” updated — {n} option(s)",
            { name: entry.name, n: Object.keys(patch).length }));
  } catch (e) {
    toast(t("could not update: {msg}", { msg: e.message }), "bad");
  }
}

function renderOvPresets() {
  const sel = $("ovPreset");
  const keep = sel.value;
  sel.innerHTML = "";
  const blank = el("option", "", t("— apply a preset —"));
  blank.value = "";
  sel.append(blank);
  const groups = [[true, t("built-in")], [false, t("saved")]];
  for (const [builtin, label] of groups) {
    const items = (PRESETS || []).filter((p) => !!p.builtin === builtin);
    if (!items.length) continue;
    const group = document.createElement("optgroup");
    group.label = label;
    for (const p of items) {
      const o = el("option", "", p.name +
        (p.description ? " — " + p.description : ""));
      o.value = p.name;
      group.append(o);
    }
    sel.append(group);
  }
  // the select mirrors which preset is APPLIED (OV.name), not a stale pick:
  // a freshly saved preset only becomes selectable after this re-render
  sel.value = (OV.name && Array.from(sel.options).some((o) => o.value === OV.name))
    ? OV.name : keep;
}

function initOverrides() {
  $("ovPreset").onchange = () => {
    if ($("ovPreset").value) applyOvPreset();
    else { clearOv(); toast(t("cleared — using your settings")); }
  };
  $("ovClear").onclick = () => { clearOv(); toast(t("cleared — using your settings")); };
  // the preset row grows the two actions it used to lack (v0.34.0): save
  // the block as a preset, and write the fields back into the applied one
  $("ovSaveLink").onclick = () => {
    $("ovSaveRow").classList.remove("hidden");
    $("ovSaveMsg").classList.add("hidden");
    $("ovSaveMsg").textContent = "";
    $("ovSaveName").focus();
  };
  $("ovSaveGo").onclick = savePanelPreset;
  $("ovSaveCancel").onclick = () => {
    $("ovSaveRow").classList.add("hidden");
    $("ovSaveMsg").classList.add("hidden");
    $("ovSaveMsg").textContent = "";
  };
  $("ovUpdate").onclick = updatePanelPreset;
  $("ovSaveName").addEventListener("keydown", (e) => {
    if (e.key === "Enter") savePanelPreset();
  });
  // the "whole video" button sat in the clip row since v0.22.0 with nothing
  // attached to it (UI review): pressing it did nothing at all
  $("ovClipClear").onclick = () => {
    $("ovClipStart").value = "";
    $("ovClipEnd").value = "";
    syncChapterChipState();
    renderOvCount();
  };
  // the strip's clear button is the block's Clear; tapping its text brings
  // the block in — the card echoes the block, it does not duplicate it (v0.35.0)
  $("armedClear").onclick = () => {
    clearOv();
    toast(t("cleared — using your settings"));
  };
  $("armedText").tabIndex = 0;
  $("armedText").setAttribute("role", "button");
  $("armedText").onkeydown = (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    $("armedText").onclick();   // one behaviour, two doors (v0.38.3 audit #12)
  };
  $("armedText").onclick = () => {
    $("ovBlock").open = true;
    // instant, not smooth: a smooth scroll proved inert in the stripped-down
    // headless browser — and a tap that appears to do nothing is worse than
    // a jump (v0.35.0)
    $("ovBlock").scrollIntoView({ block: "start" });
  };
  for (const id of ["ovSubs", "ovSubLangs", "ovSb", "ovMeta", "ovThumb", "ovRaw",
                    "ovClipStart", "ovClipEnd", "ovContainer", "ovArchive",
                    "ovTitle", "ovArtist", "ovSplit"]) {
    $(id).addEventListener("input", renderOvCount);
    $(id).addEventListener("change", renderOvCount);
  }
  for (const id of ["ovClipStart", "ovClipEnd"]) {
    $(id).addEventListener("input", syncChapterChipState);
    $(id).addEventListener("change", syncChapterChipState);
  }
}

function progressPct(j) {
  const total = j.progress && j.progress.total_bytes;
  return total ? Math.min(100, (j.progress.downloaded_bytes / total) * 100) : 0;
}

function jobSig(j) {
  const saved = j.status === "paused" && j.progress && j.progress.downloaded_bytes
    ? Math.floor(j.progress.downloaded_bytes) : 0;
  return j.status + "|" + (j.paused_reason || "") + "|" +
    (j.filepath ? "p" : "") + "|" + (j.error ? "e" : "") + "|" +
    (j.note || "") + "|" + (saved ? "s" : "");
}

function metaParts(j) {
  const downloading = j.status === "downloading";
  if (j.live && downloading) {
    // a live recording has no total and no honest ETA: time on air and
    // bytes on disk are the truth it has (v0.46.1 "the recorder")
    const started = Date.parse(j.created_at || "");
    const secs = started ? Math.max(0, Math.round((Date.now() - started) / 1000)) : null;
    const onAir = secs != null
      ? (secs >= 3600 ? Math.floor(secs / 3600) + ":" +
            String(Math.floor((secs % 3600) / 60)).padStart(2, "0")
        : String(Math.floor(secs / 60))) + ":" + String(secs % 60).padStart(2, "0")
      : "";
    // the ffmpeg downloader emits no per-byte progress for a live:
    // downloaded_bytes can sit at 0 while the file on disk grows — the
    // stat is the truth a recorder should report
    const bytes = (j.progress && j.progress.downloaded_bytes) || j.size_bytes || 0;
    return [...(onAir ? [t("{t} on air", { t: onAir })] : []),
            ...(bytes ? [humanBytes(bytes) + " " + t("recorded")] : [])];
  }
  const pct = Math.round(progressPct(j));
  const spd = j.progress && j.progress.speed ? humanBytes(j.progress.speed) + "/s" : "";
  // an ETA is an estimate, not a measurement: it reads in the same clock
  // voice as every other duration (0:19, 2:05, 1:02:03) — the raw engine
  // float (19.126124260462905) was fake precision on the readout
  // (2026-10-12, field report)
  const eta = j.progress && j.progress.eta != null
    ? t("ETA {t}", { t: clock(j.progress.eta) }) : "";
  const pl = j.progress && j.progress.playlist_index && j.progress.playlist_count
    ? t("video {i}/{n}", { i: j.progress.playlist_index,
                          n: j.progress.playlist_count }) : "";
  const size = `${humanBytes(j.progress && j.progress.downloaded_bytes)} / ${humanBytes(j.progress && j.progress.total_bytes)}`;
  // A queued or merging job has no percentage worth printing ("0%" beside a
  // moving bar reads as a stall) and nothing has been fetched yet, so its
  // bytes read as "0 B / 0 B" — show only what is actually known.
  const known = j.progress && (j.progress.total_bytes || j.progress.downloaded_bytes);
  return [...(pl ? [pl] : []), ...(downloading ? [pct + "%"] : []),
          ...(spd ? [spd] : []), ...(eta ? [eta] : []), ...(known ? [size] : [])];
}

/** Stop a still-running job (cancel + wait for the worker), then delete it. */
async function settleThenDelete(job) {
  if (ACTIVE.has(job.status)) {
    await api(`/jobs/${job.id}/cancel`, { method: "POST" });
    for (let i = 0; i < 12; i++) {
      const { jobs } = await api("/jobs");
      const cur = jobs.find((x) => x.id === job.id);
      if (!cur || !ACTIVE.has(cur.status)) break;
      await new Promise((r) => setTimeout(r, 250));
    }
  }
  return api(`/jobs/${job.id}/delete`, { method: "POST" });
}

/* ---------- queue bulk actions (v0.44.x audit) ----------
   The sieve made big queues readable; acting on them still meant one modal
   per row. Two counters do the bulk work — retry everything failed, clear
   everything filed — each behind its own single confirm. */
function sumActiveSpeed(jobs) {
  let total = 0;
  for (const j of (jobs || [])) {
    if (!ACTIVE.has(j.status)) continue;
    const sp = j.progress && Number(j.progress.speed);
    if (Number.isFinite(sp) && sp > 0) total += sp;
  }
  return total;
}

function renderQueueActions(jobs) {
  const list = jobs || [];
  // v0.46.7 "the brief": the queue answers its own question before you
  // scroll — counts on the chips and one mono state line (critique round 2)
  const counts = { all: list.length, active: 0, filed: 0, error: 0, stopped: 0 };
  let pausedN = 0;
  for (const j of list) {
    counts[queueBucket(j.status)] += 1;
    if (j.status === "paused") pausedN += 1;
  }
  const activeSpeed = counts.active ? sumActiveSpeed(list) : 0;
  const failed = counts.error;
  const filed = counts.filed;
  const filters = $("queueFilters");
  if (filters) {
    const fsig = counts.all + "|" + counts.active + "|" + filed + "|" + failed + "|" + counts.stopped + "|" + QFILTER + "|" + LANG;
    if (filters.dataset.sig !== fsig) {
      filters.dataset.sig = fsig;
      for (const b of filters.querySelectorAll("[data-qfilter]")) {
        const base = t(b.dataset.i18n || b.textContent);
        const n = counts[b.dataset.qfilter] || 0;
        b.textContent = n ? base + " " + n : base;
        if (b.dataset.qfilter === "stopped") {
          b.classList.toggle("hidden", !n && QFILTER !== "stopped");
        }
      }
    }
  }
  const st = $("queueState");
  if (st) {
    const parts = [];
    if (counts.active) {
      const label = activeSpeed > 0
        ? t("{n} running · {speed}", { n: counts.active, speed: humanBytes(activeSpeed) + "/s" })
        : t("{n} running", { n: counts.active });
      parts.push([label, "amber"]);
    } else {
      parts.push([t("nothing running"), "dim"]);
    }
    if (counts.filed) parts.push([t("{n} filed", { n: counts.filed }), "green"]);
    if (counts.error) parts.push([t("{n} failed", { n: counts.error }), "rose"]);
    if (counts.stopped) parts.push([t("{n} stopped", { n: counts.stopped }), "dim"]);
    // a poll that found the same numbers must not rebuild these nodes every
    // 1.2s (the bins rail got the same guard in v0.47.26)
    const sig = parts.map(([text, tone]) => tone + ":" + text).join("|");
    if (st.dataset.sig !== sig) {
      st.dataset.sig = sig;
      st.replaceChildren();
      parts.forEach(([text, tone], i) => {
        if (i) st.append(el("span", "qsep", "\u00b7"));
        const chip = el("span", "qstat");
        chip.append(el("span", "sdot " + tone), el("span", "", text));
        st.append(chip);
      });
    }
  }
  const box = $("queueActions");
  if (!box) return;
  const asig = counts.active + "|" + pausedN + "|" + failed + "|" + filed + "|" + LANG;
  if (box.dataset.sig === asig) return;
  box.dataset.sig = asig;
  const pa = $("queuePauseAll"), ra = $("queueResumeAll");
  const rb = $("queueRetryFailed"), cb = $("queueClearFiled");
  const ch = $("queueClearHistory");
  if (pa) {
    pa.textContent = t("Pause all ({n})", { n: counts.active });
    pa.classList.toggle("hidden", counts.active < 2);
  }
  if (ra) {
    ra.textContent = t("Resume all ({n})", { n: pausedN });
    ra.classList.toggle("hidden", pausedN < 2);
  }
  rb.textContent = t("Retry failed ({n})", { n: failed });
  cb.textContent = t("Delete filed files ({n})", { n: filed });
  cb.title = t("deletes the filed files from your downloads folder");
  rb.classList.toggle("hidden", !failed);
  cb.classList.toggle("hidden", !filed);
  if (ch) {
    // v0.47.7: forget the rows, keep the files. Desktop only — on the phone
    // the downloads live in app storage, so a cleared row would leave a file
    // the user cannot reach (owner's call, 2026-10-18).
    ch.textContent = t("Clear history ({n})", { n: filed });
    ch.title = t("clear the history — the files stay in your downloads folder");
    ch.classList.toggle("hidden", !filed || ANDROID());
  }
  box.classList.toggle("hidden", counts.active < 2 && pausedN < 2 && !failed && !filed);
}

async function pauseAllJobs() {
  const { jobs } = await api("/jobs").catch(() => ({ jobs: [] }));
  const active = (jobs || []).filter((j) => ACTIVE.has(j.status));
  if (!active.length) return;
  let n = 0;
  for (const j of active) {
    try { await api(`/jobs/${j.id}/pause`, { method: "POST" }); n += 1; }
    catch (_) { /* keep pausing the rest */ }
  }
  toast(t("paused {n}", { n }));
  refreshJobs();
}

async function resumeAllJobs() {
  const { jobs } = await api("/jobs").catch(() => ({ jobs: [] }));
  const paused = (jobs || []).filter((j) => j.status === "paused");
  if (!paused.length) return;
  let n = 0;
  for (const j of paused) {
    try { await api(`/jobs/${j.id}/resume`, { method: "POST" }); n += 1; }
    catch (_) { /* keep resuming the rest */ }
  }
  toast(t("resumed {n}", { n }));
  refreshJobs();
}

async function retryFailedJobs() {
  const { jobs } = await api("/jobs").catch(() => ({ jobs: [] }));
  const failed = (jobs || []).filter((j) => QUEUE_BUCKETS.error.includes(j.status));
  if (!failed.length) return;
  let n = 0;
  for (const j of failed) {
    try { await api(`/jobs/${j.id}/retry`, { method: "POST" }); n += 1; }
    catch (_) { /* one refusal must not stop the rest */ }
  }
  toast(t("retrying {n}", { n }));
  refreshJobs();
}

async function clearFiledJobs() {
  const { jobs } = await api("/jobs").catch(() => ({ jobs: [] }));
  const filed = (jobs || []).filter((j) => QUEUE_BUCKETS.filed.includes(j.status));
  if (!filed.length) return;
  const msg = t("Delete the {n} filed files?", { n: filed.length })
    + " " + t("They leave your downloads folder.")
    + (GALLERY() ? " " + t("Their Gallery/Music copies go too.") : "")
    + " " + t("This cannot be undone.");
  if (!(await askConfirm(msg, { okText: t("Delete") }))) return;
  let deleted = 0, freed = 0;
  for (const j of filed) {
    try {
      const r = await settleThenDelete(j);
      deleted += r.deleted || 0;
      freed += r.freed_bytes || 0;
      // by job, not by name: two downloads can share a display name, and the
      // name route took every same-named copy with it (v0.47.18)
      if (ANDROID() && window.AndroidHost.deleteMediaForJob) {
        try { window.AndroidHost.deleteMediaForJob(j.id); } catch (_) { }
      } else if (ANDROID() && window.AndroidHost.deleteMediaNamed) {
        const names = (j.files && j.files.length ? j.files : [j.filepath || ""])
          .map((p) => baseName(p)).filter(Boolean);
        for (const name of names) {
          try { window.AndroidHost.deleteMediaNamed(name); } catch (_) { }
        }
      }
    } catch (_) { /* report below; keep clearing the rest */ }
  }
  toast(deleted
    ? (deleted === 1
       ? t("deleted 1 file · freed {free}", { free: humanBytes(freed) })
       : t("deleted {n} files · freed {free}", { n: deleted, free: humanBytes(freed) }))
    : t("removed from the list"));
  refreshJobs();
  if (refreshStorageInfo) refreshStorageInfo();
}
if ($("queuePauseAll")) $("queuePauseAll").onclick = pauseAllJobs;
if ($("queueResumeAll")) $("queueResumeAll").onclick = resumeAllJobs;
$("queueRetryFailed").onclick = retryFailedJobs;
$("queueClearFiled").onclick = clearFiledJobs;

async function clearHistory() {
  const { jobs } = await api("/jobs").catch(() => ({ jobs: [] }));
  const filed = (jobs || []).filter((j) => QUEUE_BUCKETS.filed.includes(j.status));
  if (!filed.length) return;
  const msg = t("Clear the history of {n} filed downloads?", { n: filed.length })
    + " " + t("The files stay in your downloads folder.")
    + " " + t("This cannot be undone.");
  if (!(await askConfirm(msg, { okText: t("Clear history"), danger: false }))) return;
  try {
    await api("/jobs/forget", {
      method: "POST", body: JSON.stringify({ confirm: "forget" }),
    });
    toast(t("history cleared"));
  } catch (e) {
    toast(t("could not clear: {msg}", { msg: e.message }), "bad");
  }
  refreshJobs();
}
if ($("queueClearHistory")) $("queueClearHistory").onclick = clearHistory;

/* ---------- rename (v0.47.7) ----------
   The stem changes; `Movie.mp4`, `Movie.en.srt` and `Movie.jpg` all follow
   the new name, so a renamed video never orphans its subtitles. */
function startRename(row, j) {
  if (row.querySelector(".renamebar")) return;
  const current = baseName(j.filepath || "").replace(/\.[^.]+$/, "");
  const bar = el("div", "renamebar");
  const input = el("input", "renameinput");
  input.type = "text";
  input.value = current;
  input.maxLength = 150;
  input.setAttribute("aria-label", t("New name"));
  const ok = el("button", "btn sm", t("Save"));
  const no = el("button", "btn sm ghost", t("Cancel"));
  bar.append(input, ok, no);
  row.append(bar);
  input.focus();
  input.select();
  const close = () => bar.remove();
  no.onclick = close;
  input.onkeydown = (e) => {
    if (e.key === "Escape") close();
    if (e.key === "Enter") { e.preventDefault(); ok.click(); }
  };
  ok.onclick = async () => {
    try {
      await api(`/jobs/${j.id}/rename`, {
        method: "POST", body: JSON.stringify({ name: input.value }),
      });
      toast(t("renamed to {name}", { name: input.value.trim() }));
      close();
      refreshJobs();
    } catch (e) {
      toast(t("could not rename: {msg}", { msg: e.message }), "bad");
    }
  };
}

/* ---------- the yt-dlp log card (v0.44.x audit) ----------
   The verbose switch asked people to turn on a log they could never read.
   The engine keeps the last lines in memory (logcap); this card shows them. */
async function loadLog() {
  const box = $("logView");
  if (!box) return;
  try {
    const r = await api("/logs");
    const lines = r.lines || [];
    box.textContent = lines.length
      ? lines.join("\n")
      : t("nothing logged yet — turn on Verbose log for the deep one");
    box.scrollTop = box.scrollHeight;
  } catch (e) {
    box.textContent = t("could not read the log: {msg}", { msg: e.message });
  }
}
initDiagnostics();

/* ---------- ffmpeg, fetched on demand (v0.47.13 "the tool") ----------
   Not bundled: the installers stay small. The row says whether one is
   reachable, offers the pinned static build when it is not, and removes
   only the app's own copy. "Check now" asks upstream for its newest tag
   and says plainly whether this app can install it. */
let FF_CHECK = null;   // last answer from "Check now" for this row
let FF_STATE = null;   // cached /tools/ffmpeg response for instant relabel

function renderFfmpegCheck(st) {
  const note = $("ffNote"), get = $("ffGet");
  if (!note) return;
  const r = FF_CHECK;
  if (!r || !st || !st.installed || !st.download ||
      st.download.state === "downloading" || st.download.state === "unpacking") {
    note.classList.add("hidden");
    note.textContent = "";
    return;
  }
  note.classList.remove("hidden");
  if (r.error) {
    note.textContent = t("could not check");
    return;
  }
  if (r.update_available && r.can_install) {
    note.textContent = t("update available: {version}", { version: r.pinned });
    if (get) {
      get.textContent = t("Update ({size})", { size: "~25 MB" });
      get.classList.remove("hidden");
    }
    return;
  }
  if (r.update_available) {
    note.textContent = t("newer build available: {version} — it comes with a suravidl update",
                         { version: r.latest || "" });
    if (get) get.classList.add("hidden");
    return;
  }
  note.textContent = t("up to date") + " · " + t("checked {when}", { when: t("just now") });
}

function renderFfmpeg(st) {
  const stateEl = $("ffState"), get = $("ffGet"), rem = $("ffRemove"), meta = $("ffMeta");
  const chk = $("ffCheck");
  if (!stateEl) return;
  if (!st) {
    // never leave "checking…" as the last word (v0.47.17)
    stateEl.textContent = t("could not check");
    return;
  }
  const d = st.download || {};
  if (d.state === "downloading" || d.state === "unpacking") {
    stateEl.textContent = d.state === "unpacking"
      ? t("unpacking…")
      : t("downloading… {pct}%", { pct: d.pct || 0 });
    get.classList.add("hidden");
    rem.classList.add("hidden");
    if (chk) chk.classList.add("hidden");
    meta.textContent = t("a static build from ffmpeg-static, pinned by checksum");
    renderFfmpegCheck(st);
    return;
  }
  if (st.installed) {
    stateEl.textContent = t("installed") + (st.version ? " · " + st.version : "");
    meta.textContent = st.path;
    if (chk) chk.classList.remove("hidden");
    get.classList.add("hidden");
    rem.classList.remove("hidden");
    renderFfmpegCheck(st);
    return;
  }
  stateEl.textContent = d.state === "error"
    ? t("download failed: {msg}", { msg: d.error || "" })
    : t("not installed");
  meta.textContent = st.supported
    ? t("the best quality needs it to join video and audio")
    : t("no build for this platform ({p})", { p: st.platform });
  if (chk) chk.classList.add("hidden");
  get.classList.toggle("hidden", !st.supported);
  get.textContent = t("Download ({size})", { size: "~25 MB" });
  rem.classList.add("hidden");
  renderFfmpegCheck(st);
}

async function refreshFfmpeg() {
  const stateEl = $("ffState");
  if (!stateEl) return;
  // the APK ships ffmpeg; showing a download button there would be a lie
  // (v0.47.14 — the engine also answers 501, this just hides the row)
  if (ANDROID()) { const f = $("ffmpegField"); if (f) f.classList.add("hidden"); return; }
  const st = await api("/tools/ffmpeg").catch(() => null);
  FF_STATE = st;
  renderFfmpeg(st);
  const d = (st && st.download) || {};
  if (d.state === "downloading" || d.state === "unpacking") {
    setTimeout(refreshFfmpeg, 800);
  }
}

function initFfmpegRow() {
  if (!$("ffGet")) return;
  $("ffGet").onclick = async () => {
    const b = $("ffGet");
    b.disabled = true;
    FF_CHECK = null;
    try {
      await api("/tools/ffmpeg", { method: "POST" });
    } catch (e) {
      toast(t("download failed: {msg}", { msg: e.message }), "bad");
    } finally {
      b.disabled = false;
    }
    refreshFfmpeg();
  };
  if ($("ffCheck")) {
    $("ffCheck").onclick = async () => {
      const b = $("ffCheck");
      b.disabled = true;
      try {
        FF_CHECK = await api("/tools/ffmpeg/check");
      } catch (e) {
        FF_CHECK = { error: e.message || "could not check" };
      } finally {
        b.disabled = false;
      }
      refreshFfmpeg();
    };
  }
  $("ffRemove").onclick = async () => {
    FF_CHECK = null;
    try {
      await api("/tools/ffmpeg/remove", { method: "POST" });
    } catch (_) { /* the refresh below says what is true */ }
    refreshFfmpeg();
  };
  setTimeout(() => refreshFfmpeg(), 2000);
}

initFfmpegRow();
initFollows();

$("logOpen").onclick = async () => {
  $("logView").textContent = t("loading…");
  openModal($("logModal"));
  await loadLog();
};
$("logRefresh").onclick = loadLog;
$("logClose").onclick = () => closeModal($("logModal"));
$("logCopy").onclick = async () => {
  const ok = await copyText($("logView").textContent || "");
  toast(ok ? t("Copied") : t("copy failed"), ok ? "ok" : "bad");
};
{
  const modal = $("logModal");
  if (modal) {
    modal.onclick = (e) => { if (e.target === modal) closeModal(modal); };
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && isTopModal(modal) && !modal.classList.contains("closing")) {
        closeModal(modal);
      }
    });
  }
}

/** The trash button — one download gone, file and all, after a confirm. */
function deleteButton(j) {
  const running = ACTIVE.has(j.status);
  const b = el("button", "ghost-sm del", t("Delete"));
  b.prepend(ico("trash"));
  b.title = t("Delete this download — the file on disk goes with it");
  b.onclick = async () => {
    const name = j.filepath ? baseName(j.filepath)
      : String(j.title || prettySource(j.url)).slice(0, 60);
    // v0.46.7: the copy is no longer inverted — a file row says the file
    // dies, a fileless row is just a list removal and stops borrowing the
    // "cannot be undone" gravity (critique round 2)
    const msg = (running ? t("Stop “{name}” and delete the partial file?", { name: name })
      : j.filepath ? t("Delete “{name}”?", { name: name }) + " " + t("The file on disk goes too.")
        : t("Remove “{name}” from the list?", { name: name }))
      + (j.filepath && GALLERY() ? " " + t("Its Gallery/Music copy goes too.") : "")
      + (j.filepath || running ? " " + t("This cannot be undone.") : "");
    if (!(await askConfirm(msg, { okText: running ? t("Stop and delete") : t("Delete") }))) {
      return;
    }
    // The settle can take up to three seconds (cancel → the worker returns →
    // the delete lands). The confirm dialog is gone by then, so without a mark
    // the row sat there looking untouched and people clicked Delete again
    // (motion review). `.pending` dims it and says what is happening.
    const row = $("jobs").querySelector(`.job[data-id="${j.id}"]`);
    if (row) {
      row.classList.add("pending");
      const pill = row.querySelector(".pill");
      if (pill) pill.textContent = running ? t("stopping…") : t("deleting…");
    }
    try {
      const r = await settleThenDelete(j);
      // Gallery cleanup: by job, so a same-named twin survives (v0.47.18).
      // A playlist row names its own files; its filepath is a folder.
      if (ANDROID() && window.AndroidHost.deleteMediaForJob) {
        try { window.AndroidHost.deleteMediaForJob(j.id); }
        catch (_) { /* the row is gone either way */ }
      } else if (ANDROID() && window.AndroidHost.deleteMediaNamed) {
        const names = (j.files && j.files.length ? j.files : [j.filepath || ""])
          .map((p) => baseName(p)).filter(Boolean);
        for (const name of names) {
          try { window.AndroidHost.deleteMediaNamed(name); }
          catch (_) { /* the row is gone either way */ }
        }
      }
      toast(r.deleted
        ? (r.deleted === 1
           ? t("deleted 1 file · freed {free}", { free: humanBytes(r.freed_bytes) })
           : t("deleted {n} files · freed {free}",
               { n: r.deleted, free: humanBytes(r.freed_bytes) }))
        : t("removed from the list"));
      refreshJobs();
      // a delete empties part of the folder the Settings row reports on: keep
      // that row from reading stale (the "Delete 0 files (0 B)?" bug)
      if (refreshStorageInfo) refreshStorageInfo();
    } catch (e) {
      toast(t("could not delete: {msg}", { msg: e.message }), "bad");
      if (row) row.classList.remove("pending");   // the row is staying: undo it
    }
  };
  return b;
}

let _CHEV_TPL = null;
function chevIcon() {
  if (!_CHEV_TPL) {
    _CHEV_TPL = el("span", "chev");
    _CHEV_TPL.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-chev"/></svg>';
  }
  return _CHEV_TPL.cloneNode(true);
}

function jobRow(j) {
  const row = el("div", "job");
  row.setAttribute("role", "listitem");
  row.dataset.status = j.status;   // v0.40.2: what the queue sieve reads
  const top = el("div", "jobtop");
  // the direction contract: each source site tints its rows (v0.46.6 —
  // liveryOf() lived only on the probe card until the queue critique)
  const lv = liveryOf(j.url);
  if (lv) row.dataset.livery = lv;
  const title = el("span", "jobtitle");
  // a drawn caret, not a guessed cursor (v0.46.7): the fold had no
  // affordance — cursor:pointer never reaches touch (critique round 2)
  const titleText = j.title || prettySource(j.url);
  const titleNode = document.createTextNode(titleText);
  title.append(chevIcon(), titleNode);
  title.title = j.url;
  // the title ellipsises on a phone and nothing hover-reveals it there: a
  // tap unfolds the whole line (2026-10-01 report). v0.38.3: it is a real
  // button to the keyboard too — focus, Enter/Space, and the expanded state
  // announced.
  //
  // v0.45.8: the fold hung off the title text alone, so the rest of the
  // card — the pills, the stamp, the empty middle, the path row — did
  // nothing, and on a phone the one live spot was a word at the top left
  // (2026-10-06 report). The whole card flips it now; anything with its own
  // job — buttons, links, fields, the error text with its own tap — is
  // skipped by the guard.
  title.tabIndex = 0;
  title.setAttribute("role", "button");
  title.setAttribute("aria-expanded", "false");
  const flip = () => {
    const open = !title.classList.contains("open");
    // one owner for the fold state (v0.46.7): class + row class + aria +
    // the receipt's a11y tree membership move together, never apart
    title.classList.toggle("open", open);
    row.classList.toggle("open", open);
    title.setAttribute("aria-expanded", open ? "true" : "false");
    const det = row.querySelector(".jdetails");
    if (det) {
      if (open) det.removeAttribute("aria-hidden");
      else det.setAttribute("aria-hidden", "true");
    }
  };
  row.onclick = (e) => {
    if (e.target.closest("button, a, input, select, textarea, .jerr")) return;
    flip();
  };
  title.onkeydown = (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    flip();
  };
  row._titleEl = title;
  row._titleNode = titleNode;
  row._lastTitle = titleText;
  row._lastUrl = j.url;
  const pillWord = j.live
    ? (j.status === "downloading" ? t("recording")
      : j.status === "paused" ? t("recorded (stopped)") : t(j.status))
    : (j.status === "paused" && j.paused_reason === "disk"
      ? t("waiting for space") : t(j.status));
  top.append(title, el("span", "pill " + j.status, pillWord));
  // v0.47.10 "the trim": the FILED stamp is gone — it was drawn on exactly
  // the rows the COMPLETED pill already names, so every row said it twice
  // (owner's screenshot, 2026-10-21). "Filed" survives where it means the
  // bulk actions (Delete filed files / Clear history), not as a second state.
  // what this job actually carries (preset / per-download overrides)
  const extra = j.overrides ? Object.keys(j.overrides).length : 0;
  if (j.preset) {
    const chip = el("span", "chip tag",
      t("{name} preset", { name: j.preset.replace("audio-", "") }));
    chip.title = t("audio preset: {name}", { name: j.preset });
    top.append(chip);
  }
  if (j.follow_id) {
    // grabbed by the watch list (v0.46.2): a quiet tag, not a siren
    top.append(el("span", "chip tag", t("watch list")));
  }
  if (extra) {
    const chip = el("span", "chip tag",
      extra === 1 ? t("1 option") : t("{n} options", { n: extra }));
    chip.title = t("{keys} — this download only",
                   { keys: Object.keys(j.overrides).join(", ") });
    top.append(chip);
  }
  row.append(top);

  // a settled row carries its record (v0.46.6): size · finished · site —
  // it used to hide every number in the receipt (queue critique, 2026-10-11)
  if (j.status === "completed") {
    const bits = [];
    if (j.size_bytes) bits.push(humanBytes(j.size_bytes));
    const ts = Date.parse(j.completed_at || j.created_at || "");
    if (!isNaN(ts)) bits.push(humanSince(ts));
    if (lv) bits.push(lv);
    else if (j.url) {
      try { bits.push(new URL(j.url).hostname.replace(/^www\./, "")); } catch (_) {}
    }
    if (bits.length) {
      const meta = el("div", "jmeta settled");
      for (const b of bits) meta.append(el("span", "", b));
      row.append(meta);
    }
  }

  let trashHost = null;   // the button row the trash belongs to

  if (ACTIVE.has(j.status)) {
    // Every active state gets a bar: "downloading" carries real progress, and
    // queued/merging get an indeterminate track. A 15–45s ffmpeg mux with no
    // motion anywhere reads as a hung engine (motion review).
    // a live recording never gets a percentage: there is no total, and a
    // fake one would be a lie that moves (v0.46.1 "the recorder")
    const sized = j.status === "downloading" && !j.live;
    const bar = el("div", "bar");
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    if (sized) bar.setAttribute("aria-valuenow", progressPct(j).toFixed(0));
    const fill = el("div", "fill" + (j.status === "queued" ? "" : " active") + (sized ? "" : " indet"));
    fill.style.transform = sized ? `scaleX(${(progressPct(j) / 100).toFixed(4)})` : "scaleX(1)";
    bar.append(fill);
    row._barEl = bar;
    row._fillEl = fill;
    row.append(bar);
    // v0.47.6 "the clock": the finishing phase names its step and counts up —
    // a 600 MB copy-mux is minutes of silence otherwise (owner's screenshot,
    // 2026-10-18: a dead bar said nothing while the disk was working).
    if (j.phase && j.phase.label) {
      const secs = Math.max(0, Math.round(Date.now() / 1000 - (j.phase.started || 0)));
      const ph = el("div", "jphase", t(j.phase.label) + " · " + mmss(secs));
      bar.setAttribute("aria-label", ph.textContent);
      row.append(ph);
    }
    const meta = el("div", "jmeta");
    const parts = metaParts(j);
    row._metaEl = meta;
    row._metaSig = parts.join("\x00");
    meta.append(...parts.map((s) => el("span", "", s)));
    row.append(meta);
  } else if (j.status === "error" || j.status === "interrupted") {
    // the human consequence leads; the engine's own dialect goes below,
    // behind the toggle (v0.37.0 — it used to be the first thing you read).
    // v0.46.6: when humanErr has no arm and would just echo the raw first
    // line, the sentence is suppressed — one red line, never the same one
    // twice (queue critique, 2026-10-11)
    const say = humanErr(j.error || "", undefined, j.url);
    const rawLine = String(j.error || "").split("\n")[0];
    const fallbackEcho = say === rawLine ||
      say === (rawLine.length > 140 ? rawLine.slice(0, 140) + "\u2026" : rawLine);
    if (!fallbackEcho) row.append(el("div", "jerrsay", t(say)));
    // The whole message. A 160-char slice in a single ellipsised line cut
    // yt-dlp's explanation down to "ERROR: Unable to down…" — the part that
    // says what to do next was exactly the part that was hidden. Long text
    // starts clamped to two lines; a tap unfolds it (2026-09-27 report).
    // v0.37.1: it reads at its own full width — it used to share one flex
    // line with the buttons and wrapped to about one word per line on a
    // phone (2026-09-30 photo).
    const errText = j.error || "";
    const errEl = el("div", "jerr", errText);
    errEl.id = "jerr-" + j.id;   // the details toggle names its region
    if (errText.length > 90) errEl.classList.add("clamp");
    // v0.46.7: the machine dialect starts CLOSED — the design's own rule
    // ("the raw text sits clamped behind Show details"). The human sentence
    // above carries the row's only rose; the toggle is the one door and the
    // one owner of this state (the text's own tap desynced the two).
    errEl.hidden = true;
    row.append(errEl);
    const r = el("div", "jrow");
    const retry = el("button", "ghost-sm", t("Retry"));
    retry.onclick = () => api(`/jobs/${j.id}/retry`, { method: "POST" })
      .then(refreshJobs)
      .catch((e) => toast(t("retry failed: {msg}", { msg: e.message }), "bad"));
    const edit = el("button", "ghost-sm", t("Edit & retry"));
    edit.title = t("load this job's URL and options into the Download tab");
    edit.onclick = () => editAndRetry(j);
    const more = el("button", "linkbtn jrr-toggle", t("Show details"));
    more.setAttribute("aria-expanded", "false");
    more.setAttribute("aria-controls", errEl.id);
    more.onclick = () => {
      const open = more.getAttribute("aria-expanded") !== "true";
      errEl.hidden = !open;
      more.textContent = open ? t("Hide details") : t("Show details");
      more.setAttribute("aria-expanded", open ? "true" : "false");
    };
    const copy = el("button", "ghost-sm", t("Copy"));
    copy.title = t("copy the whole message");
    copy.onclick = async () => {
      const ok = await copyText(errText);
      toast(ok ? t("error copied") : t("copy failed"), ok ? "ok" : "bad");
    };
    // Where the failure is, the report is one click away (unreleased): the
    // Settings card is three tabs from the thing that just went wrong.
    const support = el("button", "ghost-sm", t("Support info"));
    support.title = t("copy versions and the last failures — no secrets");
    support.onclick = async () => {
      try {
        const { ok } = await copyDiagnostics();
        toast(ok ? t("support info copied") : t("copy failed"),
              ok ? "ok" : "bad");
      } catch (e) {
        toast(String(e), "bad");
      }
    };
    r.append(retry, edit, more, copy, support);
    // contextual 1-click recovery actions (UX2-05)
    if (j.error && /HTTP Error 403|forbidden|\bsign[ -]?in\b|\blog[ -]?in\b|login required|private video/i.test(j.error)) {
      const authBtn = el("button", "ghost-sm", t("Open Authentication →"));
      authBtn.onclick = () => {
        showTab("settings");
        showSettingsTab("auth");
      };
      r.append(authBtn);
    } else if (j.error && /unsupported url|no (suitable )?extractor/i.test(j.error)) {
      if (ANDROID() && window.AndroidHost && window.AndroidHost.openBrowser) {
        const brBtn = el("button", "ghost-sm", t("Open in browser"));
        brBtn.onclick = () => {
          try { window.AndroidHost.openBrowser(j.url || ""); } catch (_) {}
        };
        r.append(brBtn);
      } else {
        const howBtn = el("button", "ghost-sm", t("How it works"));
        howBtn.onclick = openExtGuide;
        r.append(howBtn);
      }
    }
    // a certificate failure is the one case where "checks off" can help:
    // offer it on the row itself (v0.47.19)
    if (j.error && /certificate|SSL/i.test(j.error)) {
      const loose = el("button", "ghost-sm", t("Retry without certificate check"));
      loose.title = t("this job only — the setting stays as it is");
      loose.onclick = async () => {
        loose.disabled = true;
        try {
          // /jobs/{id}/retry clones the row — headers (the referer the site
          // demands) included. Building a new job from j.url dropped them,
          // and the CDN answered /404.html (v0.47.22)
          const overrides = { ...(j.overrides || {}), no_check_certificates: true };
          await api(`/jobs/${j.id}/retry`, { method: "POST",
            body: JSON.stringify({ overrides }) });
          refreshJobs();
        } catch (e) {
          toast(t("retry failed: {msg}", { msg: e.message }), "bad");
        } finally {
          loose.disabled = false;
        }
      };
      r.append(loose);
    }
    trashHost = r;
    row.append(r);
    if (j.error && /ffmpeg/i.test(j.error) &&
        /not found|not installed|No such file/i.test(j.error)) {
      row.append(el("div", "jobhint",
        t("This step needs ffmpeg. Use “keep original” for audio-only, or install ffmpeg.")));
    }
    if (j.note) {
      // the engine's own probe of the failure: which layer broke (v0.47.21)
      const hint = el("div", "jobhint");
      hint.append(ico("info"));
      hint.append(document.createTextNode(j.note));
      row.append(hint);
    }
  } else if (j.filepath) {
    const r = el("div", "jrow");
    const pathEl = el("span", "path", baseName(j.filepath));
    pathEl.title = j.filepath;
    r.append(pathEl);
    if (DESKTOP) {
      const open = el("button", "ghost-sm", t("Open folder"));
      open.onclick = () => api(`/jobs/${j.id}/reveal`, { method: "POST" })
        .catch((e) => toast(t("could not open: {msg}", { msg: e.message }), "bad"));
      r.append(open);
    }
    // A playlist row's filepath is the download folder, so the row-level
    // hand-offs would ask a player (or another app) to open a directory.
    // The row still owns real files — `files` — so it offers them, each
    // with the same Open / Share / Play a single-file row has (2026-09-27
    // report: "There's no open and share button for the playlist").
    //
    // A merged single-file download is NOT a playlist: its `files` also
    // lists the video/audio fragments it muxed (master.f200.mp4, …), but
    // its own filepath is among them — a folder is never (2026-09-27,
    // caught live: a merged row offered "Files (3)" instead of Play).
    // v0.47.29: a split row's filepath is its FIRST section, so the old
    // "filepath is not among the files" test hid chapters 2..N behind one
    // Play button. `j.split` comes from the engine.
    const playlistRow = !!(j.files && j.files.length
      && (j.split || (j.files[0] !== j.filepath && !j.files.includes(j.filepath))));
    if (playlistRow) {
      const count = j.files.length;
      const toggle = el("button", "ghost-sm", t("Files ({n})", { n: count }));
      toggle.title = t("show every file this playlist downloaded");
      const listHost = el("div", "jobfiles hidden");
      toggle.onclick = () => {
        const hidden = listHost.classList.toggle("hidden");
        toggle.textContent = hidden
          ? t("Files ({n})", { n: count })
          : t("Hide files ({n})", { n: count });
      };
      for (const file of j.files) listHost.append(jobFileItem(j, file));
      r.append(toggle);
      row.append(listHost);
    } else {
      // Hand off a *file*: Android/data is off-limits to file managers, so
      // hand the file itself to another app (a provider grant).
      if (ANDROID() && j.filepath) {
        const open = el("button", "ghost-sm", t("Open"));
        open.onclick = () => {
          try { window.AndroidHost.openFile(j.filepath); }
          catch (e) { toast(t("could not open: {msg}", { msg: e.message }), "bad"); }
        };
        const share = el("button", "ghost-sm", t("Share"));
        share.onclick = () => {
          try { window.AndroidHost.shareFile(j.filepath); }
          catch (e) { toast(t("could not share: {msg}", { msg: e.message }), "bad"); }
        };
        r.append(open, share);
      }
      // Play it right here (v0.22.0). Works on every platform: the engine
      // answers Range requests, so the player can seek.
      if (j.status === "completed" && j.filepath) {
        const play = el("button", "ghost-sm", t("Play"));
        play.onclick = () => openPlayer(j);
        r.append(play);
        // v0.47.7: rename the stem — the file and its sidecars follow
        if (!playlistRow) {
          const ren = el("button", "ghost-sm", t("Rename"));
          ren.title = t("rename the file and its subtitles together");
          ren.onclick = () => startRename(row, j);
          r.append(ren);
        }
      }
    }
    trashHost = r;
    row.append(r);
    // the unfolded card reads like a receipt (v0.38.2: "other than name show
    // us the file size and the location too — it's expanding for a reason").
    // Collapsed rows keep the compact strip; the title tap unfolds both.
    const details = el("div", "jdetails");
    details.setAttribute("aria-hidden", "true");   // folded = out of the tree (v0.46.7)
    details.id = "jd-" + j.id;   // the title button names what it controls
    const grid = el("div", "jdgrid");   // the shrinkable row the fold animates
    grid.append(
      el("span", "jdlbl", t("size")),
      el("span", "jdval", j.size_bytes != null ? humanBytes(j.size_bytes) : "—"),
      el("span", "jdlbl", t("saved")),
      el("span", "jdpath", j.filepath || "—"),
    );
    details.append(grid);
    title.setAttribute("aria-controls", details.id);
    row.append(details);
    if (j.note) {
      // a caveat on a job that still succeeded: the ⓘ is the point — the
      // app must say when something it was asked to do could not be done,
      // though the file itself arrived (owner request, 2026-10-10)
      const hint = el("div", "jobhint");
      hint.append(ico("info"));
      hint.append(document.createTextNode(j.note));
      row.append(hint);
    }
  } else if (j.note) {
    // a disk-paused row before any file exists still carries its reason
    const hint = el("div", "jobhint");
    hint.append(ico("info"));
    hint.append(document.createTextNode(j.note));
    row.append(hint);
  }

  if (j.raw_args) {
    row.append(el("div", "jobhint",
                  t("yt-dlp args: {args}", { args: j.raw_args })));
  }

  const pausedBytes = j.status === "paused" && j.progress
    ? Number(j.progress.downloaded_bytes || 0) : 0;
  if (pausedBytes > 0) {
    const total = Number((j.progress && j.progress.total_bytes) || 0);
    const bar = el("div", "bar");
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    const pct = total ? Math.min(100, (pausedBytes / total) * 100) : 0;
    if (total) bar.setAttribute("aria-valuenow", pct.toFixed(0));
    const fill = el("div", "fill paused");
    fill.style.transform = `scaleX(${total ? (pct / 100).toFixed(4) : "0"})`;
    bar.append(fill);
    row._barEl = bar;
    row._fillEl = fill;
    row.append(bar);
    const savedLabel = total
      ? `${Math.round(pct)}% · ${humanBytes(pausedBytes)} / ${humanBytes(total)}`
      : humanBytes(pausedBytes);
    const meta = el("div", "jmeta settled");
    meta.append(el("span", "", t("{bytes} saved", { bytes: savedLabel })));
    row._metaEl = meta;
    row.append(meta);
  }

  const actions = el("div", "jrow");
  if (ACTIVE.has(j.status)) {
    // pause keeps the bytes already fetched; cancel throws them away
    // (v0.22.0 review #6)
    // on a live recording the pause IS the product: stop the recording,
    // keep every byte (v0.46.1 "the recorder")
    const pause = el("button", "ghost-sm", t(j.live ? "Stop & keep" : "Pause"));
    pause.onclick = () => api(`/jobs/${j.id}/pause`, { method: "POST" })
      .then(refreshJobs)
      .catch((e) => toast(t("pause failed: {msg}", { msg: e.message }), "bad"));
    const c = el("button", "ghost-sm", t("Cancel"));
    c.onclick = () => api(`/jobs/${j.id}/cancel`, { method: "POST" })
      .then(refreshJobs)
      .catch((e) => toast(t("cancel failed: {msg}", { msg: e.message }), "bad"));
    actions.append(pause, c);
  } else if (j.status === "paused") {
    const res = el("button", "ghost-sm", t("Resume"));
    res.onclick = () => api(`/jobs/${j.id}/resume`, { method: "POST" })
      .then(refreshJobs)
      .catch((e) => toast(t("resume failed: {msg}", { msg: e.message }), "bad"));
    actions.append(res);
  } else if (j.status === "cancelled") {
    // a cancelled job shows no error line of its own, so its retry lives here
    const r = el("button", "ghost-sm", t("Retry"));
    r.onclick = () => api(`/jobs/${j.id}/retry`, { method: "POST" })
      .then(refreshJobs)
      .catch((e) => toast(t("retry failed: {msg}", { msg: e.message }), "bad"));
    actions.append(r);
  }
  // every row can be deleted (a running one is stopped first, after a confirm)
  if (!trashHost) trashHost = actions;
  const delBtn = deleteButton(j);
  if (j.status === "error" || j.status === "interrupted") {
    delBtn.classList.add("jdel-end");
  }
  trashHost.append(delBtn);
  if (actions.children.length) row.append(actions);
  row.dataset.sig = jobSig(j);
  return row;
}

/** One entry of a playlist's file list: the same hand-offs a single-file
 *  row has, applied to the entry itself (2026-09-27). */
function jobFileItem(j, file) {
  const item = el("div", "jitem");
  const name = baseName(file);
  const label = el("span", "jname", name);
  label.title = file;
  item.append(label);
  if (ANDROID() && window.AndroidHost) {
    const open = el("button", "ghost-sm", t("Open"));
    open.onclick = () => {
      try { window.AndroidHost.openFile(file); }
      catch (e) { toast(t("could not open: {msg}", { msg: e.message }), "bad"); }
    };
    const share = el("button", "ghost-sm", t("Share"));
    share.onclick = () => {
      try { window.AndroidHost.shareFile(file); }
      catch (e) { toast(t("could not share: {msg}", { msg: e.message }), "bad"); }
    };
    item.append(open, share);
  }
  if (j.status === "completed") {
    const play = el("button", "ghost-sm", t("Play"));
    play.onclick = () => openPlayer(j, file);
    item.append(play);
  }
  return item;
}

/** Patch an existing row in place (smooth progress); rebuild on status change. */
/* job ids that already played the landing beat (v0.49.0) */
const LANDED = new Set();

function updateJobRow(row, j) {
  const was = row.dataset.status;   // the state this row was painted in
  if (was !== j.status) row.dataset.status = j.status;   // v0.40.2: what the queue sieve reads
  if (row.dataset.sig !== jobSig(j)) {
    const fresh = jobRow(j);
    fresh.dataset.id = j.id;
    // the receipt's fold survives a poll-driven rebuild (the audit): a row
    // rebuilt while its details were open used to slam shut, unanimated
    if (row.querySelector(".jobtitle.open")) {
      fresh.classList.add("open");
      const ftitle = fresh.querySelector(".jobtitle");
      if (ftitle) {
        ftitle.classList.add("open");
        ftitle.setAttribute("aria-expanded", "true");
      }
      const fdet = fresh.querySelector(".jdetails");
      if (fdet) fdet.removeAttribute("aria-hidden");
    }
    markRowSwap(fresh);
    // the take lands: only on a real transition into "completed", never on a
    // first paint and never twice for the same job (a rebuild must not replay)
    if (j.status === "completed" && was && ACTIVE.has(was) && !LANDED.has(j.id)) {
      LANDED.add(j.id);
      if (LANDED.size > 300) LANDED.delete(LANDED.values().next().value);
      if (motionMs(1) > 0) {
        fresh.classList.add("landed");
        let landedDone = false;
        const clearLanded = () => {
          if (landedDone) return;
          landedDone = true;
          clearTimeout(landedT);
          fresh.removeEventListener("animationend", onLandEnd);
          fresh.classList.remove("landed");
        };
        const onLandEnd = (e) => {
          if (e.target === fresh && e.animationName === "scanPass") clearLanded();
        };
        fresh.addEventListener("animationend", onLandEnd);
        const landedT = setTimeout(clearLanded, motionMs(560));
      }
    }
    row.replaceWith(fresh);
    return fresh;
  }
  const title = row._titleEl || row.querySelector(".jobtitle");
  if (title) {
    const text = j.title || (row._lastUrl === j.url && row._lastTitle
      ? row._lastTitle : prettySource(j.url));
    if (row._lastTitle !== text) {
      // rewrite the TEXT NODE, never textContent: assigning textContent wiped
      // the chevron out of every row on the first poll, so the fold lost its
      // caret and the title fell back to the raw URL (v0.47.19 — found while
      // chasing a failed row that showed its address)
      let textNode = row._titleNode;
      if (!textNode) {
        for (const n of title.childNodes) {
          if (n.nodeType === Node.TEXT_NODE) { textNode = n; break; }
        }
        row._titleNode = textNode;
      }
      if (textNode) {
        if (textNode.nodeValue !== text) textNode.nodeValue = text;
      } else {
        textNode = document.createTextNode(text);
        row._titleNode = textNode;
        title.append(textNode);
      }
      row._lastTitle = text;
    }
    if (row._lastUrl !== j.url) {
      title.title = j.url;
      row._lastUrl = j.url;
    }
  }
  // settled rows have no live bar or speed/eta strip to poll
  if (!ACTIVE.has(j.status)) return row;
  const fill = row._fillEl !== undefined ? row._fillEl : (row._fillEl = row.querySelector(".fill"));
  if (fill && !fill.classList.contains("indet")) {
    const pct = progressPct(j);
    const w = `scaleX(${(pct / 100).toFixed(4)})`;
    if (row._lastWidth !== w) {
      fill.style.transform = w;
      row._lastWidth = w;
      const bar = row._barEl !== undefined ? row._barEl : (row._barEl = row.querySelector(".bar"));
      const now = pct.toFixed(0);
      if (bar && row._lastNow !== now) {
        bar.setAttribute("aria-valuenow", now);
        row._lastNow = now;
      }
    }
  }
  // v0.46.6: the settled strip shares the .jmeta look but is not live data —
  // the poll's metaParts rewrite belongs to the ACTIVE row only (the rig
  // caught the strip being overwritten with speed/ETA on the next poll)
  const meta = row._metaEl !== undefined ? row._metaEl : (row._metaEl = row.querySelector(".jmeta:not(.settled)"));
  if (meta) {
    const parts = metaParts(j);
    const msig = parts.join("\x00");
    if (row._metaSig !== msig) {
      row._metaSig = msig;
      meta.replaceChildren(...parts.map((s) => el("span", "", s)));
    }
  }
  return row;
}

/** Which view a job belongs to (v0.40.2). Unknown states count as active:
 *  a state the sieve has not met yet should never vanish silently. */
function queueBucket(status) {
  if (QUEUE_BUCKETS.filed.includes(status)) return "filed";
  if (QUEUE_BUCKETS.error.includes(status)) return "error";
  if (QUEUE_BUCKETS.stopped.includes(status)) return "stopped";
  return "active";
}

let QUEUE_FILTERED = false;

/** Lowercase haystack across the fields a user expects search to hit. */
function jobSearchHaystack(j) {
  if (!j) return "";
  // baseName keeps folder prefixes out of matches so only the filename hits
  const file = j.filepath ? baseName(j.filepath) : "";
  return [j.title, j.url, j.note, j.error, file, j.video_id]
    .filter(Boolean)
    .join("\n")
    .toLowerCase();
}

function searchWords(q) {
  return String(q || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
}

/** Apply QFILTER and QSEARCH to the rows on screen right now and say what got
 *  hidden, so a filtered or searched view never reads as an empty queue. */
function applyQueueFilter() {
  const words = searchWords(QSEARCH);
  if (QFILTER === "all" && !words.length && !QUEUE_FILTERED) return;
  const box = $("jobs");
  if (!box) return;
  const byId = new Map((LAST_JOBS || []).map((j) => [j.id, j]));
  let shown = 0, hidden = 0, shownFiled = 0, shownFailed = 0;
  let leavingCount = 0;
  for (const row of box.querySelectorAll(".job")) {
    if (row._deleting) continue;      // on its way out; the delete owns it
    const bucket = queueBucket(row.dataset.status || "");
    const job = byId.get(row.dataset.id);
    const searchOk = !words.length ||
      (job ? words.every((w) => jobSearchHaystack(job).includes(w)) : false);
    const show = (QFILTER === "all" || bucket === QFILTER) && searchOk;
    if (show) {
      shown += 1;
      if (bucket === "filed") shownFiled += 1;
      else if (bucket === "error") shownFailed += 1;
      // a filter flipped mid-flight reverses cleanly: clear whatever the
      // previous pass on this row started (v0.42.1)
      if (row._hideT) { clearTimeout(row._hideT); row._hideT = 0; }
      if (row._hideEnd) { row.removeEventListener("animationend", row._hideEnd); row._hideEnd = null; }
      if (row.classList.contains("hidden") || row.classList.contains("leaving")) {
        row.classList.remove("hidden");
        row.classList.remove("leaving");
        markRowSwap(row);            // it returns: soft, like a rebuilt row
      }
    } else if (!row.classList.contains("hidden") && !row.classList.contains("leaving")) {
      const spot = row.getBoundingClientRect();
      const onScreen = spot.bottom > 0 && spot.top < window.innerHeight;
      if (leavingCount < 8 && motionMs(1) > 0 && onScreen) {
        leavingCount += 1;
        // rows glide out, then hide — capped at 8 rows per pass so a 300-row
        // filter never promotes hundreds of glass layers at once
        row.classList.add("leaving");
        const settle = () => {
          if (row._hideT) { clearTimeout(row._hideT); row._hideT = 0; }
          if (row._hideEnd) { row.removeEventListener("animationend", row._hideEnd); row._hideEnd = null; }
          const matches = QFILTER === "all" ||
            queueBucket(row.dataset.status || "") === QFILTER;
          const curWords = searchWords(QSEARCH);
          const curJob = byId.get(row.dataset.id);
          const curSearch = !curWords.length ||
            (curJob ? curWords.every((w) => jobSearchHaystack(curJob).includes(w)) : false);
          if (matches && curSearch) { row.classList.remove("leaving"); return; }
          row.classList.add("hidden");
          row.classList.remove("leaving");
        };
        const h = (ev) => {
          if (ev.target !== row) return;
          settle();
        };
        row._hideEnd = h;
        row.addEventListener("animationend", h);
        row._hideT = setTimeout(settle, motionMs(280));
      } else {
        row.classList.add("hidden");
      }
      hidden += 1;
    } else {
      hidden += 1;   // already hidden, or on its way: it still counts
    }
  }
  // the failure caption belongs to the All view only (v0.46.7) and hides
  // when a search leaves either side of the divider empty
  const hideGroup = QFILTER !== "all" || (words.length > 0 && (!shownFiled || !shownFailed));
  box.querySelectorAll(".jgroup").forEach((g) =>
    g.classList.toggle("hidden", hideGroup));
  const empty = $("filterEmpty");
  if (empty) {
    empty.classList.toggle("hidden", hidden === 0);
    const say = empty.querySelector(".say");
    if (say) {
      const q = String(QSEARCH || "").trim();
      if (q && shown === 0) {
        say.textContent = t('No downloads match "{q}".', { q: q });
      } else {
        say.textContent = hidden === 1
          ? t("1 job hidden by this filter")
          : t("{n} jobs hidden by this filter", { n: hidden });
      }
    }
  }
  QUEUE_FILTERED = QFILTER !== "all" || !!words.length || hidden > 0;
}

/** The chips row, search input and sort picker: session-only controls over
 *  LAST_JOBS; "Show all" clears both search and filter. */
function wireQueueFilters() {
  const row = $("queueFilters");
  if (!row) return;
  row.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-qfilter]");
    if (!btn) return;
    QFILTER = btn.dataset.qfilter;
    for (const b of row.querySelectorAll("[data-qfilter]")) {
      const on = b === btn;
      b.classList.toggle("pick", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    }
    applyQueueFilter();
  });
  const search = $("queueSearch");
  if (search) {
    search.oninput = () => {
      QSEARCH = search.value || "";
      applyQueueFilter();
    };
  }
  const sortSel = $("queueSort");
  if (sortSel) {
    sortSel.onchange = () => {
      QSORT = sortSel.value || "new";
      applyQueueSort();
    };
  }
  const all = $("filterAll");
  if (all) {
    all.onclick = () => {
      QSEARCH = "";
      if (search) search.value = "";
      row.querySelector('[data-qfilter="all"]').click();
    };
  }
}

let JOBS_SEQ = 0;
let JOBS_BUSY = false;
let JOBS_FAILS = 0;

/** A poll that keeps failing has to say so: a silently empty queue reads as
 *  "nothing downloaded" when the truth is "could not ask" (v0.21.1 audit). */
function showQueueTrouble(e) {
  const box = $("jobs");
  if (!box || box.querySelector(".trouble")) return;
  box.prepend(el("div", "empty trouble",
    t("cannot reach the engine ({why}) — retrying every couple of seconds.",
      { why: (e && e.message) || t("no answer") })));
}

/** Take a queue row (or the empty-state box) off screen with an exit.
 *
 *  Deleting used to `remove()` the node between two frames — a glitch next to
 *  toasts, which slide away properly — and it also meant the row was gone
 *  before anyone could see WHICH row left. Transform/opacity only: animating
 *  height would put layout on the main thread on every tick, which is exactly
 *  what the WebView cannot afford. The node is dropped when the animation
 *  ends, with a timer as a backstop for a hidden tab (where animations do not
 *  run and `animationend` never arrives), and the guard keeps a second poll
 *  from restarting an exit already in flight. */
function markRowEnter(row) {
  if (motionMs(1) === 0) return;
  row.classList.add("enter");
  let done = false;
  const clear = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    row.removeEventListener("animationend", onEnd);
    row.classList.remove("enter");
  };
  const onEnd = (e) => { if (e.target === row) clear(); };
  row.addEventListener("animationend", onEnd);
  const timer = setTimeout(clear, motionMs(260));
}

/** A rebuilt row fades back in once; the class must not stay on it, or it
 *  outranks `.leaving` for good and the row freezes on the way out. */
function markRowSwap(row) {
  if (motionMs(1) === 0 || row._swapT) return;
  row.classList.add("swap");
  const clear = () => {
    row.classList.remove("swap");
    row._swapT = 0;
  };
  row._swapT = setTimeout(clear, motionMs(260));
}

function leaveRow(node, keepView) {
  if (!node || node._deleting) return;
  node._deleting = true;             // a delete is not a filter fold
  // take the row over from any filter fold in flight, or it would sit
  // `.hidden` as a zombie until the next poll (audit 2, #2)
  if (node._hideT) { clearTimeout(node._hideT); node._hideT = 0; }
  if (node._hideEnd) {
    node.removeEventListener("animationend", node._hideEnd);
    node._hideEnd = null;
  }
  node.classList.remove("swap");     // the exit must own the animation
  const q = leaveRow._q || (leaveRow._q = []);
  const flush = () => {
    leaveRow._raf = 0;
    leaveRow._t = 0;
    const batch = q.splice(0);
    leaveRow._anim = 0;              // a new frame gets a fresh animation budget
    if (!batch.length) return;
    let anchor = null;
    const inBatch = new Set(batch.map((x) => x.node));
    const parent = batch.find((x) => x.node.parentElement)?.node.parentElement;
    if (parent && batch.some((x) => x.keepView)) {
      const vh = window.innerHeight;
      for (const r of parent.children) {
        if (!r.classList.contains("job") || r.classList.contains("leaving")
            || r._deleting || inBatch.has(r)) continue;
        const b = r.getBoundingClientRect();
        if (b.bottom > 0 && b.top < vh) { anchor = { el: r, y: b.top }; break; }
      }
    }
    for (const { node: n } of batch) n.remove();
    if (anchor && document.contains(anchor.el)) {
      const sc = document.scrollingElement || document.documentElement;
      const dy = anchor.el.getBoundingClientRect().top - anchor.y;
      if (Math.abs(dy) > 4) sc.scrollTop = Math.max(0, sc.scrollTop + dy);
    }
  };
  let gone = false;
  const drop = () => {
    if (gone) return;
    gone = true;
    q.push({ node, keepView });
    if (document.hidden) {
      if (!leaveRow._t) leaveRow._t = setTimeout(flush, 0);
    } else if (!leaveRow._raf) {
      leaveRow._raf = requestAnimationFrame(flush);
    }
  };
  // animate what the reader can see, and at most 8 rows: a bulk delete of
  // 250 cards is a removal, not 250 glass layers promoted at once
  const box = node.getBoundingClientRect();
  const onScreen = box.bottom > 0 && box.top < window.innerHeight;
  const animated = motionMs(1) > 0 && onScreen
    && (leaveRow._anim || 0) < 8;
  if (animated) {
    leaveRow._anim = (leaveRow._anim || 0) + 1;
    node.classList.add("leaving");
    node.addEventListener("animationend", (e) => {
      if (e.target === node) drop();
    });
    setTimeout(drop, motionMs(400));
  } else {
    node.classList.add("hidden");
    drop();                             // straight out, in the same batch
  }
}

/* ---------- a finish that speaks (v0.37.0) ---------- */
/** The queue used to turn a pill green in a tab you were not on. The first
 *  poll that sees a job BECOME `completed` fires one toast with the real
 *  choices — play it, or open the folder it was filed in. */
let JOB_STATE = new Map();

function onFiled(j) {
  const name = j.filepath ? baseName(j.filepath)
    : (j.title || j.url);
  const actions = [];
  if (j.filepath) {
    actions.push({ label: t("Play"), prime: true,
                   onClick: () => openPlayer(j) });
  }
  actions.push({
    label: t("Show folder"),
    onClick: () => { const b = $("openDir"); if (b) b.click(); },
  });
  toast(t("Filed — {name}", { name: name }), "ok", { actions: actions });
}

/** A failure that speaks (v0.46.6 "the flare"): the FIRST poll that sees a
 *  job enter error/interrupted says so wherever the user is, with the two
 *  actions that matter. Success had this since v0.37.0; the outcome that
 *  costs the user time settled in silence (queue critique, 2026-10-11). */
function onFailed(j) {
  const name = j.title || j.url;
  const why = humanErr(j.error || "", undefined, j.url);
  // v0.49.9: a browser-only verdict is not retryable — the link will fail the
  // same way, so the toast must not offer a loop. The next step is the browser.
  const dead = browserOnlySay(why);
  const actions = [];
  if (dead) {
    if (window.AndroidHost && window.AndroidHost.openBrowser) {
      actions.push({ label: t("Open in the browser"), prime: true,
        onClick: () => { try { window.AndroidHost.openBrowser(j.url); } catch (_) { } } });
    }
  } else {
    actions.push({ label: t("Retry"), prime: true,
      onClick: () => api(`/jobs/${j.id}/retry`, { method: "POST" })
        .catch((e) => toast(t("retry failed: {msg}", { msg: e.message }), "bad")) });
  }
  actions.push({ label: t("Show queue"), onClick: () => showTab("queue") });
  toast(t("Couldn't download \u201c{name}\u201d \u2014 {why}",
          { name: name, why: why }), "bad", { actions: actions });
}

/** Within a status rank, order rows by the session's QSORT picker. */
function compareJobsBySort(a, b) {
  if (QSORT === "old") {
    const ac = a.created_at || "", bc = b.created_at || "";
    return ac < bc ? -1 : ac > bc ? 1 : 0;
  }
  if (QSORT === "big") {
    const as = a.size_bytes != null ? Number(a.size_bytes) : -1;
    const bs = b.size_bytes != null ? Number(b.size_bytes) : -1;
    if (bs !== as) return bs - as;
  } else if (QSORT === "name") {
    const an = (a.title || (a.filepath ? baseName(a.filepath) : "") || a.url || "").toLowerCase();
    const bn = (b.title || (b.filepath ? baseName(b.filepath) : "") || b.url || "").toLowerCase();
    const cmp = an.localeCompare(bn);
    if (cmp !== 0) return cmp;
  }
  const ac = a.created_at || "", bc = b.created_at || "";
  return bc < ac ? -1 : bc > ac ? 1 : 0;
}

/** Status rank leads (so the "N failed" caption stays between filed and
 *  failed); QSORT only orders within each rank. */
function sortQueueJobs(jobs) {
  const rank = (j) => {
    const b = queueBucket(j.status);
    return b === "active" ? 0 : b === "filed" ? 1 : b === "stopped" ? 2 : 3;
  };
  return [...(jobs || [])].sort((a, b) => {
    const d = rank(a) - rank(b);
    if (d !== 0) return d;
    return compareJobsBySort(a, b);
  });
}

/** Reorder the already-rendered queue rows from LAST_JOBS without a fetch. */
function applyQueueSort() {
  const box = $("jobs");
  if (!box || !LAST_JOBS.length) return;
  const list = sortQueueJobs(LAST_JOBS);
  const byId = new Map();
  box.querySelectorAll(".job").forEach((r) => byId.set(r.dataset.id, r));
  let prev = null, firstFailed = null, firstFiled = null;
  for (const j of list) {
    const row = byId.get(j.id);
    if (!row) continue;
    if (!firstFailed && (j.status === "error" || j.status === "interrupted")) firstFailed = row;
    if (!firstFiled && j.status === "completed") firstFiled = row;
    let anchor = prev ? prev.nextElementSibling : box.firstElementChild;
    while (anchor && (anchor.classList.contains("leaving") ||
                      anchor.classList.contains("jgroup"))) {
      anchor = anchor.nextElementSibling;
    }
    if (row !== anchor) box.insertBefore(row, anchor);
    prev = row;
  }
  const g = box.querySelector(".jgroup");
  if (g && firstFailed && firstFiled && g.nextElementSibling !== firstFailed) {
    box.insertBefore(g, firstFailed);
  }
  applyQueueFilter();
}

/** The bins rail: the last few finished takes, newest first (v0.37.0). */
function renderBins(list) {
  const box = $("binsList");
  if (!box) return;
  const filed = (list || []).filter((j) => j.status === "completed")
    .sort((a, b) => {
      const ac = a.completed_at || a.created_at || "";
      const bc = b.completed_at || b.created_at || "";
      return bc < ac ? -1 : bc > ac ? 1 : 0;
    });
  const count = $("binsCount");
  if (count) count.textContent = filed.length ? String(filed.length) : "";
  // v0.47.26: this ran on every 1.2s poll and re-created every .bin button,
  // whether or not anything had been filed — glass surfaces re-composited
  // once a second for nothing. Rebuild only when the rail really changed.
  const sig = filed.slice(0, 8).map((j) => j.id + "|" + (j.title || "")).join("~") + "|" + LANG;
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.replaceChildren();
  if (!filed.length) {
    box.append(el("div", "bins-empty muted small",
      t("Nothing filed yet — a finished download lands here.")));
    return;
  }
  for (const j of filed.slice(0, 8)) {
    const b = el("button", "bin");
    b.type = "button";
    b.title = j.filepath || j.url;
    b.append(el("span", "bin-title", j.title || j.url));
    // v0.46.9: the second line carries what DIFFERS — size and when it
    // filed (the queue row's own pattern). The filename was the title's
    // echo by construction (the default template derives it from the
    // title) and the 236px rail cut it at 34% (critique round 3); the
    // full path lives in the tooltip and the player's head.
    const bits = [];
    if (j.size_bytes) bits.push(humanBytes(j.size_bytes));
    if (j.completed_at) bits.push(humanSince(Date.parse(j.completed_at)));
    if (bits.length) b.append(el("span", "bin-meta mono", bits.join(" · ")));
    b.onclick = () => { if (j.filepath) openPlayer(j); };
    box.append(b);
  }
}

let JOBS_ACTIVE_NOW = false;   // did the last poll see work in flight?

function formatDiskFree(bytes) {
  if (bytes == null) return "?";
  if (bytes >= 1024 ** 3) return (bytes / (1024 ** 3)).toFixed(1) + " GB";
  return Math.max(0, Math.floor(bytes / (1024 ** 2))) + " MB";
}

function formatDiskNeeded(bytes) {
  if (bytes == null) return "?";
  if (bytes < 100 * 1024 * 1024) return Math.max(0, Math.floor(bytes / (1024 ** 2))) + " MB";
  return (bytes / (1024 ** 3)).toFixed(1) + " GB";
}

function renderDiskBanner(disk, jobs) {
  const banner = $("diskBanner");
  if (!banner) return;
  if (!disk || !disk.blocked) {
    banner.classList.add("hidden");
    banner.textContent = "";
    delete banner.dataset.sig;
    return;
  }
  const paused = (jobs || []).find((j) => j.status === "paused" && j.paused_reason === "disk");
  const dir = (paused && paused.download_dir) || CFG.downloadDir || "";
  const msg = t(
    "The disk is full — {free} free in {dir}, {needed} needed. Downloads continue by themselves once space is free.",
    {
      free: formatDiskFree(disk.free_bytes),
      dir: dir,
      needed: formatDiskNeeded(disk.floor_bytes),
    },
  );
  if (banner.dataset.sig !== msg) {
    banner.dataset.sig = msg;
    banner.textContent = msg;
  }
  banner.classList.remove("hidden");
}

let _TITLE_HAD_ACTIVE = false;
let _TITLE_DONE_UNTIL = 0;
let _TITLE_DONE_TIMER = null;

/** Reflect active download count/progress in the browser tab title (non-Android). */
function updateDocumentTitle(jobs) {
  if (ANDROID()) return;
  const base = t("suravidl");
  const active = (jobs || []).filter((j) => ACTIVE.has(j.status));
  if (active.length) {
    _TITLE_HAD_ACTIVE = true;
    _TITLE_DONE_UNTIL = 0;
    if (_TITLE_DONE_TIMER) { clearTimeout(_TITLE_DONE_TIMER); _TITLE_DONE_TIMER = null; }
    let sum = 0, counted = 0;
    for (const j of active) {
      if (j.progress && j.progress.total_bytes > 0) {
        sum += progressPct(j);
        counted += 1;
      }
    }
    const pctStr = counted ? " " + Math.round(sum / counted) + "%" : "";
    document.title = "(" + active.length + ")" + pctStr + " · " + base;
    return;
  }
  if (_TITLE_HAD_ACTIVE) {
    _TITLE_HAD_ACTIVE = false;
    _TITLE_DONE_UNTIL = Date.now() + 8000;
    document.title = "\u2713 " + t("Done") + " · " + base;
    if (_TITLE_DONE_TIMER) clearTimeout(_TITLE_DONE_TIMER);
    _TITLE_DONE_TIMER = setTimeout(() => {
      _TITLE_DONE_UNTIL = 0;
      _TITLE_DONE_TIMER = null;
      if (!JOBS_ACTIVE_NOW && !ANDROID()) document.title = t("suravidl");
    }, 8000);
    return;
  }
  document.title = _TITLE_DONE_UNTIL > Date.now()
    ? "\u2713 " + t("Done") + " · " + base
    : base;
}

async function refreshJobs() {
  if (document.hidden) return;   // a hidden page keeps its last snapshot;
  // the visibilitychange below re-syncs the moment it is looked at again
  if (JOBS_BUSY) return;      // one poll at a time: a slow, older snapshot
  JOBS_BUSY = true;           // must never repaint newer state
  const seq = ++JOBS_SEQ;
  try {
    const [{ jobs }, health] = await Promise.all([
      api("/jobs"),
      fetch("/health", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]);
    if (seq !== JOBS_SEQ) return;
    JOBS_FAILS = 0;
    if (ENGINE_OFFLINE) setEngineOffline(false);
    LAST_JOBS = jobs;
    LAST_DISK = (health && health.disk) || null;
    renderDiskBanner(LAST_DISK, jobs);
    JOBS_ACTIVE_NOW = jobs.some((j) => ACTIVE.has(j.status));
    updateDocumentTitle(jobs);
    renderQueueBadge(jobs);
    renderQueueActions(jobs);
    const box = $("jobs");
    // a banner raised by an outage has to die with the outage: it was only
    // ever removed on the non-empty path, so it stayed on screen forever over
    // an empty queue, claiming the engine was unreachable while everything
    // worked (UI review)
    const stale = box.querySelector(".trouble");
    if (stale) stale.remove();
    // v0.40.2: the sieve's chips follow the queue's real emptiness
    $("queueFilters").classList.toggle("hidden", !jobs.length);
    if ($("queueControls")) $("queueControls").classList.toggle("hidden", !jobs.length);
    // the static boot line ("Checking the queue…") yields to real content
    const boot = box.querySelector("#jobsInitial");
    if (boot) boot.remove();
    // v0.46.7: success leads — running first, then filed, then failures
    // gathered at the end under a quiet caption (critique round 2: newest-
    // first landed three rose rows above the two finished takes)
    const list = sortQueueJobs(jobs);
    // a finish that speaks: the FIRST poll that sees a job become completed
    // says so — once (v0.37.0)
    const seen = new Set();
    for (const j of list) {
      seen.add(j.id);
      const prev = JOB_STATE.get(j.id);
      if (j.status === "completed" && prev && prev !== "completed") onFiled(j);
      else if ((j.status === "error" || j.status === "interrupted") &&
               prev && prev !== "error" && prev !== "interrupted") onFailed(j);
      JOB_STATE.set(j.id, j.status);
    }
    for (const id of [...JOB_STATE.keys()]) if (!seen.has(id)) JOB_STATE.delete(id);
    renderBins(list);
    if (!list.length) {
      // rows that are gone should leave, not blink out: the same exit the
      // delete path uses, then the empty state fades in behind them
      box.querySelectorAll(".job").forEach((r) => leaveRow(r, false));
      if (!box.querySelector(".empty")) {
        box.append(el("div", "empty",
          t("Nothing in the queue. Downloads you start land here — finished ones stay put so you can open, share or delete them.")));
      }
      const fe = $("filterEmpty");
      if (fe) fe.classList.add("hidden");
      return;
    }
    const empty = box.querySelector(".empty");
    if (empty) leaveRow(empty);

    const keep = new Set(list.map((j) => j.id));
    // v0.45.13: mark the dying rows BEFORE the placement loop. The loop
    // used to run first, so its anchor chain walked onto the just-deleted
    // row while it still looked ordinary — every other row was inserted
    // IN FRONT of it and the deleted row visibly sailed to the end of the
    // list while fading ("the screen scrolls to the bottom", 2026-10-07;
    // it was content motion, not scrolling). Marking first lets the
    // anchors skip the dying rows and everyone keeps their place.
    const existing = new Map();
    box.querySelectorAll(".job").forEach((r) => {
      if (!keep.has(r.dataset.id)) leaveRow(r, true);   // the reader's spot stays
      else existing.set(r.dataset.id, r);
    });
    if (existing.size === 0) {
      box.querySelectorAll(".jgroup").forEach((g) => g.remove());
      const frag = document.createDocumentFragment();
      let firstFailed = null, firstFiled = null, failedN = 0;
      for (const j of list) {
        const row = jobRow(j);
        row.dataset.id = j.id;
        // first paint is not an arrival: 300 rows entering at once is a
        // main-thread bill, not an animation (audit 2, #1)
        if (!firstFailed && (j.status === "error" || j.status === "interrupted")) firstFailed = row;
        if (!firstFiled && j.status === "completed") firstFiled = row;
        if (QUEUE_BUCKETS.error.includes(j.status)) failedN += 1;
        frag.append(row);
      }
      if (firstFailed && firstFiled) {
        const g = el("div", "jgroup", t("{n} failed", { n: failedN }));
        g.dataset.sig = failedN + "|" + LANG;
        g.classList.toggle("hidden", QFILTER !== "all");
        frag.insertBefore(g, firstFailed);
      }
      box.append(frag);
    } else {
      let prev = null;
      let firstFailed = null, firstFiled = null, failedN = 0;
      let entered = 0;
      for (const j of list) {
        let row = existing.get(j.id);
        if (!row) {
          row = jobRow(j);
          row.dataset.id = j.id;
          if (entered < 8) {           // a poll adds a few, never a hundred
            markRowEnter(row);
            entered += 1;
          }
        } else {
          row = updateJobRow(row, j);
        }
        if (!firstFailed && (j.status === "error" || j.status === "interrupted")) firstFailed = row;
        if (!firstFiled && j.status === "completed") firstFiled = row;
        if (QUEUE_BUCKETS.error.includes(j.status)) failedN += 1;
        let anchor = prev ? prev.nextElementSibling : box.firstElementChild;
        // v0.45.13: skip PAST dying rows when anchoring the order — the old
        // chain could land on a `.leaving` sibling, so the deleted row's
        // neighbours were inserted BEFORE it and the dying row visibly
        // sailed to the end of the list (the 2026-10-07 "screen scrolls to
        // the bottom" report — it was content motion, not scrolling).
        // The dying row keeps its exact place while it fades; everyone
        // else keeps theirs.
        // v0.46.13: skip the failure caption too — it is decoration this
        // same function inserted before the first failed row, and the walk
        // used to land on it, so EVERY failed row was torn out and
        // re-inserted past it on EVERY poll. Re-inserting a row restarts
        // its `enter` fade — the field's blinking error card (2026-10-12).
        while (anchor && (anchor.classList.contains("leaving") ||
                          anchor.classList.contains("jgroup"))) {
          anchor = anchor.nextElementSibling;
        }
        if (row !== anchor) box.insertBefore(row, anchor);
        prev = row;
      }
      // keep the failure caption without tearing it out on unchanged polls
      const groups = box.querySelectorAll(".jgroup");
      if (firstFailed && firstFiled) {
        const sig = failedN + "|" + LANG;
        let g = groups[0] || null;
        for (let k = 1; k < groups.length; k++) groups[k].remove();
        if (!g) {
          g = el("div", "jgroup", t("{n} failed", { n: failedN }));
          g.dataset.sig = sig;
        } else if (g.dataset.sig !== sig) {
          g.textContent = t("{n} failed", { n: failedN });
          g.dataset.sig = sig;
        }
        g.classList.toggle("hidden", QFILTER !== "all");
        if (g.nextElementSibling !== firstFailed) box.insertBefore(g, firstFailed);
      } else {
        groups.forEach((g) => g.remove());
      }
    }
    applyQueueFilter();          // v0.40.2: a repaint keeps the view
  } catch (e) {
    if (seq !== JOBS_SEQ) return;
    JOBS_FAILS += 1;
    if (JOBS_FAILS >= 2) setEngineOffline(true, e);
    if (JOBS_FAILS === 3) showQueueTrouble(e);   // then keep retrying quietly
  } finally {
    JOBS_BUSY = false;
  }
}

/* ---------- header ---------- */
async function loadVersions() {
  try {
    const v = await api("/version");
    $("versions").textContent =
      t("engine {engine} · yt-dlp {dlp}", { engine: v.engine, dlp: v.yt_dlp });
    // the yt-dlp tab shows it beside its own update button
    const yv = $("ytdlpVer");
    if (yv) yv.textContent = v.yt_dlp;
    // a staged copy (v0.43.0) waits for the next start — say so until live
    const st = $("ytdlpStaged");
    if (st) {
      st.hidden = !v.staged;
      st.textContent = v.staged
        ? t("yt-dlp {v} is staged — restart to use it", { v: v.staged }) : "";
    }
    // where the running copy comes from (v0.43.1) — and the undo lives here
    const src = $("ytdlpSrc");
    if (src) src.textContent =
      v.source === "downloaded" ? t("(downloaded)")
        : v.source === "bundled" ? t("(bundled)") : "";
    const row = $("ytdlpRemoveRow"), hint = $("ytdlpRemoveHint");
    if (row) {
      row.hidden = !(v.source === "downloaded" || v.staged);
      const btn = $("removeBtn");
      if (btn) btn.hidden = !!v.remove_pending;   // nothing left to remove
      if (hint) hint.textContent = v.remove_pending
        ? t("removal is set — the bundled copy takes over on the next start")
        : v.staged
        ? (v.source === "downloaded"
          ? t("a newer copy from PyPI is staged — removing deletes the downloaded copy and cancels the stage")
          : t("a copy from PyPI is staged — removing cancels it"))
        : t("downloaded from PyPI — removing falls back to the bundled copy on the next start");
    }
  } catch (_) { $("versions").textContent = ""; }
}

/* ---------- app updates --------------------------------------------------- *
 * One check feeds two places: the Settings → General row (always visible, with
 * a way to ask again) and one persistent toast that carries the actual
 * choices. Skip and snooze are per-device, so they live in localStorage —
 * Android loads this UI from a fixed origin (127.0.0.1:8787), so they survive
 * a restart; on desktop the engine port can vary, in which case the notice may
 * ask once more. Nothing here installs anything: "Get it" only opens the
 * release page, because no build of this app can replace itself in place. */
const UPD = {
  skipped: "suravidl.upd.skipped",   // the version the user said no to
  snooze: "suravidl.upd.snooze",     // epoch ms until which to stay quiet
  last: "suravidl.upd.last",         // {at, latest, available, error}
  SNOOZE_MS: 24 * 60 * 60 * 1000,
};
const updStore = {
  get(k, dflt = "") {
    try { const v = localStorage.getItem(k); return v === null ? dflt : v; }
    catch (_) { return dflt; }
  },
  set(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* private mode */ } },
};
const RELEASES_LATEST = "https://github.com/LoLyeah/suravidl/releases/latest";
let UPD_STATE = null;   // the last /update-check answer

function humanSince(ts) {
  const s = Math.max(0, Math.round((Date.now() - ts) / 1000));
  if (s < 90) return t("just now");
  const m = Math.round(s / 60);
  if (m < 90) return m === 1 ? t("1 minute ago") : t("{m} minutes ago", { m: m });
  const h = Math.round(m / 60);
  if (h < 36) return h === 1 ? t("1 hour ago") : t("{h} hours ago", { h: h });
  const d = Math.round(h / 24);
  return d === 1 ? t("1 day ago") : t("{d} days ago", { d: d });
}

/** Settings → General → Updates: state, the versions, and what to do. */
function renderUpdateRow() {
  const state = $("updState"), meta = $("updMeta");
  if (!state) return;
  const get = $("updGet"), skip = $("updSkip"), man = $("updManual");
  const chk = $("updCheck");
  const u = UPD_STATE;
  let last = null;
  try { last = JSON.parse(updStore.get(UPD.last, "") || "null"); } catch (_) { last = null; }
  const when = last && last.at
    ? t("checked {when}", { when: humanSince(last.at) }) : t("not checked yet");
  const err = (u && u.error) || (last && last.error) || null;
  meta.classList.remove("bad");
  // an available update makes "Check now" redundant; the row is crowded
  // enough at 360px without it (v0.41.x audit)
  if (chk) chk.classList.toggle("hidden", !!(u && u.update_available));
  const installedVer = (u && u.current) || (CFG && CFG.version) || "";
  const installedV = installedVer ? String(installedVer).replace(/^v/, "") : "";
  if (err) {
    // One error class the user can act on: a build that can't verify the
    // server's certificate (packaged Mac apps before v0.38.8 carried no CA
    // store). It gets plain words and the one door that fixes it; everything
    // else stays raw — it's information, not noise.
    const cert = /CERTIFICATE_VERIFY_FAILED|certificate verify failed/i.test(String(err));
    state.textContent = t("could not check for updates");
    const offlinePrefix = installedV ? t("you have v{v} · offline", { v: installedV }) + " · " : "";
    meta.textContent = cert
      ? offlinePrefix + t("can't verify server certificates in this build — get the newest suravidl once and checks work from there · {when}", { when: when })
      : `${offlinePrefix}${err} · ${when}`;
    if (cert) {
      get.textContent = t("Open the releases page");
      get.classList.remove("hidden");
      get.onclick = () => openExternal(RELEASES_LATEST);
    } else {
      get.classList.add("hidden");
    }
    skip.classList.add("hidden");
    man.classList.add("hidden");
    return;
  }
  if (!u) {                       // no answer yet: say so, offer the button
    state.textContent = t("not checked yet");
    meta.textContent = (last && last.at)
      ? when
      : (installedV ? t("you have v{v}", { v: installedV }) : "");
    get.classList.add("hidden");
    skip.classList.add("hidden");
    man.classList.add("hidden");
    return;
  }
  const skipped = !!u.latest && updStore.get(UPD.skipped, "") === u.latest;
  // The courier (v0.41.0): when this build can fetch and install its own
  // update, the row becomes the whole flow — stage it, watch it, restart
  // into it. Builds that cannot keep the plain release-page door below.
  if (u.update_available && u.can_apply) {
    renderCourierRow(u, { state, meta, get, skip, man }, when, skipped);
    return;
  }
  if (u.update_available && u.url) {
    state.textContent = t("suravidl {v} is available", { v: u.latest });
    meta.textContent = t("you have {v} · {when}", { v: u.current, when: when })
      + (skipped ? " · " + t("skipped") : "");
    man.classList.add("hidden");
    get.textContent = t("Get {v}", { v: u.latest });
    get.classList.remove("hidden");
    get.onclick = () => openExternal(u.url);
    skip.textContent = skipped ? t("Stop skipping") : t("Skip this version");
    skip.classList.remove("hidden");
    skip.onclick = () => {
      updStore.set(UPD.skipped, skipped ? "" : u.latest);
      renderUpdateRow();
    };
  } else {
    state.textContent = t("up to date");
    meta.textContent = t("you have {v} · {when}", { v: u.current, when: when });
    get.classList.add("hidden");
    skip.classList.add("hidden");
    man.classList.add("hidden");
  }
}

/** The one persistent notice: a toast that waits, with the three answers. */
function showUpdateBanner(u) {
  if (document.querySelector(".toast.update")) return;   // one notice, not a stack
  // The courier (v0.41.0): a build that can install its own update gets the
  // one-tap door; every other build keeps the release page.
  const prime = u.can_apply
    ? { label: t("Update now"), prime: true, onClick: () => startUpdateDownload() }
    : { label: t("Get {v}", { v: u.latest }), prime: true,
        onClick: () => openExternal(u.url) };
  toast(t("suravidl {v} is available — you have {cur}",
          { v: u.latest, cur: u.current }), "info update", {
    sticky: true,
    actions: [
      prime,
      { label: t("Later"), onClick: () => {
        updStore.set(UPD.snooze, String(Date.now() + UPD.SNOOZE_MS));
        toast(t("I'll remind you tomorrow"));
      } },
      { label: t("Skip this version"), onClick: () => {
        updStore.set(UPD.skipped, u.latest);
        toast(t("won't ask about {v} again", { v: u.latest }));
        renderUpdateRow();
      } },
    ],
  });
}

/** The courier (v0.41.0): stage the release in-app, then install it.
 *
 * The engine downloads this platform's asset from the release manifest,
 * verifies sha256, and stages it; this side watches and offers the one door
 * that fits the shell — desktop rides the installer, Android hands the APK
 * to the system installer (the one confirmation Android insists on), and any
 * refusal falls back to the release page. */
let UPD_DL = null;     // the last /update/status answer
let UPD_POLL = 0;      // one poller at a time
let UPD_PERM_WAIT = false;   // sent to Android's settings; greet on return

function updPct(st) {
  if (!st || !st.total) return null;
  return Math.min(100, Math.round((st.bytes / st.total) * 100));
}

async function startUpdateDownload() {
  try {
    UPD_DL = await api("/update/download", { method: "POST" });
  } catch (e) {
    toast(t("could not start the update: {msg}", { msg: e.message }), "bad");
    return;
  }
  toast(t("downloading the update in the background — watch Settings → Updates"));
  renderUpdateRow();
  pollUpdateStatus();
}

function pollUpdateStatus() {
  clearTimeout(UPD_POLL);
  UPD_POLL = setTimeout(async () => {
    try { UPD_DL = await api("/update/status"); } catch (_) { /* hold the last truth */ }
    renderUpdateRow();
    if (UPD_DL && (UPD_DL.status === "downloading" || UPD_DL.status === "verifying")) {
      pollUpdateStatus();
    } else if (UPD_DL && UPD_DL.status === "ready") {
      announceUpdateReady();
    } else if (UPD_DL && UPD_DL.status === "failed") {
      // a failure buried in a hidden Settings tab reads as "nothing
      // happened" (v0.41.x audit) — it gets a voice wherever the user is
      toast(t("the update download failed: {why}",
              { why: humanErr(UPD_DL.error || "") || UPD_DL.error || t("unknown reason") }),
            "bad");
    }
  }, 900);
}

/** The ready door as a notice: sticky, one tap, and it names the real
 *  action per shell — restarting the app alone installs nothing. */
function announceUpdateReady() {
  if (document.querySelector(".toast.update-ready")) return;
  toast(t("the update is downloaded and verified"), "info update-ready", {
    sticky: true,
    actions: [{ label: ANDROID() ? t("Install now") : t("Restart & Install"),
                prime: true, onClick: installStagedUpdate }],
  });
}

/** Abort a staged download the user no longer wants: the worker stops
 *  between chunks, leaves nothing behind, and the row resets to idle. */
async function cancelUpdateDownload() {
  try { UPD_DL = await api("/update/cancel", { method: "POST" }); } catch (_) {}
  renderUpdateRow();
  pollUpdateStatus();     // settles in idle on its own and stops
}

/** Back from Android's settings detour: if the permission is granted
 *  now, put the door back in front of the user (v0.41.x audit). */
function checkUpdatePermResume() {
  if (!UPD_PERM_WAIT || !ANDROID()) return;
  if (!UPD_DL || UPD_DL.status !== "ready") { UPD_PERM_WAIT = false; return; }
  if (window.AndroidHost && window.AndroidHost.canInstallPackages &&
      window.AndroidHost.canInstallPackages()) {
    UPD_PERM_WAIT = false;
    announceUpdateReady();
  }
}

/** The ready-state door: installer here, system installer on Android,
 *  release page everywhere else. */
async function installStagedUpdate() {
  const st = UPD_DL || {};
  if (ANDROID() && window.AndroidHost && window.AndroidHost.installApk) {
    try {
      if (window.AndroidHost.canInstallPackages &&
          !window.AndroidHost.canInstallPackages()) {
        // the OS settings detour used to end in a dead-end: remember that
        // we sent the user away, and greet them on the way back (audit)
        UPD_PERM_WAIT = true;
        toast(t("let suravidl install updates, then tap Install again"));
        if (window.AndroidHost.openInstallPermissionSettings)
          window.AndroidHost.openInstallPermissionSettings();
        return;
      }
      window.AndroidHost.installApk(st.name);
      return;
    } catch (e) {
      // never silently eject to a browser: say what failed first (audit)
      toast(t("could not launch the installer: {msg}",
              { msg: (e && e.message) || t("unknown reason") }), "bad");
      return;
    }
  }
  // the desktop shells hand the staged file to /update/apply; each shell
  // installs its own way (Windows: the silent setup; macOS: the bundle
  // swap) — one list, so a third shell cannot be forgotten
  const DESKTOP_APPLY_KINDS = ["windows_installer", "macos_app_zip"];
  if (!ANDROID() && UPD_STATE &&
      DESKTOP_APPLY_KINDS.indexOf(UPD_STATE.apply_kind) !== -1) {
    try {
      const r = await api("/update/apply", { method: "POST" });
      if (r.ok) { toast(t("restarting to install…")); return; }
      toast(r.reason || t("could not start the installer"), "bad");
    } catch (e) {
      toast(t("could not start the installer: {msg}", { msg: e.message }), "bad");
    }
    return;
  }
  openExternal((UPD_STATE && UPD_STATE.url) || RELEASES_LATEST);
}

/* a real state change in the courier row refreshes with the house fade;
   poll ticks (same state, new numbers) stay crisp (v0.42.1) */
function _restartSwap(node) {
  if (!node) return;
  node.classList.remove("swap");
  void node.offsetWidth;
  node.classList.add("swap");
}
let UPD_LAST_BUCKET = null;

/** Settings → Updates, courier edition: one row walks the whole flow. */
function renderCourierRow(u, els, when, skipped) {
  const { state, meta, get, skip, man } = els;
  const st = UPD_DL || { status: "idle" };
  if (UPD_LAST_BUCKET !== null && st.status !== UPD_LAST_BUCKET) {
    // idle → downloading → ready: one house fade over the row and its meta
    // (v0.42.1 — buttons used to hard-swap mid-poll)
    _restartSwap(state.parentElement);
    _restartSwap(meta);
  }
  UPD_LAST_BUCKET = st.status;
  state.textContent = t("suravidl {v} is available", { v: u.latest });
  const base = t("you have {v} · {when}", { v: u.current, when: when })
    + (skipped ? " · " + t("skipped") : "");
  // the skip toggle stays reachable in every resting state; the manual
  // release-page door is a button of its own now — it used to squat on
  // skip, so "Skip this version" (and its undo) became unreachable in
  // Settings (v0.41.x audit)
  const skipToggle = () => {
    skip.textContent = skipped ? t("Stop skipping") : t("Skip this version");
    skip.classList.remove("hidden");
    skip.onclick = () => {
      updStore.set(UPD.skipped, skipped ? "" : u.latest);
      renderUpdateRow();
    };
  };
  if (st.status === "downloading" || st.status === "verifying") {
    if (st.status === "downloading") {
      const pct = updPct(st);
      meta.textContent = t("downloading… {detail}", {
        detail: pct == null ? humanBytes(st.bytes || 0)
          : t("{pct}% of {size}", { pct: pct, size: humanBytes(st.total) }),
      });
      get.textContent = t("Downloading…");
    } else {
      meta.textContent = t("verifying the download…");
      get.textContent = t("Verifying…");
    }
    get.disabled = true;
    get.classList.remove("hidden");
    get.onclick = null;
    // the one way out of a download the user regrets: the engine aborts
    // between chunks and leaves nothing behind (v0.41.x audit)
    skip.textContent = t("Cancel download");
    skip.classList.remove("hidden");
    skip.onclick = cancelUpdateDownload;
    man.classList.add("hidden");
  } else if (st.status === "ready") {
    meta.textContent = t("{base} · downloaded and verified", { base: base });
    get.textContent = ANDROID() ? t("Install update") : t("Restart & Install");
    get.disabled = false;
    get.classList.remove("hidden");
    get.onclick = installStagedUpdate;
    skip.classList.add("hidden");
    man.classList.add("hidden");
  } else if (st.status === "failed") {
    // same words as every other refusal, same rose (v0.41.x audit)
    meta.classList.add("bad");
    meta.textContent = t("the download failed: {why}",
        { why: humanErr(st.error || "") || st.error || t("unknown reason") })
      + " · " + base;
    get.textContent = t("Try again");
    get.disabled = false;
    get.classList.remove("hidden");
    get.onclick = startUpdateDownload;
    skipToggle();
    man.classList.remove("hidden");
    man.onclick = () => openExternal(u.url);
  } else {
    meta.textContent = base;
    get.textContent = t("Update to {v}", { v: u.latest });
    get.disabled = false;
    get.classList.remove("hidden");
    get.onclick = startUpdateDownload;
    skipToggle();
    man.classList.remove("hidden");
    man.onclick = () => openExternal(u.url);
  }
}

/** Resume the row's truth after a reload: the engine remembers the stage. */
async function syncStagedUpdate() {
  try {
    const st = await api("/update/status");
    if (st && st.status !== "idle") {
      UPD_DL = st;
      renderUpdateRow();
      if (st.status === "downloading" || st.status === "verifying") pollUpdateStatus();
      // a reload while the update is ready keeps the door in front of the
      // user instead of hiding it in a Settings row (v0.41.x audit)
      else if (st.status === "ready") announceUpdateReady();
    }
  } catch (_) { /* the row keeps its last truth */ }
}

/** force = the user pressed Check now: show the notice even if skipped/snoozed.
 *  fresh = ignore the six-hour "up to date" memory and ask the engine now.
 *  The boot check passes it (v0.50.4): a release published after the last
 *  launch used to stay unseen for up to six hours, because the cached
 *  "up to date" answer short-circuited the startup request. The banner
 *  still obeys Skip/Later below — only the question gets asked. */
async function checkAppUpdate(force, fresh) {
  if (!force && !fresh) {
    try {
      const prev = JSON.parse(updStore.get(UPD.last, "null"));
      if (prev && !prev.error && prev.at && !prev.available
          && (Date.now() - prev.at) < 6 * 3600 * 1000) {
        // last answer was "up to date" and is fresh: show it without a fetch
        UPD_STATE = { current: CFG.version, latest: prev.latest || null,
                      update_available: false, url: null, error: null };
        renderUpdateRow();
        return;
      }
    } catch (_) { /* invalid cache: check normally */ }
  }
  try {
    const u = await api("/update-check");
    UPD_STATE = u;
    // a frozen/Android build bundles yt-dlp and has no pip — the update
    // button must say where updates come from instead of failing (v0.40.10)
    if (u.bundled && $("updateBtn")) {
      // v0.43.0: packaged builds fetch the newest release from PyPI
      // (sha256-verified) and it applies from the next start — nothing
      // to disable any more, the tooltip just says where it comes from
      $("updateBtn").title = t(
        "packaged build: fetches the newest yt-dlp from PyPI, verified — applies on next start");
    }
    updStore.set(UPD.last, JSON.stringify({
      at: Date.now(), latest: u.latest || null,
      available: !!u.update_available, error: u.error || null,
    }));
    renderUpdateRow();
    if (!u.update_available || !u.url || u.error) return;
    const skipped = updStore.get(UPD.skipped, "") === u.latest;
    const until = Number(updStore.get(UPD.snooze, "0")) || 0;
    if (force || (!skipped && Date.now() >= until)) showUpdateBanner(u);
  } catch (e) {
    updStore.set(UPD.last, JSON.stringify({
      at: Date.now(), latest: null, available: false,
      error: t("the engine did not answer"),
    }));
    renderUpdateRow();
  }
}

function wireUpdateRow() {
  const b = $("updCheck");
  if (!b) return;
  b.onclick = async () => {
    const old = b.textContent;
    b.disabled = true;
    b.textContent = t("checking…");
    await checkAppUpdate(true);
    b.disabled = false;
    b.textContent = old;
    if (UPD_STATE && UPD_STATE.error)
      toast(t("update check failed: {msg}", { msg: UPD_STATE.error }), "bad");
    else if (UPD_STATE && !UPD_STATE.update_available)
      toast(t("you're on the latest version ({v})", { v: UPD_STATE.current }));
  };
  renderUpdateRow();
  setTimeout(() => syncStagedUpdate(), 2000);   // a staged download survives a page reload
}

/** Open a link outside the app shell: host bridge -> desktop opener -> browser. */
function openExternal(url) {
  if (!url) return;
  if (window.AndroidHost && window.AndroidHost.openUrl) {
    try { window.AndroidHost.openUrl(url); return; } catch (_) { /* fall through */ }
  }
  if (APP_INFO && APP_INFO.can_open_url) {
    api("/app/open-url", { method: "POST", body: JSON.stringify({ url }) })
      .catch((e) => toast(t("could not open browser: {msg}", { msg: e.message }), "bad"));
    return;
  }
  window.open(url, "_blank", "noopener");
}

$("removeBtn").onclick = async () => {
  const ok = await askConfirm(
    t("Remove the downloaded yt-dlp copy? suravidl goes back to the copy bundled with the app (from the next start)."),
    { okText: t("Remove"), danger: true });
  if (!ok) return;
  $("removeBtn").disabled = true;
  try {
    const r = await api("/ytdlp/remove", { method: "POST" });
    loadVersions();
    if (r.pending)
      toast(t("removal is set — the downloaded copy goes at the next start"));
    else if (r.was_active)
      toast(t("downloaded copy removed — bundled yt-dlp from the next start"));
    else if (r.removed) toast(t("staged copy removed"));
    else toast(t("nothing to remove"));
  } catch (e) {
    toast(t("could not remove: {msg}", { msg: e.message }), "bad");
  } finally {
    $("removeBtn").disabled = false;
  }
};

$("updateBtn").onclick = async () => {
  const ok = await askConfirm(
    t("Update yt-dlp? The newest release is fetched and verified — packaged builds apply it on the next start."),
    { okText: t("Update"), danger: false });
  if (!ok) return;
  $("updateBtn").disabled = true;
  const old = $("updateBtn").textContent;
  $("updateBtn").textContent = t("updating…");
  try {
    const r = await api("/update", { method: "POST" });
    loadVersions();          // the tab shows the version next to this button
    if (r.updated && r.restart)
      toast(t("yt-dlp {v} is staged — restart to use it", { v: r.after }));
    else if (r.updated) toast(t("yt-dlp updated → {v}", { v: r.after }));
    else if (r.ok === false)
      toast(t("update failed: {msg}", { msg: r.detail || t("unknown") }), "bad");
    else toast(t("yt-dlp already latest ({v})", { v: r.after }));
  } catch (e) {
    toast(t("update failed: {msg}", { msg: e.message }), "bad");
  }
  $("updateBtn").textContent = old;
  $("updateBtn").disabled = false;
};

/* ---------- what's new ----------------------------------------------------- *
 * One card per DEVICE after an update: the engine answers with its version and
 * the notes for recent releases, and the UI shows the entries newer than the
 * last version this device has seen (localStorage — the same per-device
 * durability as the update skip/snooze; the Android WebView origin is fixed,
 * so it survives there). A device that has never seen a card gets the CURRENT
 * release's notes — the very first one; after that it is strictly what is new
 * to it. The card waits for "Got it": until then, the next launch asks again. */
const WN = {
  seen: "suravidl.whatsnew.seen", // the engine version this device has seen
  MAX: 3,                         // entries shown for one update, newest first
};

/** "0.32.0" -> [0, 32, 0]; junk floors at 0 so it only ever ranks below real versions. */
function versionTuple(v) {
  return String(v || "").split(".").map((x) => {
    const n = parseInt(x, 10);
    return Number.isFinite(n) ? n : 0;
  });
}

/** a > b ? 1 : a < b ? -1 : 0 — element by element, missing parts are 0. */
function versionCmp(a, b) {
  const A = versionTuple(a), B = versionTuple(b);
  for (let i = 0; i < Math.max(A.length, B.length); i++) {
    const d = (A[i] || 0) - (B[i] || 0);
    if (d) return d > 0 ? 1 : -1;
  }
  return 0;
}

/** The entries this device has not seen yet, newest first, capped. */
function whatsNewFor(seen, entries) {
  const pick = [];
  for (const e of entries || []) {
    if (!e || !e.version) continue;
    if (versionCmp(e.version, seen) <= 0) continue;
    pick.push(e);
    if (pick.length >= WN.MAX) break;
  }
  return pick;
}

function showWhatsNew(entries, version) {
  const box = $("whatsNewList");
  box.innerHTML = "";
  if (LANG === "id") {
    const note = document.createElement("p");
    note.className = "muted small";
    note.textContent = t("Release notes are in English");
    box.appendChild(note);
  }
  for (const e of entries) {
    const sec = document.createElement("div");
    sec.className = "wnentry";
    const head = document.createElement("div");
    head.className = "wntitle";
    head.textContent = e.title ? `${e.version} — ${e.title}` : e.version;
    sec.appendChild(head);
    const ul = document.createElement("ul");
    for (const item of e.items || []) {
      const li = document.createElement("li");
      li.textContent = item;
      ul.appendChild(li);
    }
    sec.appendChild(ul);
    box.appendChild(sec);
  }
  $("whatsNewDone").onclick = () => dismissWhatsNew(version);
  $("whatsNewClose").onclick = () => dismissWhatsNew(version);
  // Escape and the backdrop close it like every other dialog (v0.38.3
  // audit #2 — it used to toggle `hidden` directly, with no exit transition
  // and no keyboard way out)
  wnVersion = version;
  const modal = $("whatsNewModal");
  modal.onclick = (e) => { if (e.target === modal) dismissWhatsNew(version); };
  openModal(modal);
  $("whatsNewDone").focus({ preventScroll: true });
}

/** Record on dismiss: until "Got it" is pressed, the next launch asks again. */
function dismissWhatsNew(version) {
  wnVersion = null;
  if (version) updStore.set(WN.seen, version);
  closeModal($("whatsNewModal"));
}

async function maybeShowWhatsNew() {
  const seen = updStore.get(WN.seen, "");
  if (CFG && CFG.version && seen === CFG.version) return;
  let data;
  try { data = await api("/whats-new"); } catch (_) { return; }
  // Fresh install: seed silently so new users are not blocked by release notes.
  if (!seen) { updStore.set(WN.seen, data.version); return; }
  if (seen === data.version) return;
  const pick = whatsNewFor(seen, data.entries);
  if (!pick.length) { updStore.set(WN.seen, data.version); return; }
  showWhatsNew(pick, data.version);
}

async function openWhatsNew() {
  let data;
  try { data = await api("/whats-new"); }
  catch (_) { toast(t("could not fetch what's new"), "bad"); return; }
  const pick = (data.entries || []).filter((e) => e && e.version === data.version);
  if (!pick.length) { toast(t("nothing new to show")); return; }
  showWhatsNew(pick, data.version);
}

function wireWhatsNewRow() {
  const b = $("wnOpen");
  if (b) b.onclick = openWhatsNew;
}

/* ---------- window controls (desktop app) / host controls (android app) ---------- */
function wireQuitButton() {
  const quit = $("quitBtn");
  quit.classList.remove("hidden");
  quit.onclick = async () => {
    const ok = await askConfirm(
      t("Quit suravidl? Active downloads will be interrupted."),
      { okText: t("Quit") });
    if (!ok) return;
    if (window.AndroidHost) {
      window.AndroidHost.quit();          // stops the service + kills the process
    } else {
      try { await api("/app/quit", { method: "POST" }); } catch (_) {}
    }
  };
}

/* ---------- host-aware download location ---------- */
// a function declaration, not a const arrow: refreshFfmpeg() runs at load
// and asked "is this Android?" long before a `const` down here had a value,
// which threw a TDZ ReferenceError inside the async call and left the ffmpeg
// row spinning on every phone (v0.47.17)
function ANDROID() {
  return !!window.AndroidHost;
}

/** Does this host give finished downloads a Gallery/Music copy?
 *
 *  The host answers, because only it knows: below Android 10 (API 29) there is
 *  no scoped storage, the app's own folder is already browsable, and the import
 *  is skipped — so promising "Gallery → suravidl" there sends the user looking
 *  for something that was never written. */
function GALLERY() {
  if (!ANDROID()) return false;
  try { return !!window.AndroidHost.galleryExport(); } catch (_) { return false; }
}

/** Android's app folder lives under Android/data/, which no file manager will
 *  open on Android 11+ — so say where the user can actually find their files
 *  (the gallery/music copies the app adds), and keep the raw path one tap away. */
/* ---------- the welcome mat: FAQ + tour (v0.39.4) --------------------------
   Two quiet doors in the footer row: answers to the questions this app keeps
   receiving, and a short walk over the parts of the room. The copy is plain
   on purpose — nothing in here should need a manual. */
const FAQ = [
  ["Where do my downloads go?",
   "The folder shown at the bottom of the screen — press Open folder next to it. To change it, open Settings → General → Download folder, type a path or press Browse… in the desktop app, then Save; new downloads use it while anything already running keeps the folder it started in. On a phone, finished downloads get Open and Share buttons instead; files land in Gallery (video) or Music (audio) under suravidl."],
  ["A link says 'unsupported URL'. What now?",
   "Some pages cannot hand a plain link over. Play it in your browser for a second: the extension (on desktop) or the browser offer right here catches the stream, and you pick the quality here before anything downloads.",
   { label: "the extension, step by step", open: openExtGuide }],
  ["A page keeps bouncing me at ads.",
   "The phone app's built-in browser refuses off-site jumps and pop-ups while you hunt for a stream — the page, and the find list, stay put. If a refused hop was one you meant, tap the note on screen to follow it anyway."],
  ["A site asks me to turn off my ad blocker.",
   "The phone app's browser serves a few known ad networks empty, and some pages notice. In its second row there is an 'ads blocked / ads allowed' switch — flip it and reload. The off-site jump and pop-up guard keeps working either way."],
  ["Why does it use my browser's cookies?",
   "Signed-in sites — private videos, member areas — only serve files to a signed-in session. The extension passes the session details for exactly the stream you picked, nothing else, and Settings → Authentication shows what is held and clears it on ask."],
  ["Where are the cookies kept?",
   "On this machine alone, in the app's own data folder, readable only by your user account. They never leave your devices."],
  ["The extension finds nothing, or says the app isn't running.",
   "Update both sides first, and pair them once: the token from Settings → Authentication goes into the extension's Options. They find each other along a short row of nearby ports, so a busy port is fine. If the popup was open while the app started, press Check again.",
   { label: "the extension, step by step", open: openExtGuide }],
  ["A site won't offer 1080p or 4K.",
   "That is the site, not the app: some pages publish only up to a certain quality, or as separate video and audio streams — suravidl merges separate streams automatically."],
  ["How do I install or update ffmpeg?",
   "ffmpeg joins separate picture and sound into one file (and handles audio conversions). The phone app already ships it; on desktop, Settings → General → ffmpeg shows Download (~25 MB) when it is missing. Once installed, Check now asks whether a newer build is out, Update installs a newer build this app can verify, and Remove deletes only the app's own copy (a system ffmpeg is left untouched). Only builds verified against their fingerprint are installed."],
  ["A link or a direct stream — which one do I paste?",
   "Links go through the full lookup (playlists, subtitles, chapters and all). A direct mp4/m3u8 address skips the lookup, for anything already playing in front of you."],
  ["A download failed — how do I see why?",
   "Turn Verbose log on in the yt-dlp tab, let the job run again, then press View log: the last lines yt-dlp said are there, ready to copy. The log lives in memory only — it dies with the app."],
  ["What do the Network settings do?",
   "Settings → Network holds Parallel fragments (pieces fetched at once for HLS/DASH streams; 1 is safest), Retries (tries again on a flaky connection), Speed limit (e.g. 500K or 2M; blank = unlimited) and Proxy (http:// or socks5://; blank = direct). The ? beside “What these do” opens the full manual; saved changes apply to downloads that start afterwards."],
  ["How do I update?",
   "Settings → General checks for a new release and installs it — Check now, then Get it. The check runs a few seconds after every launch; on Linux, it opens the release page instead. The browser extension updates itself through the Chrome Web Store or Mozilla Add-ons once the new version clears review."],
  ["The window appears before the app is ready — is that normal?",
   "Yes: the window opens straight away while the engine starts behind it, so a second of the app's name on your theme background is expected (on a Mac, the app also no longer unpacks itself on every launch). If the engine ever fails to start, the window shows the reason instead of sitting blank."],
  ["Keyboard shortcuts",
   "Enter probes the link; Ctrl/Cmd+Enter checks and downloads best quality right away; / focuses the link or search box; Alt+1–4 switches tabs; Ctrl/Cmd+S saves Settings; ? opens shortcuts help; Esc closes any dialog."],
];

function buildFaqList() {
  const box = $("faqList");
  if (!box) return;
  // one painter for the list: boot builds it lazily, a language switch asks
  // it to repaint (relabelUI), so the two can never drift
  box.replaceChildren();
  for (const [q, a, link] of FAQ) {
    const it = document.createElement("details");
    it.className = "faq-item";
    if (q === "Keyboard shortcuts") it.dataset.faqKey = "shortcuts";
    const s = document.createElement("summary");
    s.textContent = t(q);
    const wrap = document.createElement("div");
    wrap.className = "faq-body";   // the FAQ folds like the deck's bay door
    wrap.append(el("p", "muted", t(a)));
    if (link) {
      const lb = el("button", "linkbtn", t(link.label));
      lb.type = "button";
      lb.onclick = link.open;
      wrap.append(lb);
    }
    it.append(s, wrap);
    box.append(it);
  }
  box.querySelectorAll(".faq-item").forEach((it) =>
    wireBayDoor(it, it.querySelector(".faq-body")));
}

function openFaq(opts) {
  const box = $("faqList");
  if (box && !box.childElementCount) buildFaqList();
  openModal($("faqModal"));
  if (opts && opts.section && box) {
    const prev = box.querySelectorAll(".faq-item.is-focus");
    prev.forEach((n) => n.classList.remove("is-focus"));
    const item = box.querySelector(`.faq-item[data-faq-key="${opts.section}"]`);
    if (item) {
      item.open = true;
      item.classList.add("is-focus");
      if (item.scrollIntoView) item.scrollIntoView({ block: "nearest" });
      setTimeout(() => item.classList.remove("is-focus"), 2400);
    }
  }
}

/* The two doors the guide's get-it step opens (v0.46.16). */
const EXT_AMO = "https://addons.mozilla.org/en-US/firefox/addon/suravidl/";
const EXT_CWS = "https://chromewebstore.google.com/detail/suravidl/akllhdboeienonojebagehplgigjfkep";

/** The guide sheet behind the offer row and the FAQ's extension answers.
 *  A desktop story with a phone footnote — and it says up front that most
 *  links need none of it (v0.46.16). */
function openExtGuide() {
  const phone = !!window.AndroidHost;
  const steps = $("extDesktopSteps");
  if (steps) steps.classList.toggle("hidden", phone);
  const line = $("extPhoneLine");
  if (line) line.classList.toggle("hidden", !phone);
  const faq = $("faqModal");   // a likely caller — one frost at a time
  if (faq && !faq.classList.contains("hidden")) closeModal(faq);
  openModal($("extModal"));
}

/* The tour points at the places a first run actually shows, so every step
   lands even before anything has been probed. A target this device does not
   show (the rail on a phone) is skipped silently, never pointed at thin air. */
const TOUR = [
  { tab: "download", sel: "#url", title: "Paste any video link",
    body: "Any site yt-dlp knows, or a direct mp4/m3u8 stream — then press Probe." },
  { tab: "download", sel: "#probeBtn", title: "Probe reads the page",
    body: "The real formats, quality, codecs and subtitles — what the site actually offers." },
  { tab: "download", sel: "#dlEmpty", title: "The deck fills up here",
    body: "After a probe this area lists the real formats: take one, or arm a take for the transport below." },
  { tab: "download", sel: "#transport", title: "START commits a take",
    body: "The armed take rides down here. START begins the download; Studio opens the extra options." },
  { tab: "queue", sel: "#jobs", title: "The queue",
    body: "Progress, speed and a live receipt for everything you start." },
  { tab: "queue", sel: "#binsRail", title: "Filed takes",
    body: "Finished downloads land in this rail — click one to play it." },
  { tab: "settings", sel: "#settingsTabs", title: "Settings holds the rest",
    body: "Download folder, ffmpeg, Updates, appearance, cookies and network — and the yt-dlp tab lists every option the engine takes." },
  { tab: "settings", subtab: "general", sel: "#setDir", title: "Choose your download folder",
    body: "Type a path or press Browse… in the desktop app, then Save. New downloads use it right away; anything already running finishes where it started." },
  { tab: "settings", subtab: "general", sel: "#ffmpegField", title: "ffmpeg joins picture and sound",
    body: "On desktop, Download fetches a verified build (~25 MB) when missing; Check now, Update and Remove manage the app's own copy without touching a system ffmpeg." },
  { tab: "settings", subtab: "network", sel: "#netHelp", title: "Network controls, explained",
    body: "Parallel fragments, Retries, Speed limit and Proxy live here — press ? for the full manual on what each dial changes." },
  { tab: "download", sel: ".footrow", title: "Questions live down here",
    body: "FAQ has the common answers; this tour replays from the same row whenever you like." },
];
let TOUR_ON = false;
let TOUR_STEP = 0;
let TOUR_DIR = 1;
let TOUR_ACTIVE = [];
let TOUR_RAF = 0;
let TOUR_STEP_T = 0;
let TOUR_CLOSE_T = 0;
let TOUR_CLOSE_END = null;
let TOUR_RETURN_FOCUS = null;

function tourSteps() {
  return (typeof TOUR_ACTIVE !== "undefined" && TOUR_ACTIVE.length) ? TOUR_ACTIVE : TOUR;
}

function tourApplicableSteps() {
  const narrow = typeof window !== "undefined" && window.innerWidth < 1080;
  return TOUR.filter((step) => {
    if (step.sel === "#binsRail" && narrow) return false;
    const node = document.querySelector(step.sel);
    if (!node) return false;
    if (step.sel === "#dlEmpty" && node.classList && node.classList.contains("hidden")) {
      return false;
    }
    return true;
  });
}

function clearTourMotion() {
  const ring = $("tourRing");
  const card = $("tourCard");
  if (ring) {
    ring.style.opacity = "";
    ring.style.animation = "";
  }
  if (card) {
    card.style.opacity = "";
    card.style.transform = "";
    card.style.animation = "";
  }
}

function tourPlace() {
  const list = tourSteps();
  const step = list[TOUR_STEP];
  if (!step || !TOUR_ON) return;
  const target = document.querySelector(step.sel);
  const r = target && target.getBoundingClientRect ? target.getBoundingClientRect() : null;
  if (!r || r.width < 2 || r.height < 2) {
    // a target this device does not show: skip in the direction the user moved
    const dir = TOUR_DIR < 0 ? -1 : 1;
    TOUR_STEP += dir;
    if (TOUR_STEP >= list.length || TOUR_STEP < 0) return tourEnd();
    return tourShow(true, dir);
  }
  const ring = $("tourRing");
  const card = $("tourCard");
  const pad = 8;
  ring.style.left = Math.round(r.left - pad) + "px";
  ring.style.top = Math.round(r.top - pad) + "px";
  ring.style.width = Math.round(r.width + pad * 2) + "px";
  ring.style.height = Math.round(r.height + pad * 2) + "px";
  const cw = Math.min(380, window.innerWidth - 24);
  card.style.width = cw + "px";
  card.style.left = Math.round(Math.min(Math.max(12, r.left), window.innerWidth - cw - 12)) + "px";
  let y = r.bottom + 14;
  if (y + 190 > window.innerHeight) y = Math.max(12, r.top - 200);
  card.style.top = Math.round(y) + "px";
}

function tourSchedulePlace() {
  if (!TOUR_ON || TOUR_RAF) return;
  TOUR_RAF = requestAnimationFrame(() => {
    TOUR_RAF = 0;
    if (!TOUR_ON) return;
    const ring = $("tourRing");
    if (ring) ring.classList.remove("tour-step");
    tourPlace();
  });
}

function tourShow(animateStep = false, dir = 1) {
  const list = tourSteps();
  const step = list[TOUR_STEP];
  if (!step || !TOUR_ON) return;
  TOUR_DIR = dir < 0 ? -1 : 1;
  if (step.tab) showTab(step.tab);
  if (step.tab === "download" && typeof showSub === "function") showSub("link");
  if (step.subtab) showSettingsTab(step.subtab);
  $("tourTitle").textContent = t(step.title);
  $("tourBody").textContent = t(step.body);
  $("tourCount").textContent = t("{i} of {n}", { i: TOUR_STEP + 1, n: list.length });
  if ($("tourBack")) $("tourBack").disabled = TOUR_STEP <= 0;
  $("tourNext").textContent = TOUR_STEP === list.length - 1 ? t("Done") : t("Next");
  // every step lands with the primary button focused: the walk is
  // keyboard-complete, not just keyboard-startable (v0.41.x audit)
  try { $("tourNext").focus({ preventScroll: true }); } catch (_) {}
  const target = document.querySelector(step.sel);
  if (target && target.scrollIntoView) target.scrollIntoView({ block: "center" });
  if (TOUR_RAF) { cancelAnimationFrame(TOUR_RAF); TOUR_RAF = 0; }
  TOUR_RAF = requestAnimationFrame(() => {
    TOUR_RAF = 0;
    if (!TOUR_ON) return;
    const ring = $("tourRing");
    clearTimeout(TOUR_STEP_T);
    if (animateStep && ring.style.width && motionMs(1) > 0) {
      ring.classList.add("tour-step");
      TOUR_STEP_T = setTimeout(() => ring.classList.remove("tour-step"), motionMs(180));
    } else {
      ring.classList.remove("tour-step");
    }
    tourPlace();
  });
}

function tourNext() {
  const list = tourSteps();
  if (TOUR_STEP >= list.length - 1) return tourEnd();
  TOUR_STEP += 1;
  tourShow(true, 1);
}

function tourBack() {
  if (TOUR_STEP <= 0) return;
  TOUR_STEP -= 1;
  tourShow(true, -1);
}

function tourEnd() {
  TOUR_ON = false;
  if (TOUR_RAF) { cancelAnimationFrame(TOUR_RAF); TOUR_RAF = 0; }
  clearTimeout(TOUR_STEP_T);
  TOUR_STEP_T = 0;
  window.removeEventListener("resize", tourSchedulePlace);
  window.removeEventListener("scroll", tourSchedulePlace, true);
  const shade = $("tourShade");
  if (!shade || shade.classList.contains("hidden") || shade.classList.contains("closing")) return;
  clearTimeout(TOUR_CLOSE_T);
  TOUR_CLOSE_T = 0;
  if (TOUR_CLOSE_END) {
    shade.removeEventListener("transitionend", TOUR_CLOSE_END);
    TOUR_CLOSE_END = null;
  }
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    clearTimeout(TOUR_CLOSE_T);
    TOUR_CLOSE_T = 0;
    if (TOUR_CLOSE_END) {
      shade.removeEventListener("transitionend", TOUR_CLOSE_END);
      TOUR_CLOSE_END = null;
    }
    clearTourMotion();
    shade.classList.remove("closing");
    shade.classList.add("hidden");
    const ring = $("tourRing");
    if (ring) {
      ring.classList.remove("tour-step");
      ring.style.left = "";
      ring.style.top = "";
      ring.style.width = "";
      ring.style.height = "";
    }
    const card = $("tourCard");
    if (card) {
      card.style.width = "";
      card.style.left = "";
      card.style.top = "";
    }
    const back = TOUR_RETURN_FOCUS;
    TOUR_RETURN_FOCUS = null;
    if (back && document.contains(back)) {
      try { back.focus({ preventScroll: true }); }
      catch (_) { back.focus(); }
    }
  };
  if (motionMs(1) === 0) {
    finish();
    return;
  }
  const ring = $("tourRing");
  const card = $("tourCard");
  const startRingOp = ring ? getComputedStyle(ring).opacity : "";
  const startCardOp = card ? getComputedStyle(card).opacity : "";
  const startCardTf = card ? getComputedStyle(card).transform : "";
  if (ring) {
    ring.style.animation = "none";
    ring.style.opacity = startRingOp;
  }
  if (card) {
    card.style.animation = "none";
    card.style.opacity = startCardOp;
    card.style.transform = startCardTf === "none" ? "translateY(0px)" : startCardTf;
  }
  void shade.offsetWidth;
  shade.classList.add("closing");
  if (ring) ring.style.opacity = "";
  if (card) {
    card.style.opacity = "";
    card.style.transform = "";
  }
  const endTarget = card || shade;
  TOUR_CLOSE_END = (e) => {
    if (e.target === endTarget && e.propertyName === "opacity") finish();
  };
  shade.addEventListener("transitionend", TOUR_CLOSE_END);
  TOUR_CLOSE_T = setTimeout(finish, motionMs(170));
}

function startTour() {
  const shade = $("tourShade");
  clearTimeout(TOUR_CLOSE_T);
  TOUR_CLOSE_T = 0;
  if (TOUR_CLOSE_END && shade) {
    shade.removeEventListener("transitionend", TOUR_CLOSE_END);
    TOUR_CLOSE_END = null;
  }
  clearTourMotion();
  if (!TOUR_ON) TOUR_RETURN_FOCUS = document.activeElement;
  TOUR_ACTIVE = tourApplicableSteps();
  if (!TOUR_ACTIVE.length) return;
  TOUR_ON = true;
  TOUR_STEP = 0;
  TOUR_DIR = 1;
  shade.classList.remove("hidden", "closing");
  const ring = $("tourRing");
  if (ring) ring.classList.remove("tour-step");
  window.addEventListener("resize", tourSchedulePlace, { passive: true });
  window.addEventListener("scroll", tourSchedulePlace, { passive: true, capture: true });
  tourShow(false, 1);
}

function wireWelcome() {
  const on = (id, fn) => { const b = $(id); if (b) b.onclick = fn; };
  on("faqBtn", openFaq);
  on("tourBtn", startTour);
  on("faqClose", () => closeModal($("faqModal")));
  on("faqDone", () => closeModal($("faqModal")));
  const faqModal = $("faqModal");
  if (faqModal) faqModal.onclick = (e) => { if (e.target === faqModal) closeModal(faqModal); };
  on("tourSkip", tourEnd);
  on("tourBack", tourBack);
  on("tourNext", tourNext);
  on("extOfferBtn", openExtGuide);
  on("extClose", () => closeModal($("extModal")));
  on("extDone", () => closeModal($("extModal")));
  const extModal = $("extModal");
  if (extModal) extModal.onclick = (e) => { if (e.target === extModal) closeModal(extModal); };
  const ff = $("extGetFf");
  if (ff) ff.onclick = () => openExternal(EXT_AMO);
  const cws = $("extGetChrome");
  if (cws) cws.onclick = () => openExternal(EXT_CWS);
}

// the tour declares itself a modal dialog, so it must behave like one:
// Escape closes it and Tab cycles inside the card (v0.41.x audit — focus
// used to wander into the page behind the shade)
document.addEventListener("keydown", (e) => {
  if (!TOUR_ON) return;
  if (e.key === "Escape") { e.preventDefault(); tourEnd(); return; }
  if (e.key !== "Tab") return;
  const f = $("tourCard") ? $("tourCard").querySelectorAll("button") : [];
  if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) {
    e.preventDefault(); last.focus();
  } else if (!e.shiftKey && document.activeElement === last) {
    e.preventDefault(); first.focus();
  }
}, true);

function renderWhere(dir) {
  const d = dir || "";
  $("dlDir").textContent = d;
  if (ANDROID()) {
    const gallery = GALLERY();
    $("dlWhere").textContent = gallery
      ? t("saved where you can open it — Gallery → suravidl (audio: Music → suravidl)")
      : t("saved in the app's folder — use Open or Share on a finished download");
    $("dlDir").title = gallery
      ? t("the app's own folder (not browsable): {path}", { path: d })
      : t("the app's folder (reachable by file managers on this Android): {path}", { path: d });
  } else {
    $("dlWhere").textContent = t("downloads");
  }
}

function wireCopyPath() {
  const b = $("copyDir");
  if (!b) return;
  b.onclick = async () => {
    const ok = await copyText($("dlDir").textContent || "");
    toast(ok ? t("path copied") : t("copy failed"), ok ? "ok" : "bad");
  };
}

async function initAppControls() {
  if (window.AndroidHost) {
    // inside the Android app: quit + battery settings, no minimize
    // (re-applied here too: the bridge may only appear after first paint)
    document.documentElement.dataset.host = "android";
    wireQuitButton();
    $("androidSection").classList.remove("hidden");
    $("tabDevice").classList.remove("hidden");
    if ($("quickShareField")) $("quickShareField").classList.remove("hidden");   // android-only row
    $("batteryBtn").onclick = () => window.AndroidHost.openBatterySettings();
    $("quitAppBtn").onclick = () => $("quitBtn").onclick();
    // browser cookie DBs aren't readable on Android — offer file import instead
    $("browserRow").classList.add("hidden");
    $("impersonateRow").classList.add("hidden");   // no curl_cffi on the phone
    // the phone's two routes, said in its own terms: the app browser's session,
    // or a cookies.txt exported from a desktop browser (the encrypted import)
    const authHintEl = $("authHint");
    if (authHintEl) {
      authHintEl.textContent = t("Two routes: sign in to the site in “Find a video on a page” — that session goes with the download — or import a cookies.txt exported from a desktop browser (encrypted on this device). Instagram sessions expire in hours — re-import when a download asks for a sign-in.");
    }
    const imp = $("importCookies");
    imp.classList.remove("hidden");
    imp.onclick = () => window.AndroidHost.pickCookiesFile();
    // a page yt-dlp has no extractor for still has a player: this opens our own
    // browser with a sniffer attached (Android has no extensions — the browser
    // *is* the extension). Hidden on any host that cannot do it.
    if (window.AndroidHost.openBrowser) {
      $("sniffRow").classList.remove("hidden");
      $("sniffBtn").onclick = () => {
        try { window.AndroidHost.openBrowser(($("url").value || "").trim()); } catch (_) { }
      };
    }
    initVaultSection();
    initStorageSection();
    return;
  }
  try {
    const info = await api("/app/info");
    APP_INFO = info;
    if (!info.desktop) return;
    DESKTOP = true;
    const revealField = $("revealField");
    if (revealField) revealField.classList.remove("hidden");   // desktop-only row
    if (info.can_minimize) {
      const min = $("minBtn");
      min.classList.remove("hidden");
      min.onclick = () => api("/app/minimize", { method: "POST" })
        .catch((e) => toast(t("could not minimize: {msg}", { msg: e.message }), "bad"));
    }
    if (info.can_pick_file) {
      const browse = $("browseCookies");
      browse.classList.remove("hidden");
      browse.onclick = async () => {
        try {
          const { path } = await api("/app/pick-file", { method: "POST" });
          if (path) {
            $("setCookies").value = path;
            toast(t("selected — press Save"));
          }
        } catch (e) {
          toast(t("file picker unavailable: {msg}", { msg: e.message }), "bad");
        }
      };
    }
    if (info.can_pick_folder) {
      const browse = $("browseDir");
      browse.classList.remove("hidden");
      browse.onclick = async () => {
        try {
          const { path } = await api("/app/pick-folder", { method: "POST" });
          if (path) {
            $("setDir").value = path;
            $("setDir").title = path;
            toast(t("selected — press Save"));
          }
        } catch (e) {
          toast(t("file picker unavailable: {msg}", { msg: e.message }), "bad");
        }
      };
    }
    wireQuitButton();
  } catch (_) { /* browser mode */ }
}

/** Android: the "cookies on this device" row (encrypted vault status + wipe). */
function initVaultSection() {
  const sec = $("vaultSection");
  if (!sec || !window.AndroidHost || !window.AndroidHost.cookiesStatus) return;
  sec.classList.remove("hidden");
  const show = () => {
    try { $("vaultStatus").textContent = window.AndroidHost.cookiesStatus(); }
    catch (_) { $("vaultStatus").textContent = t("status unavailable"); }
  };
  show();
  $("deleteCookiesBtn").onclick = async () => {
    // the wipe is irreversible — same ask as every other delete (v0.44.x audit)
    if (!(await askConfirm(t("Delete the stored cookies from this device?"),
                           { okText: t("Delete") }))) return;
    try { window.AndroidHost.deleteCookies(); } catch (_) { }
    $("setCookies").value = "";
    api("/settings", { method: "POST", body: JSON.stringify({ cookies_file: "" }) })
      .catch(() => { });
    toast(t("stored cookies deleted"));
    show();
  };
}

/** Android: storage row in Settings → Device — how much is downloaded, and a
 *  way to delete it, because the folder (Android/data/…) is unreachable. */
// declared at the top of the module on purpose (see ANDROID above): the
// checks that call it run before this line executes

async function initStorageSection() {
  const sec = $("storageSection");
  if (!sec) return;
  sec.classList.remove("hidden");
  const show = async () => {
    try {
      const s = await api("/files/summary");
      $("storageInfo").textContent = s.files
        ? (s.files === 1 ? t("1 file") : t("{n} files", { n: s.files }))
          + " · " + humanBytes(s.bytes)
        : t("no downloaded files");
      // the app cache (yt-dlp's player/signature data): counted apart from
      // the downloads, with its own button since v0.29.0
      const cache = typeof s.cache_bytes === "number" ? s.cache_bytes : 0;
      $("storageCache").textContent = cache
        ? t("app cache · {size}", { size: humanBytes(cache) })
        : t("app cache · empty");
    } catch (_) {
      $("storageInfo").textContent = t("size unavailable");
      $("storageCache").textContent = "";
    }
  };
  await show();
  refreshStorageInfo = show;
  // Two deletes, one flow (the 2026-09-26 ask): the app's own folder can be
  // emptied while the Gallery/Music copy — the one the user can actually
  // open — stays. That copy is removed by a separate host call, so the
  // app-copies path simply never makes it. Since v0.29.0 these only touch
  // files: the cache has its own button below.
  const clearFiles = async (keepGallery) => {
    const s = await api("/files/summary").catch(() => null);
    const known = s && typeof s.files === "number";
    // Nothing to delete: do not offer it. The row above could have read
    // "2 files · 73.2 MB" a minute ago (it is only re-read on tab open)
    // while a delete elsewhere emptied the folder — and "Delete 0 files
    // (0 B)?" against a row that says 2 is the consistency bug this fixes.
    if (known && s.files === 0) {
      toast(t("nothing to delete"));
      show();
      return;
    }
    const one = known && s.files === 1;
    const counted = known
      ? (one ? t("Delete 1 file ({size})", { size: humanBytes(s.bytes) })
             : t("Delete {n} files ({size})",
                 { n: s.files, size: humanBytes(s.bytes) }))
      : t("Delete every downloaded file");
    let msg;
    if (keepGallery) {
      msg = counted + " " + t("from the app's folder? The Gallery/Music copies stay.");
    } else if (known) {
      msg = counted +
        (GALLERY() ? " " + (one ? t("and its Gallery/Music copy")
                                : t("and their Gallery/Music copies")) : "") +
        t("? This cannot be undone.");
    } else {
      msg = counted + t("? (its size could not be read) This cannot be undone.");
    }
    const ok = await askConfirm(msg, { okText: t("Delete") });
    if (!ok) return;
    try {
      const r = await api("/files/clear", { method: "POST", body: JSON.stringify({ confirm: "delete" }) });
      if (!keepGallery && ANDROID() && window.AndroidHost.deleteMediaCopies) {
        try { window.AndroidHost.deleteMediaCopies(); } catch (_) { }
      }
      const parts = [];
      if (r.deleted > 0) {
        parts.push(r.deleted === 1 ? t("deleted 1 file")
                                   : t("deleted {n} files", { n: r.deleted }),
                   t("freed {size}", { size: humanBytes(r.freed_bytes) }));
      }
      if (keepGallery && GALLERY()) parts.push(t("Gallery/Music copies kept"));
      toast(parts.length ? parts.join(" · ") : t("nothing freed"));
      refreshJobs();
      show();
    } catch (e) {
      toast(t("could not delete: {msg}", { msg: e.message }), "bad");
    }
  };
  $("clearDownloadsBtn").onclick = () => clearFiles(false);
  $("clearAppCopiesBtn").onclick = () => clearFiles(true);
  // The distinction — and therefore this button — exists only where the host
  // actually writes gallery copies (Android 10+; the browser build has none).
  if (GALLERY()) $("clearAppCopiesBtn").classList.remove("hidden");
  // v0.29.0: the cache frees through its own endpoint, and it never touches
  // a download — the file deletes above no longer touch the cache either.
  $("clearCacheBtn").onclick = async () => {
    const s = await api("/files/summary").catch(() => null);
    const cacheBytes = s && typeof s.cache_bytes === "number" ? s.cache_bytes : 0;
    if (s && cacheBytes === 0) {
      toast(t("the app cache is already empty"));
      show();
      return;
    }
    const what = s && cacheBytes ? " (" + humanBytes(cacheBytes) + ")" : "";
    const ok = await askConfirm(
      t("Clear the app cache{what}? Player data yt-dlp simply fetches again — nothing downloaded is touched.",
        { what: what }), { okText: t("Clear") });
    if (!ok) return;
    try {
      const r = await api("/cache/clear", { method: "POST", body: JSON.stringify({ confirm: "delete" }) });
      toast(r.freed_bytes > 0
        ? t("cache cleared ({size})", { size: humanBytes(r.freed_bytes) })
        : t("cache was already empty"));
      show();
    } catch (e) {
      toast(t("could not clear the cache: {msg}", { msg: e.message }), "bad");
    }
  };
}

/* called back by the Android host after the cookies file is imported */
window.onCookiesPicked = (path) => {
  if (!path) {
    toast(t("cookies import failed"), "bad");
    return;
  }
  $("setCookies").value = path;
  saveSettings().then(() => toast(t("cookies imported"))).catch((e) =>
    toast(t("could not save: {msg}", { msg: e.message }), "bad"));
};

/* ---------- settings ---------- */
// a tab switch reloads Settings from the server (showTab); that must not wipe
// what the user typed but has not saved yet (v0.21.1 audit)
let SETTINGS_DIRTY = false;
let ARCHIVE_COUNT = 0;

/** A dot on the Settings tab while the form holds edits the engine has not
 *  been told about. The tab is a primary destination: someone who changes the
 *  template and walks away had no way to know the next download would still
 *  use the OLD values (motion review). */
function markSettingsDirty(on) {
  SETTINGS_DIRTY = on;
  const tab = document.querySelector('#tabs .tab[data-tab="settings"]');
  if (tab) tab.classList.toggle("has-dirty", on);
  const foot = document.querySelector("#panel-settings .modal-foot");
  if (foot) {
    foot.classList.toggle("is-dirty", !!on);
    foot.classList.toggle("is-clean", !on);
  }
  const yfoot = document.querySelector("#panel-ytdlp .foot-row");
  if (yfoot) {
    yfoot.classList.toggle("is-dirty", !!on);
    yfoot.classList.toggle("is-clean", !on);
  }
  const disc = $("setDiscard");
  if (disc) disc.classList.toggle("hidden", !on);
  const ydisc = $("ytdlpDiscard");
  if (ydisc) ydisc.classList.toggle("hidden", !on);
  const dmsg = on ? t("Unsaved changes · applies to new downloads") : "";
  if ($("setMsg") && (on || $("setMsg").dataset.dirtyMsg === "1")) {
    $("setMsg").textContent = dmsg;
    $("setMsg").dataset.dirtyMsg = on ? "1" : "";
  }
  if ($("ytdlpMsg") && (on || $("ytdlpMsg").dataset.dirtyMsg === "1")) {
    $("ytdlpMsg").textContent = dmsg;
    $("ytdlpMsg").dataset.dirtyMsg = on ? "1" : "";
  }
}

function syncMediaDeps() {
  const subSel = $("setSubMode");
  const subOff = subSel ? subSel.value === "off" : false;
  const subKids = $("subChildrenField");
  if (subKids) subKids.classList.toggle("is-dim", subOff);
  for (const id of ["setSubLangs", "setSubAuto", "setSubSrt"]) {
    const elNode = $(id);
    if (elNode) {
      elNode.disabled = subOff;
      elNode.classList.toggle("is-dim", subOff);
    }
  }
  const sbSel = $("setSbMode");
  const sbOff = sbSel ? sbSel.value === "off" : false;
  const sbCats = $("setSbCats");
  if (sbCats) {
    sbCats.disabled = sbOff;
    sbCats.classList.toggle("is-dim", sbOff);
  }
  const dupSel = $("setDupMode");
  const dupMode = dupSel ? dupSel.value : "disk";
  const hint = $("dupModeHint");
  if (hint) {
    hint.textContent = dupMode === "archive"
      ? t("remembered even if you move or delete the file")
      : dupMode === "off"
        ? t("downloads the video again even if it already exists")
        : t("matched by the site's own id — the earlier file must still be on disk");
  }
  const arch = $("archiveField");
  if (arch) arch.classList.toggle("hidden", dupMode !== "archive" && ARCHIVE_COUNT <= 0);
}

async function loadSettings() {
  try {
    const s = await api("/settings");
    LIVE_START_DEFAULT = !!s.live_from_start;
    SETTINGS_SNAPSHOT = s;
    CURRENT = { theme: s.theme, glass: s.glass, accent: s.accent };
    $("setDir").value = s.download_dir || "";
    $("setDir").title = s.download_dir || "";   // v0.49.3: the field ellipsises
    $("setConc").value = s.max_concurrent;
    $("setReveal").checked = !!s.open_dir_on_complete;
    $("setResume").checked = !!s.auto_resume;
    if ($("setQuickShare")) $("setQuickShare").checked = !!s.quick_share;
    $("setCookies").value = s.cookies_file || "";
    $("setCookiesBrowser").value = s.cookies_from_browser || "";
    $("setImpersonate").value = s.impersonate || "";
    $("setTemplate").value = s.filename_template || "";
    $("setNameLength").value = s.filename_length || "standard";
    $("setSubfolders").value = s.subfolders || "off";
    $("setContainer").value = s.video_container || "auto";
    $("setLiveFromStart").checked = !!s.live_from_start;
    $("setSubSrt").checked = !!s.subtitles_to_srt;
    $("setEmbMeta").checked = !!s.embed_metadata;
    $("setEmbThumb").checked = !!s.embed_thumbnail;
    $("setSubMode").value = s.subtitles_mode || "off";
    $("setSubLangs").value = s.subtitles_langs || "";
    $("setSubAuto").checked = !!s.subtitles_auto;
    $("setSbMode").value = s.sponsorblock_mode || "off";
    $("setSbCats").value = s.sponsorblock_categories || "";
    if ($("setDupMode")) {
      $("setDupMode").value = s.archive ? "archive"
        : (s.skip_duplicates === false ? "off" : "disk");
    }
    syncMediaDeps();
    $("setFragments").value = s.fragments != null ? s.fragments : 1;
    $("setRetries").value = s.retries != null ? s.retries : 10;
    $("setMaxDownloads").value = s.max_downloads != null ? s.max_downloads : 0;
    $("setRateLimit").value = s.rate_limit || "";
    $("setProxy").value = s.proxy || "";
    $("setRawEnabled").checked = !!s.raw_args_enabled;
    $("setRawArgs").value = s.raw_args || "";
    renderRawAccess(!!s.raw_args_enabled);
    // curated groups (yt-dlp tab)
    $("setVerbose").checked = !!s.verbose;
    $("setIpVersion").value = s.ip_version || "auto";
    $("setNoCheckCerts").checked = !!s.no_check_certificates;
    $("setSleepRequests").value = Number(s.sleep_requests || 0);
    $("setGeoBypass").checked = !!s.geo_bypass;
    $("setGeoCountry").value = s.geo_bypass_country || "";
    $("setExtractorArgs").value = s.extractor_args || "";
    $("setLang").value = s.language === "id" ? "id" : "en";
    renderWhere(s.download_dir);
    renderDefaultPreset();
    renderBatchPresets();
    markSwatches(CURRENT);
    markSettingsDirty(false);   // the form now mirrors the server
    renderTemplatePreview();
  } catch (e) {
    toast(t("could not load settings: {msg}", { msg: e.message }), "bad");
  }
}

/* ---------- settings sub-tabs ---------- */
function showSettingsTab(name) {
  const incoming = $("spanel-" + name);
  const cur = document.querySelector("#settingsTabs .stab.active");
  const wasOn = !!cur && cur.dataset.stab === name;
  document.querySelectorAll("#settingsTabs .stab").forEach((b) => {
    const on = b.dataset.stab === name;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
    b.tabIndex = on ? 0 : -1;   // one tab stop; arrows move (v0.44.x audit)
    // only a row that actually scrolls is worth centering — on a wrapped
    // phone row the old call nudged the page for nothing (v0.44.x audit)
    if (on && b.scrollIntoView) {
      const row = b.parentElement;
      try {
        if (row && row.scrollWidth > row.clientWidth + 4) {
          b.scrollIntoView({ inline: "center", block: "nearest" });
        }
      } catch (_) { /* older WebView */ }
    }
  });
  document.querySelectorAll(".spanel").forEach((p) =>
    p.classList.toggle("hidden", p.id !== "spanel-" + name));
  const ps = $("panel-settings");
  if (ps) ps.dataset.stab = name;   // the Save strip retires on the Device tab
  // v0.37.1: the swap dresses itself — the sub-tabs were the only navigation
  // in the app with no transition at all (2026-09-30); a re-tap doesn't re-run
  if (incoming && !wasOn) markArrival(incoming, "spanel-in");
}
/* The sub-tabs follow the same APG pattern as the main deck (v0.44.x audit:
   they carried aria-selected only — one tab stop and arrow moves were
   missing, while the main tabs' comment claimed they already had them). */
function syncStabTabs() {
  const cur = document.querySelector("#settingsTabs .stab.active");
  const name = cur ? cur.dataset.stab : "general";
  document.querySelectorAll("#settingsTabs .stab").forEach((b) => {
    b.tabIndex = b.dataset.stab === name ? 0 : -1;
  });
  const ps = $("panel-settings");
  if (ps) ps.dataset.stab = name;
}
document.querySelectorAll("#settingsTabs .stab").forEach((b) => {
  b.onclick = () => {
    if ($("settingsSearch") && $("settingsSearch").value.trim()) {
      $("settingsSearch").value = "";
      filterSettings();
    }
    showSettingsTab(b.dataset.stab);
  };
  b.addEventListener("keydown", (e) => {
    const tabs = [...document.querySelectorAll("#settingsTabs .stab")]
      .filter((t) => !t.classList.contains("hidden"));
    const i = tabs.indexOf(b);
    let t = null;
    if (e.key === "ArrowRight") t = tabs[(i + 1) % tabs.length];
    if (e.key === "ArrowLeft") t = tabs[(i - 1 + tabs.length) % tabs.length];
    if (e.key === "Home") t = tabs[0];
    if (e.key === "End") t = tabs[tabs.length - 1];
    if (!t) return;
    e.preventDefault();
    showSettingsTab(t.dataset.stab);
    t.focus();
  });
});
syncStabTabs();

/* ---------- the shell: four tabs, hash-routed ---------- */
const TABS = ("download queue settings ytdlp").split(" ");

/* The arrival is a one-shot. It used to be a class that stayed on the panel
   for ever, and the queue rebuilds its chips and action buttons on every 1.2 s
   poll — so each new button started `contentIn` again from opacity 0 and the
   controls blinked for as long as you stayed on the tab (2026-11-01 report:
   "the button is blinking after switching tabs"). The class now lives only for
   the length of the arrival: whichever ends first, the last child's animation
   or a timer, takes it off — and a seq guard keeps a stale timer or a late
   animationend from stripping a newer arrival. */
function markArrival(panel, cls) {
  const seq = (panel._arrivalSeq = (panel._arrivalSeq || 0) + 1);
  panel.classList.remove(cls);
  void panel.offsetWidth;            // restart on a rapid re-switch
  panel.classList.add(cls);
  clearTimeout(panel._arrivalT);
  const done = () => { if (panel._arrivalSeq === seq) panel.classList.remove(cls); };
  panel.addEventListener("animationend", done, { once: true });
  // motionMs: under reduced motion the CSS duration is .001s, so the timer is
  // 0 — the class must not sit on the panel for a quarter of a second either
  panel._arrivalT = setTimeout(done, motionMs(180));
}

function showTab(name, opts) {
  const target = TABS.includes(name) ? name : "download";
  const current = document.body.dataset.tab;
  // the active tab on the body, so CSS can react to it (the mobile toast lane
  // needs to clear the Settings tab's pinned Save bar — theme review)
  document.body.dataset.tab = target;
  const panels = TABS.map((tab) => $("panel-" + tab)).filter(Boolean);
  const incoming = $("panel-" + target);
  // v0.37.1: the swap is immediate. It used to wait out the old screen's exit
  // fade and then wash the new one in over .4s — on a phone the next tab only
  // STARTED arriving after the previous one had finished leaving (2026-09-30
  // report). The arrival fade dresses the switch; it never delays it. Never on
  // first paint, and never when the target is already visible: the per-tab
  // refreshes at the end of this function call back into here and must not
  // restart the fade.
  const switching = !!(incoming && current && current !== target &&
    !panels.filter((p) => !p.classList.contains("hidden")).includes(incoming));
  panels.forEach((p) => p.classList.toggle("hidden", p !== incoming));
  if (switching) markArrival(incoming, "tab-in");
  TABS.forEach((tab) => {
    document.querySelectorAll(`#tabs .tab[data-tab="${tab}"]`).forEach((b) => {
      b.classList.toggle("active", tab === target);
      b.setAttribute("aria-selected", tab === target ? "true" : "false");
    });
  });
  if (location.hash.slice(1) !== target) {
    history.replaceState(null, "", "#" + target);
  }
  if (target === "settings" && !SETTINGS_DIRTY) loadSettings();
  if (target === "settings" && typeof refreshFfmpeg === "function") refreshFfmpeg();
  // the storage row counts what is on disk — downloads land and deletes happen
  // while other tabs are up, so re-read it whenever Settings comes into view
  if (target === "settings" && refreshStorageInfo) refreshStorageInfo();
  if (target === "ytdlp") loadOptions(false);
  if (target === "queue") refreshJobs();
  if (!(opts && opts.keepScroll)) scrollTo({ top: 0, behavior: "instant" });
  syncTabA11y();
  syncToastLane();
}

/* The main deck's tabs follow the same APG pattern the Settings tabs already
   use (v0.40.10 audit): one tab stop, arrows move between tabs, aria-selected
   and tabindex follow the active panel. */
function syncTabA11y() {
  const active = document.body.dataset.tab || "download";
  document.querySelectorAll("#tabs .tab").forEach((b) => {
    const on = b.dataset.tab === active;
    b.setAttribute("aria-selected", on ? "true" : "false");
    b.tabIndex = on ? 0 : -1;
  });
}
document.querySelectorAll("#tabs .tab").forEach((b) => {
  b.onclick = () => showTab(b.dataset.tab);
  b.addEventListener("keydown", (e) => {
    const tabs = [...document.querySelectorAll("#tabs .tab")];
    const i = tabs.indexOf(b);
    let t = null;
    if (e.key === "ArrowRight") t = tabs[(i + 1) % tabs.length];
    if (e.key === "ArrowLeft") t = tabs[(i - 1 + tabs.length) % tabs.length];
    if (e.key === "Home") t = tabs[0];
    if (e.key === "End") t = tabs[tabs.length - 1];
    if (!t) return;
    e.preventDefault();
    t.focus();
    showTab(t.dataset.tab);
  });
});
syncTabA11y();

/* The forecourt rule: an empty URL box means START is not a live control
   (v0.40.10 audit — a scold toast was doing a disabled state's job).
   v0.49.9 "the formality" reverses the rest of it: start-without-probe was a
   feature until the owner pressed it on a link the engine refused. A URL says
   nothing about whether it can be downloaded, so the start controls stay off
   until a probe has read THIS link — paste → Probe → Download now. */
function syncStartState() {
  const url = $("url").value.trim();
  const empty = !url;
  // v0.49.6: a probe that REFUSED this link turns the start controls off —
  // the app knows there is no extractor, so "Download now" must not promise a
  // download it would only fail. Editing the box brings them back.
  const refused = !empty && PROBE_FAILED_URL === url;
  const unread = !empty && !refused && PROBE_OK_URL !== url;
  let plBlocked = false;
  if (typeof playlistMode === "function" && playlistMode()) {
    const text = typeof playlistFieldText === "function" ? playlistFieldText() : "";
    const want = text && typeof parseItemRange === "function" ? parseItemRange(text) : null;
    plBlocked = !!(text && want === null) || !!(PLAYLIST_NONE && !text);
  }
  const dead = empty || refused || unread;
  $("bestBtn").disabled = dead;
  if (plBlocked) $("bestBtn").disabled = true;
  if ($("quickBtn")) $("quickBtn").disabled = empty || refused;
  const refusedWhy = window.AndroidHost
    ? t("this link cannot be read here — open it in the browser, press play, then Scan")
    : t("this link cannot be read here — open it in the browser, then hand the stream over with the extension");
  const why = refused
    ? refusedWhy
    : unread
      ? t("Probe first — the app has to read the link before it can download it")
      : "";
  for (const id of ["quickBtn", "bestBtn"]) {
    const b = $(id);
    if (!b) continue;
    const msg = id === "quickBtn" ? (refused ? refusedWhy : "") : why;
    if (msg) {
      if (!b.dataset.ownTitle) b.dataset.ownTitle = b.getAttribute("title") || "";
      b.title = msg;
    } else if (b.dataset.ownTitle !== undefined) {
      const own = b.dataset.ownTitle;
      if (own) b.title = own; else b.removeAttribute("title");
      delete b.dataset.ownTitle;
    }
  }
}
$("url").addEventListener("input", () => {
  PROBE_FAILED_URL = "";       // a new link is an unknown link
  PROBE_OK_URL = "";           // …and an unread one
  syncStartState();
  syncUrlActions();
});
syncStartState();
// moved off initFolderSheet (v0.44.x audit): a download-deck control must not
// ride an Android folder-sheet initializer
$("noSound").addEventListener("change", refreshSoundLabels);

/* ---------- yt-dlp tab: curated groups + option browser ---------- */
let OPTIONS = null;

async function loadOptions(force) {
  if (OPTIONS && !force) { renderOptions($("optionsSearch").value); return; }
  $("optionsList").textContent = t("loading…");
  try {
    const r = await api("/options");
    OPTIONS = r.options || [];
    $("optionsCount").textContent = t("{n} options", { n: r.count });
  } catch (e) {
    $("optionsList").textContent = t("could not load options: {msg}", { msg: e.message });
    return;
  }
  renderOptions($("optionsSearch").value);
}

async function openOptionsBrowser() {
  showTab("ytdlp");
  await loadOptions(false);
  $("optionsSearch").focus();
}

/* yt-dlp's longest help runs to ~970 characters — fourteen lines in a row
   that is otherwise two. The cut happens in the string, not in CSS: a
   -webkit-line-clamp clipped the text with no ellipsis at all (measured), so
   the row just stopped mid-sentence and said nothing about it. */
const HELP_MAX = 300;
function trimHelp(text) {
  const s = text || "";
  if (s.length <= HELP_MAX) return s;
  const cut = s.slice(0, HELP_MAX);
  const space = cut.lastIndexOf(" ");
  return (space > 200 ? cut.slice(0, space) : cut).trimEnd() + " …";
}

function renderOptions(query) {
  const q = (query || "").trim().toLowerCase();
  const list = (OPTIONS || []).filter((o) =>
    !q || o.name.toLowerCase().includes(q) || o.group.toLowerCase().includes(q) ||
    o.help.toLowerCase().includes(q));
  const box = $("optionsList");
  box.innerHTML = "";
  // v0.49.7 "the index": grouped by category, because repeating the category
  // under all 322 flags cost a line per row and read as noise. General leads,
  // then A→Z; inside a group the flags stay alphabetical.
  const lead = (g) => (/^general/i.test(g) ? "" : g.toLowerCase());
  const sorted = list.slice().sort((a, b) =>
    lead(a.group).localeCompare(lead(b.group)) || a.name.localeCompare(b.name));
  let group = null;
  for (const o of sorted.slice(0, 400)) {
    if (o.group !== group) {
      group = o.group;
      box.append(el("div", "optgroup", group));
    }
    const row = el("div", "optrow");
    const flag = el("div", "flag");
    flag.append(el("span", "flagname", o.name));
    if (o.takes_value) flag.append(el("span", "metavar", o.metavar || "VALUE"));
    const plus = el("span", "plus");
    plus.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-plus"/></svg>';
    const help = el("div", "ohelp", trimHelp(o.help));
    if (o.help) help.title = o.help;      // the clamp keeps the rest here
    row.append(flag, help, plus);
    const add = () => {
      const ta = $("setRawArgs");
      ta.value = (ta.value.trim() + " " +
        (o.takes_value ? `${o.name} ${o.metavar || "VALUE"}` : o.name)).trim();
      $("setRawEnabled").checked = true;
      renderRawAccess(true);
      toast(t("added {name} — save to keep it", { name: o.name }));
    };
    row.onclick = add;
    makeOptionRowReachable(row, add);
    box.append(row);
  }
  if (!list.length) box.append(el("div", "optempty", t("nothing matches that search")));
  $("optionsCount").textContent = q
    ? (list.length === 1 ? t("1 match") : t("{n} matches", { n: list.length }))
    : t("{n} options", { n: (OPTIONS || []).length });
}

/** Raw arguments only matter once enabled in Settings → Advanced. */
function renderRawAccess(enabled) {
  $("rawEditor").classList.toggle("hidden", !enabled);
  $("rawOffHint").classList.toggle("hidden", !!enabled);
  $("ovRawRow").classList.toggle("hidden", !enabled);
}

/* --- presets: named bundles the user saves and reuses --------------------- */

let PRESETS = [];          // [{name, patch, builtin, description}]

let PRESETS_ERROR = null;   // set when /presets could not be read: a server
                            // failure must not look like "you have no presets"
async function loadPresets() {
  try {
    const data = await api("/presets");
    PRESETS = data.presets || [];
    OV.defaults = data.defaults || {};
    OV.perJobKeys = data.per_job_keys || [];
    OV.qualities = data.qualities || [];
    PRESETS_ERROR = null;
  } catch (e) {
    PRESETS = [];
    PRESETS_ERROR = (e && e.message) || "no answer";
  }
  renderOvPresets();
  renderBatchPresets();
  renderPresetList();
  renderOvPresetInfo();
  renderOvPresetActions();
}

/** The default-preset select (Settings → Presets): the permanent answer to
 *  "I always want this". It rides every NEW download; anything the download
 *  itself says — its own preset, a quality pick, per-download fields — still
 *  wins, the engine layers it that way (v0.36.0). */
function renderDefaultPreset() {
  const sel = $("defaultPreset");
  if (!sel) return;
  const stored = (SETTINGS_SNAPSHOT && SETTINGS_SNAPSHOT.default_preset) || "";
  const keep = sel.value || stored;
  sel.innerHTML = "";
  const none = el("option", "", t("none — use my settings"));
  none.value = "";
  sel.append(none);
  const groups = [[true, t("built-in")], [false, t("saved")]];
  for (const [builtin, label] of groups) {
    const items = (PRESETS || []).filter((p) => !!p.builtin === builtin);
    if (!items.length) continue;
    const group = document.createElement("optgroup");
    group.label = label;
    for (const p of items) {
      const o = el("option", "", p.name +
        (p.description ? " — " + p.description : ""));
      o.value = p.name;
      group.append(o);
    }
    sel.append(group);
  }
  if (keep && !Array.from(sel.options).some((o) => o.value === keep)) {
    // the setting outlived its preset (deleted later) — say so instead of
    // silently falling back to none
    const gone = el("option", "", t("“{name}” (no longer exists)", { name: keep }));
    gone.value = keep;
    sel.append(gone);
  }
  sel.value = keep;
  sel.onchange = async () => {
    const name = sel.value;
    try {
      const s = await api("/settings", {
        method: "POST", body: JSON.stringify({ default_preset: name }) });
      if (SETTINGS_SNAPSHOT) SETTINGS_SNAPSHOT.default_preset = s.default_preset;
      renderBatchPresets();
      toast(name
        ? t("default preset: “{name}” rides every new download", { name: name })
        : t("default preset cleared — downloads use just your settings"));
    } catch (e) {
      toast(t("could not save: {msg}", { msg: e.message }), "bad");
      sel.value = stored;       // the control goes back to what is stored
    }
  };
}

function renderPresetList() {
  renderDefaultPreset();        // the select keeps step with the list — save,
                                // delete and load all land here (v0.36.0)
  const box = $("presetList");
  if (!box) return;
  box.innerHTML = "";
  if (!PRESETS.length) {
    if (PRESETS_ERROR) {
      box.append(el("div", "empty",
        t("could not load presets ({err}) —", { err: PRESETS_ERROR })));
      const again = el("button", "btn sm ghost-sm", t("retry"));
      again.onclick = () => loadPresets();
      box.append(again);
      box.append(el("div", "muted",
        t("your saved presets are not gone, they just could not be read")));
    } else {
      box.append(el("div", "empty", t("No presets yet — save one from your settings above, or from the download panel.")));
    }
    return;
  }
  for (const p of PRESETS) {
    const row = el("div", "optrow");
    const left = el("div", "col");
    left.append(el("span", "optname",
                   p.name + (p.builtin ? " " + t("(built-in)") : "")));
    const keys = Object.keys(p.patch || {});
    left.append(el("span", "optsum small muted",
      (p.description || keys.map((k) => `${k}=${p.patch[k]}`).join(" · ")).slice(0, 140)));
    row.append(left);
    if (!p.builtin) {
      const del = el("button", "ghost-sm del", t("Delete"));
      del.setAttribute("aria-label",
        t("Delete preset “{name}”", { name: p.name }));
      del.prepend(ico("trash"));
      del.onclick = async () => {
        if (!(await askConfirm(
          t("Delete the preset “{name}”? Downloads already started keep their options.",
            { name: p.name }), { okText: t("Delete") }))) return;
        try {
          await api(`/presets/${encodeURIComponent(p.name)}`, { method: "DELETE" });
          toast(t("preset deleted"));
          loadPresets();
        } catch (e) {
          toast(t("could not delete: {msg}", { msg: e.message }), "bad");
        }
      };
      row.append(del);
    }
    box.append(row);
  }
}

/** The patch "save my current settings" should store: what differs from the
 *  defaults, limited to the keys a single download may override. It reads
 *  the live form, not the disk (v0.44.x audit: fresh edits were missed). */
function presetPatchFromSettings() {
  const patch = {};
  const keys = OV.perJobKeys || [];
  const defaults = OV.defaults || {};
  const form = settingsFormPayload();
  for (const k of keys) {
    const v = form[k];
    if (v === undefined || v === null) continue;
    const d = defaults[k];
    const isDefault = Array.isArray(v) || typeof v === "object"
      ? JSON.stringify(v) === JSON.stringify(d)
      : v === d;
    if (!isDefault && v !== "") patch[k] = v;
  }
  return patch;
}

async function saveCurrentAsPreset() {
  const name = $("presetName").value.trim();
  const msg = $("presetMsg");
  const patch = presetPatchFromSettings();
  if (!Object.keys(patch).length) {
    msg.textContent = OV.perJobKeys
      ? t("Nothing to save yet — change a download option first (Settings → Media / Network).")
      : t("presets could not be loaded, so there is nothing to diff against — retry from Settings → Presets.");
    msg.className = OV.perJobKeys ? "msg warn" : "msg bad";
    return;
  }
  if (!name) {
    // the server refuses this too — say it here, without the round trip
    msg.textContent = t("a preset needs a name");
    msg.className = "msg warn";
    return;
  }
  try {
    await api("/presets", { method: "POST", body: JSON.stringify({ name, patch }) });
    msg.textContent = t("saved “{name}” with {n} option(s): {keys}",
      { name: name, n: Object.keys(patch).length,
        keys: Object.keys(patch).join(", ") });
    msg.className = "msg ok";
    $("presetName").value = "";
    loadPresets();
  } catch (e) {
    msg.textContent = t("could not save: {msg}", { msg: e.message });
    msg.className = "msg bad";
  }
}

$("optionsBtn").onclick = openOptionsBrowser;

// The support block (unreleased): versions and the last failures, in a shape
// a person can paste into a message. The engine already strips URLs, cookies
// and paths — this only formats, and shows the same text it copies so nobody
// has to trust a clipboard.
function diagText(d) {
  const jobs = d.jobs || {};
  const counts = Object.entries(jobs.counts || {})
    .map(([k, v]) => k + " " + v).join(", ");
  // the ffmpeg summary is an object (path, version, encoders), not a string,
  // and its version line carries a copyright notice that belongs in a log
  const ffRaw = typeof d.ffmpeg === "string"
    ? d.ffmpeg : (d.ffmpeg && d.ffmpeg.version) || "unknown";
  const ff = String(ffRaw).split(" Copyright")[0].trim();
  const rows = [
    "suravidl " + d.engine + " (api " + d.api + ")",
    "extension " + (d.extension || "not reported") +
      " (min " + d.min_extension + ")",
    "yt-dlp " + d["yt-dlp"] + " · " + ff,
    "python " + d.python + " · " + d.platform,
    "jobs " + (counts || "none"),
  ];
  (jobs.recent || []).forEach((j) => {
    let line = "- " + (j.status || "?") + "  " + (j.title || "");
    if (j.error) line += " · " + j.error;
    rows.push(line);
  });
  return rows.join("\n");
}

async function copyDiagnostics() {
  const d = await api("/diagnostics");
  const text = diagText(d);
  const ok = await copyText(text);
  return { ok, text };
}

if ($("copyDiag")) {
  $("copyDiag").onclick = async () => {
    $("diagMsg").textContent = "";
    try {
      const { ok, text } = await copyDiagnostics();
      $("diagOut").textContent = text;
      $("diagOut").classList.remove("hidden");
      $("diagMsg").textContent = ok
        ? t("Copied")
        : t("copy failed — select the text below");
    } catch (e) {
      $("diagMsg").textContent = String(e);
    }
  };
}

$("optionsSearch").oninput = (e) => renderOptions(e.target.value);

/** Escape is the keyboard way out of Settings (the tab bar is the visible one). */
function closeSettings() {
  showTab("download");
}

/** Android system Back/gesture hook (UX-17): closes the tour or top open
 *  dialog, else returns to the Download tab, else lets Android exit. */
window.suravidlBack = () => {
  if (TOUR_ON) {
    tourEnd();
    return "handled";
  }
  const openAll = [...document.querySelectorAll(".overlay:not(.hidden):not(.closing)")];
  const top = topOverlay(openAll);
  if (top) {
    if (top === $("confirmModal")) {
      const no = $("confirmNo");
      if (no && typeof no.click === "function") no.click();
      else closeModal(top);
    } else if (top === $("whatsNewModal") && wnVersion) {
      dismissWhatsNew(wnVersion);
    } else if (top === $("playModal")) {
      closePlayer();
    } else {
      closeModal(top);
    }
    return "handled";
  }
  if (document.body && document.body.dataset && document.body.dataset.tab
      && document.body.dataset.tab !== "download") {
    showTab("download");
    return "handled";
  }
  return "unhandled";
};

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const openAll = [...document.querySelectorAll(".overlay:not(.hidden)")];
  const top = topOverlay(openAll);
  if (top && top.classList.contains("closing")) return;
  if (top === $("confirmModal")) return;
  if (top === $("whatsNewModal") && wnVersion) { dismissWhatsNew(wnVersion); return; }
  if (top === $("playModal")) { closePlayer(); return; }
  if (!$("confirmModal").classList.contains("hidden")) {
    return;   // the confirm dialog handles its own Escape
  }
  // any other dialog answers Escape here, generically: #diagModal used to be
  // missing from the per-modal list, so Escape opened from Settings closed
  // Settings and left the dialog trapped on screen (v0.47.31 audit)
  const openCards = [...document.querySelectorAll(".overlay:not(.hidden)")]
    // the what's-new card records that it was seen when it leaves; the
    // generic close would hide it without that and it would be back on the
    // next load, so it keeps its own branch below
    .filter((m) => !m.classList.contains("closing") && m !== $("confirmModal") && m !== $("whatsNewModal"));
  if (openCards.length) {
    closeModal(openCards[openCards.length - 1]);
    return;
  }
  // the player and the folder sheet close themselves on Escape; without
  // these the same press ALSO ran closeSettings() below and yanked a
  // Settings user straight to the Download tab (v0.40.10 audit)
  if (!$("playModal").classList.contains("hidden")) return;
  if (!$("folderModal").classList.contains("hidden")) return;
  // a running tour: Escape leaves it (v0.39.4)
  if (TOUR_ON) { tourEnd(); return; }
  // the FAQ card answers on Escape like every dialog (v0.39.4)
  if (!$("faqModal").classList.contains("hidden")) { closeModal($("faqModal")); return; }
  // the extension guide answers on Escape like every dialog (v0.46.16)
  if (!$("extModal").classList.contains("hidden")) { closeModal($("extModal")); return; }
  // the what's-new card: a real dialog, so Escape is its way out (v0.38.3)
  if (wnVersion) { dismissWhatsNew(wnVersion); return; }
  // only when Settings is really open: this used to close it from any tab and
  // yank the user back to Download (v0.21.1 audit)
  const panel = $("panel-settings");
  if (panel && !panel.classList.contains("hidden")) closeSettings();
});

// the hash is a real address (reload lands on the same tab); when something
// else changes it — a link, a host gesture — follow it instead of disagreeing
window.addEventListener("hashchange", () => {
  const name = location.hash.slice(1);
  if (TABS.includes(name)) showTab(name);
});

document.querySelectorAll("#themeSwatches .swatch").forEach((b) => {
  b.onclick = () => setAppearance({ theme: b.dataset.theme },
    t("Theme: {name}", { name: b.querySelector(".sw-label").textContent }));
});
document.querySelectorAll("#glassSwatches .swatch").forEach((b) => {
  b.onclick = () => setAppearance({ glass: b.dataset.glass },
    t("Glass: {name}", { name: b.querySelector(".sw-label").textContent }));
});
document.querySelectorAll("#schemeSwatches .swatch").forEach((b) => {
  b.onclick = () => setAppearance({ accent: b.dataset.accent },
    t("Scheme: {name}", { name: b.querySelector(".sw-label").textContent }));
});
const langSel = $("setLang");
if (langSel) langSel.onchange = () => setLanguage(langSel.value);
/* ---------- the template's own manual (v0.49.16) ---------- */
// the field said "must contain %(ext)s" and left the rest to a search engine.
// The grammar is yt-dlp's: anything it knows about the video can be used.
const TPL_HELP = [
  ["%(title)s", "the video's title"],
  ["%(uploader)s", "who posted it"],
  ["%(channel)s", "the channel, when the site names one"],
  ["%(id)s", "the site's own id (or a short hash for direct links) — what keeps two videos with the same title apart"],
  ["%(ext)s", "the file extension (required)"],
  ["%(upload_date)s", "the date it was posted, as YYYYMMDD"],
  ["%(resolution)s", "the picture size, like 1920x1080"],
  ["%(duration)s", "the length in seconds"],
  ["%(playlist_index)s", "its place in a playlist"],
  ["%(playlist_title)s", "the playlist it came from"],
];
const TPL_SHAPES = [
  ["%(title).100B", "cut the title to 100 bytes"],
  ["%(title).40s", "cut it to 40 characters"],
  ["channel/%(title)s.%(ext)s", "a folder inside the download folder, created if missing"],
];

function tplHelpList(rows) {
  const list = el("dl", "hplist");
  for (const [code, what] of rows) {
    const row = el("div", "hprow");
    row.append(el("dt", "", t(code)), el("dd", "", t(what)));
    list.append(row);
  }
  return list;
}

function fillTemplateHelp() {
  const box = $("tplHelpBox");
  if (!box || box.childElementCount) return;      // built once per language
  box.append(
    el("p", "hp-title", t("The name is built from what the site says about the video. These are the fields worth knowing.")),
    tplHelpList(TPL_HELP),
    el("p", "hp-sub", t("Shaping a field")),
    tplHelpList(TPL_SHAPES),
    el("p", "hp-note", t("Without %(id)s, a collision with a different video gets the id slipped in before the extension, so nothing is overwritten.")),
  );
}

/* ---------- the network tab's own manual ---------- */
// the four controls that change how downloads talk to the network; each
// had a one-line hint or only a placeholder, and no place that said what
// the numbers actually trade off.
const NET_HELP = [
  ["Parallel fragments", "Splits one video into pieces and fetches several at once. Faster on large HLS/DASH streams; on a slow or strict site, 1 is safest."],
  ["Retries", "How many times a failed request is tried again before the download gives up. Helps on a flaky connection; an expired link still needs a fresh page."],
  ["Speed limit", "A ceiling in bytes per second — 500K or 2M — so downloads leave room for browsing and calls. Blank means no limit."],
  ["Proxy", "Routes downloads through an HTTP or SOCKS5 proxy, written like socks5://127.0.0.1:1080. Blank connects directly."],
];

function fillNetworkHelp() {
  const box = $("netHelpBox");
  if (!box || box.childElementCount) return;      // built once per language
  box.append(
    el("p", "hp-title", t("The four dials behind how downloads use the network.")),
    tplHelpList(NET_HELP),
    el("p", "hp-note", t("Saved changes apply to downloads that start after you press Save.")),
  );
}

function wireHelp(btnId, boxId, fill) {
  const btn = $(btnId);
  const box = $(boxId);
  if (!btn || !box) return;
  btn.onclick = () => {
    fill();
    const open = box.classList.toggle("hidden") === false;
    btn.setAttribute("aria-expanded", open ? "true" : "false");
  };
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || box.classList.contains("hidden")) return;
    box.classList.add("hidden");
    btn.setAttribute("aria-expanded", "false");
    btn.focus();
  });
}
wireHelp("tplHelp", "tplHelpBox", fillTemplateHelp);
wireHelp("netHelp", "netHelpBox", fillNetworkHelp);
wireMotionNote();

/* ---------- live filename preview ---------- */
const TPL_DEFAULT = "%(title).100B [%(id)s].%(ext)s";
const TPL_LIMITS = { short: 60, standard: 100, long: 180, none: 0 };
const TPL_SAMPLE = {
  title: "How to make crusty sourdough bread at home — full step by step beginner guide with fermentation schedule and baking tips", // 122 UTF-8 bytes
  uploader: "Baker Studio",
  channel: "Baker Studio",
  id: "dQw4w9WgXcQ",
  ext: "mp4",
  upload_date: "20261220",
  resolution: "1920x1080",
  duration: "754",
  playlist_index: "01",
  playlist_title: "Baking Basics",
  webpage_url_domain: "youtube.com",
};

function cutUtf8Bytes(str, limit) {
  const s = String(str == null ? "" : str);
  if (!limit || limit <= 0) return s;
  let used = 0;
  let out = "";
  for (const ch of Array.from(s)) {
    const cp = ch.codePointAt(0);
    const size = cp <= 0x7f ? 1 : cp <= 0x7ff ? 2 : cp <= 0xffff ? 3 : 4;
    if (used + size > limit) break;
    out += ch;
    used += size;
  }
  return out.replace(/[ .]+$/g, "");
}

function previewFilename(template, lengthKey = "standard", subfolders = "off", container = "auto") {
  const bad = (noteKey) => ({
    ok: false, state: "bad", preview: "", unknown: [], hasId: false,
    noteKey, noteVars: null,
  });
  const raw = String(template == null ? "" : template).trim();
  if (!raw) return bad("Cannot be empty — Save will reject a blank template.");
  if (raw.length > 200) return bad("Template is too long (max 200 characters).");
  if (raw.includes("\\") || raw.includes("\0")) return bad("Use '/' for folders, not '\\'.");
  if (raw.startsWith("/")) return bad("Must be a relative path — remove the leading '/'.");
  for (const segment of raw.split("/")) {
    if (segment === "" || segment === "." || segment === "..") {
      return bad("Folder segments cannot be empty, '..', or a drive letter.");
    }
    if (segment.length >= 2 && segment[1] === ":" && /^[A-Za-z]$/.test(segment[0])) {
      return bad("Folder segments cannot be empty, '..', or a drive letter.");
    }
  }
  if (!raw.includes("%(ext)s")) return bad("Must contain %(ext)s for the file extension.");

  const limit = Object.prototype.hasOwnProperty.call(TPL_LIMITS, lengthKey)
    ? TPL_LIMITS[lengthKey] : TPL_LIMITS.standard;
  const sample = Object.assign({}, TPL_SAMPLE, {
    title: cutUtf8Bytes(TPL_SAMPLE.title, limit),
  });
  if (container && container !== "auto") sample.ext = String(container);

  let effective = raw;
  if (raw === TPL_DEFAULT) {
    effective = (limit ? `%(title).${limit}B` : "%(title)s") + " [%(id)s].%(ext)s";
  }
  if (subfolders === "site") effective = "%(webpage_url_domain)s/" + effective;
  else if (subfolders === "playlist") effective = "%(playlist_title&{}/|)s" + effective;

  const tokenRe = /%%|%\(([a-zA-Z0-9_]+)(?:&([^|)]*)\|([^)]*))?\)(?:\.(\d+)([Bs])|[-+ #0]*\d*([a-zA-Z]))/g;
  const unknown = [];
  let hasId = false;
  raw.replace(tokenRe, (m, name) => {
    if (name === "id") hasId = true;
    return m;
  });

  const preview = effective.replace(tokenRe, (m, name, trueFmt, falseFmt, width, unit) => {
    if (m === "%%") return "%";
    if (!Object.prototype.hasOwnProperty.call(sample, name)) {
      if (!unknown.includes(name)) unknown.push(name);
      return m;
    }
    let val = String(sample[name]);
    if (trueFmt !== undefined) {
      return val ? trueFmt.replace(/\{\}/g, val) : (falseFmt || "");
    }
    if (width !== undefined) {
      const n = Number(width);
      if (unit === "B") val = cutUtf8Bytes(val, n);
      else if (unit === "s") val = Array.from(val).slice(0, n).join("");
    }
    return val;
  });

  if (unknown.length > 0) {
    return {
      ok: true, state: "warn", preview, unknown, hasId,
      noteKey: "Not in the sample: {fields} — filled only when the site provides it.",
      noteVars: { fields: unknown.map((k) => `%(${k})s`).join(", ") },
    };
  }
  if (!hasId) {
    return {
      ok: true, state: "ok", preview, unknown, hasId,
      noteKey: "If two videos share this name, the id is added before the extension.",
      noteVars: null,
    };
  }
  return { ok: true, state: "ok", preview, unknown, hasId, noteKey: "", noteVars: null };
}

function renderTemplatePreview() {
  const box = $("tplPreview");
  const out = $("tplPreviewOut");
  const note = $("tplPreviewNote");
  const tpl = $("setTemplate");
  if (!box || !out || !note || !tpl) return;
  const lenSel = $("setNameLength");
  const subSel = $("setSubfolders");
  const conSel = $("setContainer");
  const res = previewFilename(
    tpl.value,
    lenSel ? lenSel.value : "standard",
    subSel ? subSel.value : "off",
    conSel ? conSel.value : "auto"
  );
  box.classList.toggle("is-bad", res.state === "bad");
  box.classList.toggle("is-warn", res.state === "warn");
  out.textContent = res.preview;
  out.classList.toggle("hidden", !res.preview);
  if (res.noteKey) {
    note.textContent = res.noteVars ? t(res.noteKey, res.noteVars) : t(res.noteKey);
    note.classList.remove("hidden");
  } else {
    note.textContent = "";
    note.classList.add("hidden");
  }
}

{
  const tpl = $("setTemplate");
  if (tpl) tpl.addEventListener("input", renderTemplatePreview);
  for (const id of ["setNameLength", "setSubfolders", "setContainer"]) {
    const ctrl = $(id);
    if (ctrl) ctrl.addEventListener("change", renderTemplatePreview);
  }
}

/** The settings form as an API payload — ONE builder, two readers: Save
 *  posts it, and the preset diff reads it, so "the current settings" means
 *  the form in front of the user, not the last disk write (v0.44.x audit:
 *  a preset saved after fresh edits recorded the stale snapshot). */
function settingsFormPayload() {
  return {
      download_dir: $("setDir").value.trim(),
      max_concurrent: Number($("setConc").value),
      open_dir_on_complete: $("setReveal").checked,
      auto_resume: $("setResume").checked,
      quick_share: !!($("setQuickShare") && $("setQuickShare").checked),
      cookies_file: $("setCookies").value.trim(),
      cookies_from_browser: $("setCookiesBrowser").value,
      impersonate: $("setImpersonate").value,
      filename_template: $("setTemplate").value.trim(),
      filename_length: $("setNameLength").value,
      subfolders: $("setSubfolders").value,
      video_container: $("setContainer").value,
      live_from_start: $("setLiveFromStart").checked,
      embed_metadata: $("setEmbMeta").checked,
      embed_thumbnail: $("setEmbThumb").checked,
      subtitles_mode: $("setSubMode").value,
      subtitles_langs: $("setSubLangs").value.trim(),
      subtitles_auto: $("setSubAuto").checked,
      subtitles_to_srt: $("setSubSrt").checked,
      sponsorblock_mode: $("setSbMode").value,
      sponsorblock_categories: $("setSbCats").value.trim(),
      skip_duplicates: $("setDupMode") ? $("setDupMode").value !== "off" : true,
      archive: $("setDupMode") ? $("setDupMode").value === "archive" : false,
      fragments: Number($("setFragments").value),
      retries: Number($("setRetries").value),
      max_downloads: Number($("setMaxDownloads").value),
      rate_limit: $("setRateLimit").value.trim(),
      proxy: $("setProxy").value.trim(),
      raw_args_enabled: $("setRawEnabled").checked,
      raw_args: $("setRawArgs").value.trim(),
      // curated groups (yt-dlp tab)
      verbose: $("setVerbose").checked,
      ip_version: $("setIpVersion").value,
      no_check_certificates: $("setNoCheckCerts").checked,
      sleep_requests: Number($("setSleepRequests").value || 0),
      geo_bypass: $("setGeoBypass").checked,
      geo_bypass_country: $("setGeoCountry").value.trim().toUpperCase(),
      extractor_args: $("setExtractorArgs").value.trim(),
  };
}

function saveSettings() {
  return api("/settings", {
    method: "POST",
    body: JSON.stringify(settingsFormPayload()),
  }).then((s) => {
    SETTINGS_SNAPSHOT = s;   // the preset diff reads this
    markSettingsDirty(false);  // the form was accepted as-is
    CFG.downloadDir = s.download_dir || CFG.downloadDir;
    renderWhere(s.download_dir);
    // the engine clamps (0 -> 1, junk refused): show what it actually stored
    $("setConc").value = s.max_concurrent;
    $("setFragments").value = s.fragments;
    $("setRetries").value = s.retries;
    $("setMaxDownloads").value = s.max_downloads;
    renderRawAccess(!!s.raw_args_enabled);
    return s;
  });
}

async function saveAndToast(msgEl) {
  msgEl.textContent = t("saving…");
  try {
    await saveSettings();
    msgEl.textContent = "";
    $("setMsg").textContent = "";
    $("ytdlpMsg").textContent = "";
    toast(t("Settings saved"), "ok", { key: "saved" });
  } catch (e) {
    msgEl.textContent = t("save failed: {msg}", { msg: e.message });
  }
}

$("setSave").onclick = () => saveAndToast($("setMsg"));
$("ytdlpSave").onclick = () => saveAndToast($("ytdlpMsg"));
async function discardSettingsChanges() {
  await loadSettings();
  toast(t("changes discarded"), "info", { key: "discard" });
}
if ($("setDiscard")) $("setDiscard").onclick = discardSettingsChanges;
if ($("ytdlpDiscard")) $("ytdlpDiscard").onclick = discardSettingsChanges;

const SETTINGS_RESET_DEFAULTS = {
  max_concurrent: 2,
  open_dir_on_complete: false,
  auto_resume: true,
  default_preset: "",
  filename_template: "%(title).100B [%(id)s].%(ext)s",
  filename_length: "standard",
  subtitles_mode: "off",
  subtitles_langs: "en",
  subtitles_auto: false,
  subtitles_to_srt: false,
  embed_metadata: false,
  embed_thumbnail: false,
  rate_limit: "",
  subfolders: "off",
  video_container: "auto",
  live_from_start: false,
  fragments: 1,
  retries: 10,
  max_downloads: 0,
  proxy: "",
  archive: false,
  skip_duplicates: true,
  sponsorblock_mode: "off",
  sponsorblock_categories: "sponsor, selfpromo",
  raw_args_enabled: false,
  raw_args: "",
  verbose: false,
  ip_version: "auto",
  no_check_certificates: false,
  sleep_requests: 0,
  geo_bypass: false,
  geo_bypass_country: "",
  extractor_args: "",
};

if ($("resetDefaultsBtn")) {
  $("resetDefaultsBtn").onclick = async () => {
    const ok = await askConfirm(
      t("Reset download and yt-dlp settings to defaults? Your folder, theme, and cookies stay as they are."),
      { okText: t("Reset to defaults"), danger: true },
    );
    if (!ok) return;
    try {
      await api("/settings", {
        method: "POST",
        body: JSON.stringify(SETTINGS_RESET_DEFAULTS),
      });
      await loadSettings();
      renderRawAccess(false);
      if (typeof syncMediaDeps === "function") syncMediaDeps();
      if (typeof renderTemplatePreview === "function") renderTemplatePreview();
      markSettingsDirty(false);
      toast(t("Settings reset to defaults"), "ok", { key: "saved" });
    } catch (e) {
      toast(t("save failed: {msg}", { msg: e.message }), "bad");
    }
  };
}

window.addEventListener("beforeunload", (e) => {
  if (!ANDROID() && SETTINGS_DIRTY) {
    e.preventDefault();
    e.returnValue = "";
  }
});
if ($("openAdvancedBtn")) {
  $("openAdvancedBtn").onclick = () => {
    showTab("settings");
    showSettingsTab("advanced");
  };
}
for (const id of ["setSubMode", "setSbMode", "setDupMode"]) {
  const node = $(id);
  if (node) node.addEventListener("change", syncMediaDeps);
}
$("setRawEnabled").onchange = (e) => renderRawAccess(e.target.checked);

// anything the user edits in Settings marks the form dirty, so a tab switch
// does not silently reload it from the server (v0.21.1 audit). Controls that
// persist themselves — or scratch boxes that were never settings — must not
// light the dot (v0.44.x audit: it stayed lit after a language or default-
// preset change, and typing in the preset-name box claimed unsaved work)
{
  const panel = $("panel-settings");
  if (panel) {
    const DIRTY_IGNORE = new Set(["setLang", "defaultPreset", "setConc",
                                  "presetName", "archiveEntry", "settingsSearch"]);
    for (const ev of ["input", "change"]) {
      panel.addEventListener(ev, (e) => {
        const id = e.target && e.target.id;
        if (id && DIRTY_IGNORE.has(id)) return;
        markSettingsDirty(true);
      });
    }
  }
}

/* "applied live" is a promise the field now keeps (v0.44.x audit): a change
   posts just this key, so the queue's capacity moves without a Save — the
   rest of the form keeps its unsaved edits untouched */
$("setConc").onchange = async () => {
  const n = Math.min(4, Math.max(1, Math.round(Number($("setConc").value) || 1)));
  $("setConc").value = n;
  try {
    const s = await api("/settings", { method: "POST",
                                       body: JSON.stringify({ max_concurrent: n }) });
    if (SETTINGS_SNAPSHOT) SETTINGS_SNAPSHOT.max_concurrent = s.max_concurrent;
    toast(t("Concurrent downloads: {n}", { n: s.max_concurrent }));
  } catch (e) {
    toast(t("could not apply: {msg}", { msg: e.message }), "bad");
  }
};

/* ---------- test cookies: the button that answers "did it work?" ---------- */
async function testCookies() {
  const msg = $("cookiesMsg");
  const btn = $("testCookies");
  btn.disabled = true;
  msg.textContent = t("testing…");
  msg.classList.remove("good", "bad");
  try {
    // the test must check what is on screen — the cookie fields ride as
    // transient overrides, so testing never commits the form (v0.44.x audit:
    // it used to silently save every dirty panel). The URL box stays the
    // subject when the user just pasted something.
    const url = ($("url").value || "").trim();
    const r = await api("/auth/check", {
      method: "POST",
      body: JSON.stringify({
        url: url || null,
        cookies_file: $("setCookies").value.trim(),
        cookies_from_browser: $("setCookiesBrowser").value,
      }),
    });
    msg.textContent = r.message;
    msg.classList.toggle("good", !!r.ok);
    msg.classList.toggle("bad", !r.ok);
    if (r.detail) msg.title = r.detail;
    if (r.cookies) {
      msg.textContent += " " + t("({domains})",
        { domains: r.cookies.domains.join(", ") || t("no domains") });
    }
  } catch (e) {
    msg.textContent = t("test failed: {msg}", { msg: e.message });
    msg.classList.add("bad");
  } finally {
    btn.disabled = false;
  }
}
$("testCookies").onclick = testCookies;

/* ---------- share target (Android): a link from another app --------------- */
/** MainActivity hands a shared link here once the UI is on screen: prefill the
 *  box and probe it. The format stays the user's choice, exactly like a paste. */
window.suravidlShared = (url) => {
  if (!url || typeof url !== "string") return;
  showTab("download");
  showSub("link");
  $("url").value = url.trim();
  syncUrlActions();
  syncStartState();
  // Settings → "A link shared to the app downloads at once": the share is the
  // whole instruction, so do not stop at the format list (v0.47.28)
  if (SETTINGS_SNAPSHOT && SETTINGS_SNAPSHOT.quick_share) { quickStart(); return; }
  doProbe();
  toast(t("shared link ready — pick a format"));
};

/* the bay's door: summary clicks are intercepted (preventDefault) so
   <details> never snaps its content in or out; the wrapper transitions
   explicit px height (measured via scrollHeight) + opacity together with
   overflow hidden only while moving, then clears all inline styles once
   settled so nothing clips or sticks. Closing flips d.open = false only
   after the fold completes (or the never-jam fallback fires).
   prefers-reduced-motion (motionMs(1) === 0) toggles instantly with no
   timers or listeners left behind. Programmatic opens (Studio, the armed
   strip) skip the door on purpose — they are "bring me there" actions. */
function wireBayDoor(d, bodyEl) {
  // one door, two houses: the deck's format bay and the FAQ's answers
  // (v0.42.1 — the FAQ snapped where the bay glided)
  const body = bodyEl || d.querySelector(".bay-body");
  if (!body) return;
  const clearInline = () => {
    body.style.height = "";
    body.style.opacity = "";
    body.style.overflow = "";
  };
  const seal = () => { clearInline(); d.open = false; };
  // one close in flight, one listener, one fallback (the audit): the old
  // per-click guard let a second click mid-close re-run the close AND the
  // first listener then sealed on the new transition — a slamming door
  let closing = false;
  let fallback = null;
  const disarm = () => {
    closing = false;
    if (fallback) { clearTimeout(fallback); fallback = null; }
    if (body._doorEnd) {
      body.removeEventListener("transitionend", body._doorEnd);
      body._doorEnd = null;
    }
  };
  const onEnd = (fn) => {                          // never two live listeners
    const h = (ev) => {
      if (ev.target !== body || ev.propertyName !== "height") return;
      body.removeEventListener("transitionend", h);
      if (body._doorEnd === h) body._doorEnd = null;
      fn();
    };
    body._doorEnd = h;
    body.addEventListener("transitionend", h);
  };
  d.addEventListener("toggle", () => {
    // the Studio button sits outside the fold — its state follows the door
    if (d.id === "ovBlock") {
      const b = $("studioBtn");
      if (b) b.setAttribute("aria-expanded", d.open ? "true" : "false");
    }
    if (!d.open) { disarm(); clearInline(); }
  });
  d.querySelector("summary").addEventListener("click", (e) => {
    e.preventDefault();                            // <details> must not snap
    const wantsOpen = !d.open || closing;          // a mid-close click reverses
    const wasShut = !d.open;
    const inFlight = !!body._doorEnd;
    disarm();
    if (motionMs(1) === 0) {
      clearInline();
      d.open = wantsOpen;
      return;
    }
    const curH = wasShut ? 0
      : (inFlight ? body.getBoundingClientRect().height
                  : (body.getBoundingClientRect().height || body.scrollHeight));
    const curO = wasShut ? "0" : getComputedStyle(body).opacity;
    if (wantsOpen) {
      body.style.overflow = "hidden";
      body.style.height = curH + "px";
      body.style.opacity = curO;
      if (wasShut) d.open = true;
      const target = body.scrollHeight;
      void body.offsetHeight;
      body.style.height = target + "px";
      body.style.opacity = "1";
      const settleOpen = () => {
        if (d.open && !closing) {
          disarm();
          clearInline();
        }
      };
      onEnd(settleOpen);
      fallback = setTimeout(settleOpen, motionMs(300));
      return;
    }
    closing = true;                                // close: fold, then flip
    body.style.overflow = "hidden";
    body.style.height = curH + "px";
    body.style.opacity = curO;
    void body.offsetHeight;
    body.style.height = "0px";
    body.style.opacity = "0";
    onEnd(() => { if (closing) { disarm(); seal(); } });
    fallback = setTimeout(() => {                  // a door that can never jam
      if (closing) { disarm(); seal(); }
    }, motionMs(300));
  });
}
wireBayDoor($("ovBlock"));

/* ---------- boot ---------- */
$("probeBtn").onclick = doProbe;
if ($("quickBtn")) $("quickBtn").onclick = quickStart;
// A different link invalidates the chapters the last probe found: sending
// them with a new URL would cut the wrong file at the wrong times (v0.47.29)
$("url").addEventListener("input", () => {
  if (!CHAPTERS.length) return;
  CHAPTERS = [];
  if ($("ovSplit")) $("ovSplit").checked = false;
  if ($("ovSplitField")) $("ovSplitField").hidden = true;
});
// Enter probes; Ctrl/Cmd+Enter is the shortcut for the one-tap path
$("url").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  if (e.metaKey || e.ctrlKey) { e.preventDefault(); quickStart(); }
  else { doProbe(); }
});
// the transport: picks arm a take; the START lamp commits it (v0.37.0)
$("bestBtn").onclick = () => commitTake($("bestBtn"));
$("studioBtn").onclick = () => {
  $("ovBlock").open = true;
  $("ovBlock").scrollIntoView({ block: "start" });
};
$("probeDetails").setAttribute("aria-expanded", "false");
$("probeDetails").setAttribute("aria-controls", "probeMsg");
$("probeDetails").onclick = () => {
  const hidden = $("probeMsg").classList.toggle("hidden");
  $("probeDetails").textContent = hidden ? t("Show details") : t("Hide details");
  $("probeDetails").setAttribute("aria-expanded", hidden ? "false" : "true");
};
$("audioNativeBtn").dataset.pick = "audio-native";
$("audioM4aBtn").dataset.pick = "audio-m4a";
$("audioMp3Btn").dataset.pick = "audio-mp3";
$("audioNativeBtn").onclick = () => armTake("audio-native", "keep original", $("audioNativeBtn"));
$("audioM4aBtn").onclick = () => armTake("audio-m4a", "m4a", $("audioM4aBtn"));
$("audioMp3Btn").onclick = () => armTake("audio-mp3", "mp3", $("audioMp3Btn"));
// the formats people kept asking for (review #9) — a picker beats raw args
$("audioMore").onchange = () => {
  const preset = $("audioMore").value;
  $("audioMore").value = "";
  if (!preset) return;
  armTake(preset, preset.replace(/^audio-/, ""), $("audioMore"));
};
renderTake();
$("playlistBtn").onclick = () => startJob($("url").value.trim(), null, null, true, $("playlistBtn"));
$("plAll").onclick = () => pickAll(true);
$("plNone").onclick = () => pickAll(false);
$("playlistItems").addEventListener("input", checkboxFromRange);   // typing reacts at once
$("playlistItems").addEventListener("change", checkboxFromRange);

/** Keep the field being typed into above the sticky save bar. Tapping an
 *  input on a phone raises the keyboard, which shrinks the visual viewport —
 *  the field ended up underneath the pinned footer exactly when the user was
 *  looking at it (motion review). Only scrolls when the field is actually
 *  obscured, so desktop focus never moves the page. */
document.addEventListener("focusin", (e) => {
  const field = e.target;
  if (!field || !/^(INPUT|SELECT|TEXTAREA)$/.test(field.tagName || "")) return;
  const r = field.getBoundingClientRect();
  const pad = 90;   // the sticky header and footer own this much of each edge
  if (r.top >= pad && r.bottom <= window.innerHeight - pad) return;   // visible
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  field.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
});

initOptionListKeyboard();

// v0.48.1: the palette decides whether the Wallpaper swatch EXISTS. It used
// to be read only when that accent was already chosen — a scheme nobody can
// see cannot be chosen, so Material You never appeared on any phone.
applyDynamicPalette();
applyTheme(CURRENT.theme, CURRENT.glass, CURRENT.accent);
if (ANDROID()) document.documentElement.dataset.host = "android";
if (LANG !== "en") applyStaticI18n();      // v0.44.0: English DOM is already translated
applyLanguageChrome();  // <html lang> + the window title
renderWhere(CFG.downloadDir);
wireCopyPath();
wireWelcome();
initOverrides();
$("presetSave").onclick = saveCurrentAsPreset;

/* The token the extension needs. It is already in this page's source — the
   engine inlines it so the UI can call its own API — so showing a masked copy
   costs nothing and saves a trip to ~/.suravidl/token, which the phone cannot
   make at all. Masked, because screenshots happen. */
function wireToken() {
  const el = $("apiToken");
  if (!el) return;
  const tok = (CFG && CFG.token) || "";
  el.textContent = tok ? tok.slice(0, 6) + "…" + tok.slice(-4) : t("not set");
  const btn = $("copyToken");
  if (btn) {
    btn.onclick = async () => {
      const legacy = (tok) => {          // most engines still allow this path
        try {
          const ta = document.createElement("textarea");
          ta.value = tok;
          ta.setAttribute("readonly", "");
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.append(ta);
          ta.select();
          const ok = document.execCommand("copy");
          ta.remove();
          return ok;
        } catch (_) { return false; }
      };
      let ok = false;
      if (navigator.clipboard) {
        try { await navigator.clipboard.writeText(tok); ok = true; }
        catch (_) { ok = legacy(tok); }
      } else {
        ok = legacy(tok);
      }
      if (!ok) {
        // "select it above" only works if the FULL token is up there — the
        // masked string copied an unusable half-token (v0.44.x audit)
        el.textContent = tok;
        try {
          const range = document.createRange();
          range.selectNodeContents(el);
          const sel = getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        } catch (_) { /* selection is best-effort */ }
      }
      btn.textContent = ok ? t("Copied") : t("Select it above");
      setTimeout(() => (btn.textContent = t("Copy")), 1800);
    };
  }
  el.title = t("send it as: Authorization: Bearer <token>");
}

function _bootMark(label) {
  try {
    if (localStorage.getItem("suravidl_boot_trace")
        || location.search.includes("boot_trace=1")) {
      performance.mark("suravidl:" + label);
      console.debug("[boot]", label, Math.round(performance.now()) + "ms");
    }
  } catch (_) { /* tracing is optional */ }
}

wireToken();
// Critical tier first (fits within HTTP/1.1's 6-connection limit):
const _firstJobs = refreshJobs();
initAppControls();
loadSettings();
loadVersions();
_firstJobs.finally(() => _bootMark("firstJobsRendered"));
// Deferred tier:
setTimeout(() => loadPresets(), 800);
wireUpdateRow();
wireWhatsNewRow();
setTimeout(() => checkAppUpdate(false, true), 3500);
maybeShowWhatsNew();
initPlayer();
initFolderSheet();
initBatch();
initUrlActions();
initSettingsSearch();
initShortcuts();
initArchive();
wireQueueFilters();
/* Start on Download — a quit and reopen is a fresh start, not a return to
   wherever the device was left (v0.38.1 report). The URL stays a real
   address: a hash that names a tab (#settings in a bookmark or a link)
   still opens it. */
(function bootTab() {
  const want = location.hash.slice(1);
  showTab(TABS.includes(want) ? want : "download", { keepScroll: true });
})();
/* 1.2s while something is moving, 10s when the queue is still: fifty
   loopback requests a minute to a sleeping engine is not free on a phone
   (v0.47.31 audit — the bins rail got the same treatment as a DOM guard). */
const JOBS_ACTIVE_MS = 1200, JOBS_IDLE_MS = 10000;
let JOBS_TIMER = null;
function scheduleJobsPoll(delay) {
  clearTimeout(JOBS_TIMER);
  JOBS_TIMER = setTimeout(async () => {
    try { await refreshJobs(); } catch (e) { /* refreshJobs reports its own */ }
    scheduleJobsPoll(JOBS_ACTIVE_NOW ? JOBS_ACTIVE_MS : JOBS_IDLE_MS);
  }, delay);
}
function pollNow() { scheduleJobsPoll(0); }
_firstJobs.finally(() => scheduleJobsPoll(JOBS_ACTIVE_NOW ? JOBS_ACTIVE_MS : JOBS_IDLE_MS));
_bootMark("appJsDone");

/* ---------- browser handoffs (v0.39.0) -----------------------------------
   The extension's popup hands a find to the engine; the engine probes it
   there (with the page's captured headers) and this deck picks the result
   up: the format list opens and the user chooses the quality — the popup
   stays a doorman. The seen-list lives in localStorage so a reload does
   not re-open the same handoff; the engine side keeps the item (and its
   headers — a job started from it reuses them) until its own TTL. */
let HANDOFF = null;               // { id, url } the deck is showing
let HANDOFF_ANNOUNCED = new Set();  // "preparing…" already said this session

function handoffSeen() {
  try { return JSON.parse(localStorage.getItem("suravidl.handoff.seen") || "[]"); }
  catch (_) { return []; }
}
function markHandoffSeen(id) {
  const seen = handoffSeen();
  if (!seen.includes(id)) {
    seen.push(id);
    try {
      localStorage.setItem("suravidl.handoff.seen", JSON.stringify(seen.slice(-20)));
    } catch (_) { /* private mode */ }
  }
}

function focusWindow() {
  // the desktop shell can raise itself; a plain browser tab just gets the
  // content when the user looks — the engine holds the handoff either way
  api("/app/focus", { method: "POST" }).catch(() => {});
}

async function checkHandoff() {
  if (document.hidden || window.AndroidHost) return;
  let items = [];
  try {
    ({ items } = await api("/handoff"));
  } catch (_) { return; }        // no engine, or one without handoffs
  const seen = handoffSeen();
  const fresh = (items || []).filter((h) => !seen.includes(h.id));
  if (!fresh.length) return;
  const h = fresh[0];
  if (h.status === "probing") {
    if (!HANDOFF_ANNOUNCED.has(h.id)) {
      HANDOFF_ANNOUNCED.add(h.id);
      showTab("download");
      $("url").value = h.url;
      $("probeMsg").className = "msg muted";
      $("probeMsg").textContent = t("preparing the video your browser sent…");
      $("probeMsg").classList.remove("hidden");
      $("probeSay").classList.add("hidden");
      $("probeDetails").classList.add("hidden");
      setScopes("scan", { say: "reading the source…" });
      $("probeBtn").classList.add("busy");
      focusWindow();
    }
    return;
  }
  markHandoffSeen(h.id);
  $("probeBtn").classList.remove("busy");
  if (h.status === "ready" && h.probe) {
    $("url").value = h.resolved_url || h.url;
    $("probeMsg").textContent = "";
    renderProbe($("url").value, h.probe);
    setScopes("live", { say: "sent from your browser — pick a take" });
    HANDOFF = { id: h.id, url: $("url").value };
    toast(t("Sent from your browser — pick the quality, then take it"), "info");
    focusWindow();
  } else {
    // the engine probed it and it failed; said the one way every failed probe
    // is said — and stored, so a language switch can say it again
    showProbeFailure(h.error || t("probe failed"), null, $("url").value.trim());
    toast(t("the browser sent a video, but reading it failed"), "bad");
  }
}

setInterval(checkHandoff, 2600);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    checkHandoff();
    refreshJobs();      // the queue is current the moment it is visible
    checkUpdatePermResume();
    window.onDynamicPaletteChanged();   // v0.48.1: the wallpaper may have moved
  }
});
checkHandoff();

/** Play a finished download without leaving the page (the v0.22 review's #10:
 *  "check what you downloaded, before you hunt for the file"). A media element
 *  cannot send an Authorization header, so the stream route also takes the
 *  page's own token in the query string. */
function openPlayer(job, file) {
  // one entry of a playlist row plays by basename; everything else plays the
  // job's own filepath (2026-09-27: playlist rows had no Play at all)
  PLAY_JOB = job;              // v0.46.9: the cut needs the take itself
  const stream = `/jobs/${encodeURIComponent(job.id)}/stream?`;
  if (file) {
    const name = baseName(file);
    openPlayerSrc(job.title || t("download"),
      stream + "name=" + encodeURIComponent(name) +
      "&token=" + encodeURIComponent(CFG.token), extOf(name));
    return;
  }
  openPlayerSrc(job.title || t("download"),
    stream + "token=" + encodeURIComponent(CFG.token), extOf(job.filepath));
}

/** The file's extension, lowercased ("e1.MP4" → "mp4"). */
function extOf(p) {
  return (String(p || "").split(".").pop() || "").toLowerCase();
}

/** The player modal, driven by whatever URL carries the media. */
function openPlayerSrc(title, src, ext) {
  const modal = $("playModal");
  if (modal) {
    clearTimeout(modal._clearTimer);
    modal._clearTimer = 0;
  }
  if (PLAY_NODE && typeof PLAY_NODE.pause === "function") {
    try { PLAY_NODE.pause(); } catch (_) {}
  }
  const isVideo = ["mp4", "m4v", "webm", "mkv", "mov"].includes(ext);
  const isText = ["srt", "vtt"].includes(ext);
  $("playTitle").textContent = title || t("download");
  const body = $("playBody");
  body.replaceChildren();
  let node;
  if (isVideo) {
    node = document.createElement("video");
    node.controls = true;
    node.autoplay = true;
    node.className = "player-video";
    node.playsInline = true;
    node.src = src;
  } else if (isText) {
    node = document.createElement("pre");
    node.className = "player-text";
    fetch(src).then((r) => r.text()).then((txt) => { node.textContent = txt; })
      .catch(() => { node.textContent = t("could not load the subtitles"); });
  } else {
    node = document.createElement("audio");
    node.controls = true;
    node.autoplay = true;
    node.className = "player-audio";
    node.src = src;
  }
  body.append(node);
  PLAY_NODE = node;            // v0.40.4: what the marks read
  PLAY_MARK = { in: "", out: "" };
  $("markIn").classList.toggle("hidden", !isVideo);
  $("markOut").classList.toggle("hidden", !isVideo);
  // v0.46.9: the cut appears for a playable take with a real file behind it
  $("cutTake").classList.toggle(
    "hidden", !(isVideo && PLAY_JOB && PLAY_JOB.filepath));
  renderMarkSay();
  // the lifecycle, not a class poke (the audit): a close timer still
  // pending from 170ms ago could execute and hide the just-opened player
  openModal($("playModal"));
  // v0.46.9: focus the take, not "Mark in" — Enter right after opening
  // used to write 0:00 into the clip start (critique round 3, minor)
  try { if (node.focus) node.focus(); } catch (_) { /* not focusable */ }
}

function closePlayer() {
  // the same exit every other dialog uses, then release the media element so a
  // hidden player cannot keep playing; closing used to hard-cut (motion review)
  const modal = $("playModal");
  if (PLAY_NODE && typeof PLAY_NODE.pause === "function") {
    try { PLAY_NODE.pause(); } catch (_) {}
  }
  closeModal(modal);
  PLAY_NODE = null;            // v0.40.4: nothing left to mark
  PLAY_JOB = null;             // v0.46.9: and nothing left to cut
  PLAY_MARK = { in: "", out: "" };
  renderMarkSay();
  clearTimeout(modal._clearTimer);
  const clearDelay = motionMs(180);
  if (clearDelay === 0) {
    modal._clearTimer = 0;
    $("playBody").replaceChildren();
  } else {
    modal._clearTimer = setTimeout(() => {
      modal._clearTimer = 0;
      $("playBody").replaceChildren();
    }, clearDelay);
  }
}

/** v0.40.4 / UX-09: Mark in / Mark out — stored locally in PLAY_MARK so
 *  trimming a finished file never leaks clip timestamps into the Download
 *  tab's next unrelated download. */
function markClip(which) {
  const node = PLAY_NODE;
  if (!node) return;
  const at = node.currentTime;
  if (typeof at !== "number" || !isFinite(at)) return;
  // v0.46.9: `const t = …` here shadowed the i18n helper — every mark
  // threw right after the write, so the toast never spoke and the option
  // chip stayed stale (critique round 3, P1). The seconds truncate for
  // the in and ceil for the out: a mark may give back a frame, never
  // take one.
  const v = clock(which === "in" ? Math.floor(at) : Math.ceil(at));
  if (which === "in") PLAY_MARK.in = v;
  else PLAY_MARK.out = v;
  renderMarkSay();
  toast(which === "in" ? t("clip starts at {v}", { v: v })
                       : t("clip ends at {v}", { v: v }));
}

/** The marks' own reading in the player's head (v0.46.9). */
function renderMarkSay() {
  const say = $("markSay");
  if (!say) return;
  const a = PLAY_MARK.in.trim();
  const b = PLAY_MARK.out.trim();
  say.textContent = a && b ? t("clip {a}–{b}", { a: a, b: b })
    : a ? t("in {a} — mark the out", { a: a })
      : b ? t("out {b} — mark the in", { b: b }) : "";
}

/** v0.46.9 "the cut": the marks trim the file you are watching. Local,
 *  lossless, no network — reads PLAY_MARK only. */
async function cutTake() {
  const job = PLAY_JOB;
  if (!job || !job.filepath) return;
  const start = PLAY_MARK.in.trim();
  const end = PLAY_MARK.out.trim();
  if (!start || !end) {
    toast(t("mark both ends first — in and out"), "info");
    return;
  }
  const btn = $("cutTake");
  btn.classList.add("busy");
  try {
    const r = await api(`/jobs/${encodeURIComponent(job.id)}/cut`, {
      method: "POST",
      body: JSON.stringify({ start: start, end: end }),
    });
    toast(t("cut filed — {name}", { name: (r.job && r.job.title) || "" }), "ok");
    refreshJobs();
  } catch (e) {
    toast(t("the cut failed: {msg}", { msg: e.message }), "bad");
  } finally {
    btn.classList.remove("busy");
  }
}

function initPlayer() {
  $("playClose").onclick = closePlayer;
  $("markIn").onclick = () => markClip("in");
  $("markOut").onclick = () => markClip("out");
  $("cutTake").onclick = cutTake;
  $("playModal").onclick = (e) => {
    if (e.target === $("playModal")) closePlayer();
  };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && isTopModal($("playModal")) && !$("playModal").classList.contains("closing")) {
      closePlayer();
    }
  });
}

/* ---------- the folder sheet ("open folder") ---------- */
/** Desktop shells reveal the folder itself in the OS file manager; on
 *  Android no file manager may open Android/data, so the folder is shown
 *  inside the app instead — every file with Play, and Open / Share through
 *  the host bridge (2026-09-27 report: "Add the open folder button too,
 *  below copy path"). */
async function openFolderSheet() {
  const list = $("folderList");
  list.replaceChildren(el("div", "muted", t("loading…")));
  openModal($("folderModal"));
  try {
    const r = await api("/files/list");
    $("folderTitle").textContent = r.files.length === 1
      ? t("downloads · 1 file")
      : t("downloads · {n} files", { n: r.files.length });
    list.replaceChildren();
    if (!r.files.length) {
      list.append(el("div", "muted", t("the folder is empty")));
      return;
    }
    for (const f of r.files) list.append(folderItem(f));
  } catch (e) {
    list.replaceChildren(
      el("div", "muted", t("could not read the folder: {msg}", { msg: e.message })));
  }
}

/** One file line of the folder sheet. */
function folderItem(f) {
  const item = el("div", "jitem");
  const name = el("span", "jname", f.name);
  name.title = f.path;
  item.append(name, el("span", "fsize", humanBytes(f.bytes)));
  if (f.kind === "video" || f.kind === "audio") {
    const play = el("button", "ghost-sm", t("Play"));
    play.onclick = () => openPlayerSrc(f.name,
      "/files/stream?path=" + encodeURIComponent(f.name) +
      "&token=" + encodeURIComponent(CFG.token), extOf(f.name));
    item.append(play);
  }
  if (ANDROID() && window.AndroidHost) {
    const open = el("button", "ghost-sm", t("Open"));
    open.onclick = () => {
      try { window.AndroidHost.openFile(f.path); }
      catch (e) { toast(t("could not open: {msg}", { msg: e.message }), "bad"); }
    };
    const share = el("button", "ghost-sm", t("Share"));
    share.onclick = () => {
      try { window.AndroidHost.shareFile(f.path); }
      catch (e) { toast(t("could not share: {msg}", { msg: e.message }), "bad"); }
    };
    item.append(open, share);
  }
  return item;
}

function initFolderSheet() {
  const modal = $("folderModal");
  if (!modal) return;
  $("folderClose").onclick = () => closeModal(modal);
  modal.onclick = (e) => { if (e.target === modal) closeModal(modal); };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && isTopModal(modal) && !modal.classList.contains("closing")) {
      closeModal(modal);
    }
  });
  $("openDir").onclick = async () => {
    if (DESKTOP) {
      try {
        await api("/app/reveal-dir", { method: "POST" });
        return;
      } catch (_) { /* no file manager on this shell — show the sheet */ }
    }
    openFolderSheet();
  };
}

/** Several links in the box at once: offer to queue them all (review #5).
 *  Pasting into a single-line input collapses the newlines to spaces, so a
 *  multi-line paste arrives as space-separated URLs — split on whitespace.
 *
 *  A link counts with a scheme, or as the bare host shape the engine already
 *  accepts ("youtu.be/x"): the UI used to demand a scheme, so pasting a bare
 *  link produced no batch at all while the engine would have taken it (UI
 *  review). */
const BARE_HOST = /^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(\/\S*)?$/i;

function pastedTokens() {
  const box = $("batchUrls");
  const text = box ? box.value.trim() : "";
  return text ? text.split(/\s+/) : [];
}

function extractUrlsFromText(text) {
  const s = String(text || "").trim();
  if (!s) return [];
  return s.split(/\s+/).filter((tok) =>
    /^(https?|ftp|magnet):/i.test(tok) || BARE_HOST.test(tok));
}

function pastedUrls() {
  return extractUrlsFromText(pastedTokens().join(" "));
}

/** Explicit Batch preset selector — completely isolated from Link's #ovBlock. */
function renderBatchPresets() {
  const sel = $("batchPreset");
  const badge = $("batchDefaultBadge");
  const defName = (SETTINGS_SNAPSHOT && SETTINGS_SNAPSHOT.default_preset) || "";
  if (badge) {
    if (defName) {
      badge.textContent = t("Default preset: {name}", { name: defName });
      badge.classList.remove("hidden");
    } else {
      badge.textContent = "";
      badge.classList.add("hidden");
    }
  }
  if (!sel) return;
  const keep = sel.value || "";
  sel.innerHTML = "";
  const useDef = el("option", "", t("Use my settings"));
  useDef.value = "";
  sel.append(useDef);
  const groups = [[true, t("built-in")], [false, t("saved")]];
  for (const [builtin, label] of groups) {
    const items = (PRESETS || []).filter((p) => !!p.builtin === builtin);
    if (!items.length) continue;
    const group = document.createElement("optgroup");
    group.label = label;
    for (const p of items) {
      const o = el("option", "", p.name +
        (p.description ? " — " + p.description : ""));
      o.value = p.name;
      group.append(o);
    }
    sel.append(group);
  }
  sel.value = (keep && Array.from(sel.options).some((o) => o.value === keep)) ? keep : "";
}

/** Build the batch job payload without inheriting Link-only overrides. */
function buildBatchPayload(urls) {
  const body = { urls };
  const preset = ($("batchPreset") && $("batchPreset").value) || "";
  if (preset) body.preset = preset;
  return body;
}

/* ---------- UX3-05: session-only recent probed links ---------- */
const RECENT_LINKS_KEY = "suravidl.recent_links";
const RECENT_LINKS_MAX = 5;

function loadRecentLinks() {
  try {
    const raw = sessionStorage.getItem(RECENT_LINKS_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(arr)) return [];
    return arr
      .filter((x) => x && typeof x.url === "string" && x.url.trim())
      .slice(0, RECENT_LINKS_MAX)
      .map((x) => ({ url: x.url.trim(), title: String(x.title || x.url).trim() }));
  } catch (_) {
    return [];
  }
}

function saveRecentLinks(list) {
  try {
    sessionStorage.setItem(RECENT_LINKS_KEY, JSON.stringify(list.slice(0, RECENT_LINKS_MAX)));
  } catch (_) { /* sessionStorage unavailable */ }
}

function recordRecentLink(url, title) {
  const cleanUrl = String(url || "").trim();
  if (!cleanUrl) return;
  const cleanTitle = String(title || cleanUrl).trim() || cleanUrl;
  const next = [{ url: cleanUrl, title: cleanTitle }]
    .concat(loadRecentLinks().filter((x) => x.url !== cleanUrl))
    .slice(0, RECENT_LINKS_MAX);
  saveRecentLinks(next);
  renderRecentLinks();
  syncUrlActions();
}

function clearRecentLinks() {
  try { sessionStorage.removeItem(RECENT_LINKS_KEY); } catch (_) {}
  closeRecentPopover();
  renderRecentLinks();
  syncUrlActions();
  toast(t("recent links cleared"), "info", { key: "recent" });
}

function closeRecentPopover() {
  const pop = $("recentPopover");
  const btn = $("urlRecentBtn");
  if (pop) pop.classList.add("hidden");
  if (btn) btn.setAttribute("aria-expanded", "false");
}

function openRecentPopover() {
  const list = loadRecentLinks();
  const pop = $("recentPopover");
  const btn = $("urlRecentBtn");
  if (!pop || !list.length) return;
  renderRecentLinks();
  pop.classList.remove("hidden");
  if (btn) btn.setAttribute("aria-expanded", "true");
}

function renderRecentLinks() {
  const box = $("recentList");
  const clearBtn = $("recentClearBtn");
  const headLbl = document.querySelector("#recentPopover .recent-head .lbl");
  if (headLbl) headLbl.textContent = t("Recent links");
  if (clearBtn) clearBtn.textContent = t("Clear recent");
  if (!box) return;
  const list = loadRecentLinks();
  box.replaceChildren();
  if (!list.length) {
    closeRecentPopover();
    return;
  }
  for (const item of list) {
    const b = el("button", "recent-item");
    b.type = "button";
    b.setAttribute("role", "option");
    b.title = item.url;
    b.append(el("span", "recent-title", item.title));
    b.append(el("span", "recent-url mono", item.url));
    b.onclick = () => {
      closeRecentPopover();
      if ($("url")) {
        $("url").value = item.url;
        PROBE_FAILED_URL = "";
        PROBE_OK_URL = "";
        syncUrlActions();
        renderMultiHint();
        syncStartState();
      }
      doProbe();
    };
    box.append(b);
  }
}

/* ---------- UX3-07: mobile probe collapsible options ---------- */
let PROBE_MORE_OPEN = false;

function syncProbeMore() {
  const btn = $("probeMoreBtn");
  const body = $("probeMoreBody");
  if (!btn || !body) return;
  const rows = [$("audioLangRow"), $("subsRow"), $("chapterRow")].filter(Boolean);
  const anyVisible = rows.some((r) => !r.classList.contains("hidden"));
  if (!anyVisible) {
    btn.classList.add("hidden");
    body.classList.remove("is-open");
    btn.setAttribute("aria-expanded", "false");
    return;
  }
  btn.classList.remove("hidden");
  body.classList.toggle("is-open", PROBE_MORE_OPEN);
  btn.setAttribute("aria-expanded", PROBE_MORE_OPEN ? "true" : "false");
  let active = 0;
  if (AUDIO_LANG) active += 1;
  if ($("ovSubLangs") && $("ovSubLangs").value.trim()) active += 1;
  if ($("ovClipStart") && $("ovClipStart").value.trim()) active += 1;
  const label = PROBE_MORE_OPEN ? t("Less options") : t("More options");
  btn.textContent = (!PROBE_MORE_OPEN && active > 0) ? `${label} (${active})` : label;
}

/* ---------- UX2-04: inline Clear/Paste + window drag-and-drop ---------- */
function syncUrlActions() {
  const inp = $("url");
  const pasteBtn = $("urlPasteBtn");
  const clearBtn = $("urlClearBtn");
  const recentBtn = $("urlRecentBtn");
  if (!inp) return;
  const has = !!inp.value.trim();
  if (pasteBtn) pasteBtn.classList.toggle("hidden", has);
  if (clearBtn) clearBtn.classList.toggle("hidden", !has);
  if (recentBtn) {
    const showRecent = !has && loadRecentLinks().length > 0;
    recentBtn.classList.toggle("hidden", !showRecent);
    if (!showRecent) closeRecentPopover();
  }
}

function resetUrlEntry() {
  const inp = $("url");
  if (inp) inp.value = "";
  PROBE_FAILED_URL = "";
  PROBE_OK_URL = "";
  PROBE_LIVE = false;
  PROBE_URL = "";
  LAST_PROBE = null;
  LAST_FAIL = null;
  CHAPTERS = [];
  PLAYLIST = null;
  PLAYLIST_NONE = false;
  if ($("ovTitle")) $("ovTitle").value = "";
  if ($("ovArtist")) $("ovArtist").value = "";
  if ($("ovClipStart")) $("ovClipStart").value = "";
  if ($("ovClipEnd")) $("ovClipEnd").value = "";
  if ($("ovSplit")) $("ovSplit").checked = false;
  if ($("ovSplitField")) $("ovSplitField").hidden = true;
  if (typeof syncChapterChipState === "function") syncChapterChipState();
  if (typeof renderOvCount === "function") renderOvCount();
  if ($("probeCard")) $("probeCard").classList.add("hidden");
  if ($("browserOffer")) $("browserOffer").classList.add("hidden");
  if ($("extOffer")) $("extOffer").classList.add("hidden");
  if ($("probeSay")) { $("probeSay").classList.add("hidden"); $("probeSay").textContent = ""; }
  if ($("probeDetails")) $("probeDetails").classList.add("hidden");
  if ($("probeMsg")) { $("probeMsg").textContent = ""; $("probeMsg").className = "msg muted"; }
  if ($("probeThumb")) { $("probeThumb").removeAttribute("src"); $("probeThumb").classList.add("hidden"); }
  if ($("probeUploader")) { $("probeUploader").textContent = ""; $("probeUploader").classList.add("hidden"); }
  if ($("qualityRow")) $("qualityRow").classList.add("hidden");
  if ($("qualityBtns")) $("qualityBtns").replaceChildren();
  if ($("playlistRow")) $("playlistRow").classList.add("hidden");
  const emptyCard = $("dlEmpty");
  if (emptyCard) emptyCard.classList.remove("hidden");
  setFormatsHead(false);
  setScopes("off", { src: "—", fmt: "—", size: "—", say: "feed the deck a link — the probe fills these" });
  renderMultiHint();
  syncStartState();
  renderTake();
  syncUrlActions();
  if (inp) inp.focus();
}

function openBatchWithUrls(urlsText) {
  if ($("batchUrls")) $("batchUrls").value = urlsText;
  showTab("download");
  renderBatchRow();
  renderBatchPresets();
  showSub("batch");
  if ($("batchUrls")) $("batchUrls").focus();
}

function isUrlDrag(dt) {
  if (!dt || !dt.types) return false;
  const types = Array.from(dt.types);
  const hasText = types.includes("text/uri-list") || types.includes("text/plain");
  return hasText;
}

function initUrlActions() {
  syncUrlActions();
  renderRecentLinks();
  const clearBtn = $("urlClearBtn");
  if (clearBtn) clearBtn.onclick = resetUrlEntry;
  const recentBtn = $("urlRecentBtn");
  if (recentBtn) {
    recentBtn.onclick = (e) => {
      e.stopPropagation();
      const pop = $("recentPopover");
      if (pop && !pop.classList.contains("hidden")) closeRecentPopover();
      else openRecentPopover();
    };
  }
  const recentClearBtn = $("recentClearBtn");
  if (recentClearBtn) recentClearBtn.onclick = clearRecentLinks;
  const urlInp = $("url");
  if (urlInp) {
    urlInp.addEventListener("focus", () => {
      if (!urlInp.value.trim() && loadRecentLinks().length) openRecentPopover();
    });
    urlInp.addEventListener("input", () => {
      if (urlInp.value.trim()) closeRecentPopover();
    });
    urlInp.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeRecentPopover();
    });
  }
  document.addEventListener("click", (e) => {
    const wrap = document.querySelector(".url-wrap");
    if (wrap && !wrap.contains(e.target)) closeRecentPopover();
  });
  const moreBtn = $("probeMoreBtn");
  if (moreBtn) {
    moreBtn.onclick = () => {
      PROBE_MORE_OPEN = !PROBE_MORE_OPEN;
      syncProbeMore();
    };
  }
  const pasteBtn = $("urlPasteBtn");
  if (pasteBtn) {
    pasteBtn.onclick = async () => {
      if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
        toast(t("clipboard unavailable — press Ctrl/Cmd+V in the box"), "info");
        if ($("url")) $("url").focus();
        return;
      }
      try {
        const text = String(await navigator.clipboard.readText() || "").trim();
        if (!text) {
          if ($("url")) $("url").focus();
          return;
        }
        const urls = extractUrlsFromText(text);
        if (urls.length >= 2) {
          openBatchWithUrls(urls.join("\n"));
          return;
        }
        if ($("url")) {
          $("url").value = urls.length === 1 ? urls[0] : text;
          PROBE_FAILED_URL = "";
          PROBE_OK_URL = "";
          syncUrlActions();
          renderMultiHint();
          syncStartState();
          $("url").focus();
        }
        if (urls.length === 1) doProbe();
      } catch (_) {
        toast(t("clipboard unavailable — press Ctrl/Cmd+V in the box"), "info");
        if ($("url")) $("url").focus();
      }
    };
  }
  let dragDepth = 0;
  const card = document.querySelector(".paste-card");
  const hint = $("dropHint");
  const globalBanner = $("globalDropBanner");
  const hideDrop = () => {
    dragDepth = 0;
    if (card) card.classList.remove("drop-active");
    if (hint) { hint.classList.add("hidden"); hint.textContent = ""; }
    if (globalBanner) { globalBanner.classList.add("hidden"); globalBanner.textContent = ""; }
  };
  window.addEventListener("dragenter", (e) => {
    if (!isUrlDrag(e.dataTransfer)) return;
    e.preventDefault();
    dragDepth += 1;
    const msg = t("Drop link to probe — or multiple links for Batch");
    const cardVisible = !!(card && card.offsetParent !== null);
    if (cardVisible) {
      if (card) card.classList.add("drop-active");
      if (hint) {
        hint.textContent = msg;
        hint.classList.remove("hidden");
      }
      if (globalBanner) { globalBanner.classList.add("hidden"); globalBanner.textContent = ""; }
    } else {
      if (card) card.classList.remove("drop-active");
      if (hint) { hint.classList.add("hidden"); hint.textContent = ""; }
      if (globalBanner) {
        globalBanner.textContent = msg;
        globalBanner.classList.remove("hidden");
      }
    }
  });
  window.addEventListener("dragover", (e) => {
    if (!isUrlDrag(e.dataTransfer)) return;
    e.preventDefault();
    try { e.dataTransfer.dropEffect = "copy"; } catch (_) { /* read-only */ }
  });
  window.addEventListener("dragleave", (e) => {
    if (!isUrlDrag(e.dataTransfer)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) hideDrop();
  });
  window.addEventListener("drop", (e) => {
    const dt = e.dataTransfer;
    hideDrop();
    if (!isUrlDrag(dt)) return;
    const uriList = String(dt.getData("text/uri-list") || "")
      .split(/\r?\n/)
      .filter((l) => l.trim() && !l.trim().startsWith("#"))
      .join("\n");
    const raw = uriList || String(dt.getData("text/plain") || "");
    const urls = extractUrlsFromText(raw);
    if (!urls.length) return;
    e.preventDefault();
    if (urls.length >= 2) {
      openBatchWithUrls(urls.join("\n"));
    } else {
      showTab("download");
      showSub("link");
      if ($("url")) {
        $("url").value = urls[0];
        PROBE_FAILED_URL = "";
        PROBE_OK_URL = "";
        syncUrlActions();
        renderMultiHint();
        syncStartState();
      }
      doProbe();
    }
  });
}

/* ---------- UX2-08: desktop keyboard shortcuts ---------- */
function handleAppShortcut(e) {
  if (!e || TOUR_ON) return false;
  const openOverlay = document.querySelector(".overlay:not(.hidden)");
  if (openOverlay) return false;
  const key = String(e.key || "");
  const tab = (document.body && document.body.dataset && document.body.dataset.tab) || "download";
  // Ctrl/Cmd+S saves Settings / yt-dlp when active (and swallows browser Save when clean)
  if ((e.ctrlKey || e.metaKey) && !e.altKey && key.toLowerCase() === "s") {
    if (tab === "settings" || tab === "ytdlp") {
      e.preventDefault();
      if (SETTINGS_DIRTY) {
        const saveBtn = tab === "ytdlp" ? $("ytdlpSave") : $("setSave");
        if (saveBtn) saveBtn.click();
      } else {
        toast(t("Already saved"), "info", { key: "saved" });
      }
      return true;
    }
    return false;
  }
  const tgt = e.target;
  const tag = (tgt && tgt.tagName) ? tgt.tagName.toUpperCase() : "";
  const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" ||
                 !!(tgt && tgt.isContentEditable);
  if (typing) return false;
  // ? opens FAQ straight to keyboard shortcuts
  if (key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) {
    e.preventDefault();
    openFaq({ section: "shortcuts" });
    return true;
  }
  // Alt+1..4 switches Download / Queue / Settings / yt-dlp
  if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && /^[1-4]$/.test(key)) {
    const idx = Number(key) - 1;
    if (TABS[idx]) {
      e.preventDefault();
      showTab(TABS[idx]);
      return true;
    }
  }
  // / focuses the current tab's primary link or search input (only when visible)
  if (key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
    let target = null;
    if (tab === "download") {
      target = SUBTAB === "batch" ? $("batchUrls")
        : SUBTAB === "follows" ? $("followUrl")
        : $("url");
    } else if (tab === "queue") {
      target = $("queueSearch");
    } else if (tab === "settings") {
      target = $("settingsSearch");
    } else if (tab === "ytdlp") {
      target = $("optionsSearch");
    }
    if (target && target.offsetParent !== null) {
      e.preventDefault();
      target.focus();
      return true;
    }
  }
  return false;
}

function initShortcuts() {
  document.addEventListener("keydown", handleAppShortcut);
}

/* ---------- UX2-09: cross-section Settings search ---------- */
function filterSettings() {
  const input = $("settingsSearch");
  const wrap = $("subwrap");
  const tabsBar = $("settingsTabs");
  const empty = $("settingsSearchEmpty");
  if (!input || !wrap) return;
  const q = input.value.trim().toLowerCase();
  const panels = Array.from(wrap.querySelectorAll(".spanel"));
  if (!q) {
    wrap.classList.remove("is-searching");
    if (tabsBar) tabsBar.classList.remove("is-searching");
    if (empty) empty.classList.add("hidden");
    for (const p of panels) {
      p.classList.remove("search-has-match", "search-no-match");
      for (const f of p.querySelectorAll(":scope > .field")) {
        f.classList.remove("search-match", "search-miss");
        const tag = f.querySelector(":scope > .search-tag");
        if (tag) tag.remove();
      }
    }
    const activeTab = document.querySelector("#settingsTabs .stab.active");
    showSettingsTab(activeTab ? activeTab.dataset.stab : "general");
    return;
  }
  wrap.classList.add("is-searching");
  if (tabsBar) tabsBar.classList.add("is-searching");
  let totalMatches = 0;
  for (const p of panels) {
    const stabName = p.id.replace(/^spanel-/, "");
    const stabBtn = document.querySelector(`#settingsTabs .stab[data-stab="${stabName}"]`);
    if (stabBtn && stabBtn.classList.contains("hidden")) {
      p.classList.add("hidden", "search-no-match");
      p.classList.remove("search-has-match");
      continue;
    }
    const sectionLabel = stabBtn ? stabBtn.textContent.trim() : stabName;
    let panelMatches = 0;
    for (const f of p.querySelectorAll(":scope > .field")) {
      if (f.classList.contains("hidden")) {
        f.classList.remove("search-match");
        const old = f.querySelector(":scope > .search-tag");
        if (old) old.remove();
        continue;
      }
      let tag = f.querySelector(":scope > .search-tag");
      const rawText = (f.childNodes && typeof f.childNodes.length === "number")
        ? Array.from(f.childNodes).filter((n) => n !== tag).map((n) => n.textContent || "").join(" ")
        : (f.textContent || "");
      const bits = [rawText, sectionLabel];
      for (const ctrl of f.querySelectorAll("input, select, textarea")) {
        if (ctrl.placeholder) bits.push(ctrl.placeholder);
        if (ctrl.getAttribute("aria-label")) bits.push(ctrl.getAttribute("aria-label"));
        if (ctrl.title) bits.push(ctrl.title);
      }
      const hay = bits.join(" ").toLowerCase();
      const hit = hay.includes(q);
      if (hit) {
        if (!tag) {
          tag = el("span", "chip search-tag", sectionLabel);
          f.insertBefore(tag, f.firstChild);
        } else if (tag.textContent !== sectionLabel) {
          tag.textContent = sectionLabel;
        }
        f.classList.add("search-match");
        f.classList.remove("search-miss");
        panelMatches += 1;
        totalMatches += 1;
      } else {
        if (tag) tag.remove();
        f.classList.remove("search-match");
        f.classList.add("search-miss");
      }
    }
    p.classList.toggle("hidden", panelMatches === 0);
    p.classList.toggle("search-has-match", panelMatches > 0);
    p.classList.toggle("search-no-match", panelMatches === 0);
  }
  if (empty) empty.classList.toggle("hidden", totalMatches > 0);
}

function initSettingsSearch() {
  const input = $("settingsSearch");
  if (!input) return;
  input.addEventListener("input", filterSettings);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && input.value.trim()) {
      e.preventDefault();
      e.stopPropagation();
      input.value = "";
      filterSettings();
    }
  });
}

function renderBatchRow() {
  const tokens = pastedTokens();
  const urls = pastedUrls();
  const junk = tokens.length - urls.length;
  // the desk (v0.46.5): the batch box is its own room, so ONE link pasted
  // here still gets the row (it used to need two in the shared Source box)
  const show = tokens.length >= 1;
  const over = urls.length > 20;          // the engine's own batch ceiling
  $("batchRow").classList.toggle("hidden", !show);
  if ($("batchHint")) $("batchHint").classList.toggle("hidden", show);
  const links = urls.length === 1
    ? t("1 link") : t("{n} links", { n: urls.length });
  // v0.40.5: a line the paste cannot use is named, not silently uncounted
  const skipped = junk
    ? (junk === 1 ? t("1 skipped — not a link")
                  : t("{n} skipped — not links", { n: junk })) : "";
  const say = urls.length ? [links, skipped].filter(Boolean).join(" · ") : skipped;
  $("batchCount").textContent = !show ? ""
    : over ? t("{links} pasted{skipped} — only 20 fit in one batch",
               { links: links, skipped: skipped ? " · " + skipped : "" })
    : urls.length > 1 ? say + t(" — queue them all?")
    : say;
  const check = $("batchCheck");
  if (check) check.classList.toggle("hidden", !(urls.length > 1 && !over));
  const ticked = BULK.filter((x) => x.ticked).length;
  if ($("batchBtn")) {
    $("batchBtn").textContent = BULK.length
      ? t("Queue {n} checked", { n: ticked }) : t("Queue all");
    const enough = BULK.length ? ticked > 0 : urls.length >= 1;
    $("batchBtn").disabled = over || !enough;
  }
}

function initBatch() {
  if ($("batchUrls")) {
    $("batchUrls").addEventListener("input", renderBatchRow);
    // typing over the paste invalidates the check pass it came from
    $("batchUrls").addEventListener("input", clearBulkPreview);
  }
  // the desk (v0.46.5): the sub-nav, and the hint that CARRIES a multi-link
  // paste from Link into Batch instead of letting the probe eat it
  for (const b of document.querySelectorAll(".subbtn")) {
    b.onclick = () => showSub(b.dataset.sub);
    // WAI-ARIA tabs, like #tabs and #settingsTabs already do: one tab stop,
    // arrows move between rooms (v0.47.31 audit)
    b.tabIndex = b.classList.contains("on") ? 0 : -1;
    b.addEventListener("keydown", (e) => {
      const list = [...document.querySelectorAll(".subbtn")];
      const i = list.indexOf(b);
      let t = null;
      if (e.key === "ArrowRight") t = list[(i + 1) % list.length];
      if (e.key === "ArrowLeft") t = list[(i - 1 + list.length) % list.length];
      if (e.key === "Home") t = list[0];
      if (e.key === "End") t = list[list.length - 1];
      if (!t) return;
      e.preventDefault();
      t.focus();
      showSub(t.dataset.sub);
    });
  }
  if ($("url")) $("url").addEventListener("input", renderMultiHint);
  if ($("multiGoBatch")) {
    $("multiGoBatch").onclick = () => {
      const carry = $("url").value.trim();
      if (carry && $("batchUrls")) $("batchUrls").value = carry;
      $("url").value = "";
      syncUrlActions();
      renderMultiHint();
      renderBatchRow();
      renderBatchPresets();
      showSub("batch");
      if ($("batchUrls")) $("batchUrls").focus();
    };
  }
  renderBatchPresets();
  // NO eager renderBatchRow() here: it reads BULK, and BULK's `let` runs
  // later in the file — calling at load dies in TDZ and takes the whole
  // script (and the sub-nav) with it. The row paints on input, and when
  // the Batch room opens (showSub). (Caught by the rig, v0.46.5.)
  renderMultiHint();
  if ($("batchCheck")) $("batchCheck").onclick = checkBatch;
  $("batchBtn").onclick = async () => {
    // with a check pass on screen, only the ticked rows ride; without one,
    // the whole paste does (v0.46.0)
    const urls = BULK.length
      ? BULK.filter((x) => x.ticked).map((x) => x.url)
      : pastedUrls();
    if (!urls.length) return;
    const body = buildBatchPayload(urls);
    $("batchBtn").classList.add("busy");
    try {
      const r = await api("/jobs/batch",
        { method: "POST", body: JSON.stringify(body) });
      if ($("batchUrls")) $("batchUrls").value = "";
      renderBatchRow();
      clearBulkPreview();
      const n = (r.jobs || []).length;
      const skipped = r.skipped || [];
      const qOpts = { actions: [{ label: t("Show queue"), onClick: () => showTab("queue") }] };
      if (skipped.length) {
        toast(t("{n} queued · {k} skipped: {err}",
                { n: n, k: skipped.length, err: skipped[0].error }), "bad", qOpts);
      } else {
        toast(t("{n} links queued", { n: n }), "info", qOpts);
      }
      refreshJobs();
    } catch (e) {
      toast(t("could not queue those links: {msg}", { msg: e.message }), "bad");
    } finally {
      $("batchBtn").classList.remove("busy");
    }
  };
}

/* ---------- v0.46.5 "the desk": Download's three jobs, named ----------
 * Link (default) keeps the single flow; Batch owns the many-links box;
 * Watch list owns the follows. Naming the jobs is the discoverability —
 * the features stop hiding in one long column. */
let SUBTAB = "link";

function showSub(name, opts) {
  const prev = SUBTAB;
  SUBTAB = ["link", "batch", "follows"].includes(name) ? name : "link";
  let incoming = null;
  for (const n of ["link", "batch", "follows"]) {
    const id = "sub" + n[0].toUpperCase() + n.slice(1);
    const panel = $(id);
    const btn = $(id + "Btn");
    const on = n === SUBTAB;
    if (on) incoming = panel;
    if (panel) panel.classList.toggle("hidden", !on);
    if (btn) {
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
      btn.tabIndex = on ? 0 : -1;
    }
  }
  if (incoming && prev !== SUBTAB) markArrival(incoming, "spanel-in");
  if (!(opts && opts.keepScroll)) scrollTo({ top: 0, behavior: "instant" });
  if (SUBTAB === "follows") renderFollows();
  if (SUBTAB === "batch") renderBatchRow();
  if (SUBTAB === "batch") renderBatchPresets();
}

function renderMultiHint() {
  const hint = $("multiHint");
  if (!hint || !$("url")) return;
  const text = $("url").value.trim();
  const urls = text ? text.split(/\s+/).filter((s) =>
    /^(https?|ftp|magnet):/i.test(s) || BARE_HOST.test(s)) : [];
  hint.classList.toggle("hidden", urls.length < 2);
  if (urls.length >= 2 && $("multiSay")) {
    $("multiSay").textContent =
      t("{n} links — better in Batch", { n: urls.length });
  }
}

/* ---------- v0.46.0: the paste list looks before it leaps ----------
 * The batch door existed (v0.40.5): paste, queue all, hear about failures
 * afterwards. This adds the missing half — a check pass: every link is
 * probed (bounded, three at a time) and becomes a row with its real name,
 * its length and host, or its own honest refusal; tick what is good, then
 * queue. Tapping a row goes the full single-link way (format picking). */
let BULK = [];

function clearBulkPreview() {
  if (!BULK.length) return;
  BULK = [];
  const l = $("batchList");
  if (l) { l.textContent = ""; l.classList.add("hidden"); }
  renderBatchRow();
}

function bulkHost(u) {
  try { return new URL(u).hostname.replace(/^www\./, ""); } catch (_) { return u; }
}

function bulkMeta(info, url) {
  const bits = [];
  const d = info && Number(info.duration);
  if (d > 0) {
    const s = Math.round(d);
    const mm = s >= 3600 ? Math.floor(s / 3600) + ":" + String(Math.floor((s % 3600) / 60)).padStart(2, "0")
                         : String(Math.floor(s / 60));
    bits.push(mm + ":" + String(s % 60).padStart(2, "0"));
  }
  bits.push(bulkHost(url));
  return bits.join(" \u00b7 ");
}

function bulkRow(it) {
  const row = el("div", "bulk");
  const box = el("input");
  box.type = "checkbox";
  box.checked = true;
  box.setAttribute("aria-label", t("include this link"));
  const name = el("span", "bulkname", t("queued for a check\u2026"));
  const meta = el("span", "bulkmeta", "");
  row.append(box, name, meta);
  box.onchange = () => { it.ticked = box.checked; renderBatchRow(); };
  row.onclick = (e) => {
    if (e.target === box) return;
    $("url").value = it.url;
    syncUrlActions();
    renderMultiHint();
    renderBatchRow();
    showSub("link");      // the probe lands in the Link room (v0.46.5)
    doProbe();
  };
  it.el = row; it.box = box; it.name = name; it.meta = meta;
  return row;
}

async function probeInto(it) {
  try {
    const info = await api("/probe", {
      method: "POST", body: JSON.stringify({ url: it.url }),
    });
    it.name.textContent = (info && info.title) || bulkHost(it.url);
    it.meta.textContent = bulkMeta(info, it.url);
    it.el.classList.add("ok");
  } catch (e) {
    it.ticked = false;
    it.box.checked = false;
    it.el.classList.add("bad");
    it.name.textContent = t(humanErr(e.message, e.detail, it.url));
    it.meta.textContent = t("checked and refused \u2014 tick it anyway if you know better");
  }
}

async function checkBatch() {
  const urls = pastedUrls();
  if (urls.length < 2) return;
  const list = $("batchList");
  if (!list) return;
  list.textContent = "";
  list.classList.remove("hidden");
  BULK = urls.map((u) => ({ url: u, ticked: true }));
  for (const it of BULK) list.append(bulkRow(it));
  renderBatchRow();
  let i = 0;
  const worker = async () => {
    while (i < BULK.length) {
      const it = BULK[i++];
      await probeInto(it);
    }
  };
  await Promise.all([worker(), worker(), worker()]);
  renderBatchRow();
}

/** The download archive used to be a black box (review #7): show what is in
 *  it, and let the user forget an entry so that video can be fetched again. */
async function loadArchive() {
  try {
    const a = await api("/archive");
    const n = a.count || 0;
    ARCHIVE_COUNT = n;
    $("archiveCount").textContent = n
      ? (n === 1 ? t("· 1 entry") : t("· {n} entries", { n: n })) : t("· empty");
    syncMediaDeps();
    const list = $("archiveList");
    list.replaceChildren();
    list.classList.remove("hidden");
    if (!n) {
      list.append(el("div", "muted small", t("nothing archived yet")));
      return;
    }
    const entries = (a.entries || []).slice(-50).reverse();
    if (a.entries && entries.length < n) {
      list.append(el("div", "muted small",
        t("showing the last {shown} of {n}", { shown: entries.length, n: n })));
    }
    for (const line of entries) {
      const row = el("div", "jrow");
      row.append(el("span", "small mono", line));
      const forget = el("button", "ghost-sm", t("forget"));
      forget.setAttribute("aria-label",
        t("Forget archive entry {entry}", { entry: line }));
      forget.onclick = async () => {
        try {
          await api("/archive/forget",
            { method: "POST", body: JSON.stringify({ entry: line }) });
          toast(t("forgotten — that video can be downloaded again"), "info");
          loadArchive();
        } catch (e) {
          toast(t("could not forget: {msg}", { msg: e.message }), "bad");
        }
      };
      row.append(forget);
      list.append(row);
    }
  } catch (e) {
    toast(t("could not read the archive: {msg}", { msg: e.message }), "bad");
  }
}

function initArchive() {
  $("archiveShow").onclick = () => {
    const list = $("archiveList");
    if (!list.classList.contains("hidden") && list.childElementCount) {
      list.classList.add("hidden");
      return;
    }
    loadArchive();
  };
  $("archiveForget").onclick = async () => {
    const entry = $("archiveEntry").value.trim();
    if (!entry) { toast(t("paste an archive entry first"), "bad"); return; }
    try {
      const r = await api("/archive/forget",
        { method: "POST", body: JSON.stringify({ entry }) });
      toast(r.removed === 1 ? t("forgotten 1 entry")
                            : t("forgotten {n} entries", { n: r.removed }),
        "info");
      $("archiveEntry").value = "";
      loadArchive();
    } catch (e) {
      toast(t("could not forget: {msg}", { msg: e.message }), "bad");
    }
  };
}

/** Put a failed job's URL and options back into the Download tab so the next
 *  attempt can be different — a site that refused one format often takes
 *  another, and re-running the identical request is a loop (review #11). */
function editAndRetry(j) {
  $("url").value = j.url || "";
  clearOv();
  if (j.preset) { OV.preset = j.preset; $("ovPreset").value = j.preset; }
  const ov = j.overrides || {};
  if (ov.subtitles_mode) $("ovSubs").value = ov.subtitles_mode;
  if (ov.subtitles_langs) $("ovSubLangs").value = ov.subtitles_langs;
  if (ov.sponsorblock_mode) $("ovSb").value = ov.sponsorblock_mode;
  $("ovMeta").value = ov.embed_metadata === true ? "on"
    : ov.embed_metadata === false ? "off" : "";
  $("ovThumb").value = ov.embed_thumbnail === true ? "on"
    : ov.embed_thumbnail === false ? "off" : "";
  if (ov.raw_args) $("ovRaw").value = ov.raw_args;
  if (ov.video_container) $("ovContainer").value = ov.video_container;
  if (ov.archive_ignore) $("ovArchive").value = "ignore";
  if (ov.download_sections) {
    const [start, end] = String(ov.download_sections)
      .replace(/^\*/, "").split("-");
    $("ovClipStart").value = (start || "").trim();
    $("ovClipEnd").value = (end || "").trim();
  }
  // v0.47.29: a failed job's own title/artist and its chapter cut come back
  // with it, or "edit & retry" would silently drop them
  if (ov.meta_title && $("ovTitle")) $("ovTitle").value = ov.meta_title;
  if (ov.meta_artist && $("ovArtist")) $("ovArtist").value = ov.meta_artist;
  if (ov.split_chapters && Array.isArray(ov.chapters) && ov.chapters.length) {
    CHAPTERS = ov.chapters.map((c) => [Number(c[0]), Number(c[1]), c[2] || ""]);
    if ($("ovSplit")) $("ovSplit").checked = true;
    if ($("ovSplitField")) $("ovSplitField").hidden = false;
  }
  const hasOv = !!(j.preset || Object.keys(ov).length);
  renderOvCount();
  showTab("download");
  showSub("link");
  syncUrlActions();
  syncStartState();
  if ($("ovBlock")) $("ovBlock").open = hasOv;
  if ($("url")) $("url").focus({ preventScroll: true });
  const unsupported = /unsupported url|no (suitable )?extractor/i.test(j.error || "");
  if (!unsupported && /^https?:\/\//i.test(String(j.url || "").trim())) {
    doProbe();
  }
  toast(t("loaded the failed settings — change what you like, then start it"), "info");
}

addEventListener("scroll", () => {
  document.body.classList.toggle("scrolled", scrollY > 4);
}, { passive: true });
