// The extension's own phrasebook (v0.44.x): the same zero-build pattern the
// app ships — the English text is the key, one dictionary, one t(). The
// language preference (`extLang` in storage.local) is "auto" (default: follow
// the running app's /settings language, else navigator.language), "en", or "id".
//
// Loaded before popup.js / options.js (see the script tags). Nothing here
// touches the network, storage, or the DOM at import time — the guarded
// applyI18n() is what paints the static strings, and the Node test harness
// (no querySelectorAll) walks past it.
const I18N = {
  "suravidl — engine": "suravidl — mesin",
  "suravidl · engine": "suravidl · mesin",
  "Connect the extension to your engine": "Hubungkan ekstensi ke mesinmu",
  "The extension hands streams to the suravidl app running on this computer. Paste the address and the token the app shows — nothing leaves your machine.":
    "Ekstensi menyerahkan stream ke aplikasi suravidl yang berjalan di komputer ini. Tempel alamat dan token yang ditampilkan aplikasi — tidak ada yang keluar dari mesinmu.",
  "Usually http://127.0.0.1:8787 — leave it unless you changed the port.":
    "Biasanya http://127.0.0.1:8787 — biarkan kecuali kamu mengganti port.",
  "In the app: Settings → Authentication → API token → Copy.":
    "Di aplikasi: Pengaturan → Autentikasi → Token API → Salin.",
  "Show": "Tampilkan",
  "Hide": "Sembunyikan",
  "Show the token": "Tampilkan token",
  "Hide the token": "Sembunyikan token",
  "checking…": "memeriksa…",
  "which ones": "yang mana saja",
  "Select all": "Pilih semua",
  "Select none": "Kosongkan",
  "Select at least one stream": "Pilih minimal satu stream",
  "Choose quality in suravidl": "Pilih kualitas di suravidl",
  "Quick download — best quality": "Unduh cepat — kualitas terbaik",
  "Download this page with the app": "Unduh halaman ini dengan aplikasi",
  "Links on this page": "Tautan di halaman ini",
  "Checking links…": "Memeriksa tautan…",
  "Download at best quality": "Unduh kualitas terbaik",
  "Download — {name}": "Unduh — {name}",
  "Quality — {name}": "Kualitas — {name}",
  "Sent": "Terkirim",
  "This player streams through JavaScript": "Pemutar ini menyiarkan lewat JavaScript",
  "{n} parts": "{n} bagian",
  "All qualities": "Semua kualitas",
  "suravidl needs its API token": "suravidl membutuhkan token API",
  "The app refuses every download without it, so nothing on this page can be sent yet.":
    "Aplikasi menolak setiap unduhan tanpa token ini, jadi belum ada yang bisa dikirim dari halaman ini.",
  "In the app: Settings → Authentication → API token → Copy. Paste it into the extension's options.":
    "Di aplikasi: Pengaturan → Autentikasi → Token API → Salin. Tempel di opsi ekstensi.",
  "Open the token settings": "Buka pengaturan token",
  "This extension is older than the app": "Ekstensi ini lebih lama dari aplikasinya",
  "This extension is newer than the app (v{v}). Update the app from its own window.":
    "Ekstensi ini lebih baru dari aplikasinya (v{v}). Perbarui aplikasi dari jendelanya sendiri.",
  "This copy is v{v}; the app needs v{min} or newer.":
    "Salinan ini v{v}; aplikasi butuh v{min} atau lebih baru.",
  "Update it where you installed it — the browser's extensions page, or the store — then reopen the popup.":
    "Perbarui di tempat kamu memasangnya — halaman ekstensi browser, atau toko — lalu buka ulang popup.",
  "The suravidl app needs an update": "Aplikasi suravidl perlu diperbarui",
  "Update suravidl from its own window — then reopen this popup.":
    "Perbarui suravidl dari jendelanya sendiri — lalu buka ulang popup ini.",
  "Testing connection…": "Menguji koneksi…",
  "Connected to suravidl v{v}": "Terhubung ke suravidl v{v}",
  "Connected to suravidl": "Terhubung ke suravidl",
  "Token didn't match — copy it again from suravidl (401)": "Token tidak cocok — salin lagi dari suravidl (401)",
  "Saved — suravidl isn't running right now": "Tersimpan — suravidl sedang tidak berjalan",
  "Saved — unexpected response ({status})": "Tersimpan — respons tidak terduga ({status})",
  "Enter a valid http:// or https:// URL": "Masukkan URL http:// atau https:// yang valid",
  "API token (required)": "Token API (wajib)",
  "No token saved: every download will be refused until you paste one here.":
    "Belum ada token: setiap unduhan akan ditolak sampai kamu menempelkannya di sini.",
  "saved — but no token: downloads will be refused": "tersimpan — tapi tanpa token: unduhan akan ditolak",
  "The extension can only offer files the page fetches as addresses. Let the app fetch the page itself — the button below does that.":
    "Ekstensi hanya bisa menawarkan berkas yang diambil halaman sebagai alamat. Biarkan aplikasi mengambil halamannya sendiri — tombol di bawah melakukannya.",
  "The app fetches this page directly — it uses your cookies if the page needs them.":
    "Aplikasi mengambil halaman ini langsung — memakai cookie kamu jika halaman membutuhkannya.",
  "✓ Sent — suravidl is fetching the page itself.": "✓ Terkirim — suravidl mengambil halamannya sendiri.",
  "✓ Sent — suravidl is downloading that link.": "✓ Terkirim — suravidl sedang mengunduh tautan itu.",
  "Nothing playing yet": "Belum ada yang diputar",
  "Open a webpage with a video to detect it here.": "Buka halaman web yang memutar video untuk mendeteksinya di sini.",
  "If this page has a video, play it for a moment, then press Check again.":
    "Kalau halaman ini memutar video, putar sebentar lalu tekan Cek lagi.",
  "Check again": "Cek lagi",
  "suravidl isn’t running": "suravidl sedang tidak berjalan",
  "Open the suravidl app, then try again.": "Buka aplikasi suravidl, lalu coba lagi.",
  "Try again": "Coba lagi",
  "Engine settings…": "Pengaturan mesin…",
  "Not installed yet?": "Belum terpasang?",
  "Get suravidl from GitHub ↗": "Dapatkan suravidl dari GitHub ↗",
  "Playlist": "Daftar putar",
  "Video": "Video",
  "Audio": "Audio",
  "Fragment": "Fragmen",
  "Stream": "Stream",
  "best": "terbaik",
  "Newest": "Terbaru",
  "Earlier": "Sebelumnya",
  "Download": "Unduh",
  "Quality": "Kualitas",
  "{n} videos found on this page": "{n} video ditemukan di halaman ini",
  "Pick the one you are watching — the newest find is often the next reel.":
    "Pilih yang sedang kamu tonton — temuan terbaru sering kali reel berikutnya.",
  "If the video you are watching is not here, reload the page and play it for a second.":
    "Kalau video yang kamu tonton tidak ada di sini, muat ulang halaman lalu putar sebentar.",
  "Earlier on this page": "Sebelumnya di halaman ini",
  "This video — {n} streams": "Video ini — {n} stream",
  "Show {n} earlier finds on this page": "Tampilkan {n} temuan sebelumnya di halaman ini",
  "Show 1 earlier find on this page": "Tampilkan 1 temuan sebelumnya di halaman ini",
  "Queue all {n} at best quality": "Antre {n} sekaligus — kualitas terbaik",
  "Sending…": "Mengirim…",
  "Sending to suravidl…": "Mengirim ke suravidl…",
  "✓ Sent — suravidl is downloading it in best quality.":
    "✓ Terkirim — suravidl mengunduhnya dengan kualitas terbaik.",
  "✓ Sent — {n} downloading at best quality.":
    "✓ Terkirim — {n} diunduh dengan kualitas terbaik.",
  "{n} skipped.": "{n} dilewati.",
  "✓ Sent — this suravidl build downloads it straight away.":
    "✓ Terkirim — build suravidl ini langsung mengunduhnya.",
  "✓ Sent — choose the quality in suravidl.":
    "✓ Terkirim — pilih kualitasnya di suravidl.",
  "Couldn't reach suravidl — open the app, then try again.":
    "Tidak bisa menjangkau suravidl — buka aplikasinya, lalu coba lagi.",
  "suravidl didn't accept the saved token — open Engine settings and paste the current one.":
    "suravidl menolak token tersimpan — buka Pengaturan mesin dan tempel token terbaru.",
  "suravidl couldn't read this one — the app knows why.":
    "suravidl tidak bisa membaca yang ini — aplikasinya tahu kenapa.",
  "something went wrong sending it — try again.":
    "ada yang salah saat mengirim — coba lagi.",
  "Recent downloads": "Unduhan terbaru",
  "Queued": "Dalam antrean",
  "Downloading": "Mengunduh",
  "Finalizing": "Menyelesaikan",
  "Done": "Selesai",
  "Failed": "Gagal",
  "Stopped": "Berhenti",
  "Cancelled": "Dibatalkan",
  "Paused": "Dijeda",
  "Interrupted": "Terputus",
  "engine ready": "mesin siap",
  "not running": "tidak berjalan",
  "Open suravidl": "Buka suravidl",
  "Open suravidl — {name}": "Buka suravidl — {name}",
  "suravidl engine ready — Open suravidl": "mesin suravidl siap — Buka suravidl",
  "{n} audio": "{n} audio",
  "Hide the separate streams": "Sembunyikan stream terpisah",
  "Show the {n} separate streams": "Tampilkan {n} stream terpisah",
  "Video found on this page": "Video ditemukan di halaman ini",
  "{n} streams found on this page": "{n} stream ditemukan di halaman ini",
  "Tick the ones you want — queue them all at best, or choose quality for the first in the app.":
    "Centang yang kamu mau — antre semuanya sekaligus, atau pilih kualitas untuk yang pertama di aplikasi.",
  "The quality picker is in the app — suravidl opens ready to choose.":
    "Pemilih kualitas ada di aplikasi — suravidl terbuka siap memilih.",
  "Show the raw link — {name}": "Tampilkan tautan mentah — {name}",
  "Engine URL": "URL mesin",
  "Language": "Bahasa",
  "Follow the app": "Ikuti aplikasi",
  "Save": "Simpan",
  "from suravidl → Settings → Authentication": "dari suravidl → Pengaturan → Autentikasi",
};

function browserLang() {
  return (typeof navigator !== "undefined" && navigator
          && String(navigator.language || "").toLowerCase().startsWith("id"))
    ? "id" : "en";
}

function normalizeExtLang(val) {
  return (val === "en" || val === "id") ? val : "auto";
}

let LANG = browserLang();

function setLang(lang) {
  const next = (lang === "en" || lang === "id") ? lang : browserLang();
  const changed = next !== LANG;
  LANG = next;
  return changed;
}

function t(s, vars) {
  let out = (LANG === "id" && I18N[s] != null) ? I18N[s] : s;
  if (vars) {
    for (const k of Object.keys(vars)) {
      out = out.split("{" + k + "}").join(String(vars[k]));
    }
  }
  return out;
}

/** Everything static in the page, one pass — the app's own pattern. */
function applyI18n() {
  if (!document.querySelectorAll) return;   // the Node harness has no DOM
  document.querySelectorAll("[data-i18n]").forEach((n) => {
    n.textContent = t(n.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-ph]").forEach((n) => {
    n.placeholder = t(n.dataset.i18nPh);
  });
  if (document.documentElement) document.documentElement.lang = LANG;
}
